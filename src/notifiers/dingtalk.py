"""
钉钉群机器人（DingTalk Webhook）推送模块。

支持无加签与 HMAC-SHA256 加签两种安全校验模式。
"""

import base64
import hashlib
import hmac
import time
import urllib.parse

import httpx
from loguru import logger

from src.models import AIAnalysisResult, JobItem
from src.notifiers.base import BaseNotifier, format_markdown_message


class DingTalkNotifier(BaseNotifier):
    """钉钉自定义群机器人推送实现类。"""

    def __init__(self, webhook_url: str, secret: str = "") -> None:
        """
        初始化钉钉推送器。

        参数：
            webhook_url: 钉钉群机器人 Webhook 地址
            secret: 钉钉机器人加签密钥（可选；若开启加签则必填）
        """
        self.webhook_url = webhook_url.strip()
        self.secret = secret.strip()

    @property
    def name(self) -> str:
        """推送渠道名称。"""
        return "dingtalk"

    def send(self, job: JobItem, analysis: AIAnalysisResult | None) -> bool:
        """以 Markdown 格式发送项目通知至钉钉群。"""
        score_text = f"[{analysis.match_score}分]" if analysis else "[新单]"
        return self.send_text(
            f"{score_text} {job.title[:60]}",
            format_markdown_message(job, analysis),
        )

    def send_text(self, title: str, markdown_content: str) -> bool:
        """以 Markdown 格式发送通用汇总或通知消息至钉钉群。"""
        if not self.webhook_url:
            logger.warning("[DingTalk] 未配置 DINGTALK_WEBHOOK_URL，跳过推送")
            return False

        target_url = self._build_signed_url()
        payload = {
            "msgtype": "markdown",
            "markdown": {
                "title": title[:60],
                "text": markdown_content,
            },
        }

        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(target_url, json=payload)
                resp.raise_for_status()
                body = resp.json()
                if body.get("errcode") != 0:
                    logger.error(f"[DingTalk] 推送被拒绝: {body}")
                    return False
                return True
        except Exception as exc:
            logger.error(f"[DingTalk] 推送异常: {exc}")
            return False

    def _build_signed_url(self) -> str:
        """若配置了加签密钥，则按钉钉官方算法拼接 timestamp 与 sign 参数。"""
        if not self.secret:
            return self.webhook_url

        timestamp = str(round(time.time() * 1000))
        string_to_sign = f"{timestamp}\n{self.secret}".encode("utf-8")
        hmac_code = hmac.new(
            self.secret.encode("utf-8"),
            string_to_sign,
            digestmod=hashlib.sha256,
        ).digest()
        sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
        sep = "&" if "?" in self.webhook_url else "?"
        return f"{self.webhook_url}{sep}timestamp={timestamp}&sign={sign}"
