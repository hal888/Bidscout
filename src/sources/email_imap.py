"""
通用邮箱 IMAP 监听采集器。

核心原理：
通过标准 IMAP-over-SSL 协议连接用户个人邮箱，只拉取白名单发件人（如 Upwork、Freelancer、电鸭）
最近发来的未读新单提醒邮件，并交由对应平台的解析插件提取标准化 JobItem。
"""

import email
import imaplib
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.message import Message
from email.utils import parsedate_to_datetime
from typing import Optional

from loguru import logger

from src.config import EmailImapSourceConfig, SecretsConfig
from src.models import JobItem
from src.sources.base import BaseSource
from src.sources.email_parsers.generic import parse_generic_email
from src.sources.email_parsers.reddit_alert import parse_reddit_alert_email
from src.sources.email_parsers.upwork import parse_upwork_email


class EmailImapSource(BaseSource):
    """基于 IMAP 协议的新单提醒邮件采集器。"""

    def __init__(self, config: EmailImapSourceConfig, secrets: SecretsConfig) -> None:
        """
        初始化邮箱 IMAP 采集器。

        参数：
            config: 邮箱业务配置（文件夹、发件人白名单、回溯天数等）
            secrets: 邮箱服务器地址、端口、账号与授权码
        """
        self.config = config
        self.secrets = secrets

    @property
    def name(self) -> str:
        """数据源名称。"""
        return "email_imap"

    def fetch_jobs(self) -> list[JobItem]:
        """连接 IMAP 服务器拉取白名单未读邮件并解析为 JobItem 列表。"""
        if not self.config.enabled:
            return []

        if not (self.secrets.imap_host and self.secrets.imap_user and self.secrets.imap_password):
            logger.warning("[EmailIMAP] 未完整配置 IMAP_HOST/IMAP_USER/IMAP_PASSWORD，跳过本次采集")
            return []

        jobs: list[JobItem] = []
        mail: Optional[imaplib.IMAP4_SSL] = None

        try:
            mail = imaplib.IMAP4_SSL(self.secrets.imap_host, self.secrets.imap_port, timeout=20)
            mail.login(self.secrets.imap_user, self.secrets.imap_password)
            # 若不需要标记已读，使用 readonly=True 避免改动邮箱原状态
            mail.select(self.config.mailbox, readonly=not self.config.mark_as_read)

            # 仅检索最近 lookback_days 天内的未读邮件，防止历史老邮件过多导致缓慢
            since_date = (datetime.now(timezone.utc) - timedelta(days=self.config.lookback_days)).strftime(
                "%d-%b-%Y"
            )
            status, data = mail.search(None, f'(UNSEEN SINCE "{since_date}")')
            if status != "OK" or not data or not data[0]:
                return []

            msg_ids = data[0].split()
            for msg_id in msg_ids:
                # 使用 BODY.PEEK[] 避免在 readonly=False 模式下意外自动标记已读
                fetch_status, msg_data = mail.fetch(msg_id, "(BODY.PEEK[])")
                if fetch_status != "OK" or not msg_data:
                    continue

                raw_bytes = self._extract_raw_bytes(msg_data)
                if not raw_bytes:
                    continue

                msg = email.message_from_bytes(raw_bytes)
                sender = self._decode_mime_header(msg.get("From", ""))
                if not self._is_sender_allowed(sender):
                    continue

                parsed = self._parse_message(msg, sender)
                if parsed:
                    jobs.extend(parsed)
                    if self.config.mark_as_read:
                        mail.store(msg_id, "+FLAGS", "\\Seen")

            logger.info(f"[EmailIMAP] 本轮从邮箱解析出项目 {len(jobs)} 条")
        except Exception as exc:
            logger.error(f"[EmailIMAP] 邮箱轮询异常: {exc}")
        finally:
            if mail is not None:
                try:
                    mail.logout()
                except Exception:
                    pass

        return jobs

    def _is_sender_allowed(self, sender: str) -> bool:
        """检查发件人是否命中白名单（白名单为空时默认放行）。"""
        if not self.config.sender_whitelist:
            return True
        lower_sender = sender.lower()
        return any(domain.lower() in lower_sender for domain in self.config.sender_whitelist)

    def _parse_message(self, msg: Message, sender: str) -> list[JobItem]:
        """根据发件人路由至对应平台的邮件解析插件。"""
        subject = self._decode_mime_header(msg.get("Subject", ""))
        text_body, html_body = self._extract_bodies(msg)
        received_at = self._parse_date(msg.get("Date"))

        lower_sender = sender.lower()
        if "upwork.com" in lower_sender:
            return parse_upwork_email(subject, text_body, html_body, received_at)

        if any(dom in lower_sender for dom in ("f5bot.com", "redditmail.com", "reddit.com")):
            return parse_reddit_alert_email(subject, text_body, html_body, received_at, sender=sender)

        return parse_generic_email(sender, subject, text_body, html_body, received_at)

    @staticmethod
    def _extract_raw_bytes(msg_data: list) -> bytes:
        """从 imaplib fetch 返回结构中安全取出原始邮件字节流。"""
        for part in msg_data:
            if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
                return bytes(part[1])
        return b""

    @staticmethod
    def _decode_mime_header(value: str) -> str:
        """正确解码包含 UTF-8 / GBK / Base64 编码的邮件头字段。"""
        if not value:
            return ""
        decoded_parts: list[str] = []
        for chunk, encoding in decode_header(value):
            if isinstance(chunk, bytes):
                decoded_parts.append(chunk.decode(encoding or "utf-8", errors="ignore"))
            else:
                decoded_parts.append(str(chunk))
        return "".join(decoded_parts)

    @staticmethod
    def _extract_bodies(msg: Message) -> tuple[str, str]:
        """递归提取邮件中的 text/plain 与 text/html 正文内容。"""
        text_parts: list[str] = []
        html_parts: list[str] = []

        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                disposition = str(part.get("Content-Disposition") or "").lower()
                if "attachment" in disposition:
                    continue
                payload = part.get_payload(decode=True)
                if not payload:
                    continue
                charset = part.get_content_charset() or "utf-8"
                decoded = payload.decode(charset, errors="ignore")
                if content_type == "text/plain":
                    text_parts.append(decoded)
                elif content_type == "text/html":
                    html_parts.append(decoded)
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                charset = msg.get_content_charset() or "utf-8"
                decoded = payload.decode(charset, errors="ignore")
                if msg.get_content_type() == "text/html":
                    html_parts.append(decoded)
                else:
                    text_parts.append(decoded)

        return "\n".join(text_parts), "\n".join(html_parts)

    @staticmethod
    def _parse_date(date_header: Optional[str]) -> Optional[datetime]:
        """将邮件 Date 头部解析为标准 datetime 对象。"""
        if not date_header:
            return None
        try:
            return parsedate_to_datetime(date_header)
        except Exception:
            return None
