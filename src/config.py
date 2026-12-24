"""
配置加载与校验模块。

负责：
1. 加载 .env 中的敏感密钥环境变量；
2. 加载 config/config.yaml（若不存在则回退提示）中的业务规则配置；
3. 使用 Pydantic 进行强类型校验，确保启动阶段即可发现配置错误。
"""

import os
from pathlib import Path
import threading
from typing import Optional

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field


def atomic_write_text(target_path: Path, content: str, encoding: str = "utf-8") -> None:
    """
    原子写入文本文件（先写同目录临时文件再 os.replace），
    避免 Web 容器写配置到一半时被后台热重载线程读到残缺内容。
    """
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = f".{target_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    tmp_path = target_path.parent / tmp_name
    try:
        tmp_path.write_text(content, encoding=encoding)
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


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
    """Reddit 三模式需求信号源配置（明牌发单区 + 垂类痛点区 + 全站求工具/微SaaS挖掘）。"""

    enabled: bool = Field(default=False, description="是否启用 Reddit 需求信号采集")
    hiring_subreddits: list[str] = Field(
        default_factory=lambda: ["forhire", "hiring", "freelance_forhire"],
        description="明牌发单板块（自动仅保留 [Hiring]，剔除 [For Hire]）",
    )
    pain_subreddits: list[str] = Field(
        default_factory=lambda: [
            "SomebodyMakeThis",
            "shopify",
            "automation",
            "n8n",
            "SaaS",
            "smallbusiness",
            "Entrepreneur",
            "TattooArtists",
        ],
        description="隐性痛点与垂直职业求助板块（按 pain_keywords 初筛后交由 AI 判定付费/微SaaS价值）",
    )
    pain_keywords: list[str] = Field(
        default_factory=lambda: [
            "looking for",
            "willing to pay",
            "would pay",
            "hire",
            "need help",
            "is there a website",
            "is there an app",
            "is there a tool",
            "recommend a website",
            "recommend a tool",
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
        description="隐性痛点板块的求助/外包/求工具意图初筛关键词",
    )
    enable_global_search: bool = Field(
        default=True,
        description="是否开启「求工具/求网站/找软件」微SaaS与定制建单挖掘模式（默认走国内直连的 Arctic Shift 垂直行业池）",
    )
    tool_request_subreddits: list[str] = Field(
        default_factory=lambda: [
            # 需求许愿池与软件工具讨论区
            "SomebodyMakeThis",
            "AppIdeas",
            "software",
            "selfhosted",
            # 创作者 / 视觉 / 作品集强需求行业
            "TattooArtists",
            "photography",
            "WeddingPhotography",
            "ArtBusiness",
            "graphic_design",
            # 本地工作室 / 服务业（预约、客户管理、收款强需求）
            "Barber",
            "Esthetics",
            "personaltraining",
            "CleaningBusiness",
            "landscaping",
            "PropertyManagement",
            # 电商 / 财务 / 表格自动化高付费群体
            "EtsySellers",
            "ecommerce",
            "Bookkeeping",
            "excel",
            "Airtable",
            "Notion",
            "n8n",
        ],
        description="通过 Arctic Shift 国内直连扫描的高付费率垂直行业/创作者板块池",
    )
    enable_reddit_com_global_search: bool = Field(
        default=False,
        description="是否额外调用 www.reddit.com 全站搜索（国内无代理环境会超时，仅建议在海外/代理或已配 OAuth2 时开启）",
    )
    global_search_queries: list[str] = Field(
        default_factory=lambda: [
            "looking for a website",
            "looking for a site",
            "looking for an app",
            "looking for a tool",
            "looking for software",
            "looking for a platform",
            "recommend a website",
            "recommend an app",
            "recommend a tool",
            "is there a website",
            "is there an app",
            "is there a tool",
            "website where i can",
            "app where i can",
            "best website for",
            "best app for",
            "best tool for",
            "willing to pay",
            "would pay for",
            "need someone to build",
        ],
        description="「求工具/求网站/找软件」意图短语库（本地匹配垂类板块新帖，或用于 reddit.com 全站搜索）",
    )
    global_limit_per_query: int = Field(
        default=15,
        ge=5,
        le=50,
        description="全站搜索每条短语单轮拉取的最新帖子上限",
    )
    global_min_text_chars: int = Field(
        default=40,
        ge=0,
        le=1000,
        description="全站搜索帖子的最小文本长度（标题+正文），过滤无上下文的一句话灌水帖",
    )
    global_exclude_subreddits: list[str] = Field(
        default_factory=lambda: [
            "piracy",
            "freemediaheckyeah",
            "torrents",
            "anime",
            "manga",
            "comics",
            "gaming",
            "movies",
            "television",
            "music",
            "books",
            "homeworkhelp",
            "memes",
            "askreddit",
            "tipofmytongue",
            "findareddit",
            "helpmefind",
            "teenagers",
            "nsfw",
            "porn",
        ],
        description="全站搜索噪音板块黑名单（自动剔除娱乐/盗版/作业等无商业价值社区）",
    )
    global_business_keywords: list[str] = Field(
        default_factory=lambda: [
            "upload",
            "portfolio",
            "gallery",
            "booking",
            "appointment",
            "client",
            "clients",
            "customer",
            "customers",
            "manage",
            "management",
            "inventory",
            "invoice",
            "billing",
            "schedule",
            "scheduling",
            "workflow",
            "automate",
            "automation",
            "sync",
            "dashboard",
            "crm",
            "spreadsheet",
            "excel",
            "database",
            "report",
            "reporting",
            "business",
            "studio",
            "shop",
            "store",
            "agency",
            "team",
            "saas",
            "platform",
            "track",
            "tracking",
            "form",
            "portal",
            "catalog",
            "catalogue",
            "quote",
            "budget",
            "pay",
        ],
        description="全站搜索商业/工作流动作词二次初筛（至少命中一个才进入 AI 评估）",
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


# 支持通过 Web 后台在线配置并热重载的群机器人推送凭证字段
NOTIFIER_SECRET_FIELDS: tuple[str, ...] = (
    "wecom_webhook_url",
    "dingtalk_webhook_url",
    "dingtalk_secret",
    "feishu_webhook_url",
    "feishu_secret",
    "telegram_bot_token",
    "telegram_chat_id",
)


def get_notifier_secrets_path(config_path: str = "config/config.yaml") -> Path:
    """获取与 config.yaml 同目录的推送机器人凭证文件路径（不纳入 Git）。"""
    return Path(config_path).parent / "notifiers.secrets.yaml"


def load_notifier_secrets_file(config_path: str = "config/config.yaml") -> dict[str, str]:
    """读取后台保存的推送机器人凭证覆盖文件；不存在或损坏时返回空字典。"""
    secrets_file = get_notifier_secrets_path(config_path)
    if not secrets_file.is_file():
        return {}
    try:
        raw = yaml.safe_load(secrets_file.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            return {}
        return {
            field: str(raw[field]).strip()
            for field in NOTIFIER_SECRET_FIELDS
            if field in raw and raw[field] is not None
        }
    except Exception:
        return {}


def save_notifier_secrets_file(
    config_path: str,
    overrides: dict[str, str],
) -> Path:
    """原子保存后台配置的推送机器人凭证并收紧为仅属主读写（0600）。"""
    secrets_file = get_notifier_secrets_path(config_path)
    clean_payload = {
        field: str(overrides[field]).strip()
        for field in NOTIFIER_SECRET_FIELDS
        if field in overrides and str(overrides[field]).strip()
    }
    atomic_write_text(
        secrets_file,
        yaml.safe_dump(clean_payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    try:
        os.chmod(secrets_file, 0o600)
    except OSError:
        pass
    return secrets_file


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

    # 3. 组装敏感环境变量配置（并叠加 Web 后台保存的 notifiers.secrets.yaml 热配置覆盖）
    imap_port_raw = os.getenv("IMAP_PORT", "993").strip()
    notifier_overrides = load_notifier_secrets_file(config_path)

    def _pick_notifier_secret(field_name: str, env_name: str) -> str:
        # 优先使用后台在线配置的非空凭证，未配置时回退 .env 环境变量
        override_val = notifier_overrides.get(field_name, "").strip()
        if override_val:
            return override_val
        return os.getenv(env_name, "").strip()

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
        wecom_webhook_url=_pick_notifier_secret("wecom_webhook_url", "WECOM_WEBHOOK_URL"),
        dingtalk_webhook_url=_pick_notifier_secret("dingtalk_webhook_url", "DINGTALK_WEBHOOK_URL"),
        dingtalk_secret=_pick_notifier_secret("dingtalk_secret", "DINGTALK_SECRET"),
        feishu_webhook_url=_pick_notifier_secret("feishu_webhook_url", "FEISHU_WEBHOOK_URL"),
        feishu_secret=_pick_notifier_secret("feishu_secret", "FEISHU_SECRET"),
        telegram_bot_token=_pick_notifier_secret("telegram_bot_token", "TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=_pick_notifier_secret("telegram_chat_id", "TELEGRAM_CHAT_ID"),
    )

    raw_data["secrets"] = secrets.model_dump()
    return AppConfig.model_validate(raw_data)
