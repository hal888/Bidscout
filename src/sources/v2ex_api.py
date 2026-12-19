"""
V2EX（v2ex.com）公开 JSON API 数据源采集器。

使用 V2EX 官方公开节点主题接口 `GET https://www.v2ex.com/api/topics/show.json?node_name=...`，
直接拉取 `remote`（远程工作）与 `jobs`（酷工作）等节点的最新帖子与完整正文。
"""

import json
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from loguru import logger

from src.config import V2exSourceConfig
from src.models import JobItem
from src.sources.base import BaseSource

_REMOTE_OR_FREELANCE_KEYWORDS: tuple[str, ...] = (
    "远程",
    "remote",
    "兼职",
    "外包",
    "接单",
    "自由职业",
    "freelance",
    "项目制",
    "按天",
    "按小时",
    "wfh",
)


class V2exApiSource(BaseSource):
    """基于 V2EX 官方公开 JSON API 的远程/外包岗位采集器。"""

    API_URL = "https://www.v2ex.com/api/topics/show.json"

    def __init__(self, config: V2exSourceConfig) -> None:
        self.config = config

    @property
    def name(self) -> str:
        """数据源名称。"""
        return "v2ex_api"

    def fetch_jobs(self) -> list[JobItem]:
        """按配置的节点列表依次拉取最新帖子，并在本轮按主题 ID 去重。"""
        if not self.config.enabled:
            return []

        nodes = [n.strip() for n in self.config.nodes if n and n.strip()] or ["remote", "jobs"]
        headers = {
            "Accept": "application/json",
            "User-Agent": "BidScout/1.0",
        }
        collected: dict[str, JobItem] = {}

        with httpx.Client(timeout=15.0, headers=headers) as client:
            for idx, node_name in enumerate(nodes):
                if idx > 0:
                    time.sleep(0.5)
                topics = self._fetch_node_topics(client, node_name)
                for topic in topics:
                    if not self._should_keep_topic(topic, node_name):
                        continue
                    job = self._parse_topic(topic, fallback_node=node_name)
                    if job:
                        collected[job.external_id] = job

        logger.info(f"[V2exAPI] 本轮共拉取去重后项目 {len(collected)} 条")
        return list(collected.values())

    def _fetch_node_topics(self, client: httpx.Client, node_name: str) -> list[dict[str, Any]]:
        """拉取单个节点的最新主题列表（对瞬时 DNS 抖动与超时自动重试）。"""
        last_exc: Optional[Exception] = None
        for attempt in range(1, 3):
            try:
                resp = client.get(self.API_URL, params={"node_name": node_name})
                if resp.status_code == 429:
                    logger.warning(f"[V2exAPI] 触发频率限制 (429)，节点={node_name}，将在下轮重试")
                    return []
                resp.raise_for_status()
                payload = resp.json()
                if isinstance(payload, list):
                    return [t for t in payload if isinstance(t, dict)]
                return []
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(1.5)
        logger.warning(f"[V2exAPI] 拉取节点失败 (node={node_name}，已重试): {last_exc}")
        return []

    def _should_keep_topic(self, topic: dict[str, Any], node_name: str) -> bool:
        """过滤已删除主题，并按配置可选过滤纯坐班全职帖。"""
        if topic.get("deleted"):
            return False

        if self.config.only_remote_or_freelance:
            # remote 节点本身即为远程工作节点，直接放行；其他节点按关键词判断
            if node_name.lower() == "remote":
                return True
            haystack = f"{topic.get('title') or ''}\n{topic.get('content') or ''}".lower()
            if not any(kw in haystack for kw in _REMOTE_OR_FREELANCE_KEYWORDS):
                return False

        return True

    @staticmethod
    def _parse_topic(topic: dict[str, Any], fallback_node: str = "jobs") -> Optional[JobItem]:
        """将 V2EX 单条主题 JSON 映射为标准 JobItem。"""
        topic_id = topic.get("id")
        if not topic_id:
            return None

        title = (topic.get("title") or "").strip()
        content = (topic.get("content") or "").strip()
        url = (topic.get("url") or f"https://www.v2ex.com/t/{topic_id}").strip()

        node = topic.get("node") or {}
        node_title = str(node.get("title") or "").strip()
        node_name = str(node.get("name") or fallback_node).strip()
        skills: list[str] = []
        if node_title:
            skills.append(node_title)
        if node_name and node_name not in skills:
            skills.append(node_name)

        created_ts = topic.get("created")
        published_at = (
            datetime.fromtimestamp(created_ts, tz=timezone.utc)
            if isinstance(created_ts, (int, float))
            else None
        )
        replies = topic.get("replies")

        return JobItem(
            platform="v2ex",
            external_id=str(topic_id),
            title=title or f"V2EX Topic #{topic_id}",
            description=(content or title)[:3500],
            url=url,
            budget_type="unknown",
            currency="CNY",
            skills=skills,
            bid_count=int(replies) if isinstance(replies, int) else None,
            client_country="中国",
            published_at=published_at,
            raw_payload=json.dumps(topic, ensure_ascii=False)[:4000],
        )

