"""
推送渠道抽象基类与公共消息排版工具模块。

所有推送通道（企业微信、钉钉、Telegram 等）均继承 BaseNotifier，
便于统一管理开关、失败隔离与未来扩展新推送方式。
"""

from abc import ABC, abstractmethod
from typing import Optional

from src.models import AIAnalysisResult, JobItem


class BaseNotifier(ABC):
    """推送渠道统一抽象基类。"""

    @property
    @abstractmethod
    def name(self) -> str:
        """推送渠道名称。"""

    @abstractmethod
    def send(self, job: JobItem, analysis: Optional[AIAnalysisResult]) -> bool:
        """
        发送单条高匹配项目推送通知。

        参数：
            job: 标准化项目对象
            analysis: AI 分析与提案结果（允许为 None，降级推送原始项目摘要）

        返回：
            True 表示推送成功，False 表示推送失败
        """


def format_markdown_message(job: JobItem, analysis: Optional[AIAnalysisResult]) -> str:
    """
    将项目信息与 AI 分析结果渲染为通用的精炼 Markdown 推送卡片文本。
    适用于企业微信、钉钉等支持 Markdown 的群机器人。
    """
    score_tag = f"[{analysis.match_score}分]" if analysis else "[规则命中]"
    bid_text = f"{job.bid_count} 人" if job.bid_count is not None else "未知"
    pay_text = (
        "已验证"
        if job.payment_verified is True
        else ("未验证" if job.payment_verified is False else "未知")
    )

    lines = [
        f"### 🎯 {score_tag} 新单推荐 | {job.platform}",
        f"**标题**：{job.title}",
        f"**预算**：{job.format_budget()} | **已投标**：{bid_text} | **付款**：{pay_text}",
        f"**直达链接**：[点击查看项目]({job.url})",
    ]

    if analysis:
        if analysis.matched_skills:
            lines.append(f"**命中技能**：{', '.join(analysis.matched_skills[:8])}")
        lines.append(f"\n**📝 中文摘要**：\n{analysis.summary_zh}")
        if analysis.risk_flags:
            lines.append(f"\n**⚠️ 风险提示**：{'；'.join(analysis.risk_flags)}")
        lines.append(f"\n**✉️ 英文提案草稿（可直接复制微调）**：\n```\n{analysis.proposal_en}\n```")
    else:
        preview = (job.description or "无详细描述")[:350]
        lines.append(f"\n**📝 需求摘录**：\n{preview}")

    return "\n".join(lines)
