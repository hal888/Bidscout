"""
通用平台新单邮件解析器。

用于兜底解析 Freelancer、电鸭社区或其他任何支持邮件通知的接单平台新单提醒。
"""

import hashlib
import re
from datetime import datetime
from typing import Optional

from bs4 import BeautifulSoup

from src.models import JobItem

URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)


def parse_generic_email(
    sender: str,
    subject: str,
    text_body: str,
    html_body: str,
    received_at: Optional[datetime] = None,
) -> list[JobItem]:
    """
    将一封通用接单平台提醒邮件解析为单条 JobItem。

    参数：
        sender: 发件人地址
        subject: 邮件主题
        text_body: 邮件纯文本正文
        html_body: 邮件 HTML 正文
        received_at: 邮件接收时间

    返回：
        包含 0 或 1 条 JobItem 的列表
    """
    clean_text = text_body.strip()
    if not clean_text and html_body:
        clean_text = BeautifulSoup(html_body, "html.parser").get_text(" ", strip=True)

    # 优先提取正文里的第一个非退订业务链接
    first_url = _pick_primary_url(html_body, clean_text)
    if not first_url and not subject.strip():
        return []

    # 根据发件人域名粗略识别平台名称
    platform = _detect_platform(sender)
    dedup_key = first_url or f"{sender}:{subject.strip()}"
    external_id = hashlib.sha256(dedup_key.encode("utf-8")).hexdigest()[:16]

    return [
        JobItem(
            platform=platform,
            external_id=external_id,
            title=subject.strip() or f"新单提醒 ({platform})",
            description=clean_text[:2500],
            url=first_url or "mailto:" + sender,
            published_at=received_at,
            raw_payload=clean_text[:2500],
        )
    ]


def _pick_primary_url(html_body: str, text_body: str) -> str:
    """从邮件 HTML 或文本中挑选最可能指向项目详情页的链接。"""
    candidates: list[str] = []
    if html_body:
        soup = BeautifulSoup(html_body, "html.parser")
        for a in soup.find_all("a", href=True):
            candidates.append(a["href"].strip())
    candidates.extend(URL_PATTERN.findall(text_body))

    for url in candidates:
        lower = url.lower()
        if any(skip in lower for skip in ("unsubscribe", "privacy", "terms", "facebook.com", "twitter.com")):
            continue
        if lower.startswith("http"):
            return url.split("?")[0]
    return ""


def _detect_platform(sender: str) -> str:
    """根据发件人字符串推断来源平台标识。"""
    lower = sender.lower()
    if "freelancer.com" in lower:
        return "freelancer_email"
    if "eleduck.com" in lower:
        return "eleduck_email"
    return "email"
