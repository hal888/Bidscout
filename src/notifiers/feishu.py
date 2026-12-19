"""
飞书群机器人（Feishu / Lark Webhook）推送模块。

功能说明：
1. 使用飞书自定义群机器人 Webhook（支持飞书国内版 open.feishu.cn 与国际版 open.larksuite.com）；
2. 支持无加签与官方 HMAC-SHA256 签名校验两种安全模式；
3. 采用飞书交互式卡片（interactive）排版，提供项目摘要、风险提示、英文提案草稿与一键直达按钮。
"""

import base64
import hashlib
import hmac
import time
from typing import Any

import httpx
from loguru import logger

from src.models import AIAnalysisResult, JobItem
from src.notifiers.base import BaseNotifier


class FeishuNotifier(BaseNotifier):
    """飞书自定义群机器人推送实现类。"""

    def __init__(self, webhook_url: str, secret: str = "") -> None:
        """
        初始化飞书推送器。

        参数：
            webhook_url: 飞书群机器人 Webhook 地址
            secret: 飞书机器人签名校验密钥（可选；若在飞书后台开启了“签名校验”则必填）
        """
        self.webhook_url = webhook_url.strip()
        self.secret = secret.strip()

    @property
    def name(self) -> str:
        """推送渠道名称。"""
        return "feishu"

    def send(self, job: JobItem, analysis: AIAnalysisResult | None) -> bool:
        """
        以交互式卡片（interactive）格式发送高匹配项目通知至飞书群。

        参数：
            job: 标准化项目对象
            analysis: AI 分析与提案结果（允许为 None，降级推送原始项目摘要）

        返回：
            True 表示推送成功，False 表示推送失败
        """
        if not self.webhook_url:
            logger.warning("[Feishu] 未配置 FEISHU_WEBHOOK_URL，跳过推送")
            return False

        # 发送飞书卡片请求体（若配置了签名密钥则自动附加 timestamp 与 sign 字段）
        payload = self._build_payload(job, analysis)
        return self._post_payload(payload)

    def send_text(self, title: str, markdown_content: str) -> bool:
        """
        以飞书交互式卡片（青色主题）发送每日总结或系统通知。

        参数：
            title: 卡片头部标题
            markdown_content: lark_md 格式正文内容

        返回：
            True 表示推送成功，False 表示推送失败
        """
        if not self.webhook_url:
            logger.warning("[Feishu] 未配置 FEISHU_WEBHOOK_URL，跳过推送")
            return False

        payload: dict[str, Any] = {
            "msg_type": "interactive",
            "card": {
                "config": {"wide_screen_mode": True},
                "header": {
                    "title": {"tag": "plain_text", "content": title},
                    "template": "turquoise",
                },
                "elements": [
                    {
                        "tag": "div",
                        "text": {"tag": "lark_md", "content": markdown_content},
                    }
                ],
            },
        }
        if self.secret:
            timestamp = str(int(time.time()))
            payload["timestamp"] = timestamp
            payload["sign"] = self._build_sign(timestamp)

        return self._post_payload(payload)

    def _post_payload(self, payload: dict[str, Any]) -> bool:
        """统一执行飞书 Webhook HTTP POST 请求与状态码校验。"""
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(self.webhook_url, json=payload)
                resp.raise_for_status()
                body = resp.json()

                # 飞书 Webhook v2 正常返回 {"code": 0, ...}，部分版本返回 {"StatusCode": 0, ...}
                status_code = body.get("code", body.get("StatusCode"))
                if status_code != 0:
                    logger.error(f"[Feishu] 推送被拒绝: {body}")
                    return False
                return True
        except Exception as exc:
            logger.error(f"[Feishu] 推送异常: {exc}")
            return False

    def _build_sign(self, timestamp: str) -> str:
        """
        按飞书开放平台官方算法生成签名字符串。

        算法规范：
        1. 将 "{timestamp}\\n{secret}" 作为 HMAC-SHA256 的密钥；
        2. 对空字节串执行 HMAC-SHA256 摘要；
        3. 对摘要结果进行 Base64 编码并转为 UTF-8 字符串。

        参数：
            timestamp: 秒级 Unix 时间戳字符串

        返回：
            Base64 编码后的签名字符串
        """
        string_to_sign = f"{timestamp}\n{self.secret}"
        hmac_code = hmac.new(
            string_to_sign.encode("utf-8"),
            digestmod=hashlib.sha256,
        ).digest()
        return base64.b64encode(hmac_code).decode("utf-8")

    def _build_payload(
        self,
        job: JobItem,
        analysis: AIAnalysisResult | None,
    ) -> dict[str, Any]:
        """
        构建飞书交互式卡片（interactive）完整 JSON 请求体。

        参数：
            job: 标准化项目对象
            analysis: AI 分析结果或 None

        返回：
            可直接作为 JSON 发送给飞书 Webhook 的字典对象
        """
        score_tag = f"[{analysis.match_score}分]" if analysis else "[规则命中]"
        bid_text = f"{job.bid_count} 人" if job.bid_count is not None else "未知"
        country_text = (job.client_country or "").strip() or "未知"
        pay_text = (
            "已验证"
            if job.payment_verified is True
            else ("未验证" if job.payment_verified is False else "未知")
        )

        # 根据匹配分动态选择卡片顶部主题色：高分用绿色醒目提示，常规用蓝色
        header_template = "green" if (analysis and analysis.match_score >= 85) else "blue"

        # 拼接核心元信息区块（飞书 lark_md 语法）
        meta_lines = [
            f"**标题**：{job.title}",
            f"**发布时间**：{job.format_published_at_utc8()} | **客户地区**：{country_text}",
            f"**预算**：{job.format_budget()} | **已投标**：{bid_text} | **付款**：{pay_text}",
        ]
        if analysis and analysis.matched_skills:
            meta_lines.append(f"**命中技能**：{', '.join(analysis.matched_skills[:8])}")

        elements: list[dict[str, Any]] = [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": "\n".join(meta_lines),
                },
            }
        ]

        if analysis:
            # 补充中文需求摘要与风险提示
            summary_parts = [f"**📝 中文摘要**\n{analysis.summary_zh}"]
            if analysis.risk_flags:
                summary_parts.append(f"**⚠️ 风险提示**：{'；'.join(analysis.risk_flags)}")

            elements.append({"tag": "hr"})
            elements.append(
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "\n\n".join(summary_parts),
                    },
                }
            )

            # 补充英文提案草稿（独立区块，便于在飞书手机端/桌面端直接复制，并标注所用 Skill 方便对比）
            skill_suffix = (
                f" | Skill: {analysis.proposal_skill.strip()}"
                if analysis.proposal_skill.strip()
                else ""
            )
            elements.append({"tag": "hr"})
            elements.append(
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": f"**✉️ 英文提案草稿（可直接复制微调{skill_suffix}）**\n{analysis.proposal_en}",
                    },
                }
            )

            # 若存在提案译文，独立区块展示对应语言的完整翻译，便于快速核对内容
            translation_text = analysis.proposal_translation.strip()
            if translation_text:
                lang_label = analysis.proposal_translation_language.strip() or "中文"
                elements.append({"tag": "hr"})
                elements.append(
                    {
                        "tag": "div",
                        "text": {
                            "tag": "lark_md",
                            "content": f"**🌐 提案翻译（{lang_label}）**\n{translation_text}",
                        },
                    }
                )
        else:
            # 降级模式：无 AI 分析时展示原始需求摘录
            preview = (job.description or "无详细描述")[:350]
            elements.append({"tag": "hr"})
            elements.append(
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": f"**📝 需求摘录**\n{preview}",
                    },
                }
            )

        # 底部追加“一键查看项目”跳转按钮（仅当 URL 存在时添加）
        if job.url:
            elements.append(
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "button",
                            "text": {
                                "tag": "plain_text",
                                "content": "点击查看项目详情",
                            },
                            "type": "primary",
                            "url": job.url,
                        }
                    ],
                }
            )

        payload: dict[str, Any] = {
            "msg_type": "interactive",
            "card": {
                "config": {
                    "wide_screen_mode": True,
                },
                "header": {
                    "title": {
                        "tag": "plain_text",
                        "content": f"🎯 {score_tag} 新单推荐 | {job.platform}",
                    },
                    "template": header_template,
                },
                "elements": elements,
            },
        }

        # 若配置了签名密钥，按飞书官方要求在请求体顶层注入 timestamp 与 sign
        if self.secret:
            timestamp = str(int(time.time()))
            payload["timestamp"] = timestamp
            payload["sign"] = self._build_sign(timestamp)

        return payload
