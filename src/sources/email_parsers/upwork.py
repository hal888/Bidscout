"""
Upwork 新单提醒邮件解析器。

用于解析 Upwork Saved Search / Job Alert 发送的 HTML 或纯文本邮件，
提取其中的职位直达链接、标题与摘要，100% 合规且零封号风险。
"""

import hashlib
import re
from datetime import datetime
from typing import Optional

from bs4 import BeautifulSoup

from src.models import JobItem

# 匹配 Upwork 常见职位详情页链接（包含 /jobs/~... 格式）
UPWORK_JOB_URL_PATTERN = re.compile(
    r"https?://(?:www\.)?upwork\.com/[^\s\"'<>]*(?:/jobs/|~[0-9a-zA-Z]+)[^\s\"'<>]*",
    re.IGNORECASE,
)

# 从 Upwork 提醒邮件正文中提取雇主所在国家（如 "Location: United States" / "Client location: Australia"）
UPWORK_COUNTRY_PATTERN = re.compile(
    r"(?:client\s+location|location|country)\s*[:：]\s*([A-Za-z][A-Za-z\s\-]{1,35}?)(?=\s*(?:\||·|•|,|\n|$|budget|est\.|posted|payment))",
    re.IGNORECASE,
)


def parse_upwork_email(
    subject: str,
    text_body: str,
    html_body: str,
    received_at: Optional[datetime] = None,
) -> list[JobItem]:
    """
    解析单封 Upwork 提醒邮件（一封汇总邮件中可能包含 1 条或多条新单）。

    参数：
        subject: 邮件主题
        text_body: 邮件纯文本正文
        html_body: 邮件 HTML 正文
        received_at: 邮件接收时间

    返回：
        提取出的 JobItem 列表
    """
    jobs: list[JobItem] = []
    seen_urls: set[str] = set()

    # 优先解析 HTML 正文中的职位超链接与周边摘要文本
    if html_body:
        soup = BeautifulSoup(html_body, "html.parser")
        for anchor in soup.find_all("a", href=True):
            href = anchor["href"].strip()
            if not _is_upwork_job_link(href):
                continue

            clean_url = _normalize_url(href)
            if clean_url in seen_urls:
                continue

            title = anchor.get_text(" ", strip=True)
            # 过滤“View Job”“Apply Now”等纯按钮文案，尝试向上查找标题
            if len(title) < 6 or title.lower() in {"view job", "apply now", "see details", "more"}:
                continue

            # 取链接所在父容器的可见文本作为项目摘要
            container = anchor.find_parent(["td", "div", "tr", "section"])
            snippet = container.get_text(" ", strip=True) if container else title

            seen_urls.add(clean_url)
            jobs.append(
                JobItem(
                    platform="upwork_email",
                    external_id=_extract_upwork_id(clean_url),
                    title=title[:200],
                    description=snippet[:2500],
                    url=clean_url,
                    client_country=_extract_client_country(snippet),
                    published_at=received_at,
                    raw_payload=snippet[:2500],
                )
            )

    # 若 HTML 未提取到链接，则回退使用纯文本正则提取
    if not jobs:
        combined = f"{text_body}\n{html_body}"
        for match in UPWORK_JOB_URL_PATTERN.findall(combined):
            clean_url = _normalize_url(match)
            if clean_url in seen_urls:
                continue
            seen_urls.add(clean_url)
            jobs.append(
                JobItem(
                    platform="upwork_email",
                    external_id=_extract_upwork_id(clean_url),
                    title=subject.strip() or "Upwork Job Alert",
                    description=(text_body or subject).strip()[:2500],
                    url=clean_url,
                    client_country=_extract_client_country(text_body or ""),
                    published_at=received_at,
                    raw_payload=(text_body or "")[:2500],
                )
            )

    return jobs


def _is_upwork_job_link(url: str) -> bool:
    """判断链接是否为 Upwork 职位详情页链接。"""
    lower = url.lower()
    if "upwork.com" not in lower:
        return False
    # 排除退订、隐私政策、首页等非职位链接
    if any(skip in lower for skip in ("unsubscribe", "privacy", "help", "settings", "login")):
        return False
    return ("/jobs/" in lower) or ("/nx/find-work" in lower) or ("~" in lower)


def _normalize_url(url: str) -> str:
    """去除常见追踪参数，确保同一职位链接稳定去重。"""
    return url.split("?")[0].rstrip("/")


def _extract_upwork_id(url: str) -> str:
    """
    优先提取 Upwork 职位特征 ID（如 ~01abcdef...），提取不到时退化为 URL 哈希。
    """
    match = re.search(r"(~[0-9a-zA-Z]+)", url)
    if match:
        return match.group(1)
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


def _extract_client_country(text: str) -> Optional[str]:
    """尝试从 Upwork 邮件摘要中提取雇主国家名称。"""
    if not text:
        return None
    match = UPWORK_COUNTRY_PATTERN.search(text)
    if not match:
        return None
    country = match.group(1).strip(" .-|•·")
    return country or None
