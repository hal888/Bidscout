"""
Freelancer.com 官方 REST API 数据源采集器。

使用官方公开接口 `GET /api/projects/0.1/projects/active/`，
100% 合规拉取最新发布的活跃项目，自动提取预算、技能标签、投标人数与雇主付款验证状态。
"""

import json
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from loguru import logger

from src.config import FreelancerSourceConfig
from src.models import JobItem
from src.sources.base import BaseSource


class FreelancerApiSource(BaseSource):
    """基于 Freelancer 官方 REST API 的项目采集器。"""

    BASE_URL = "https://www.freelancer.com/api/projects/0.1/projects/active/"

    def __init__(self, config: FreelancerSourceConfig, oauth_token: str) -> None:
        """
        初始化 Freelancer API 采集器。

        参数：
            config: Freelancer 业务配置（关键词列表、单次条数上限等）
            oauth_token: 环境变量中的 FREELANCER_OAUTH_TOKEN
        """
        self.config = config
        self.oauth_token = oauth_token

    @property
    def name(self) -> str:
        """数据源名称。"""
        return "freelancer_api"

    def fetch_jobs(self) -> list[JobItem]:
        """
        按配置的关键词依次拉取最新活跃项目，并在本次批次内按项目 ID 去重。
        """
        if not self.config.enabled:
            return []

        if not self.oauth_token:
            logger.warning("[FreelancerAPI] 未配置 FREELANCER_OAUTH_TOKEN，跳过本次采集")
            return []

        queries = self.config.queries or [""]
        headers = {
            "freelancer-oauth-v1": self.oauth_token,
            "Accept": "application/json",
            "User-Agent": "BidScout/1.0",
        }

        collected: dict[str, JobItem] = {}

        with httpx.Client(timeout=20.0, headers=headers) as client:
            for idx, query in enumerate(queries):
                # 多个关键词连续查询时做轻量间隔，礼貌调用官方 API 避免触发限流
                if idx > 0:
                    time.sleep(0.5)

                items = self._fetch_single_query(client, query)
                for item in items:
                    collected[item.external_id] = item

        logger.info(f"[FreelancerAPI] 本轮共拉取去重后项目 {len(collected)} 条")
        return list(collected.values())

    def _build_query_params(self, query: str) -> list[tuple[str, Any]]:
        """
        构造 Freelancer 官方 API 请求参数列表。

        使用 (key, value) 元组列表，确保多值技能参数 `jobs[]` 能够按官方规范正确编码
        （例如 jobs[]=3380&jobs[]=7&jobs[]=13，服务端按 OR 逻辑匹配）。

        参数：
            query: 可选全文搜索关键词，为空时不传 query 参数

        返回：
            可直接传给 httpx.Client.get(..., params=...) 的参数元组列表
        """
        params: list[tuple[str, Any]] = [
            ("limit", self.config.limit_per_query),
            ("offset", 0),
            ("full_description", "true"),
            ("job_details", "true"),
            ("user_details", "true"),
            ("user_status", "true"),
            # 按发布时间降序拉取最新项目；切勿传 reverse_sort="false"（Freelancer 服务端会将非空字符串视为真值而反序返回旧单）
            ("sort_field", "submitdate"),
        ]

        # 注入官方技能 ID 列表（对应网页筛选 URL 中的 projectSkills=...）
        for skill_id in self.config.skill_ids:
            params.append(("jobs[]", skill_id))

        if query.strip():
            params.append(("query", query.strip()))

        return params

    def _fetch_single_query(self, client: httpx.Client, query: str) -> list[JobItem]:
        """
        执行单次 API 请求，并将响应体解析为 JobItem 列表。
        """
        params = self._build_query_params(query)

        try:
            resp = client.get(self.BASE_URL, params=params)
            if resp.status_code == 429:
                logger.warning(f"[FreelancerAPI] 触发频率限制 (429)，关键词='{query}'，将在下轮重试")
                return []
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            logger.error(f"[FreelancerAPI] 拉取失败 (query='{query}'): {exc}")
            return []

        result = payload.get("result") or {}
        projects = result.get("projects") or []
        users_map: dict[str, Any] = result.get("users") or {}

        jobs: list[JobItem] = []
        for proj in projects:
            job = self._parse_project(proj, users_map)
            if job:
                jobs.append(job)
        return jobs

    def _parse_project(self, proj: dict[str, Any], users_map: dict[str, Any]) -> JobItem | None:
        """
        将 Freelancer 单条项目 JSON 映射为标准 JobItem。
        """
        proj_id = proj.get("id")
        if not proj_id:
            return None

        title = (proj.get("title") or "").strip()
        description = (proj.get("description") or proj.get("preview_description") or "").strip()
        seo_url = (proj.get("seo_url") or "").lstrip("/")
        url = (
            f"https://www.freelancer.com/projects/{seo_url}"
            if seo_url
            else f"https://www.freelancer.com/projects/{proj_id}"
        )

        # 解析计费模式与预算区间
        raw_type = (proj.get("type") or "").lower()
        budget_type = "hourly" if raw_type == "hourly" else ("fixed" if raw_type == "fixed" else "unknown")
        budget_info = proj.get("budget") or {}
        currency_info = proj.get("currency") or {}

        # 提取技能标签名称
        skills = [
            j.get("name", "").strip()
            for j in (proj.get("jobs") or [])
            if isinstance(j, dict) and j.get("name")
        ]

        # 提取当前投标人数
        bid_stats = proj.get("bid_stats") or {}
        bid_count = bid_stats.get("bid_count")

        # 关联雇主信息，提取付款验证状态与国家
        owner_id = str(proj.get("owner_id") or "")
        owner_info = users_map.get(owner_id) or {}
        owner_status = owner_info.get("status") or {}
        payment_verified = owner_status.get("payment_verified")
        client_country = ((owner_info.get("location") or {}).get("country") or {}).get("name")

        # 解析发布时间戳（秒）
        time_submitted = proj.get("time_submitted")
        published_at = (
            datetime.fromtimestamp(time_submitted, tz=timezone.utc)
            if isinstance(time_submitted, (int, float))
            else None
        )

        # 提取平台返回的币种对美元实时汇率（1 单位原币种 = ? USD）
        raw_rate = currency_info.get("exchange_rate")
        exchange_rate = float(raw_rate) if isinstance(raw_rate, (int, float)) and raw_rate > 0 else None

        return JobItem(
            platform="freelancer",
            external_id=str(proj_id),
            title=title or f"Freelancer Project #{proj_id}",
            description=description,
            url=url,
            budget_type=budget_type,
            budget_min=budget_info.get("minimum"),
            budget_max=budget_info.get("maximum"),
            currency=currency_info.get("code") or "USD",
            exchange_rate=exchange_rate,
            skills=skills,
            bid_count=int(bid_count) if isinstance(bid_count, int) else None,
            payment_verified=bool(payment_verified) if payment_verified is not None else None,
            client_country=client_country,
            published_at=published_at,
            raw_payload=json.dumps(proj, ensure_ascii=False)[:4000],
        )
