"""
Telegram Bot 推送模块。

使用 HTML 安全转义模式发送消息，并附带一键直达项目页面的内联按钮（Inline Keyboard）。
"""

import html

import httpx
from loguru import logger

from src.models import AIAnalysisResult, JobItem
from src.notifiers.base import BaseNotifier


class TelegramNotifier(BaseNotifier):
    """Telegram Bot 推送实现类。"""

    def __init__(self, bot_token: str, chat_id: str) -> None:
        """
        初始化 Telegram 推送器。

        参数：
            bot_token: 通过 @BotFather 申请的 Bot Token
            chat_id: 接收推送的个人或群组 Chat ID
        """
        self.bot_token = bot_token.strip()
        self.chat_id = chat_id.strip()

    @property
    def name(self) -> str:
        """推送渠道名称。"""
        return "telegram"

    def send(self, job: JobItem, analysis: AIAnalysisResult | None) -> bool:
        """通过 Telegram sendMessage API 推送带直达按钮的高匹配项目卡片。"""
        if not (self.bot_token and self.chat_id):
            logger.warning("[Telegram] 未配置 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID，跳过推送")
            return False

        api_url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": self._format_html_message(job, analysis),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": {
                "inline_keyboard": [[{"text": "🚀 前往查看并投标", "url": job.url}]]
            },
        }

        return self._post_message(payload)

    def send_text(self, title: str, markdown_content: str) -> bool:
        """发送通用每日总结或系统通知至 Telegram（安全转义为纯文本 HTML）。"""
        if not (self.bot_token and self.chat_id):
            logger.warning("[Telegram] 未配置 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID，跳过推送")
            return False

        text = f"<b>{html.escape(title)}</b>\n\n{html.escape(markdown_content)}"[:4000]
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        return self._post_message(payload)

    def _post_message(self, payload: dict) -> bool:
        """统一执行 Telegram sendMessage HTTP POST 请求。"""
        api_url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(api_url, json=payload)
                resp.raise_for_status()
                body = resp.json()
                if not body.get("ok"):
                    logger.error(f"[Telegram] 推送失败: {body}")
                    return False
                return True
        except Exception as exc:
            logger.error(f"[Telegram] 推送异常: {exc}")
            return False

    @staticmethod
    def _format_html_message(job: JobItem, analysis: AIAnalysisResult | None) -> str:
        """构建经过严格 HTML 转义的 Telegram 消息正文（限制 4000 字符以内）。"""
        score_tag = f"[{analysis.match_score}分]" if analysis else "[规则命中]"
        bid_text = f"{job.bid_count} 人" if job.bid_count is not None else "未知"
        country_text = (job.client_country or "").strip() or "未知"

        parts = [
            f"<b>🎯 {html.escape(score_tag)} 新单推荐 | {html.escape(job.platform)}</b>",
            f"<b>标题</b>：{html.escape(job.title)}",
            f"<b>发布时间</b>：{html.escape(job.format_published_at_utc8())} | <b>客户地区</b>：{html.escape(country_text)}",
            f"<b>预算</b>：{html.escape(job.format_budget())} | <b>已投标</b>：{html.escape(bid_text)}",
        ]

        if analysis:
            if analysis.matched_skills:
                parts.append(f"<b>命中技能</b>：{html.escape(', '.join(analysis.matched_skills[:8]))}")
            parts.append(f"\n<b>📝 中文摘要</b>：\n{html.escape(analysis.summary_zh)}")
            if analysis.risk_flags:
                parts.append(f"\n<b>⚠️ 风险提示</b>：{html.escape('；'.join(analysis.risk_flags))}")
            skill_suffix = (
                f" | Skill: {html.escape(analysis.proposal_skill.strip())}"
                if analysis.proposal_skill.strip()
                else ""
            )
            parts.append(
                f"\n<b>✉️ 英文提案草稿（点击复制{skill_suffix}）</b>：\n<pre>{html.escape(analysis.proposal_en)}</pre>"
            )
            translation_text = analysis.proposal_translation.strip()
            if translation_text:
                lang_label = analysis.proposal_translation_language.strip() or "中文"
                parts.append(
                    f"\n<b>🌐 提案翻译（{html.escape(lang_label)}）</b>：\n{html.escape(translation_text)}"
                )
        else:
            preview = (job.description or "无详细描述")[:350]
            parts.append(f"\n<b>📝 需求摘录</b>：\n{html.escape(preview)}")

        text = "\n".join(parts)
        return text[:4000]
