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
    eleduck_interval_minutes: int = Field(default=5, ge=1, description="电鸭社区 API 轮询间隔（分钟）")
    v2ex_interval_minutes: int = Field(default=5, ge=1, description="V2EX API 轮询间隔（分钟）")
    hn_interval_minutes: int = Field(default=60, ge=5, description="Hacker News 月度自由职业帖轮询间隔（分钟）")
    reddit_interval_minutes: int = Field(default=10, ge=2, description="Reddit 需求板块轮询间隔（分钟）")
    github_issues_interval_minutes: int = Field(
        default=30,
        ge=5,
        description="GitHub Issues 定制需求雷达轮询间隔（分钟）",
    )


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


class EleduckSourceConfig(BaseModel):
    """电鸭社区（eleduck.com）公开 JSON API 数据源配置。"""

    enabled: bool = Field(default=False, description="是否启用电鸭社区公开 API 采集")
    category: int = Field(default=5, ge=1, description="板块分类 ID（5 为招聘与外包）")
    pages: int = Field(default=1, ge=1, le=5, description="每轮拉取页数（每页约 25 条）")
    fetch_detail: bool = Field(default=True, description="是否拉取帖子详情获取完整需求正文")
    only_open: bool = Field(default=True, description="是否自动跳过已关闭/已删除帖子")
    include_tags: list[str] = Field(
        default_factory=list,
        description="可选标签过滤（如 ['兼职远程', '外包', '开发']，留空不过滤）",
    )


class V2exSourceConfig(BaseModel):
    """V2EX（v2ex.com）公开 JSON API 数据源配置。"""

    enabled: bool = Field(default=False, description="是否启用 V2EX 公开 JSON API 采集")
    nodes: list[str] = Field(
        default_factory=lambda: ["remote", "jobs"],
        description="监控的 V2EX 节点名称列表（如 remote 远程工作 / jobs 酷工作）",
    )
    only_remote_or_freelance: bool = Field(
        default=False,
        description="是否仅保留包含远程/外包/兼职/接单等关键词的帖子（过滤纯坐班全职）",
    )


class HackerNewsSourceConfig(BaseModel):
    """Hacker News（Algolia 官方公开 API）月度自由职业帖数据源配置。"""

    enabled: bool = Field(default=False, description="是否启用 Hacker News 自由职业需求采集")
    limit_per_story: int = Field(default=40, ge=5, le=100, description="每次拉取最新一级评论条数上限")
    only_seeking_freelancer: bool = Field(
        default=True,
        description="是否仅保留 SEEKING FREELANCER 发单评论，自动剔除 SEEKING WORK 同行求职帖",
    )


class RedditSourceConfig(BaseModel):
    """Reddit（官方 Atom RSS）明牌发单区与隐性痛点区需求信号源配置。"""

    enabled: bool = Field(default=False, description="是否启用 Reddit 需求信号采集")
    hiring_subreddits: list[str] = Field(
        default_factory=lambda: ["forhire", "hiring", "freelance_forhire"],
        description="明牌发单板块（自动仅保留 [Hiring]，剔除 [For Hire]）",
    )
    pain_subreddits: list[str] = Field(
        default_factory=lambda: ["shopify", "automation", "SaaS", "smallbusiness"],
        description="隐性痛点求助板块（按 pain_keywords 初筛后交由 AI 判定付费意图）",
    )
    pain_keywords: list[str] = Field(
        default_factory=lambda: [
            "looking for",
            "hire",
            "need help",
            "automate",
            "automation",
            "sync",
            "slow",
            "consultant",
            "budget",
            "quote",
            "developer",
            "api",
        ],
        description="隐性痛点板块的求助/外包意图初筛关键词",
    )


class GitHubIssuesSourceConfig(BaseModel):
    """GitHub Issues 开源生态定制需求 + 全网悬赏 Bounty 双模式雷达配置。"""

    enabled: bool = Field(default=False, description="是否启用 GitHub Issues 采集")
    enable_global_bounty: bool = Field(
        default=True,
        description="是否启用全网悬赏 Bounty 模式（自动搜索无人认领悬赏 Issue 并提取金额）",
    )
    bounty_labels: list[str] = Field(
        default_factory=lambda: ["bounty"],
        description="全网悬赏搜索的 Issue 标签列表（如 bounty、💎 Bounty）",
    )
    bounty_tech_keywords: list[str] = Field(
        default_factory=lambda: [
            "python",
            "typescript",
            "javascript",
            "react",
            "next.js",
            "node",
            "java",
            "go",
            "rust",
            "sql",
            "api",
            "cli",
            "sdk",
            "ai",
            "llm",
        ],
        description="全网悬赏模式的技术栈本地初筛词（过滤非软件开发类悬赏噪音）",
    )
    only_unassigned: bool = Field(
        default=True,
        description="是否仅拉取无人认领（no:assignee）的 Issue",
    )
    max_comments: int = Field(
        default=12,
        ge=0,
        le=200,
        description="最大允许评论数（超过视为高竞争扎堆帖，0 表示不限）",
    )
    repos: list[str] = Field(
        default_factory=lambda: ["langgenius/dify", "apache/superset"],
        description="指定监控的开源项目仓库列表（owner/repo 格式，用于捕捉二开/私有化咨询）",
    )
    keywords: list[str] = Field(
        default_factory=lambda: [
            "二开",
            "私有化",
            "定制",
            "商业",
            "consultant",
            "paid support",
            "hire",
            "freelancer",
            "enterprise",
        ],
        description="指定仓库模式用于过滤普通 Bug 报告、保留二开/部署/咨询意向的关键词",
    )
    lookback_days: int = Field(default=7, ge=1, le=30, description="仅扫描最近 N 天内新创建的 Open Issues")
    limit_per_repo: int = Field(default=20, ge=5, le=50, description="单次查询返回最新 Issue 上限")


class SourcesConfig(BaseModel):
    """所有数据源配置集合。"""

    freelancer: FreelancerSourceConfig = Field(default_factory=FreelancerSourceConfig)
    email_imap: EmailImapSourceConfig = Field(default_factory=EmailImapSourceConfig)
    eleduck: EleduckSourceConfig = Field(default_factory=EleduckSourceConfig)
    v2ex: V2exSourceConfig = Field(default_factory=V2exSourceConfig)
    hackernews: HackerNewsSourceConfig = Field(default_factory=HackerNewsSourceConfig)
    reddit: RedditSourceConfig = Field(default_factory=RedditSourceConfig)
    github_issues: GitHubIssuesSourceConfig = Field(default_factory=GitHubIssuesSourceConfig)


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
    max_proposal_chars: int = Field(
        default=1200,
        ge=200,
        le=5000,
        description="英文提案建议最大字符数（作为 Prompt 长度引导，后处理不做省略号硬截断）",
    )
    proposal_translation_language: str = Field(
        default="中文",
        description="提案译文的目标语言（如 '中文'、'繁體中文'、'日本語'、'한국어'；留空表示不输出译文）",
    )
    proposal_skill: str = Field(
        default="bid-proposal",
        description=(
            "全局默认竞标提案 Skill 名称或 SKILL.md 文件路径"
            "（内置可选: bid-proposal / upwork-proposal-writing-skill / upwork-proposal-generator / upwork-skills）"
        ),
    )
    platform_skills: dict[str, str] = Field(
        default_factory=lambda: {
            "reddit": "community-outreach",
            "hackernews": "community-outreach",
            "github_issues": "community-outreach",
            "xiaohongshu": "community-outreach",
        },
        description=(
            "按平台覆盖使用的专属 Skill 映射（如 {'freelancer': 'bid-proposal', 'upwork': 'upwork-skills', "
            "'reddit': 'community-outreach'}；未配置或留空时回退至全局默认 proposal_skill）"
        ),
    )
    skills_dir: str = Field(
        default=".agents/skills",
        description="本地竞标 Skill 存放根目录（按 <skills_dir>/<proposal_skill>/SKILL.md 查找）",
    )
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
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    github_token: str = ""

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
        reddit_client_id=os.getenv("REDDIT_CLIENT_ID", "").strip(),
        reddit_client_secret=os.getenv("REDDIT_CLIENT_SECRET", "").strip(),
        github_token=os.getenv("GITHUB_TOKEN", "").strip(),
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
