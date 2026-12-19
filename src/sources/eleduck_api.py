"""
电鸭社区（eleduck.com）公开 JSON API 数据源采集器。

参考 RSSHub 官方电鸭路由（eleduck/jobs），直接消费电鸭前端公开 JSON 接口：
- 列表接口：GET https://svc.eleduck.com/api/v1/posts?category=5&page=1
- 详情接口：GET https://svc.eleduck.com/api/v1/posts/{id}
"""

import json
import time
from datetime import datetime
from typing import Any, Optional

import httpx
from bs4 import BeautifulSoup
from loguru import logger

from src.config import EleduckSourceConfig
from src.models import JobItem
from src.sources.base import BaseSource


class EleduckApiSource(BaseSource):
    """基于电鸭社区公开 JSON API 的远程工作/外包采集器。"""

    LIST_URL = "https://svc.eleduck.com/api/v1/posts"
    DETAIL_URL_TEMPLATE = "https://svc.eleduck.com/api/v1/posts/{post_id}"

    def __init__(self, config: EleduckSourceConfig) -> None:
        self.config = config

    @property
    def name(self) -> str:
        """数据源名称。"""
        return "eleduck_api"

    def fetch_jobs(self) -> list[JobItem]:
        """按配置的分类与页数拉取电鸭最新远程招聘与外包帖。"""
        if not self.config.enabled:
            return []

        headers = {
            "Accept": "application/json",
            "Origin": "https://eleduck.com",
            "Referer": "https://eleduck.com/",
            "User-Agent": "BidScout/1.0",
        }
        collected: dict[str, JobItem] = {}

        # 电鸭为国内站点：默认优先直连（trust_env=False），避免本机代理开关/规则导致 Connection refused
        with httpx.Client(timeout=15.0, headers=headers, trust_env=False) as direct_client, httpx.Client(
            timeout=15.0, headers=headers, trust_env=True
        ) as env_client:
            for page in range(1, self.config.pages + 1):
                if page > 1:
                    time.sleep(0.4)
                posts = self._fetch_page(direct_client, env_client, page)
                for post in posts:
                    if not self._should_keep_post(post):
                        continue

                    post_id = str(post.get("id") or "").strip()
                    if not post_id or post_id in collected:
                        continue

                    detail_text = ""
                    if self.config.fetch_detail:
                        detail_text = self._fetch_post_detail(direct_client, env_client, post_id)
                        time.sleep(0.2)

                    job = self._parse_post(post, detail_text=detail_text)
                    if job:
                        collected[job.external_id] = job

        logger.info(f"[EleduckAPI] 本轮共拉取去重后项目 {len(collected)} 条")
        return list(collected.values())

    def _request_json_with_fallback(
        self,
        direct_client: httpx.Client,
        env_client: httpx.Client,
        url: str,
        params: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        """先直连请求并带 1 次重试，若直连失败再回退系统代理环境。"""
        last_exc: Optional[Exception] = None
        for attempt, client in enumerate((direct_client, direct_client, env_client), start=1):
            try:
                resp = client.get(url, params=params)
                resp.raise_for_status()
                data = resp.json()
                return data if isinstance(data, dict) else None
            except Exception as exc:
                last_exc = exc
                if attempt < 3:
                    time.sleep(0.8)
        if last_exc is not None:
            raise last_exc
        return None

    def _fetch_page(
        self,
        direct_client: httpx.Client,
        env_client: httpx.Client,
        page: int,
    ) -> list[dict[str, Any]]:
        """拉取单页帖子列表（内置直连优先与代理回退重试）。"""
        try:
            data = self._request_json_with_fallback(
                direct_client,
                env_client,
                self.LIST_URL,
                params={"category": self.config.category, "page": page},
            ) or {}
            posts = data.get("posts") or []
            return [p for p in posts if isinstance(p, dict)]
        except Exception as exc:
            logger.warning(f"[EleduckAPI] 拉取列表失败 (page={page}，已重试): {exc}")
            return []

    def _fetch_post_detail(
        self,
        direct_client: httpx.Client,
        env_client: httpx.Client,
        post_id: str,
    ) -> str:
        """拉取单帖完整详情正文（优先 raw_content，缺失时从 HTML content 提取纯文本）。"""
        try:
            data = self._request_json_with_fallback(
                direct_client,
                env_client,
                self.DETAIL_URL_TEMPLATE.format(post_id=post_id),
            ) or {}
            post = data.get("post") or {}
            raw_content = (post.get("raw_content") or "").strip()
            if raw_content:
                return raw_content
            html_content = (post.get("content") or "").strip()
            if html_content:
                return BeautifulSoup(html_content, "html.parser").get_text("\n", strip=True)
        except Exception as exc:
            logger.debug(f"[EleduckAPI] 拉取详情失败 (id={post_id}): {exc}")
        return ""

    def _should_keep_post(self, post: dict[str, Any]) -> bool:
        """按开放状态与可选标签白名单过滤帖子。"""
        if self.config.only_open:
            if post.get("closed") or post.get("deleted") or post.get("hide"):
                return False

        if self.config.include_tags:
            raw_tags = post.get("tags") or []
            tag_names = {
                str(t.get("name") or "").strip().lower()
                for t in raw_tags
                if isinstance(t, dict) and t.get("name")
            }
            wanted = [w.strip().lower() for w in self.config.include_tags if w.strip()]
            if wanted and not any(any(w in tn for tn in tag_names) for w in wanted):
                return False

        return True

    @staticmethod
    def _parse_published_at(raw_ts: Any) -> Optional[datetime]:
        """解析电鸭 ISO 时间戳（如 2026-12-18T11:06:07.393+08:00）。"""
        text = str(raw_ts or "").strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None

    @classmethod
    def _parse_post(cls, post: dict[str, Any], detail_text: str = "") -> Optional[JobItem]:
        """将电鸭单条帖子 JSON 映射为标准 JobItem。"""
        post_id = str(post.get("id") or "").strip()
        if not post_id:
            return None

        title = (post.get("full_title") or post.get("title") or "").strip()
        summary = (post.get("summary") or "").strip()
        description = (detail_text or summary or title).strip()[:3500]
        url = f"https://eleduck.com/posts/{post_id}"

        skills: list[str] = []
        city_name: Optional[str] = None
        for tag in post.get("tags") or []:
            if not isinstance(tag, dict):
                continue
            tag_name = str(tag.get("name") or "").strip()
            if not tag_name or tag_name in ("其它", "其他"):
                continue
            group = tag.get("tag_group") or {}
            group_code = str(group.get("code") or "").strip().lower()
            if group_code == "city" and not city_name:
                city_name = tag_name
            else:
                skills.append(tag_name)

        return JobItem(
            platform="eleduck",
            external_id=post_id,
            title=title or f"电鸭帖子 #{post_id}",
            description=description,
            url=url,
            budget_type="unknown",
            currency="CNY",
            skills=skills,
            bid_count=int(post["comments_count"]) if isinstance(post.get("comments_count"), int) else None,
            client_country=city_name or "中国",
            published_at=cls._parse_published_at(post.get("published_at")),
            raw_payload=json.dumps(post, ensure_ascii=False)[:4000],
        )

