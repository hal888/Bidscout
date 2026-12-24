"""
Reddit 主动需求信号采集器（三级采集策略：官方 OAuth2 优先 → Arctic Shift 公开归档 API 零 Key 默认 → Atom RSS 降级）。

三模式监控策略：
1. 明牌发单区（hiring_subreddits，如 r/forhire、r/hiring）：仅保留 `[Hiring]` 发单帖，自动剔除 `[For Hire]`；
2. 隐性痛点区（pain_subreddits，如 r/shopify、r/n8n、r/TattooArtists）：按求助/自动化/求工具词初筛后进入 L2 AI 判定；
3. 全站求工具/微 SaaS 挖掘（enable_global_search + global_search_queries）：突破固定 Subreddit 限制，
   在全 Reddit 扫描「looking for a website / recommend a tool / willing to pay」等高意图标题，
   经噪音板块黑名单 + 商业动作词初筛后入库，同时兼顾「定制外包接单」与「垂直微 SaaS 需求灵感库」。
"""

import hashlib
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from bs4 import BeautifulSoup
from loguru import logger

from src.config import RedditSourceConfig, SecretsConfig
from src.models import JobItem
from src.sources.base import BaseSource

_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


class RedditSource(BaseSource):
    """基于官方 OAuth2 / Arctic Shift 公开 API / Atom RSS 的 Reddit 主动需求信号采集器。"""

    OAUTH_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
    OAUTH_LIST_URL = "https://oauth.reddit.com/r/{subreddit}/new"
    OAUTH_SEARCH_URL = "https://oauth.reddit.com/search"
    PUBLIC_SEARCH_JSON_URL = "https://www.reddit.com/search.json"
    PUBLIC_SEARCH_RSS_URL = "https://www.reddit.com/search.rss"
    ARCTIC_SHIFT_URL = "https://arctic-shift.photon-reddit.com/api/posts/search"
    RSS_URL_TEMPLATE = "https://www.reddit.com/r/{subreddit}/new/.rss"
    USER_AGENT = "macOS:com.bidscout.radar:v1.0 (personal lead radar)"

    def __init__(
        self,
        config: RedditSourceConfig,
        secrets: Optional[SecretsConfig] = None,
    ) -> None:
        self.config = config
        self.secrets = secrets or SecretsConfig()
        self._access_token: str = ""
        self._token_expires_at: float = 0.0
        self._warned_anon_429: bool = False

    @property
    def name(self) -> str:
        """数据源名称。"""
        return "reddit_rss"

    def fetch_jobs(self) -> list[JobItem]:
        """依次拉取明牌发单板块与隐性痛点板块的最新帖子并去重。"""
        if not self.config.enabled:
            return []

        targets: list[tuple[str, str]] = []
        for sub in self.config.hiring_subreddits:
            if sub and sub.strip():
                targets.append((sub.strip(), "explicit_hiring"))
        for sub in self.config.pain_subreddits:
            if sub and sub.strip():
                targets.append((sub.strip(), "implicit_pain"))

        tool_subreddits = (
            [sub.strip() for sub in self.config.tool_request_subreddits if sub and sub.strip()]
            if self.config.enable_global_search
            else []
        )
        global_queries = (
            [q.strip() for q in self.config.global_search_queries if q and q.strip()]
            if (self.config.enable_global_search and self.config.enable_reddit_com_global_search)
            else []
        )

        if not targets and not tool_subreddits and not global_queries:
            return []

        collected: dict[str, JobItem] = {}
        use_oauth = bool(self.secrets.reddit_client_id and self.secrets.reddit_client_secret)
        rss_rate_limited = False
        backend_used = "arctic_shift"

        with httpx.Client(
            timeout=15.0,
            headers={"User-Agent": self.USER_AGENT},
            follow_redirects=True,
        ) as client:
            oauth_token = self._ensure_oauth_token(client) if use_oauth else ""
            if oauth_token:
                backend_used = "oauth"

            # 模式 1 & 2：拉取指定明牌发单板块与垂类痛点板块
            for idx, (subreddit, signal_type) in enumerate(targets):
                if idx > 0:
                    time.sleep(0.5)

                items: list[JobItem] = []
                if oauth_token:
                    items = self._fetch_oauth_subreddit(client, oauth_token, subreddit, signal_type)
                else:
                    # 默认优先走 Arctic Shift 公开归档 API（免 Key、无 429）
                    items, ok = self._fetch_arctic_shift_subreddit(client, subreddit, signal_type)
                    if not ok and not rss_rate_limited:
                        # Arctic Shift 异常时再降级尝试官方 Atom RSS
                        xml_text, rate_limited = self._fetch_rss(client, subreddit)
                        if rate_limited:
                            rss_rate_limited = True
                            if not self._warned_anon_429:
                                self._warned_anon_429 = True
                                logger.warning(
                                    "[Reddit] Arctic Shift 临时不可用且匿名 RSS 被限流 (429/403)，下轮再试。"
                                )
                        elif xml_text:
                            backend_used = "rss_fallback"
                            items = self._parse_atom_feed(
                                xml_text, subreddit=subreddit, signal_type=signal_type
                            )

                for item in items:
                    collected[item.external_id] = item

            # 模式 3A：国内直连主力 —— 通过 Arctic Shift 扫描高付费率垂直行业板块池，
            # 本地一次性匹配全套「求网站/求工具/求软件」意图短语 + 商业动作词（连续 3 次失败自动熔断防刷屏）
            arctic_consecutive_failures = 0
            for t_idx, subreddit in enumerate(tool_subreddits):
                if not oauth_token and arctic_consecutive_failures >= 3:
                    logger.warning(
                        "[Reddit] Arctic Shift 连续 3 次返回异常（服务端可能维护中），已熔断本轮剩余行业池扫描。"
                    )
                    break
                if targets or t_idx > 0:
                    time.sleep(0.3)

                tool_items: list[JobItem] = []
                if oauth_token:
                    tool_items = self._fetch_oauth_tool_subreddit(client, oauth_token, subreddit)
                else:
                    tool_items, ok = self._fetch_arctic_shift_tool_subreddit(client, subreddit)
                    arctic_consecutive_failures = 0 if ok else (arctic_consecutive_failures + 1)

                for item in tool_items:
                    collected.setdefault(item.external_id, item)

            # 模式 3B（可选）：海外/代理或 OAuth2 环境下的 reddit.com 全站关键词搜索，超时立即熔断不阻塞
            global_aborted = False
            for q_idx, query in enumerate(global_queries):
                if global_aborted:
                    break
                if targets or tool_subreddits or q_idx > 0:
                    time.sleep(1.2)

                global_items: list[JobItem] = []
                if oauth_token:
                    global_items, aborted = self._fetch_oauth_global_query(
                        client, oauth_token, query
                    )
                    if aborted:
                        global_aborted = True
                else:
                    global_items, ok, aborted = self._fetch_public_json_global_query(
                        client, query
                    )
                    if not ok:
                        if aborted:
                            global_aborted = True
                            if not self._warned_anon_429:
                                self._warned_anon_429 = True
                                logger.warning(
                                    "[Reddit] reddit.com 全站搜索不可达或触发限流，已熔断本轮全站检索（垂类行业池不受影响）。"
                                )
                        else:
                            rss_items, rss_aborted = self._fetch_public_rss_global_query(client, query)
                            if rss_items:
                                global_items = rss_items
                            elif rss_aborted:
                                global_aborted = True

                for item in global_items:
                    # 若同一帖子已在明牌/痛点板块采集过，保留高优先级的原记录
                    collected.setdefault(item.external_id, item)

        logger.info(
            f"[Reddit] 本轮共拉取去重后需求信号 {len(collected)} 条 "
            f"(mode={backend_used}, subreddits={len(targets)}, "
            f"tool_subreddits={len(tool_subreddits)}, global_queries={len(global_queries)})"
        )
        return list(collected.values())

    def _ensure_oauth_token(self, client: httpx.Client) -> str:
        """使用 Reddit Client Credentials 换取/复用 OAuth2 Access Token。"""
        now = time.time()
        if self._access_token and now < self._token_expires_at - 60:
            return self._access_token

        try:
            resp = client.post(
                self.OAUTH_TOKEN_URL,
                auth=(self.secrets.reddit_client_id, self.secrets.reddit_client_secret),
                data={"grant_type": "client_credentials"},
            )
            resp.raise_for_status()
            body = resp.json()
            token = str(body.get("access_token") or "").strip()
            expires_in = int(body.get("expires_in") or 3600)
            if token:
                self._access_token = token
                self._token_expires_at = now + expires_in
                return token
        except Exception as exc:
            logger.warning(f"[Reddit] 获取 OAuth2 Token 失败，将自动切换 Arctic Shift 公开 API: {exc}")
        return ""

    def _fetch_arctic_shift_subreddit(
        self,
        client: httpx.Client,
        subreddit: str,
        signal_type: str,
    ) -> tuple[list[JobItem], bool]:
        """通过 Arctic Shift 公开 Reddit 归档 API 拉取单个板块最新帖子，返回 (items, ok)。"""
        try:
            resp = client.get(
                self.ARCTIC_SHIFT_URL,
                params={
                    "subreddit": subreddit,
                    "limit": 25,
                    "sort": "desc",
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            posts = payload.get("data") if isinstance(payload, dict) else []
            if not isinstance(posts, list):
                return [], True
            return self._parse_post_dicts(posts, subreddit=subreddit, signal_type=signal_type), True
        except Exception as exc:
            logger.warning(f"[Reddit] Arctic Shift 拉取 r/{subreddit} 失败: {exc}")
            return [], False

    def _fetch_arctic_shift_tool_subreddit(
        self,
        client: httpx.Client,
        subreddit: str,
    ) -> tuple[list[JobItem], bool]:
        """
        通过国内直连的 Arctic Shift API 拉取单个垂直行业板块最新 25 条帖子，
        并在本地一次性匹配「求网站/求工具/求软件」意图短语与商业动作词。
        """
        try:
            resp = client.get(
                self.ARCTIC_SHIFT_URL,
                params={
                    "subreddit": subreddit,
                    "limit": 25,
                    "sort": "desc",
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            posts = payload.get("data") if isinstance(payload, dict) else []
            if not isinstance(posts, list):
                return [], True
            return (
                self._parse_global_post_dicts(
                    posts,
                    matched_query=f"pool:r/{subreddit}",
                    require_intent_phrase=True,
                ),
                True,
            )
        except Exception as exc:
            logger.warning(f"[Reddit] Arctic Shift 行业池拉取 r/{subreddit} 失败: {exc}")
            return [], False

    def _fetch_oauth_tool_subreddit(
        self,
        client: httpx.Client,
        token: str,
        subreddit: str,
    ) -> list[JobItem]:
        """已配置 OAuth2 时拉取垂直行业板块最新帖并执行「求工具/求网站」过滤。"""
        url = self.OAUTH_LIST_URL.format(subreddit=subreddit)
        try:
            resp = client.get(
                url,
                params={"limit": 25},
                headers={"Authorization": f"Bearer {token}", "User-Agent": self.USER_AGENT},
            )
            if resp.status_code == 429:
                return []
            resp.raise_for_status()
            children = ((resp.json().get("data") or {}).get("children")) or []
            posts = [
                child.get("data")
                for child in children
                if isinstance(child, dict) and isinstance(child.get("data"), dict)
            ]
            return self._parse_global_post_dicts(
                posts,
                matched_query=f"pool:r/{subreddit}",
                require_intent_phrase=True,
            )
        except Exception as exc:
            logger.warning(f"[Reddit] OAuth 行业池拉取 r/{subreddit} 失败: {exc}")
            return []

    def _fetch_public_json_global_query(
        self,
        client: httpx.Client,
        query: str,
    ) -> tuple[list[JobItem], bool, bool]:
        """
        通过 Reddit 公开全站 JSON 搜索接口（无需 Key）检索全站最新「求工具/求网站」帖子。
        返回：(items, ok, rate_limited)
        """
        try:
            resp = client.get(
                self.PUBLIC_SEARCH_JSON_URL,
                params={
                    "q": f'title:"{query}"',
                    "sort": "new",
                    "t": "day",
                    "limit": self.config.global_limit_per_query,
                    "raw_json": 1,
                },
            )
            if resp.status_code in (429, 403):
                return [], False, True
            resp.raise_for_status()
            children = ((resp.json().get("data") or {}).get("children")) or []
            posts = [
                child.get("data")
                for child in children
                if isinstance(child, dict) and isinstance(child.get("data"), dict)
            ]
            return self._parse_global_post_dicts(posts, matched_query=query), True, False
        except httpx.TimeoutException:
            logger.warning(f"[Reddit] 公开全站 JSON 检索 '{query}' 超时（国内网络通常需代理）")
            return [], False, True
        except Exception as exc:
            logger.warning(f"[Reddit] 公开全站 JSON 检索 '{query}' 失败: {exc}")
            return [], False, False

    def _fetch_public_rss_global_query(
        self,
        client: httpx.Client,
        query: str,
    ) -> tuple[list[JobItem], bool]:
        """
        通过 Reddit 公开全站 Atom RSS 接口降级检索全站最新帖子。
        返回：(items, rate_limited)
        """
        try:
            resp = client.get(
                self.PUBLIC_SEARCH_RSS_URL,
                params={
                    "q": f'title:"{query}"',
                    "sort": "new",
                    "t": "day",
                    "limit": self.config.global_limit_per_query,
                },
            )
            if resp.status_code in (429, 403):
                return [], True
            resp.raise_for_status()
            return self._parse_global_atom_feed(resp.text, matched_query=query), False
        except Exception as exc:
            logger.warning(f"[Reddit] 公开全站 RSS 检索 '{query}' 失败: {exc}")
            return [], False

    def _parse_global_atom_feed(self, xml_text: str, matched_query: str) -> list[JobItem]:
        """将 Reddit 全站 search.rss Atom XML 转为标准字典后复用三层降噪解析逻辑。"""
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            logger.warning(f"[Reddit] 解析全站 RSS XML 失败: {exc}")
            return []

        posts: list[dict[str, Any]] = []
        for entry in root.findall("atom:entry", _ATOM_NS):
            title = (entry.findtext("atom:title", default="", namespaces=_ATOM_NS) or "").strip()
            entry_id = (entry.findtext("atom:id", default="", namespaces=_ATOM_NS) or "").strip()
            updated = (entry.findtext("atom:updated", default="", namespaces=_ATOM_NS) or "").strip()
            published = (entry.findtext("atom:published", default="", namespaces=_ATOM_NS) or "").strip()
            content_html = entry.findtext("atom:content", default="", namespaces=_ATOM_NS) or ""

            link_el = entry.find("atom:link", _ATOM_NS)
            url = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
            cat_el = entry.find("atom:category", _ATOM_NS)
            subreddit = (cat_el.attrib.get("term", "") if cat_el is not None else "").strip()
            if not subreddit and "/r/" in url:
                parts = url.split("/r/", maxsplit=1)[1].split("/", maxsplit=1)
                subreddit = parts[0].strip()

            plain_desc = BeautifulSoup(content_html, "html.parser").get_text("\n", strip=True)
            published_dt = self._parse_iso_datetime(published or updated)
            posts.append(
                {
                    "name": entry_id,
                    "subreddit": subreddit,
                    "title": title,
                    "selftext": plain_desc,
                    "permalink": url,
                    "created_utc": published_dt.timestamp() if published_dt else None,
                    "over_18": False,
                }
            )
        return self._parse_global_post_dicts(posts, matched_query=matched_query)

    def _fetch_oauth_global_query(
        self,
        client: httpx.Client,
        token: str,
        query: str,
    ) -> tuple[list[JobItem], bool]:
        """已配置 OAuth2 时，使用官方 oauth.reddit.com/search 全站搜索接口拉取最新帖子。"""
        try:
            resp = client.get(
                self.OAUTH_SEARCH_URL,
                params={
                    "q": f'title:"{query}"',
                    "sort": "new",
                    "t": "day",
                    "limit": self.config.global_limit_per_query,
                },
                headers={"Authorization": f"Bearer {token}", "User-Agent": self.USER_AGENT},
            )
            if resp.status_code == 429:
                logger.warning(f"[Reddit] OAuth 全站搜索触发限流 (429)，query='{query}'")
                return [], True
            resp.raise_for_status()
            children = ((resp.json().get("data") or {}).get("children")) or []
            posts = [
                child.get("data")
                for child in children
                if isinstance(child, dict) and isinstance(child.get("data"), dict)
            ]
            return self._parse_global_post_dicts(posts, matched_query=query), False
        except Exception as exc:
            logger.warning(f"[Reddit] OAuth 全站搜索 '{query}' 失败: {exc}")
            return [], False

    def _parse_global_post_dicts(
        self,
        posts: list[dict[str, Any]],
        matched_query: str,
        require_intent_phrase: bool = False,
    ) -> list[JobItem]:
        """
        解析「求工具/求网站」帖子并执行三层降噪：
        1. 剔除 NSFW（over_18）、已删除帖及噪音板块黑名单（娱乐/盗版/作业等）；
        2. 剔除上下文过短（小于 global_min_text_chars）的一句话灌水帖；
        3. 若 require_intent_phrase=True（行业池拉取模式），校验命中至少 1 个求工具/求网站意图短语；
        4. 校验至少命中 1 个商业/工作流动作词（global_business_keywords）。
        """
        excluded_subs = {
            sub.strip().lower().removeprefix("r/")
            for sub in self.config.global_exclude_subreddits
            if sub and sub.strip()
        }
        intent_phrases = [
            q.strip().lower()
            for q in self.config.global_search_queries
            if q and q.strip()
        ]
        biz_kws = [
            kw.strip().lower()
            for kw in self.config.global_business_keywords
            if kw and kw.strip()
        ]

        items: list[JobItem] = []
        for post in posts:
            if not isinstance(post, dict):
                continue
            if post.get("over_18") is True:
                continue

            subreddit = str(post.get("subreddit") or "").strip()
            if not subreddit or subreddit.lower() in excluded_subs:
                continue

            title = str(post.get("title") or "").strip()
            selftext = str(post.get("selftext") or "").strip()
            if not title or selftext in ("[removed]", "[deleted]"):
                continue

            # 过滤过短灌水帖（缺少场景上下文无法判断商业价值）
            combined_text = f"{title}\n{selftext}".strip()
            if len(combined_text) < self.config.global_min_text_chars:
                continue

            lower_combined = combined_text.lower()
            # 行业板块池模式下，校验帖子确实表达了「求网站/求工具/求软件/愿付费」意图
            if require_intent_phrase and intent_phrases:
                if not any(phrase in lower_combined for phrase in intent_phrases):
                    continue

            # 商业/工作流动作词二次初筛
            if biz_kws and not any(kw in lower_combined for kw in biz_kws):
                continue

            permalink = str(post.get("permalink") or "").strip()
            raw_name = str(post.get("name") or "").strip()
            raw_id = str(post.get("id") or "").strip()
            if not permalink and raw_id:
                permalink = f"/r/{subreddit}/comments/{raw_id}/"
            if not permalink:
                continue

            if raw_name:
                external_id = raw_name
            elif raw_id:
                external_id = raw_id if raw_id.startswith("t3_") else f"t3_{raw_id}"
            else:
                external_id = ""

            created_utc = post.get("created_utc")
            published_at = (
                datetime.fromtimestamp(created_utc, tz=timezone.utc)
                if isinstance(created_utc, (int, float))
                else None
            )
            url = f"https://www.reddit.com{permalink}" if permalink.startswith("/") else permalink

            items.append(
                JobItem(
                    platform="reddit",
                    external_id=external_id or hashlib.sha256(url.encode("utf-8")).hexdigest()[:16],
                    title=title[:220],
                    description=(selftext or title)[:3500],
                    url=url,
                    budget_type="unknown",
                    currency="USD",
                    # 保留行业板块标签 r/<subreddit> + ToolRequest / MicroSaaS 标签，便于在 Web 控制台按行业或微SaaS灵感检索
                    skills=[f"r/{subreddit}", "Reddit", "ToolRequest", "MicroSaaS"],
                    bid_count=int(post["num_comments"]) if isinstance(post.get("num_comments"), int) else None,
                    published_at=published_at,
                    signal_type="tool_request",
                    raw_payload=f"[query={matched_query}] {(selftext or title)}"[:2500],
                )
            )
        return items

    def _fetch_oauth_subreddit(
        self,
        client: httpx.Client,
        token: str,
        subreddit: str,
        signal_type: str,
    ) -> list[JobItem]:
        """通过官方 oauth.reddit.com JSON API 拉取单个板块最新帖子。"""
        url = self.OAUTH_LIST_URL.format(subreddit=subreddit)
        try:
            resp = client.get(
                url,
                params={"limit": 25},
                headers={"Authorization": f"Bearer {token}", "User-Agent": self.USER_AGENT},
            )
            if resp.status_code == 429:
                logger.warning(f"[Reddit] OAuth 接口触发限流 (429)，板块=r/{subreddit}")
                return []
            resp.raise_for_status()
            children = ((resp.json().get("data") or {}).get("children")) or []
            return self._parse_oauth_children(children, subreddit=subreddit, signal_type=signal_type)
        except Exception as exc:
            logger.warning(f"[Reddit] OAuth 拉取 r/{subreddit} 失败: {exc}")
            return []

    def _parse_oauth_children(
        self,
        children: list[dict[str, Any]],
        subreddit: str,
        signal_type: str,
    ) -> list[JobItem]:
        """将 Reddit OAuth JSON children 列表解析为 JobItem。"""
        posts = [
            child.get("data")
            for child in children
            if isinstance(child, dict) and isinstance(child.get("data"), dict)
        ]
        return self._parse_post_dicts(posts, subreddit=subreddit, signal_type=signal_type)

    def _parse_post_dicts(
        self,
        posts: list[dict[str, Any]],
        subreddit: str,
        signal_type: str,
    ) -> list[JobItem]:
        """将标准 Reddit 帖子字典列表（OAuth / Arctic Shift 通用）解析为 JobItem。"""
        items: list[JobItem] = []
        for post in posts:
            if not isinstance(post, dict):
                continue
            title = str(post.get("title") or "").strip()
            selftext = str(post.get("selftext") or "").strip()
            # 剔除已被版主删除/作者撤回的无效帖子
            if selftext in ("[removed]", "[deleted]"):
                continue

            permalink = str(post.get("permalink") or "").strip()
            raw_name = str(post.get("name") or "").strip()
            raw_id = str(post.get("id") or "").strip()
            if not permalink and raw_id:
                permalink = f"/r/{subreddit}/comments/{raw_id}/"
            if not title or not permalink:
                continue
            if not self._matches_signal_rule(title, selftext, signal_type):
                continue

            # 统一规范为 t3_<id>，确保 OAuth / Arctic Shift / RSS 三种模式跨渠道去重一致
            if raw_name:
                external_id = raw_name
            elif raw_id:
                external_id = raw_id if raw_id.startswith("t3_") else f"t3_{raw_id}"
            else:
                external_id = ""

            created_utc = post.get("created_utc")
            published_at = (
                datetime.fromtimestamp(created_utc, tz=timezone.utc)
                if isinstance(created_utc, (int, float))
                else None
            )
            url = f"https://www.reddit.com{permalink}" if permalink.startswith("/") else permalink
            items.append(
                JobItem(
                    platform="reddit",
                    external_id=external_id or hashlib.sha256(url.encode("utf-8")).hexdigest()[:16],
                    title=title[:220],
                    description=(selftext or title)[:3500],
                    url=url,
                    budget_type="unknown",
                    currency="USD",
                    skills=[f"r/{subreddit}", "Reddit"],
                    bid_count=int(post["num_comments"]) if isinstance(post.get("num_comments"), int) else None,
                    published_at=published_at,
                    signal_type=signal_type,
                    raw_payload=(selftext or title)[:2500],
                )
            )
        return items

    def _fetch_rss(self, client: httpx.Client, subreddit: str) -> tuple[str, bool]:
        """拉取单个 subreddit 的官方 Atom RSS 内容，返回 (xml_text, is_rate_limited)。"""
        url = self.RSS_URL_TEMPLATE.format(subreddit=subreddit)
        try:
            resp = client.get(url)
            if resp.status_code in (429, 403):
                return "", True
            resp.raise_for_status()
            return resp.text, False
        except Exception as exc:
            logger.warning(f"[Reddit] 拉取 r/{subreddit} RSS 失败: {exc}")
            return "", False

    def _parse_atom_feed(self, xml_text: str, subreddit: str, signal_type: str) -> list[JobItem]:
        """解析 Reddit Atom XML，并按板块类型执行明牌/痛点过滤。"""
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            logger.warning(f"[Reddit] 解析 r/{subreddit} XML 失败: {exc}")
            return []

        items: list[JobItem] = []
        for entry in root.findall("atom:entry", _ATOM_NS):
            title = (entry.findtext("atom:title", default="", namespaces=_ATOM_NS) or "").strip()
            entry_id = (entry.findtext("atom:id", default="", namespaces=_ATOM_NS) or "").strip()
            updated = (entry.findtext("atom:updated", default="", namespaces=_ATOM_NS) or "").strip()
            published = (entry.findtext("atom:published", default="", namespaces=_ATOM_NS) or "").strip()
            content_html = entry.findtext("atom:content", default="", namespaces=_ATOM_NS) or ""

            link_el = entry.find("atom:link", _ATOM_NS)
            url = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
            if not title or not url:
                continue

            plain_desc = BeautifulSoup(content_html, "html.parser").get_text("\n", strip=True)
            if not self._matches_signal_rule(title, plain_desc, signal_type):
                continue

            external_id = entry_id or hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
            published_at = self._parse_iso_datetime(published or updated)

            items.append(
                JobItem(
                    platform="reddit",
                    external_id=external_id,
                    title=title[:220],
                    description=(plain_desc or title)[:3500],
                    url=url,
                    budget_type="unknown",
                    currency="USD",
                    skills=[f"r/{subreddit}", "Reddit"],
                    published_at=published_at,
                    signal_type=signal_type,
                    raw_payload=plain_desc[:2500],
                )
            )
        return items

    def _matches_signal_rule(self, title: str, description: str, signal_type: str) -> bool:
        """按明牌发单区 / 隐性痛点区分别应用本地初筛规则。"""
        lower_title = title.lower()
        if signal_type == "explicit_hiring":
            if "[for hire]" in lower_title or "for hire" in lower_title[:25]:
                return False
            return "[hiring]" in lower_title or "hiring" in lower_title or "looking for" in lower_title

        pain_kws = [kw.strip().lower() for kw in self.config.pain_keywords if kw and kw.strip()]
        if not pain_kws:
            return True
        haystack = f"{lower_title}\n{description.lower()}"
        return any(kw in haystack for kw in pain_kws)

    @staticmethod
    def _parse_iso_datetime(raw_ts: str) -> Optional[datetime]:
        """解析 Atom ISO 时间戳。"""
        text = (raw_ts or "").strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
