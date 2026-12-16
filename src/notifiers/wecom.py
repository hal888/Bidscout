"""
企业微信群机器人（WeCom Webhook）推送模块。

特点：国内微信生态零延迟弹窗提醒，配置最简单。
注意：企业微信 Markdown 单条消息上限为 4096 字节（UTF-8），代码内置安全截断保护。
"""

import httpx
from loguru import logger

from src.models import AIAnalysisResult, JobItem
from src.notifiers.base import BaseNotifier, format_markdown_message


class WeComNotifier(BaseNotifier):
    """企业微信群机器人推送实现类。"""

    MAX_BYTES = 3950  # 预留缓冲空间，严格低于企业微信 4096 字节硬限制

    def __init__(self, webhook_url: str) -> None:
        """
        初始化企业微信推送器。

        参数：
            webhook_url: 企业微信群机器人 Webhook 地址
        """
        self.webhook_url = webhook_url.strip()

    @property
    def name(self) -> str:
        """推送渠道名称。"""
        return "wecom"

    def send(self, job: JobItem, analysis: AIAnalysisResult | None) -> bool:
        """以 Markdown 卡片格式推送至企业微信群。"""
        return self.send_text("新单推荐", format_markdown_message(job, analysis))

    def send_text(self, title: str, markdown_content: str) -> bool:
        """以 Markdown 格式发送通用汇总或通知消息至企业微信群。"""
        if not self.webhook_url:
            logger.warning("[WeCom] 未配置 WECOM_WEBHOOK_URL，跳过推送")
            return False

        full_text = f"### {title}\n{markdown_content}" if not markdown_content.startswith("###") else markdown_content
        content = self._truncate_utf8(full_text, self.MAX_BYTES)
        payload = {
            "msgtype": "markdown",
            "markdown": {"content": content},
        }

        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(self.webhook_url, json=payload)
                resp.raise_for_status()
                body = resp.json()
                if body.get("errcode") != 0:
                    logger.error(f"[WeCom] 推送被拒绝: {body}")
                    return False
                return True
        except Exception as exc:
            logger.error(f"[WeCom] 推送异常: {exc}")
            return False

    @staticmethod
    def _truncate_utf8(text: str, max_bytes: int) -> str:
        """按 UTF-8 字节长度安全截断字符串，避免多字节中文字符被截断乱码。"""
        encoded = text.encode("utf-8")
        if len(encoded) <= max_bytes:
            return text
        return encoded[: max_bytes - 20].decode("utf-8", errors="ignore") + "\n...(内容过长已截断)"
