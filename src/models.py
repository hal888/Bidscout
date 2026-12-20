"""
核心数据模型定义模块。

所有外部数据源（Freelancer API、邮箱 IMAP、RSS 等）采集到的原始信息，
都会先被标准化为统一的 JobItem 对象，再进入过滤、AI 分析与推送管道。
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

from pydantic import BaseModel, Field, model_validator

# 东八区（北京时间）时区常量
UTC_PLUS_8 = timezone(timedelta(hours=8))

# 常见外币兑换美元（USD）的参考兜底汇率（1 单位原币种 ≈ ? USD）
# 当上游数据源（如 Freelancer API）已返回官方实时 exchange_rate 时优先使用官方值
FALLBACK_USD_EXCHANGE_RATES: dict[str, float] = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "AUD": 0.65,
    "CAD": 0.72,
    "NZD": 0.60,
    "INR": 0.0119,
    "SGD": 0.75,
    "HKD": 0.128,
    "CNY": 0.138,
    "RMB": 0.138,
    "JPY": 0.0066,
    "PKR": 0.0036,
    "PHP": 0.0172,
    "IDR": 0.000063,
    "MYR": 0.225,
    "AED": 0.272,
    "BRL": 0.175,
    "MXN": 0.050,
    "PLN": 0.25,
    "ZAR": 0.055,
}


def _format_usd_amount(amount: float) -> str:
    """将换算后的美元金额格式化为易读数字（小额保留 1 位小数，大额四舍五入取整）。"""
    if amount >= 10:
        return f"{round(amount):,}"
    return f"{amount:.1f}".rstrip("0").rstrip(".")


class JobItem(BaseModel):
    """标准化后的接单项目模型。"""

    platform: str = Field(..., description="来源平台标识，如 freelancer / upwork_email / email")
    external_id: str = Field(..., description="平台内唯一项目 ID 或 URL 哈希，用于全局去重")
    title: str = Field(..., description="项目标题")
    description: str = Field(default="", description="项目完整需求描述")
    url: str = Field(..., description="项目直达链接")
    budget_type: str = Field(default="unknown", description="计费类型：fixed / hourly / unknown")
    budget_min: Optional[float] = Field(default=None, description="最低预算金额")
    budget_max: Optional[float] = Field(default=None, description="最高预算金额")
    currency: str = Field(default="USD", description="货币代码，默认 USD")
    exchange_rate: Optional[float] = Field(
        default=None,
        description="原币种兑换美元（USD）的汇率（1 单位原币种 = ? USD，优先取平台实时汇率）",
    )
    skills: list[str] = Field(default_factory=list, description="技能标签列表")
    bid_count: Optional[int] = Field(default=None, description="当前已投标人数")
    payment_verified: Optional[bool] = Field(default=None, description="雇主是否已验证付款方式")
    client_country: Optional[str] = Field(default=None, description="雇主所在国家或地区")
    published_at: Optional[datetime] = Field(default=None, description="项目发布时间")
    signal_type: str = Field(
        default="job_board",
        description="信号来源类型：job_board（传统外包平台） / explicit_hiring（社区明牌招人） / implicit_pain（社区隐性痛点）",
    )
    raw_payload: Optional[str] = Field(default=None, description="原始报文或邮件正文，便于排障")

    def _resolve_usd_rate(self) -> Optional[float]:
        """获取当前币种兑换美元的汇率（优先平台实时汇率，缺失时回退内置参考汇率）。"""
        if self.exchange_rate is not None and self.exchange_rate > 0:
            return self.exchange_rate
        code = (self.currency or "USD").strip().upper()
        return FALLBACK_USD_EXCHANGE_RATES.get(code)

    def format_budget(self, include_usd: bool = True) -> str:
        """
        将预算字段格式化为便于展示的文本；非美元币种自动补充换算后的美元价格。

        例如：
        - USD 固定价：USD 100 - 300
        - INR 固定价：INR 12500 - 37500 (≈ USD 149 - 446)
        - EUR 时薪：EUR 50 - 80/hr (≈ USD 54 - 86/hr)
        - 未知预算：未标明预算
        """
        code = (self.currency or "USD").strip().upper()
        suffix = "/hr" if self.budget_type == "hourly" else ""

        if self.budget_min is not None and self.budget_max is not None:
            if self.budget_min == self.budget_max:
                base_text = f"{code} {self.budget_min:g}{suffix}"
            else:
                base_text = f"{code} {self.budget_min:g} - {self.budget_max:g}{suffix}"
        elif self.budget_min is not None:
            base_text = f"{code} {self.budget_min:g}+{suffix}"
        elif self.budget_max is not None:
            base_text = f"<= {code} {self.budget_max:g}{suffix}"
        else:
            return "未标明预算"

        # 非美元币种且可获取汇率时，自动追加美元折算参考价
        if include_usd and code != "USD":
            rate = self._resolve_usd_rate()
            if rate:
                if self.budget_min is not None and self.budget_max is not None:
                    usd_min = _format_usd_amount(self.budget_min * rate)
                    usd_max = _format_usd_amount(self.budget_max * rate)
                    usd_text = (
                        f"USD {usd_min}{suffix}"
                        if usd_min == usd_max
                        else f"USD {usd_min} - {usd_max}{suffix}"
                    )
                elif self.budget_min is not None:
                    usd_min = _format_usd_amount(self.budget_min * rate)
                    usd_text = f"USD {usd_min}+{suffix}"
                else:
                    usd_max = _format_usd_amount((self.budget_max or 0.0) * rate)
                    usd_text = f"<= USD {usd_max}{suffix}"
                return f"{base_text} (≈ {usd_text})"

        return base_text

    def format_published_at_utc8(self) -> str:
        """
        将项目发布时间转换为东八区（UTC+8）可读字符串。

        返回：
            例如 "2026-12-16 10:06 (UTC+8)"；若无发布时间则返回 "未知"
        """
        if self.published_at is None:
            return "未知"
        dt = self.published_at
        # 若原始时间缺少时区信息，按 UTC 解释后再转换为东八区
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt_utc8 = dt.astimezone(UTC_PLUS_8)
        return dt_utc8.strftime("%Y-%m-%d %H:%M (UTC+8)")


class AIAnalysisResult(BaseModel):
    """大模型对单个接单项目的结构化分析结果。"""

    match_score: int = Field(..., ge=0, le=100, description="综合匹配度评分（0-100）")
    is_recommended: bool = Field(default=False, description="AI 是否建议投标")
    matched_skills: list[str] = Field(default_factory=list, description="命中的核心技能列表")
    summary_zh: str = Field(..., description="中文核心需求与痛点摘要")
    risk_flags: list[str] = Field(default_factory=list, description="潜在风险与避坑提示")
    proposal_en: str = Field(..., description="定制英文提案草稿（不含 < > 等敏感 HTML 字符）")
    proposal_zh: str = Field(default="", description="提案译文（兼容旧字段，与 proposal_translation 保持同步）")
    proposal_translation: str = Field(
        default="",
        description="英文提案的完整译文（按配置的目标语言生成，默认中文）",
    )
    proposal_translation_language: str = Field(
        default="中文",
        description="提案译文的目标语言名称（如 中文 / 日本語）",
    )
    proposal_skill: str = Field(
        default="",
        description="生成本条提案所使用的竞标 Skill 名称（便于不同 Skill 效果对比）",
    )

    @model_validator(mode="after")
    def _sync_proposal_translation(self) -> "AIAnalysisResult":
        """保持 proposal_translation 与历史字段 proposal_zh 双向兼容同步。"""
        translation = self.proposal_translation.strip()
        legacy_zh = self.proposal_zh.strip()
        if translation and not legacy_zh:
            self.proposal_zh = translation
        elif legacy_zh and not translation:
            self.proposal_translation = legacy_zh
        return self
