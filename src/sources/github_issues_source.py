"""
GitHub Issues 开源生态定制需求 + 全网悬赏 Bounty 双模式雷达采集器。

参考开源项目（bountyhunter / bounty-radar / clawflow）最佳实践：
1. 模式 A（全网悬赏 Global Bounty）：
   搜索 `is:issue is:open no:assignee label:"bounty" created:>=<date>`，
   自动过滤非开发类噪音与高评论内卷帖，并用正则从标签/标题/正文提取美元悬赏金额；
2. 模式 B（指定仓库二开监控 Repo Custom-Dev）：
   监控高商业化开源项目（如 langgenius/dify、apache/superset）近期 Open Issues，
   按二开/私有化/定制/咨询关键词捕获企业级付费线索；
3. 工程优化：
   - 强制 `no:assignee` 避开已被认领的 Issue；
   - 支持 `ETag / If-None-Match` 增量缓存，无更新返回 304 不消耗 GitHub API 配额；
   - 未配置 `GITHUB_TOKEN` 可直接匿名调用（10 req/min），配置后自动提速至 30 req/min。
"""

import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from loguru import logger

from src.config import GitHubIssuesSourceConfig, SecretsConfig
from src.models import JobItem
from src.sources.base import BaseSource

# 匹配常见美元/稳定币悬赏金额（如 $500、$1,200、USD 300、800 USDC）
_BOUNTY_AMOUNT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\$\s*([1-9]\d{1,4}(?:,\d{3})*(?:\.\d{1,2})?)"),
    re.compile(r"\b([1-9]\d{1,4}(?:,\d{3})*(?:\.\d{1,2})?)\s*(?:USD|USDC|USDT)\b", re.IGNORECASE),
    re.compile(r"\b(?:USD|USDC|USDT)\s*([1-9]\d{1,4}(?:,\d{3})*(?:\.\d{1,2})?)\b", re.IGNORECASE),
)


class GitHubIssuesSource(BaseSource):
    """基于 GitHub REST Search API 的全网悬赏 Bounty + 开源项目二开需求双模式采集器。"""

    SEARCH_URL = "https://api.github.com/search/issues"
    USER_AGENT = "BidScout-Radar/1.0 (+https://github.com/Bidscout)"

    def __init__(
        self,
        config: GitHubIssuesSourceConfig,
        secrets: Optional[SecretsConfig] = None,
    ) -> None:
        self.config = config
        self.secrets = secrets or SecretsConfig()
        # 按查询语句缓存 ETag，无更新时返回 304 Not Modified，不消耗 API 速率配额
        self._etags: dict[str, str] = {}

    @property
    def name(self) -> str:
        """数据源名称。"""
        return "github_issues_api"

    def fetch_jobs(self) -> list[JobItem]:
        """依次执行全网悬赏 Bounty 搜索与指定仓库二开需求扫描，合并去重返回。"""
        if not self.config.enabled:
            return []

        since_date = (
            datetime.now(timezone.utc) - timedelta(days=max(1, self.config.lookback_days))
        ).strftime("%Y-%m-%d")
        assignee_clause = " no:assignee" if self.config.only_unassigned else ""

        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": self.USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.secrets.github_token:
            headers["Authorization"] = f"Bearer {self.secrets.github_token}"

        collected: dict[str, JobItem] = {}
        request_count = 0

        with httpx.Client(timeout=15.0, headers=headers, follow_redirects=True) as client:
            # 模式 A：全网悬赏 Bounty 搜索
            if self.config.enable_global_bounty:
                bounty_labels = [lbl.strip() for lbl in self.config.bounty_labels if lbl and lbl.strip()]
                for label in bounty_labels:
                    if request_count > 0:
                        time.sleep(0.8)
                    request_count += 1
                    quoted_label = f'"{label}"' if " " in label else label
                    query = f"is:issue is:open{assignee_clause} label:{quoted_label} created:>={since_date}"
                    issues, rate_limited = self._search_issues(client, query, tag=f"bounty:{label}")
                    if rate_limited:
                        self._log_rate_limit()
                        return list(collected.values())

                    for issue in issues:
                        if not self._matches_bounty_rules(issue):
                            continue
                        repo = self._extract_repo_name(issue)
                        job = self._parse_issue(issue, repo=repo, signal_type="explicit_hiring")
                        if job is not None:
                            collected[job.external_id] = job

            # 模式 B：指定商业开源仓库定制/二开监控
            repos = [r.strip() for r in self.config.repos if r and "/" in r.strip()]
            for repo in repos:
                if request_count > 0:
                    time.sleep(0.8)
                request_count += 1
                query = f"repo:{repo} is:issue is:open{assignee_clause} created:>={since_date}"
                issues, rate_limited = self._search_issues(client, query, tag=f"repo:{repo}")
                if rate_limited:
                    self._log_rate_limit()
                    break

                for issue in issues:
                    if not self._matches_keywords(issue):
                        continue
                    job = self._parse_issue(issue, repo=repo, signal_type="implicit_pain")
                    if job is not None:
                        collected[job.external_id] = job

        logger.info(f"[GitHubIssues] 本轮共拉取去重后需求/悬赏信号 {len(collected)} 条")
        return list(collected.values())

    @staticmethod
    def _log_rate_limit() -> None:
        logger.warning(
            "[GitHubIssues] 触发 GitHub Search API 频率限制 (403/429)，提前结束本轮。"
            "建议在 .env 配置 GITHUB_TOKEN 提升配额至 30 req/min。"
        )

    def _search_issues(
        self,
        client: httpx.Client,
        query: str,
        tag: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        """调用 GitHub Search API（支持 ETag 304 省配额），返回 (items, rate_limited)。"""
        req_headers: dict[str, str] = {}
        cached_etag = self._etags.get(query)
        if cached_etag:
            req_headers["If-None-Match"] = cached_etag

        try:
            resp = client.get(
                self.SEARCH_URL,
                params={
                    "q": query,
                    "sort": "created",
                    "order": "desc",
                    "per_page": min(50, max(5, self.config.limit_per_repo)),
                },
                headers=req_headers,
            )
            if resp.status_code == 304:
                logger.debug(f"[GitHubIssues] 命中 ETag 304 无新增 ({tag})，不消耗配额")
                return [], False
            if resp.status_code in (403, 429):
                return [], True
            resp.raise_for_status()

            new_etag = resp.headers.get("ETag")
            if new_etag:
                self._etags[query] = new_etag

            payload = resp.json()
            items = payload.get("items") if isinstance(payload, dict) else []
            return (items if isinstance(items, list) else []), False
        except Exception as exc:
            logger.warning(f"[GitHubIssues] 查询失败 ({tag}): {exc}")
            return [], False

    def _passes_common_guards(self, issue: dict[str, Any]) -> bool:
        """通用防噪音守卫：剔除 PR 与高评论扎堆内卷单。"""
        if issue.get("pull_request"):
            return False
        if self.config.max_comments > 0:
            comments = issue.get("comments")
            if isinstance(comments, int) and comments > self.config.max_comments:
                return False
        return True

    def _matches_bounty_rules(self, issue: dict[str, Any]) -> bool:
        """全网悬赏模式本地初筛：按词边界精准命中技术栈词（避免 ai 误匹配 claim / go 误匹配 good）。"""
        if not self._passes_common_guards(issue):
            return False
        tech_kws = [kw.strip().lower() for kw in self.config.bounty_tech_keywords if kw and kw.strip()]
        if not tech_kws:
            return True
        haystack = self._build_search_haystack(issue)
        for kw in tech_kws:
            # 纯 ASCII 英文短词使用词边界匹配，避免子串误命中
            if kw.isascii():
                if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", haystack):
                    return True
            elif kw in haystack:
                return True
        return False

    def _matches_keywords(self, issue: dict[str, Any]) -> bool:
        """指定仓库模式本地初筛：过滤普通 Bug 报告，保留二开/部署/咨询/外包意向 Issue。"""
        if not self._passes_common_guards(issue):
            return False
        keywords = [kw.strip().lower() for kw in self.config.keywords if kw and kw.strip()]
        if not keywords:
            return True
        haystack = self._build_search_haystack(issue)
        return any(kw in haystack for kw in keywords)

    @staticmethod
    def _build_search_haystack(issue: dict[str, Any]) -> str:
        title = str(issue.get("title") or "").lower()
        body = str(issue.get("body") or "").lower()
        labels = " ".join(
            str(lbl.get("name") or "").lower()
            for lbl in (issue.get("labels") or [])
            if isinstance(lbl, dict)
        )
        return f"{title}\n{labels}\n{body}"

    @staticmethod
    def _extract_repo_name(issue: dict[str, Any]) -> str:
        """从 repository_url 或 html_url 中提取 owner/repo 名称。"""
        repo_url = str(issue.get("repository_url") or "")
        if "/repos/" in repo_url:
            return repo_url.split("/repos/", 1)[1].strip("/")
        html_url = str(issue.get("html_url") or "")
        match = re.search(r"github\.com/([^/]+/[^/]+)/issues/", html_url)
        return match.group(1) if match else "github/unknown"

    @staticmethod
    def _extract_bounty_usd(title: str, labels: list[str], body: str) -> Optional[float]:
        """从标签、标题或正文前段自动提取美元悬赏金额（参考 bountyhunter 做法）。"""
        search_zones = [" ".join(labels), title, body[:800]]
        for zone in search_zones:
            if not zone:
                continue
            for pattern in _BOUNTY_AMOUNT_PATTERNS:
                match = pattern.search(zone)
                if match:
                    try:
                        amount = float(match.group(1).replace(",", ""))
                        if 10.0 <= amount <= 500_000.0:
                            return amount
                    except ValueError:
                        continue
        return None

    def _parse_issue(
        self,
        issue: dict[str, Any],
        repo: str,
        signal_type: str = "implicit_pain",
    ) -> Optional[JobItem]:
        """将单条 GitHub Issue 转换为标准 JobItem（自动解析美元悬赏金额）。"""
        number = issue.get("number")
        title = str(issue.get("title") or "").strip()
        html_url = str(issue.get("html_url") or "").strip()
        if not number or not title or not html_url:
            return None

        body = str(issue.get("body") or "").strip()
        user_login = ""
        if isinstance(issue.get("user"), dict):
            user_login = str(issue["user"].get("login") or "").strip()

        label_names = [
            str(lbl.get("name") or "").strip()
            for lbl in (issue.get("labels") or [])
            if isinstance(lbl, dict) and str(lbl.get("name") or "").strip()
        ]
        skills = [repo, "GitHub"] + label_names[:3]

        bounty_usd = self._extract_bounty_usd(title, label_names, body)
        budget_type = "fixed" if bounty_usd is not None else "unknown"

        published_at = self._parse_iso_datetime(str(issue.get("created_at") or ""))
        comments = issue.get("comments")
        desc_prefix = f"[Repo: {repo} | Author: @{user_login}]\n" if user_login else f"[Repo: {repo}]\n"
        full_desc = f"{desc_prefix}{body or title}"

        return JobItem(
            platform="github_issues",
            external_id=f"{repo}#{number}",
            title=f"[{repo.split('/')[-1]}] {title}"[:220],
            description=full_desc[:3500],
            url=html_url,
            budget_type=budget_type,
            budget_min=bounty_usd,
            budget_max=bounty_usd,
            currency="USD",
            skills=skills,
            bid_count=int(comments) if isinstance(comments, int) else None,
            published_at=published_at,
            signal_type=signal_type,
            raw_payload=full_desc[:2500],
        )

    @staticmethod
    def _parse_iso_datetime(raw_ts: str) -> Optional[datetime]:
        """解析 GitHub ISO-8601 UTC 时间戳。"""
        text = (raw_ts or "").strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
