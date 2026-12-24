"""
F5Bot 与 Reddit 官方提醒邮件解析器。

支持两类 100% 国内直连可收取（经个人邮箱 IMAP）的 Reddit 需求信号邮件：
1. F5Bot（admin@f5bot.com）：免费实时监控全 Reddit 所有 Subreddit 的关键词新帖与评论；
2. Reddit 官方邮件推送（noreply@redditmail.com）：如每日精选/关注板块推送，自动还原
   `click.redditmail.com/CL0/...` 跟踪链接中的真实 Reddit 帖子地址与板块名。
"""

import hashlib
import re
from datetime import datetime
from typing import Optional
from urllib.parse import unquote

from bs4 import BeautifulSoup

from src.models import JobItem

# 匹配真实 Reddit 帖子或评论 URL（支持标准链接与 redditmail 跳转嵌套链接）
_REDDIT_POST_RE = re.compile(
    r"https?://(?:www\.|old\.)?reddit\.com/r/([A-Za-z0-9_]+)/comments/([a-z0-9]+)(?:/[^\s\"'<>)]*)?",
    flags=re.IGNORECASE,
)

# 匹配 click.redditmail.com/CL0/<percent-encoded-url>（兼容 https:%2F%2F 与 https%3A%2F%2F）
_REDDITMAIL_WRAPPER_RE = re.compile(
    r"https?://click\.redditmail\.com/CL0/(https?(?:%3A|:)%2F%2F[^\s\"'<>)]+)",
    flags=re.IGNORECASE,
)


def _extract_reddit_links(raw_text: str) -> list[tuple[str, str, str]]:
    """
    从邮件文本或 HTML 中提取去重后的 Reddit 帖子信息列表。

    返回列表元素为：(canonical_url, subreddit, post_id)
    """
    candidates: list[str] = []

    # 1. 先解包 redditmail 跟踪跳转链接（可能需要二次 unquote）
    for wrapped in _REDDITMAIL_WRAPPER_RE.findall(raw_text):
        decoded = unquote(wrapped)
        if "%2F" in decoded or "%2f" in decoded:
            decoded = unquote(decoded)
        candidates.append(decoded)

    # 2. 直接匹配正文中的标准 reddit.com 帖子链接
    candidates.append(raw_text)

    seen_ids: set[str] = set()
    results: list[tuple[str, str, str]] = []
    for chunk in candidates:
        for match in _REDDIT_POST_RE.finditer(chunk):
            subreddit = match.group(1).strip()
            post_id = match.group(2).strip().lower()
            if not subreddit or not post_id or post_id in seen_ids:
                continue
            seen_ids.add(post_id)
            canonical_url = f"https://www.reddit.com/r/{subreddit}/comments/{post_id}/"
            results.append((canonical_url, subreddit, post_id))
    return results


def _clean_email_text(text_body: str, html_body: str) -> str:
    """优先使用纯文本正文；若为空则从 HTML 中剥离样式与脚本提取可读文本。"""
    if text_body and text_body.strip():
        return text_body.strip()
    if html_body and html_body.strip():
        soup = BeautifulSoup(html_body, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        return soup.get_text("\n", strip=True)
    return ""


def _guess_title_for_post(
    subject: str,
    plain_text: str,
    subreddit: str,
    post_id: str,
) -> str:
    """
    尝试从邮件正文或主题中提取可读帖子标题：
    - 若正文中存在包含 /r/<subreddit>/comments/<post_id> 附近的行，优先取前一行标题；
    - 否则清洗邮件主题（去掉 F5Bot / Reddit 前缀）作为标题。
    """
    lines = [line.strip() for line in plain_text.splitlines() if line.strip()]
    for idx, line in enumerate(lines):
        if post_id in line.lower() and idx > 0:
            prev = lines[idx - 1]
            if len(prev) >= 8 and not prev.lower().startswith(("http://", "https://", "unsubscribe")):
                return prev[:220]

    clean_subject = re.sub(
        r"^(?:f5bot\s*[:\-]\s*|reddit\s*[:\-]\s*|\[f5bot\]\s*)",
        "",
        (subject or "").strip(),
        flags=re.IGNORECASE,
    ).strip()
    return (clean_subject or f"Reddit r/{subreddit} 需求信号")[:220]


def parse_reddit_alert_email(
    subject: str,
    text_body: str,
    html_body: str,
    received_at: Optional[datetime] = None,
    sender: str = "",
) -> list[JobItem]:
    """
    解析 F5Bot 或 Reddit 官方提醒邮件，输出标准化的 Reddit JobItem 列表。

    统一规范：
    - platform="reddit"、external_id="t3_<post_id>"，与直接采集渠道共享全局去重；
    - signal_type="tool_request"，自动跳过 L1 技术词白名单并路由至 community-outreach Skill；
    - skills 包含 r/<subreddit>、Reddit、ToolRequest、MicroSaaS（来自 F5Bot 时附带 F5Bot 标签）。
    """
    combined_raw = "\n".join(part for part in [html_body, text_body] if part)
    links = _extract_reddit_links(combined_raw)
    if not links:
        return []

    plain_text = _clean_email_text(text_body, html_body)
    is_f5bot = "f5bot" in (sender or "").lower() or "f5bot" in (subject or "").lower()

    items: list[JobItem] = []
    for canonical_url, subreddit, post_id in links:
        title = _guess_title_for_post(subject, plain_text, subreddit, post_id)
        skills = [f"r/{subreddit}", "Reddit", "ToolRequest", "MicroSaaS"]
        if is_f5bot:
            skills.append("F5Bot")

        description = (plain_text or title)[:3500]
        external_id = f"t3_{post_id}" if post_id else hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:16]

        items.append(
            JobItem(
                platform="reddit",
                external_id=external_id,
                title=title,
                description=description,
                url=canonical_url,
                budget_type="unknown",
                currency="USD",
                skills=skills,
                published_at=received_at,
                signal_type="tool_request",
                raw_payload=description[:2500],
            )
        )
    return items
