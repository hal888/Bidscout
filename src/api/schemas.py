"""
BidScout REST API (/api/v1) 强类型请求与响应模型定义。

统一采用 Pydantic v2 DTO，自动输出标准 OpenAPI 3.1 规范，
供 Web 端及未来移动端（Capacitor / React Native）直接生成 TypeScript SDK。
"""

from typing import Literal, Optional

from pydantic import BaseModel, Field

BidStatusType = Literal[
    "new",
    "bid_sent",
    "replied",
    "interviewing",
    "won",
    "lost",
    "ignored",
]


class ProposalVariantOut(BaseModel):
    """单个项目的历史 Skill 重写提案变体。"""

    id: int
    job_id: int
    skill_name: str
    proposal_en: str
    proposal_translation: str = ""
    translation_language: str = "中文"
    match_score: Optional[int] = None
    created_at: str


class JobItemOut(BaseModel):
    """项目列表项与详情统一输出模型。"""

    id: int
    platform: str
    external_id: str
    title: str
    description: Optional[str] = None
    url: str
    budget_text: Optional[str] = None
    bid_count: Optional[int] = None
    payment_verified: Optional[bool] = None
    client_country: Optional[str] = None
    skills: list[str] = Field(default_factory=list)
    status: str
    reject_reason: Optional[str] = None
    match_score: Optional[int] = None
    summary_zh: Optional[str] = None
    risk_flags: list[str] = Field(default_factory=list)
    proposal_en: Optional[str] = None
    proposal_zh: Optional[str] = None
    proposal_translation: str = ""
    proposal_skill: Optional[str] = None
    bid_status: str = "new"
    bid_amount: Optional[str] = None
    bid_notes: Optional[str] = None
    bid_updated_at: Optional[str] = None
    signal_type: str = "job_board"
    published_at: Optional[str] = None
    created_at: str
    notified_at: Optional[str] = None


class JobDetailOut(JobItemOut):
    """单项目详情（附带多 Skill 重写提案历史变体）。"""

    variants: list[ProposalVariantOut] = Field(default_factory=list)


class JobListResponse(BaseModel):
    """分页项目列表响应结构。"""

    items: list[JobItemOut]
    total: int
    page: int
    page_size: int


class BidUpdateRequest(BaseModel):
    """更新项目投标跟进状态的请求体。"""

    bid_status: BidStatusType = Field(..., description="投标跟进状态")
    bid_amount: Optional[str] = Field(default=None, description="实际投标报价，如 USD 350")
    bid_notes: Optional[str] = Field(default=None, description="沟通进展或复盘备注")


class RewriteProposalRequest(BaseModel):
    """使用指定竞标 Skill 即时重写提案的请求体。"""

    proposal_skill: str = Field(..., min_length=1, description="目标竞标 Skill 名称")
    apply_to_job: bool = Field(
        default=True,
        description="是否将新生成的提案同步设为该项目的当前主提案",
    )


class ManualImportJobRequest(BaseModel):
    """手动快速导入外部平台项目（支持结构化填写或整页一键粘贴）的请求体。"""

    platform: str = Field(default="upwork", min_length=1, max_length=40, description="来源平台标识")
    title: str = Field(default="", max_length=300, description="项目标题（整页粘贴模式下可留空由 AI 自动抽取）")
    description: str = Field(..., min_length=5, description="完整项目需求正文或整页复制文本")
    url: str = Field(default="", description="原项目直达链接（可选）")
    budget_text: Optional[str] = Field(default=None, description="预算文本，如 USD 500 / $40/hr / ¥3000")
    client_country: Optional[str] = Field(default=None, description="客户所在国家或城市（可选）")
    skills: list[str] = Field(default_factory=list, description="技能标签列表（可选）")
    proposal_skill: Optional[str] = Field(default=None, description="指定生成提案的 Skill（留空用默认）")
    run_ai: bool = Field(default=True, description="是否立即调用大模型打分并生成英文提案与译文")
    auto_extract: bool = Field(
        default=False,
        description="整页粘贴模式：自动从 description 中抽取标题、预算、国家、技能与干净正文",
    )
    notify_high_score: bool = Field(
        default=False,
        description="若 AI 匹配分达到推送阈值，是否同步推送至已启用的群机器人",
    )


class ParseUrlRequest(BaseModel):
    """根据项目链接自动提取项目信息的请求体。"""

    url: str = Field(..., min_length=8, description="外部项目详情页 URL")


class ParseUrlResponse(BaseModel):
    """链接解析结果（自动回填导入表单）。"""

    platform: str
    url: str
    title: str = ""
    description: str = ""
    budget_text: Optional[str] = None
    client_country: Optional[str] = None
    skills: list[str] = Field(default_factory=list)
    fetched: bool = False
    message: str = ""


class SkillInfoOut(BaseModel):
    """竞标提案 Skill 元信息。"""

    name: str
    description: str = ""
    is_active: bool = False
    path: str


class SkillListResponse(BaseModel):
    """可用竞标 Skill 列表与当前默认配置。"""

    active_skill: str
    skills_dir: str
    translation_language: str
    items: list[SkillInfoOut]


class ActiveSkillUpdateRequest(BaseModel):
    """切换默认竞标 Skill 的请求体。"""

    proposal_skill: str = Field(..., min_length=1, description="要设为默认的 Skill 名称")


class MarkdownDocOut(BaseModel):
    """Markdown 文档读取响应（用于 SKILL.md 与 profile.md 在线编辑）。"""

    name: str
    path: str
    content: str


class MarkdownDocUpdateRequest(BaseModel):
    """Markdown 文档保存请求体。"""

    content: str = Field(..., description="完整的 Markdown 文本内容")


class SecretsStatusOut(BaseModel):
    """敏感密钥配置状态（仅返回是否已配置与脱敏预览，绝不暴露完整明文）。"""

    has_llm_api_key: bool
    llm_model: str
    has_freelancer_token: bool
    has_github_token: bool = False
    has_imap_credentials: bool
    has_wecom_webhook: bool
    has_dingtalk_webhook: bool
    has_dingtalk_secret: bool = False
    has_feishu_webhook: bool
    has_feishu_secret: bool = False
    has_telegram_bot: bool
    # 脱敏预览字段（例如 https://open.feishu.cn/...8f9a），便于确认已配置哪个机器人而不泄密
    feishu_webhook_masked: str = ""
    wecom_webhook_masked: str = ""
    dingtalk_webhook_masked: str = ""
    telegram_chat_id_masked: str = ""


class NotifierSecretsUpdatePayload(BaseModel):
    """
    Web 后台更新群机器人推送凭证请求体：
    - 字段为 None 或空字符串时默认保持原配置不变（防止误覆盖）；
    - 若需清空某渠道的后台配置，可传入对应 clear_* = True。
    """

    feishu_webhook_url: Optional[str] = None
    feishu_secret: Optional[str] = None
    wecom_webhook_url: Optional[str] = None
    dingtalk_webhook_url: Optional[str] = None
    dingtalk_secret: Optional[str] = None
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None

    clear_feishu: bool = False
    clear_wecom: bool = False
    clear_dingtalk: bool = False
    clear_telegram: bool = False


class BusinessConfigPayload(BaseModel):
    """可视化配置中心可读写的业务配置（不含 .env 敏感密钥）。"""

    scheduler: dict
    sources: dict
    filters: dict
    ai: dict
    notifiers: dict
    daily_summary: dict


class ConfigResponse(BusinessConfigPayload):
    """配置读取响应（附带 .env 密钥配置状态）。"""

    config_path: str
    secrets_status: SecretsStatusOut


class NotifierTestResultItem(BaseModel):
    """单个推送渠道测试结果。"""

    channel: str
    success: bool
    message: str


class NotifierTestResponse(BaseModel):
    """多渠道测试推送汇总结果。"""

    results: list[NotifierTestResultItem]


class RadarRunResult(BaseModel):
    """手动触发一轮雷达采集的处理结果。"""

    sources_run: list[str]
    stats_by_source: dict[str, dict[str, int]]


class RadarStatusResponse(BaseModel):
    """雷达状态、数据库统计与最新日志文件元信息。"""

    db_stats: dict[str, int]
    enabled_sources: list[str]
    enabled_notifiers: list[str]
    active_skill: str
    latest_log_file: Optional[str] = None


class RadarLogsResponse(BaseModel):
    """最新运行日志尾部内容响应。"""

    log_file: Optional[str] = None
    lines: list[str]


class DailySummaryPreviewResponse(BaseModel):
    """每日总结预览响应。"""

    date_str: str
    title: str
    markdown: str


class SkillComparisonRow(BaseModel):
    """单个 Skill 的 A/B 效果统计行。"""

    skill_name: str
    generated: int
    avg_score: float
    bid_sent: int
    replied: int
    won: int
    reply_rate: float
    win_rate: float


class FunnelStage(BaseModel):
    """接单转化漏斗节点。"""

    stage: str
    count: int


class NameCountItem(BaseModel):
    """名称与计数通用项。"""

    name: str
    count: int


class KPIOverview(BaseModel):
    """仪表盘核心指标摘要。"""

    total_jobs: int
    today_jobs: int
    notified: int
    inbox_pending: int
    bid_sent: int
    replied: int
    won: int
    reply_rate: float
    win_rate: float


class PeriodInfo(BaseModel):
    """当前统计周期的元信息。"""

    range: str
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    label: str


class DailyTrendItem(BaseModel):
    """单日采集与投递趋势节点。"""

    date: str
    total: int
    notified: int
    bid_sent: int
    replied: int
    won: int


class AIUsageSummaryOut(BaseModel):
    """指定统计周期内的 AI Token 消耗与缓存命中统计。"""

    total_calls: int = 0
    screen_calls: int = 0
    proposal_calls: int = 0
    extract_calls: int = 0
    saved_proposal_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cache_hit_tokens: int = 0
    cache_hit_rate: float = 0.0
    estimated_cost_cny: float = 0.0


class AnalyticsOverviewResponse(BaseModel):
    """仪表盘全景分析响应。"""

    period: PeriodInfo
    kpi: KPIOverview
    previous_kpi: Optional[KPIOverview] = None
    daily_trend: list[DailyTrendItem] = Field(default_factory=list)
    funnel: list[FunnelStage]
    skill_comparison: list[SkillComparisonRow]
    by_platform: dict[str, int]
    top_skills: list[NameCountItem]
    top_countries: list[NameCountItem]
    ai_usage: AIUsageSummaryOut = Field(default_factory=AIUsageSummaryOut)


class BatchImportJobItem(BaseModel):
    """Chrome 插件列表页批量导入的单条项目卡片数据结构。"""

    platform: str = Field(default="yuanjisong", min_length=1, max_length=40)
    title: str = Field(min_length=2, max_length=240)
    description: str = Field(default="", max_length=6000)
    url: Optional[str] = Field(default=None, max_length=1000)
    budget_text: Optional[str] = Field(default=None, max_length=120)
    bid_count: Optional[int] = Field(default=None, ge=0, le=100000)
    client_country: Optional[str] = Field(default=None, max_length=100)
    skills: list[str] = Field(default_factory=list)


class BatchImportJobsRequest(BaseModel):
    """列表页一键批量导入请求体（支持去重与后台异步两阶段省 Token 精筛）。"""

    items: list[BatchImportJobItem] = Field(min_length=1, max_length=50)
    proposal_skill: Optional[str] = Field(default=None, max_length=120)
    run_ai: bool = Field(default=True, description="是否后台执行 AI 精筛与高分单提案生成")
    apply_l1_filter: bool = Field(default=True, description="批量导入时是否先经过 L1 黑名单与内卷人数初筛")
    notify_high_score: bool = Field(default=False, description="高分单是否同步触发群机器人推送（默认关闭防刷屏）")


class BatchImportJobsResponse(BaseModel):
    """批量导入接口响应体。"""

    total: int
    accepted: int
    skipped_dup: int
    async_processing: bool
    message: str

