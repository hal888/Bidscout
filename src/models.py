"""
核心数据模型定义模块。

所有外部数据源（Freelancer API、邮箱 IMAP、RSS 等）采集到的原始信息，
都会先被标准化为统一的 JobItem 对象，再进入过滤、AI 分析与推送管道。
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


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
    skills: list[str] = Field(default_factory=list, description="技能标签列表")
    bid_count: Optional[int] = Field(default=None, description="当前已投标人数")
    payment_verified: Optional[bool] = Field(default=None, description="雇主是否已验证付款方式")
    client_country: Optional[str] = Field(default=None, description="雇主所在国家或地区")
    published_at: Optional[datetime] = Field(default=None, description="项目发布时间")
    raw_payload: Optional[str] = Field(default=None, description="原始报文或邮件正文，便于排障")

    def format_budget(self) -> str:
        """
        将预算字段格式化为便于展示的文本。

        例如：
        - 固定价：$100 - $300 USD
        - 时薪：$25 - $50 USD/hr
        - 未知预算：未知
        """
        suffix = "/hr" if self.budget_type == "hourly" else ""
        if self.budget_min is not None and self.budget_max is not None:
            if self.budget_min == self.budget_max:
                return f"{self.currency} {self.budget_min:g}{suffix}"
            return f"{self.currency} {self.budget_min:g} - {self.budget_max:g}{suffix}"
        if self.budget_min is not None:
            return f"{self.currency} {self.budget_min:g}+{suffix}"
        if self.budget_max is not None:
            return f"<= {self.currency} {self.budget_max:g}{suffix}"
        return "未标明预算"


class AIAnalysisResult(BaseModel):
    """大模型对单个接单项目的结构化分析结果。"""

    match_score: int = Field(..., ge=0, le=100, description="综合匹配度评分（0-100）")
    is_recommended: bool = Field(default=False, description="AI 是否建议投标")
    matched_skills: list[str] = Field(default_factory=list, description="命中的核心技能列表")
    summary_zh: str = Field(..., description="中文核心需求与痛点摘要")
    risk_flags: list[str] = Field(default_factory=list, description="潜在风险与避坑提示")
    proposal_en: str = Field(..., description="定制英文提案草稿（不含 < > 等敏感 HTML 字符）")
    proposal_zh: str = Field(default="", description="中文对照说明")
