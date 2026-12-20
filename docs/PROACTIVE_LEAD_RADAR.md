# BidScout 进阶演进方案：主动需求探索（全网需求信号雷达）与技术实现

> 目标：在现有外包接单平台（Freelancer / Upwork / 电鸭 / V2EX）的基础上，将 BidScout 延伸为 **「全网需求信号雷达」**——主动发现散落在海外与国内社区中的真实付费开发需求，直接对接业务决策人（Founder / CTO / 电商老板），避开外包平台的低价内卷与高额抽成。

---

## 一、主动拓客渠道矩阵（直连需求方）

### 1. 海外直连渠道（美元结算、客单价高）

| 渠道 | 需求类型 | 精准入口 / 检索方式 | BidScout 接入方式 |
| --- | --- | --- | --- |
| **Reddit（明牌发单区）** | 明牌招人 | `r/forhire`、`r/hiring`、`r/freelance_forhire`（筛选 `[Hiring]`，剔除 `[For Hire]`） | ✅ 官方 API / RSS 自动轮询 |
| **Reddit（隐性痛点区）** | 隐性高价痛点 | `r/shopify`、`r/ecommerce`、`r/smallbusiness`、`r/SaaS`、`r/n8n`、`r/LangChain`、`r/dataengineering` | ✅ 官方 API / RSS 自动轮询 + AI 意图识别 |
| **Hacker News** | 高预算科技初创外援 | 每月 1 号 `Ask HN: Freelancer? Seeking freelancer?` 与 `Who is hiring?`（筛选 `SEEKING FREELANCER`） | ✅ Algolia 官方公开 API 自动轮询 |
| **GitHub 热门开源仓库** | 二开 / 私有化部署 / 付费顾问 | 监控 Dify、Superset、n8n、Medusa 等仓库中含定制/部署求助的 Issues & Discussions | ✅ GitHub 官方 REST API 自动轮询 |
| **X (Twitter)** | 创始人实时找人 | 高级搜索：`"looking for a developer" OR "need a shopify dev" -filter:retweets` | 🔌 Chrome 剪藏助手一键导入 |
| **LinkedIn Posts** | 决策人动态直招 | 搜 `"looking for freelance" + Python/AI/Shopify`（筛选 `Posts` → `Past 24 hours`） | 🔌 Chrome 剪藏助手一键导入 |
| **垂直 SaaS 官方社区** | 已付费工具用户卡点 | Shopify Community、n8n / Make / Airtable / Supabase 官方论坛与 Discord | 🔌 Chrome 剪藏助手 / 人工直连 |

### 2. 国内直连渠道（沟通快、易转化长期顾问）

| 渠道 | 玩法策略 | BidScout 接入方式 |
| --- | --- | --- |
| **小红书** | 主动搜「找人开发 / 自动化脚本 / Shopify 二开 / AI 客服」笔记与评论区；同时发布实战作品拆解笔记吸引老板私信 | 🔌 Chrome 剪藏助手 + 个人作品引流 |
| **需求方行业社群** | 进入跨境电商、独立站、AIGC、出海 SaaS 等**老板/运营群**（而非程序员接单群），通过专业答疑自然转化 | 人工直连 + Web 工作台录入跟进 |
| **Boss 直聘（错位切入）** | 筛选「兼职 / 远程 / 顾问」，或向长期招不到全栈/AI 的小微初创提出「先按项目制/兼职跑通 MVP」 | 🔌 Chrome 剪藏助手一键导入 |

---

## 二、系统架构升级设计

复用 BidScout 现有的 `BaseSource → RuleFilter → AIJobAnalyzer → Notifiers → SQLite + Web CRM` 主干，仅做轻量扩展即可同时兼容 **「明牌外包单」** 与 **「主动拓客信号」**：

```mermaid
flowchart LR
    subgraph Sources["新增主动信号数据源 (BaseSource)"]
        R["RedditSource<br/>(r/forhire, r/shopify, r/n8n...)"]
        H["HackerNewsSource<br/>(Algolia HN API 月度外包帖)"]
        G["GitHubIssuesSource<br/>(热门开源项目二开/部署求助)"]
    end

    subgraph L1["L1 轻量意图初筛 (零成本)"]
        F1["剔除求职帖 ([For Hire] / SEEKING WORK)"]
        F2["命中技术栈词 OR 痛点求助词"]
    end

    subgraph L2["L2 AI 付费意图判定与破冰文案"]
        A1["意图分级: explicit_hiring / implicit_pain / noise"]
        A2["自动路由 Skill:<br/>明牌单 → 竞标 Skill<br/>痛点帖 → 社区破冰 Skill (先给价值再破冰)"]
    end

    subgraph Out["推送与 Web CRM 闭环"]
        N["飞书 / 企微 / Telegram 即时提醒"]
        W["Web 工作台 (筛选『主动拓客信号』)<br/>一键复制公开答疑/私信文案 + 转化追踪"]
    end

    R & H & G --> F1 --> F2 --> A1 --> A2 --> N & W
```

---

## 三、核心数据源技术实现方案

### 3.1 数据源 1：Reddit 需求雷达（`src/sources/reddit_source.py`）

- **接口方案**：
  - **生产推荐**：申请免费的 Reddit Script App（OAuth2 Client Credentials），调用 `https://oauth.reddit.com/r/{subreddit}/new?limit=25`（60–100 req/min，稳定不易 429）。
  - **免密钥轻量方案**：直接拉取各板块官方 Atom RSS `https://www.reddit.com/r/{subreddit}/new/.rss`（带规范 `User-Agent: BidScout/1.0`）。
- **核心过滤逻辑**：
  1. **明牌发单板块**（`forhire`、`hiring`、`freelance_forhire`）：仅保留标题包含 `[hiring]` 且不包含 `[for hire]` 的帖子；
  2. **隐性痛点板块**（`shopify`、`n8n`、`SaaS`、`smallbusiness`、`dataengineering`）：标题或正文至少命中 1 个痛点/求助信号词（如 `looking for`、`hire`、`need help`、`automate`、`slow`、`sync`、`api`、`budget`、`quote`、`consultant`）。
- **标准化 `JobItem` 映射**：
  - `platform = "reddit"`
  - `external_id = post["id"]`（如 `t3_1abc23`）
  - `url = f"https://www.reddit.com{post['permalink']}"`
  - `skills = [f"r/{subreddit}"]`
  - `bid_count = post["num_comments"]`
  - `published_at = datetime.fromtimestamp(post["created_utc"], tz=timezone.utc)`

### 3.2 数据源 2：Hacker News 自由职业雷达（`src/sources/hn_source.py`）

- **接口方案**：使用 HN 官方公开 **Algolia Search API**（完全免费、免 API Key、无反爬）：
  1. 查找最新一期 `Ask HN: Freelancer? Seeking freelancer?` 主帖 ID：
     `GET https://hn.algolia.com/api/v1/search_by_date?query=Seeking+freelancer&tags=ask_hn&hitsPerPage=3`
  2. 拉取该主帖下最新的一级评论（即每条发单/招聘需求）：
     `GET https://hn.algolia.com/api/v1/search_by_date?tags=comment,story_{story_id}&hitsPerPage=50`
- **核心过滤逻辑**：
  - 仅保留顶级评论（`parent_id == story_id`）；
  - 正文包含 `SEEKING FREELANCER`（忽略大小写），自动剔除 `SEEKING WORK`（同行自荐帖）。
- **标准化 `JobItem` 映射**：
  - `platform = "hackernews"`
  - `external_id = str(hit["objectID"])`
  - `title = 评论首行摘要（如 "SEEKING FREELANCER | Remote | Python/AI"）`
  - `url = f"https://news.ycombinator.com/item?id={hit['objectID']}"`
  - `published_at = datetime.fromtimestamp(hit["created_at_i"], tz=timezone.utc)`

### 3.3 数据源 3：GitHub 开源项目二开/部署求助雷达（`src/sources/github_issues.py`）

- **接口方案**：GitHub 官方 REST Search API（在 `.env` 配置个人 `GITHUB_TOKEN` 即可享 30 req/min）：
  - `GET https://api.github.com/search/issues?q=repo:langgenius/dify+is:issue+is:open+(custom+OR+deploy+OR+consultant+OR+二开+OR+私有化)&sort=created&order=desc`
- **核心过滤逻辑**：
  - 仅拉取 `state == "open"` 且最近 3 天内新创建的 Issue，通过 L2 AI 判断是「普通 Bug 反馈」还是「有付费外包/技术支持意向的企业需求」。

---

## 四、L2 AI 意图分级与「社区破冰 Skill」改造

在社区里直接发外包平台风格的投标信（Cover Letter）极易被当成广告忽略甚至删帖，因此必须在 L2 层做 **策略分流**：

### 1. AI 输出新增「付费意图判定」
在 `AIAnalysisResult` 中扩展两个轻量字段（向后兼容旧记录）：
- `signal_type: Literal["job_board", "explicit_hiring", "implicit_pain", "noise"]`
  - `noise`（纯技术讨论、无预算学生作业、同行广告）直接低分过滤，不打扰推送；
  - `explicit_hiring`（明牌找人）与 `implicit_pain`（隐性高价值痛点）高分推送。
- `outreach_strategy: str`（建议对接方式，例如：「先在评论区给出 2 步排查思路建立信任，再私信附带类似案例」）。

### 2. 新增专用 Skill：`.agents/skills/community-outreach/SKILL.md`
针对 `reddit` / `hackernews` / `github_issues` 的隐性痛点帖，采用 **Value-First（先给价值再破冰）三步法**：
1. **共情 + 免费诊断（前 2 句）**：直接指出对方问题的真实技术根因或 1 个立即可试的解决方向（绝不先自我介绍）；
2. **极简可信度背书（1 句）**：轻描淡写提 1 个来自 `config/profile.md` 的同类实战结果（绝不堆简历）；
3. **零压力轻收尾（1 句）**：例如 *"Happy to take a quick look at your schema/workflow if you want a second pair of eyes — no strings attached."*（不强推会议、不带推销腔、零感叹号）。

---

## 五、配置、存储与 Web 端最小增量改动

### 1. `config/config.yaml` 新增配置段
```yaml
scheduler:
  reddit_interval_minutes: 10
  hn_interval_minutes: 60
  github_issues_interval_minutes: 30

sources:
  reddit:
    enabled: false
    hiring_subreddits: ["forhire", "hiring", "freelance_forhire"]
    pain_subreddits: ["shopify", "n8n", "SaaS", "smallbusiness"]
    pain_keywords: ["looking for", "hire", "automate", "sync", "slow", "consultant", "budget"]
  hackernews:
    enabled: false
    only_seeking_freelancer: true
  github_issues:
    enabled: false
    repos: ["langgenius/dify", "apache/superset"]
    keywords: ["二开", "私有化", "定制", "consultant", "paid support"]
```

### 2. SQLite 与 Web 工作台增量
- **数据库**：`jobs` 表自动平滑新增 `signal_type TEXT DEFAULT 'job_board'`，无需改现有去重与统计逻辑；
- **Web 接单工作台**：
  - 顶部视角 Tab 新增 **`💡 主动拓客信号`**（独立于传统外包单）；
  - 平台筛选下拉新增 `Reddit`、`Hacker News`、`GitHub Issues`；
  - 详情抽屉对主动信号自动展示「建议对接策略 + 破冰文案（含译文）」，沿用现有「投标跟进看板」追踪 `已私信 → 对方回复 → 沟通需求 → 成交`。

---

## 六、分期实施路线图与合规红线

### 分期落地顺序（按投入产出比排序）
1. **第一期（最快见效，半天可落地）**：接入 **Hacker News（Algolia API）** + **Reddit（官方 RSS / OAuth2 API）** + 新增 `community-outreach` 破冰 Skill；
2. **第二期**：接入 **GitHub Issues 定制需求雷达** + Web 端新增 `💡 主动拓客信号` 独立视角与配置卡片；
3. **第三期**：沉淀个人「私信回复率最高」的破冰范例库（`winning-outreach.md`），持续反哺 AI 提升转化率。

### 合规与风控红线
- **严禁自动群发私信 / 自动发帖**：BidScout 仅负责「发现高价值信号 + 辅助起草高质量回复/私信」，最终发送必须由你人工审阅后在原平台发出，既保账号安全，也能保证极高的真人回复率；
- **严格遵守各平台 API 频率限制**：仅调用公开 API / RSS，设置合理的轮询间隔（Reddit ≥ 10 分钟、HN ≥ 60 分钟、GitHub ≥ 30 分钟），不做任何绕过反爬或登录态爬取操作。

