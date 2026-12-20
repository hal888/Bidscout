"""
Reddit 主动需求信号采集器（三级采集策略：官方 OAuth2 优先 → Arctic Shift 公开归档 API 零 Key 默认 → Atom RSS 降级）。

双模式监控策略：
1. 明牌发单区（hiring_subreddits，如 r/forhire、r/hiring）：仅保留 `[Hiring]` 发单帖，自动剔除 `[For Hire]`；
2. 隐性痛点区（pain_subreddits，如 r/shopify、r/n8n、r/SaaS）：按求助/自动化/外包意图词初筛后进入 L2 AI 判定。

鉴权与数据源说明：
- 若在 `.env` 配置了 `REDDIT_CLIENT_ID` 与 `REDDIT_CLIENT_SECRET`，优先通过 `https://oauth.reddit.com/r/{subreddit}/new` 拉取；
- 默认零 Key 模式直接通过社区公开的 Arctic Shift Reddit 归档检索接口（`https://arctic-shift.photon-reddit.com/api/posts/search`）
  拉取最新帖子，无需 Reddit OAuth 审批且不触发匿名 429 限流；
- 若 Arctic Shift 临时不可用，再自动降级尝试官方 Atom RSS。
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

        if not targets:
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

        logger.info(f"[Reddit] 本轮共拉取去重后需求信号 {len(collected)} 条 (mode={backend_used})")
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
