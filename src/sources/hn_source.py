"""
Hacker News（Algolia 官方公开 Search API）主动需求信号采集器。

核心原理：
1. 每月 1 号官方账号 `whoishiring` 会发布两张固定主帖：
   - `Ask HN: Freelancer? Seeking freelancer?`（筛选 `SEEKING FREELANCER` 发单评论）
   - `Ask HN: Who is hiring?`（筛选支持 `REMOTE` / `Contract` / `Freelance` 的一级招聘评论）
2. 通过 Algolia 公开免费 API 拉取最新一期两张主帖的一级评论，去重后标准化为 `JobItem(platform="hackernews")`。
"""

import json
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from bs4 import BeautifulSoup
from loguru import logger

from src.config import HackerNewsSourceConfig
from src.models import JobItem
from src.sources.base import BaseSource

_HN_REMOTE_KEYWORDS: tuple[str, ...] = (
    "remote",
    "freelance",
    "contract",
    "contractor",
    "part-time",
    "part time",
)


class HackerNewsSource(BaseSource):
    """基于 Algolia HN 公开 API 的月度自由职业与远程招聘采集器。"""

    SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"

    def __init__(self, config: HackerNewsSourceConfig) -> None:
        self.config = config

    @property
    def name(self) -> str:
        """数据源名称。"""
        return "hackernews_api"

    def fetch_jobs(self) -> list[JobItem]:
        """查找最新一期 whoishiring 官方主帖并拉取发单/远程招聘评论。"""
        if not self.config.enabled:
            return []

        headers = {"Accept": "application/json", "User-Agent": "BidScout/1.0"}
        collected: dict[str, JobItem] = {}

        with httpx.Client(timeout=15.0, headers=headers) as client:
            stories = self._find_latest_official_stories(client)
            if not stories:
                logger.info("[HackerNews] 未找到近期 whoishiring 官方主帖")
                return []

            for story_id, story_kind in stories:
                comments = self._fetch_story_comments(client, story_id)
                for hit in comments:
                    if not self._should_keep_comment(hit, story_id, story_kind=story_kind):
                        continue
                    job = self._parse_comment(hit, story_kind=story_kind)
                    if job:
                        collected[job.external_id] = job

        story_ids = [sid for sid, _ in stories]
        logger.info(f"[HackerNews] 本轮共拉取去重后发单信号 {len(collected)} 条 (stories={story_ids})")
        return list(collected.values())

    def _find_latest_official_stories(self, client: httpx.Client) -> list[tuple[int, str]]:
        """查找官方账号 whoishiring 发布的最新一期 Freelancer 与 Who is hiring 主帖。"""
        for attempt in range(1, 3):
            try:
                resp = client.get(
                    self.SEARCH_URL,
                    params={
                        "tags": "story,author_whoishiring",
                        "hitsPerPage": 6,
                    },
                )
                resp.raise_for_status()
                hits = resp.json().get("hits") or []
                found: list[tuple[int, str]] = []
                seen_kinds: set[str] = set()
                for hit in hits:
                    title = str(hit.get("title") or "").lower()
                    obj_id = hit.get("objectID")
                    if not obj_id:
                        continue
                    if "seeking freelancer" in title and "freelancer" not in seen_kinds:
                        found.append((int(obj_id), "freelancer"))
                        seen_kinds.add("freelancer")
                    elif "who is hiring" in title and "hiring" not in seen_kinds:
                        found.append((int(obj_id), "hiring"))
                        seen_kinds.add("hiring")
                return found
            except Exception as exc:
                if attempt < 2:
                    time.sleep(1.2)
                else:
                    logger.warning(f"[HackerNews] 查询官方主帖失败（已重试）: {exc}")
        return []

    def _fetch_story_comments(self, client: httpx.Client, story_id: int) -> list[dict[str, Any]]:
        """拉取指定主帖下最新评论列表。"""
        for attempt in range(1, 3):
            try:
                resp = client.get(
                    self.SEARCH_URL,
                    params={
                        "tags": f"comment,story_{story_id}",
                        "hitsPerPage": self.config.limit_per_story,
                    },
                )
                resp.raise_for_status()
                hits = resp.json().get("hits") or []
                return [h for h in hits if isinstance(h, dict)]
            except Exception as exc:
                if attempt < 2:
                    time.sleep(1.2)
                else:
                    logger.warning(f"[HackerNews] 拉取评论失败 (story={story_id}): {exc}")
        return []

    def _should_keep_comment(
        self,
        hit: dict[str, Any],
        story_id: int,
        story_kind: str = "freelancer",
    ) -> bool:
        """
        过滤评论：
        - 仅保留主帖下的一级评论；
        - freelancer 主帖：仅保留 SEEKING FREELANCER（剔除 SEEKING WORK）；
        - hiring 主帖：仅保留支持 REMOTE / Freelance / Contract 的岗位。
        """
        parent_id = hit.get("parent_id")
        if parent_id is not None and int(parent_id) != int(story_id):
            return False

        raw_html = str(hit.get("comment_text") or "").strip()
        if not raw_html:
            return False

        text_lower = BeautifulSoup(raw_html, "html.parser").get_text(" ", strip=True).lower()
        if story_kind == "freelancer":
            if self.config.only_seeking_freelancer:
                if "seeking freelancer" not in text_lower:
                    return False
                if text_lower.startswith("seeking work"):
                    return False
            return True

        # Who is hiring? 主帖：保留明确支持远程/合同/兼职外包的招聘评论
        return any(kw in text_lower for kw in _HN_REMOTE_KEYWORDS)

    @staticmethod
    def _parse_comment(hit: dict[str, Any], story_kind: str = "freelancer") -> Optional[JobItem]:
        """将 HN 单条发单评论映射为标准 JobItem。"""
        obj_id = str(hit.get("objectID") or "").strip()
        if not obj_id:
            return None

        raw_html = str(hit.get("comment_text") or "").strip()
        plain_text = BeautifulSoup(raw_html, "html.parser").get_text("\n", strip=True)
        lines = [ln.strip() for ln in plain_text.splitlines() if ln.strip()]
        first_line = lines[0] if lines else f"HN Post #{obj_id}"
        title = first_line[:160]

        created_i = hit.get("created_at_i")
        published_at = (
            datetime.fromtimestamp(created_i, tz=timezone.utc)
            if isinstance(created_i, (int, float))
            else None
        )
        skills = ["HackerNews", "Freelancer" if story_kind == "freelancer" else "WhoIsHiring"]

        return JobItem(
            platform="hackernews",
            external_id=obj_id,
            title=title,
            description=plain_text[:3500],
            url=f"https://news.ycombinator.com/item?id={obj_id}",
            budget_type="unknown",
            currency="USD",
            skills=skills,
            published_at=published_at,
            signal_type="explicit_hiring",
            raw_payload=json.dumps(hit, ensure_ascii=False)[:4000],
        )
