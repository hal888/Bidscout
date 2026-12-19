"""
推送渠道抽象基类与公共消息排版工具模块。

所有推送通道（企业微信、钉钉、Telegram 等）均继承 BaseNotifier，
便于统一管理开关、失败隔离与未来扩展新推送方式。
"""

from abc import ABC, abstractmethod
from typing import Any, Optional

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

    def send_text(self, title: str, markdown_content: str) -> bool:
        """
        发送通用 Markdown 汇总/告警消息（例如每日昨日采集总结）。

        参数：
            title: 消息标题
            markdown_content: Markdown 格式正文内容

        返回：
            True 表示推送成功，False 表示推送失败或未实现
        """
        return False


def format_markdown_message(job: JobItem, analysis: Optional[AIAnalysisResult]) -> str:
    """
    将项目信息与 AI 分析结果渲染为通用的精炼 Markdown 推送卡片文本。
    适用于企业微信、钉钉等支持 Markdown 的群机器人。
    """
    score_tag = f"[{analysis.match_score}分]" if analysis else "[规则命中]"
    bid_text = f"{job.bid_count} 人" if job.bid_count is not None else "未知"
    country_text = (job.client_country or "").strip() or "未知"
    pay_text = (
        "已验证"
        if job.payment_verified is True
        else ("未验证" if job.payment_verified is False else "未知")
    )

    lines = [
        f"### 🎯 {score_tag} 新单推荐 | {job.platform}",
        f"**标题**：{job.title}",
        f"**发布时间**：{job.format_published_at_utc8()} | **客户地区**：{country_text}",
        f"**预算**：{job.format_budget()} | **已投标**：{bid_text} | **付款**：{pay_text}",
        f"**直达链接**：[点击查看项目]({job.url})",
    ]

    if analysis:
        if analysis.matched_skills:
            lines.append(f"**命中技能**：{', '.join(analysis.matched_skills[:8])}")
        lines.append(f"\n**📝 中文摘要**：\n{analysis.summary_zh}")
        if analysis.risk_flags:
            lines.append(f"\n**⚠️ 风险提示**：{'；'.join(analysis.risk_flags)}")
        skill_suffix = (
            f" | Skill: {analysis.proposal_skill.strip()}"
            if analysis.proposal_skill.strip()
            else ""
        )
        lines.append(
            f"\n**✉️ 英文提案草稿（可直接复制微调{skill_suffix}）**：\n```\n{analysis.proposal_en}\n```"
        )
        translation_text = analysis.proposal_translation.strip()
        if translation_text:
            lang_label = analysis.proposal_translation_language.strip() or "中文"
            lines.append(f"\n**🌐 提案翻译（{lang_label}）**：\n{translation_text}")
    else:
        preview = (job.description or "无详细描述")[:350]
        lines.append(f"\n**📝 需求摘录**：\n{preview}")

    return "\n".join(lines)


def format_daily_summary_markdown(summary: dict[str, Any]) -> str:
    """
    将昨日采集汇总字典渲染为结构清晰的 Markdown 日报正文，
    适配飞书交互卡片、企业微信、钉钉与 Telegram 等多渠道推送。

    参数：
        summary: JobStorage.get_daily_summary() 返回的统计结果字典

    返回：
        可直接推送的 Markdown 文本
    """
    date_str = summary.get("date_str", "昨日")
    total = summary.get("total", 0)
    by_platform: dict[str, int] = summary.get("by_platform") or {}
    by_status: dict[str, int] = summary.get("by_status") or {}
    top_jobs: list[dict[str, Any]] = summary.get("top_jobs") or []
    top_skills: list[tuple[str, int]] = summary.get("top_skills") or []
    top_countries: list[tuple[str, int]] = summary.get("top_countries") or []

    if total == 0:
        return f"**统计日期**：{date_str} (UTC+8)\n\n昨日未采集到任何新项目，请检查数据源轮询或网络状态。"

    platform_text = "、".join(f"{plat} {cnt} 条" for plat, cnt in by_platform.items()) or "无"
    notified_cnt = by_status.get("notified", 0)
    filtered_l1_cnt = by_status.get("filtered_l1", 0)
    filtered_ai_cnt = by_status.get("filtered_ai", 0)
    quiet_cnt = by_status.get("quiet_skipped", 0)
    dry_run_cnt = by_status.get("dry_run", 0)
    failed_cnt = by_status.get("ai_failed", 0) + by_status.get("notify_failed", 0)

    funnel_parts = [
        f"已推送 **{notified_cnt}**",
        f"L1 淘汰 {filtered_l1_cnt}",
        f"AI 淘汰 {filtered_ai_cnt}",
    ]
    if quiet_cnt:
        funnel_parts.append(f"静默跳过 {quiet_cnt}")
    if dry_run_cnt:
        funnel_parts.append(f"冷启动入库 {dry_run_cnt}")
    if failed_cnt:
        funnel_parts.append(f"异常 {failed_cnt}")

    lines = [
        f"**统计日期**：{date_str} (UTC+8)",
        f"**昨日共采集**：**{total}** 条（{platform_text}）",
        f"**漏斗统计**：{' | '.join(funnel_parts)}",
    ]

    # 客户所属地分布
    if top_countries:
        country_text = "、".join(f"{name} ({cnt})" for name, cnt in top_countries)
        lines.append(f"**主要客户地区**：{country_text}")

    # 高频官方技能 Top N
    if top_skills:
        skill_text = "、".join(f"{name} ({cnt})" for name, cnt in top_skills)
        lines.append(f"\n**🔥 昨日高频技能**：\n{skill_text}")

    # AI 高分重点项目回顾
    if top_jobs:
        lines.append(f"\n**🏆 昨日 AI 高分项目 Top {len(top_jobs)}**：")
        for idx, item in enumerate(top_jobs, start=1):
            score = item.get("match_score", "-")
            title = item.get("title", "未命名项目")
            url = item.get("url", "")
            budget = item.get("budget_text", "未标明预算")
            country = item.get("client_country", "未知")
            status_tag = "已推" if item.get("status") == "notified" else item.get("status", "")
            title_link = f"[{title}]({url})" if url else title
            lines.append(
                f"{idx}. **[{score}分/{status_tag}]** {title_link} — {budget} | 地区：{country}"
            )

    return "\n".join(lines)
