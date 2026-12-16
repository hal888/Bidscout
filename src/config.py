"""
配置加载与校验模块。

负责：
1. 加载 .env 中的敏感密钥环境变量；
2. 加载 config/config.yaml（若不存在则回退提示）中的业务规则配置；
3. 使用 Pydantic 进行强类型校验，确保启动阶段即可发现配置错误。
"""

import os
from pathlib import Path
from typing import Optional

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field


class SchedulerConfig(BaseModel):
    """定时调度间隔配置。"""

    freelancer_interval_minutes: int = Field(default=2, ge=1, description="Freelancer API 轮询间隔（分钟）")
    email_interval_minutes: int = Field(default=1, ge=1, description="邮箱 IMAP 轮询间隔（分钟）")


class FreelancerSourceConfig(BaseModel):
    """Freelancer 官方 API 数据源配置。"""

    enabled: bool = Field(default=True, description="是否启用 Freelancer API 采集")
    limit_per_query: int = Field(default=15, ge=1, le=50, description="单次查询返回项目条数上限")
    skill_ids: list[int] = Field(
        default_factory=list,
        description="官方技能 ID 列表（映射为 API 参数 jobs[]，OR 匹配，与网页 projectSkills 一致）",
    )
    queries: list[str] = Field(default_factory=list, description="全文检索关键词列表（可与 skill_ids 组合或留空）")


class EmailImapSourceConfig(BaseModel):
    """邮箱 IMAP 数据源配置。"""

    enabled: bool = Field(default=True, description="是否启用邮箱 IMAP 监听")
    mailbox: str = Field(default="INBOX", description="监听的邮箱文件夹，默认收件箱")
    mark_as_read: bool = Field(default=False, description="解析后是否将邮件标记为已读")
    lookback_days: int = Field(default=1, ge=1, le=30, description="仅扫描最近 N 天内的未读邮件")
    sender_whitelist: list[str] = Field(default_factory=list, description="允许解析的发件人域名/地址白名单")


class SourcesConfig(BaseModel):
    """所有数据源配置集合。"""

    freelancer: FreelancerSourceConfig = Field(default_factory=FreelancerSourceConfig)
    email_imap: EmailImapSourceConfig = Field(default_factory=EmailImapSourceConfig)


class FilterConfig(BaseModel):
    """L1 本地硬规则过滤配置。"""

    include_keywords: list[str] = Field(default_factory=list, description="白名单关键词（至少命中一个）")
    exclude_keywords: list[str] = Field(default_factory=list, description="黑名单排除词（命中即淘汰）")
    min_fixed_budget: Optional[float] = Field(default=50, description="固定价最低预算门槛（USD）")
    min_hourly_budget: Optional[float] = Field(default=20, description="时薪最低预算门槛（USD/hr）")
    max_bid_count: Optional[int] = Field(default=15, description="最大允许已投标人数")
    require_payment_verified: bool = Field(default=False, description="是否强制要求雇主已验证付款")


class AIConfig(BaseModel):
    """L2 大模型分析与提案生成配置。"""

    enabled: bool = Field(default=True, description="是否启用 AI 精筛与提案草稿生成")
    min_push_score: int = Field(default=75, ge=0, le=100, description="触发手机推送的最低匹配分")
    max_proposal_chars: int = Field(default=900, ge=200, le=2000, description="英文提案最大字符数")
    temperature: float = Field(default=0.3, ge=0.0, le=1.5, description="大模型采样温度")
    profile_path: str = Field(default="config/profile.md", description="个人能力画像文件路径")


class NotifiersConfig(BaseModel):
    """推送渠道开关与免打扰配置。"""

    wecom_enabled: bool = Field(default=True, description="是否启用企业微信群机器人推送")
    dingtalk_enabled: bool = Field(default=False, description="是否启用钉钉群机器人推送")
    feishu_enabled: bool = Field(default=False, description="是否启用飞书群机器人推送")
    telegram_enabled: bool = Field(default=False, description="是否启用 Telegram Bot 推送")
    quiet_hours: str = Field(default="", description="夜间免打扰时段，格式 HH:MM-HH:MM，如 02:00-07:30")


class StorageConfig(BaseModel):
    """本地数据库与日志存储路径配置。"""

    db_path: str = Field(default="data/bidscout.db", description="SQLite 数据库文件路径")
    log_dir: str = Field(default="data/logs", description="日志文件目录")


class DailySummaryConfig(BaseModel):
    """每日定时采集总结配置（默认每天上午 07:00 UTC+8 总结昨日采集情况）。"""

    enabled: bool = Field(default=True, description="是否启用每日昨日采集总结定时推送")
    time: str = Field(
        default="07:00",
        description="每日推送时间（东八区 24 小时制，格式 HH:MM，如 07:00）",
    )
    top_jobs: int = Field(default=5, ge=1, le=20, description="日报中重点展示的高分项目条数")
    top_skills: int = Field(default=10, ge=1, le=30, description="日报中展示的高频技能条数")


class SecretsConfig(BaseModel):
    """从 .env 环境变量中读取的敏感密钥配置。"""

    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"

    freelancer_oauth_token: str = ""

    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_password: str = ""

    wecom_webhook_url: str = ""
    dingtalk_webhook_url: str = ""
    dingtalk_secret: str = ""
    feishu_webhook_url: str = ""
    feishu_secret: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


class AppConfig(BaseModel):
    """应用程序全局总配置。"""

    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    sources: SourcesConfig = Field(default_factory=SourcesConfig)
    filters: FilterConfig = Field(default_factory=FilterConfig)
    ai: AIConfig = Field(default_factory=AIConfig)
    notifiers: NotifiersConfig = Field(default_factory=NotifiersConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    daily_summary: DailySummaryConfig = Field(default_factory=DailySummaryConfig)
    secrets: SecretsConfig = Field(default_factory=SecretsConfig)


def load_config(
    config_path: str = "config/config.yaml",
    env_path: str = ".env",
) -> AppConfig:
    """
    加载环境变量与 YAML 业务配置，组装为 AppConfig 对象。

    参数：
        config_path: YAML 配置文件路径，若不存在则尝试回退读取 config/config.example.yaml
        env_path: 环境变量 .env 文件路径

    返回：
        校验通过的 AppConfig 实例
    """
    # 1. 加载 .env 文件（若存在则写入进程环境变量，不覆盖外部已注入的环境变量）
    if Path(env_path).exists():
        load_dotenv(dotenv_path=env_path, override=False)

    # 2. 读取 YAML 业务配置
    yaml_file = Path(config_path)
    if not yaml_file.exists():
        fallback = Path("config/config.example.yaml")
        if fallback.exists():
            yaml_file = fallback
        else:
            raise FileNotFoundError(f"未找到配置文件：{config_path}（且不存在示例配置 {fallback}）")

    with yaml_file.open("r", encoding="utf-8") as f:
        raw_data = yaml.safe_load(f) or {}

    # 3. 组装敏感环境变量配置
    imap_port_raw = os.getenv("IMAP_PORT", "993").strip()
    secrets = SecretsConfig(
        llm_api_key=os.getenv("LLM_API_KEY", "").strip(),
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1").strip(),
        llm_model=os.getenv("LLM_MODEL", "deepseek-chat").strip(),
        freelancer_oauth_token=os.getenv("FREELANCER_OAUTH_TOKEN", "").strip(),
        imap_host=os.getenv("IMAP_HOST", "").strip(),
        imap_port=int(imap_port_raw) if imap_port_raw.isdigit() else 993,
        imap_user=os.getenv("IMAP_USER", "").strip(),
        imap_password=os.getenv("IMAP_PASSWORD", "").strip(),
        wecom_webhook_url=os.getenv("WECOM_WEBHOOK_URL", "").strip(),
        dingtalk_webhook_url=os.getenv("DINGTALK_WEBHOOK_URL", "").strip(),
        dingtalk_secret=os.getenv("DINGTALK_SECRET", "").strip(),
        feishu_webhook_url=os.getenv("FEISHU_WEBHOOK_URL", "").strip(),
        feishu_secret=os.getenv("FEISHU_SECRET", "").strip(),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
    )

    raw_data["secrets"] = secrets.model_dump()
    return AppConfig.model_validate(raw_data)
