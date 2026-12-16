# BidScout（轻量接单雷达）技术实现文档

## 1. 总体架构设计

系统采用**单进程轻量模块化架构**（Python 3.11+），以“**采集器（Sources）→ 管道引擎（Pipeline：去重 / L1 规则过滤 / L2 AI 分析）→ 分发器（Notifiers）**”为核心数据流，配合 SQLite 持久化状态与 APScheduler 定时调度，兼顾开发效率、可维护性与极低运行成本。

```mermaid
flowchart TD
    subgraph Scheduler["定时调度器 (APScheduler)"]
        T1["Freelancer API 轮询 (每 2 分钟)"]
        T2["邮箱 IMAP 轮询 (每 1 分钟)"]
        T3["RSS 订阅轮询 (P1, 每 5 分钟)"]
    end

    subgraph Sources["数据源适配层 (BaseSource)"]
        S1["FreelancerSource<br/>(官方 REST API)"]
        S2["EmailImapSource<br/>(Upwork/多平台新单邮件解析)"]
        S3["RssSource (P1)"]
    end

    subgraph Pipeline["核心处理管道 (RadarPipeline)"]
        P1["1. 标准化为统一 JobItem"]
        P2["2. SQLite 全局去重"]
        P3["3. L1 本地硬规则过滤"]
        P4["4. L2 大模型语义评分 + 提案生成"]
        P1 --> P2 --> P3 --> P4
    end

    subgraph Storage["持久化层"]
        DB[("SQLite<br/>bidscout.db")]
        Profile["个人简历画像<br/>profile.md"]
    end

    subgraph Notifiers["多渠道推送层 (BaseNotifier)"]
        N1["WeComNotifier (企业微信)"]
        N2["DingTalkNotifier (钉钉)"]
        N3["TelegramNotifier (Telegram)"]
    end

    T1 --> S1
    T2 --> S2
    T3 --> S3
    S1 --> P1
    S2 --> P1
    S3 --> P1
    P2 <--> DB
    P4 <--> Profile
    P4 --> DB
    P4 -->|"score >= 阈值"| N1
    P4 -->|"score >= 阈值"| N2
    P4 -->|"score >= 阈值"| N3
```

---

## 2. 技术选型

| 层次 | 技术/依赖 | 选型理由 |
| :--- | :--- | :--- |
| **运行环境** | Python 3.11+ | 开发快、生态完善、内存占用低（< 80MB），跨平台支持 Windows/Linux |
| **HTTP 客户端** | `httpx` | 现代 HTTP 库，支持超时控制、重试与代理配置 |
| **数据模型与配置校验** | `pydantic` v2 + `PyYAML` + `python-dotenv` | 强类型校验配置与 AI JSON 返回，避免脏数据引发运行时错误 |
| **大模型接入** | `openai` 官方 SDK | 统一兼容 DeepSeek、OpenAI、Gemini（OpenAI 兼容端点）、通义千问等主流模型，切换零代码改动 |
| **邮件解析** | Python 内置 `imaplib` / `email` + `beautifulsoup4` | 零外部重依赖，支持解析 Upwork 等平台的 HTML 新单提醒邮件 |
| **数据库** | Python 内置 `sqlite3` | 零部署、单文件持久化，完全满足个人日均几百至几千条数据吞吐 |
| **定时调度** | `APScheduler` | 轻量进程内调度，支持不同数据源独立配置轮询间隔与防重入（`max_instances=1`） |
| **日志框架** | `loguru` | 开箱即用的结构化日志与自动按天/按大小轮转 |
| **容器化部署** | Docker + Docker Compose | 本地开发与云服务器 7×24 运行环境完全一致 |

---

## 3. 项目目录结构规划

```text
bid-scout/
├── docs/
│   ├── PRD.md                    # 需求文档
│   └── TECHNICAL_DESIGN.md       # 技术实现文档
├── config/
│   ├── config.example.yaml       # 业务规则与渠道配置示例（提交 Git）
│   ├── config.yaml               # 实际运行配置（.gitignore 忽略）
│   ├── profile.example.md        # 个人接单能力画像示例模板（提交 Git）
│   └── profile.md                # 真实个人简历与接单能力画像（.gitignore 忽略）
├── src/
│   ├── __init__.py
│   ├── main.py                   # 程序入口与定时调度启动
│   ├── config.py                 # Pydantic 配置加载与校验
│   ├── models.py                 # 统一领域模型（JobItem, AIAnalysisResult 等）
│   ├── storage.py                # SQLite 数据库初始化、去重与记录读写
│   ├── pipeline.py               # 核心处理管道（去重 -> L1 -> L2 -> 推送）
│   ├── sources/
│   │   ├── base.py               # BaseSource 抽象基类
│   │   ├── freelancer_api.py     # Freelancer.com 官方 REST API 采集器
│   │   ├── email_imap.py         # IMAP 邮箱监听与多平台邮件解析器
│   │   └── email_parsers/        # 各平台邮件解析插件（upwork.py / generic.py）
│   ├── filters/
│   │   └── rule_filter.py        # L1 本地硬规则过滤器
│   ├── ai/
│   │   └── analyzer.py           # L2 大模型评分、摘要与提案生成器
│   └── notifiers/
│       ├── base.py               # BaseNotifier 抽象基类
│       ├── wecom.py              # 企业微信群机器人推送
│       ├── dingtalk.py           # 钉钉群机器人推送（支持加签）
│       └── telegram.py           # Telegram Bot 推送
├── data/                         # 运行时生成：bidscout.db 与 logs/（.gitignore 忽略）
├── .env.example                  # 敏感密钥环境变量示例
├── .gitignore
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
└── README.md
```

---

## 4. 核心数据模型与数据库设计

### 4.1 统一业务模型（`src/models.py`）

所有不同来源（API / 邮件 / RSS）的项目在进入管道前，均标准化为统一的 `JobItem` 模型：

```python
class JobItem(BaseModel):
    platform: str                        # 平台标识: "freelancer" | "upwork_email" | "rss"
    external_id: str                     # 平台唯一 ID 或 URL Hash（用于全局去重）
    title: str                           # 项目标题
    description: str                     # 项目完整描述
    url: str                             # 项目直达链接
    budget_type: str = "unknown"         # "fixed" | "hourly" | "unknown"
    budget_min: Optional[float] = None   # 最低预算（美元）
    budget_max: Optional[float] = None   # 最高预算（美元）
    currency: str = "USD"                # 币种
    skills: list[str] = []               # 技能标签列表
    bid_count: Optional[int] = None      # 当前已投标人数
    payment_verified: Optional[bool] = None  # 雇主是否已验证付款方式
    client_country: Optional[str] = None # 雇主国家/地区
    published_at: Optional[datetime] = None  # 发布时间
    raw_payload: Optional[str] = None    # 原始 JSON/邮件文本（便于排查问题）
```

AI 分析输出模型 `AIAnalysisResult`（强制 JSON Schema 输出）：

```python
class AIAnalysisResult(BaseModel):
    match_score: int                     # 匹配度评分 0-100
    is_recommended: bool                 # 是否推荐投标
    matched_skills: list[str]            # 命中的个人核心技能
    summary_zh: str                      # 中文核心需求与痛点摘要
    risk_flags: list[str]                # 风险提示列表（如预算低、需求模糊）
    proposal_en: str                     # 900 字符以内的定制英文提案（禁止含 < > 字符）
    proposal_zh: str                     # 对应中文简要对照
```

### 4.2 SQLite 数据库表结构（`data/bidscout.db`）

设计简洁的单主表 + 索引结构，兼顾去重与历史复盘：

```sql
CREATE TABLE IF NOT EXISTS jobs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    platform          TEXT NOT NULL,                -- 平台来源
    external_id       TEXT NOT NULL,                -- 平台内唯一标识
    title             TEXT NOT NULL,                -- 项目标题
    url               TEXT NOT NULL,                -- 直达链接
    budget_text       TEXT,                         -- 展示用预算字符串
    bid_count         INTEGER,                      -- 捕获时的投标数
    payment_verified  INTEGER,                      -- 1=已验证, 0=未验证, NULL=未知
    skills            TEXT,                         -- 官方技能标签 JSON 数组字符串（支持旧库自动迁移）
    status            TEXT NOT NULL,                -- 状态: filtered_l1 | filtered_ai | notified | notify_failed | ai_failed
    reject_reason     TEXT,                         -- 未推送原因（如命中黑名单/分数不足）
    match_score       INTEGER,                      -- AI 匹配分 (0-100)
    summary_zh        TEXT,                         -- 中文摘要
    risk_flags        TEXT,                         -- JSON 数组字符串
    proposal_en       TEXT,                         -- 生成的英文提案草稿
    proposal_zh       TEXT,                         -- 生成的中文提案对照
    created_at        TEXT NOT NULL,                -- 首次捕获时间 (ISO8601)
    notified_at       TEXT,                         -- 成功推送时间 (ISO8601)
    UNIQUE(platform, external_id)                   -- 联合唯一约束，保证绝不重复处理
);

CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON jobs(created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_status_score ON jobs(status, match_score);
```

---

## 5. 核心模块详细设计

### 5.1 Freelancer 官方 API 采集器（`src/sources/freelancer_api.py`）
- **接口地址**：`GET https://www.freelancer.com/api/projects/0.1/projects/active/`
- **鉴权方式**：请求头携带 `freelancer-oauth-v1: <FREELANCER_OAUTH_TOKEN>`
- **核心查询参数**：
  - `query` 或 `jobs[]`：按配置的技能 ID / 关键词拉取；
  - `full_description=true`、`job_details=true`、`user_details=true`、`user_status=true`：一次性拿到完整描述、技能标签、当前投标数（`bid_stats.bid_count`）及雇主付款验证状态（`payment_verified`）；
  - `sort_field=submitdate`、`limit=30~50`（不传 `reverse_sort`）：按发布时间降序拉取最新项目。
- **限流保护**：默认每 2 分钟轮询一次，对 HTTP 429/5xx 采用指数退避重试，绝不触发 API 封禁。

### 5.2 邮箱 IMAP 监听与解析器（`src/sources/email_imap.py`）
- **工作原理**：
  1. 连接用户配置的 IMAP 邮箱（支持 QQ 邮箱、163 邮箱、Gmail App Password 等）；
  2. 按发件人白名单（如 `donotreply@upwork.com`、`@freelancer.com` 等）搜索 `UNSEEN`（未读）邮件，或结合最近 30 分钟时间戳检索；
  3. 路由至对应平台的解析插件（如 `upwork.py` 解析 Upwork Saved Search 提醒邮件中的多条/单条项目标题、预算、摘要与链接；`generic.py` 作为兜底通用解析器）；
  4. 提取标准化 `JobItem` 列表并进入主管道（可选配置是否将已处理邮件标记为已读，默认不破坏用户收件箱或仅标记已读）。

### 5.3 L1 本地硬规则过滤器（`src/filters/rule_filter.py`）
按以下顺序执行，任一条件不通过即返回 `(False, reason)`：
1. **黑名单排重**：标题或正文命中任意 `exclude_keywords`（不区分大小写）→ 淘汰；
2. **白名单命中**：若配置了 `include_keywords`，则标题/正文/技能标签至少命中一个 → 否则淘汰；
3. **投标数过滤**：若 `bid_count` 存在且 `bid_count > max_bid_count` → 淘汰；
4. **付款验证过滤**：若开启 `require_payment_verified=true` 且明确返回 `payment_verified == False` → 淘汰；
5. **预算过滤**：若明确提供 `budget_max` 且低于对应类型最低预算（`min_fixed_budget` / `min_hourly_budget`）→ 淘汰。

### 5.4 L2 AI 分析与提案生成器（`src/ai/analyzer.py`）
- **模型兼容**：使用 `openai.OpenAI(api_key=..., base_url=...)`，只需改 `.env` 里的 `LLM_BASE_URL` 和 `LLM_MODEL` 即可在 **DeepSeek (`deepseek-chat`)**、**Gemini**、**OpenAI (`gpt-4o-mini`)** 之间无缝切换。
- **Prompt 设计要点**：
  - `System Prompt` 动态读取 `config/profile.md`（个人技术栈、履历与代表项目）+ 严格打分标准 + 提案撰写规范；
  - 启用 `response_format={"type": "json_object"}` 强制返回合法 JSON，并用 Pydantic 校验；
  - **后处理安全清洗**：代码层强制对 `proposal_en` 执行字符检查，自动将 `<` 替换为 `under `、`>` 替换为 `over `，并校验长度控制在 950 字符以内，彻底杜绝 Upwork HTML 校验报错。

### 5.5 多渠道推送器（`src/notifiers/`）
- 所有推送器继承 `BaseNotifier`，统一实现 `send(job: JobItem, analysis: AIAnalysisResult) -> bool`：
  - **企业微信（WeCom）**：调用群机器人 Webhook 发送 Markdown 消息（注意单条长度限制 4096 字节，超长自动安全截断）；
  - **钉钉（DingTalk）**：支持配置 `secret` 自动计算 HMAC-SHA256 签名，发送 Markdown 消息；
  - **飞书（Feishu / Lark）**：支持配置 `secret` 自动计算 HMAC-SHA256 签名，发送交互式卡片（`interactive`）消息，内置一键直达项目按钮；
  - **Telegram Bot**：调用 `sendMessage` 接口，支持 `parse_mode=HTML`（做好文本转义）及 `InlineKeyboardMarkup` 一键直达按钮。
- **静默免打扰支持**：若当前时间处于配置的 `quiet_hours`（例如 `02:00-07:30`），跳过即时弹窗并记录状态，避免深夜打扰（或按配置全天推送）。

---

## 6. 配置文件规划

### 6.1 环境变量（`.env` — 仅放敏感信息）
```ini
# 大模型 API（兼容 DeepSeek / OpenAI / Gemini）
LLM_API_KEY=your_api_key
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat

# Freelancer 官方 API
FREELANCER_OAUTH_TOKEN=your_freelancer_token

# 邮箱 IMAP（用于接收 Upwork 等平台即时邮件）
IMAP_HOST=imap.163.com
IMAP_PORT=993
IMAP_USER=your_email@163.com
IMAP_PASSWORD=your_imap_auth_code

# 推送渠道（按需填写）
WECOM_WEBHOOK_URL=
DINGTALK_WEBHOOK_URL=
DINGTALK_SECRET=
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
```

### 6.2 业务配置（`config/config.yaml` — 灵活调优规则）
```yaml
scheduler:
  freelancer_interval_minutes: 2
  email_interval_minutes: 1

sources:
  freelancer:
    enabled: true
    queries:
      - "MySQL optimization"
      - "Elasticsearch"
      - "Spring Boot"
      - "Python ETL"
      - "Apache Superset"
      - "RAG chatbot"
  email_imap:
    enabled: true
    sender_whitelist:
      - "upwork.com"
      - "freelancer.com"

filters:
  include_keywords:
    - "java"
    - "spring"
    - "python"
    - "mysql"
    - "postgresql"
    - "sql"
    - "elasticsearch"
    - "redis"
    - "react"
    - "vue"
    - "node"
    - "superset"
    - "clickhouse"
    - "etl"
    - "api"
    - "rag"
    - "llm"
    - "openai"
    - "aws"
    - "spark"
    - "flink"
  exclude_keywords:
    - "logo design"
    - "video editing"
    - "graphic design"
    - "wordpress theme"
    - "unpaid"
  min_fixed_budget: 50
  min_hourly_budget: 20
  max_bid_count: 15
  require_payment_verified: true

ai:
  min_push_score: 75
  max_proposal_chars: 900
  profile_path: "config/profile.md"

notifiers:
  wecom_enabled: true
  dingtalk_enabled: false
  telegram_enabled: false
  quiet_hours: ""   # 例如 "02:00-07:30"，留空表示全天推送
```

---

## 7. 容错、安全与运维设计

1. **故障隔离**：
   - 单个数据源异常仅记录 `ERROR` 日志，不影响其他数据源定时任务；
   - AI 调用失败时，将该条记录标记为 `ai_failed`（支持下次重试或降级直接推送原文）；
   - 推送失败时，标记为 `notify_failed` 并记录错误原因，不阻塞后续项目处理。
2. **首次启动防刷屏（Cold Start Guard）**：
   - 提供 `--dry-run` 或首次初始化机制：首次启动可将当前存量历史项目标记为已入库不推送，避免一开机手机瞬间收到 20 条旧单轰炸。
3. **部署方式**：
   - **本地调试**：`pip install -r requirements.txt` → 填写 `.env` 与 `config.yaml` → `python -m src.main`；
   - **云服务器 7×24 运行**：`docker compose up -d`，挂载 `./config` 和 `./data` 目录，重启容器不丢数据库与配置。
