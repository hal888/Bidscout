# BidScout（轻量接单雷达）运维手册

本文档汇总了 BidScout 日常启动、Web 控制台与前后端构建、多竞标 Skill 运维、技能统计、SQLite 数据查询/导出、Docker 部署与常见故障排查的常用命令（同时覆盖 macOS/Linux 与 Windows PowerShell）。

---

## 1. 环境准备与依赖管理

> **版本要求**：Python **>= 3.11**（见 `pyproject.toml`）；如需本地开发/打包 Web 前端，还需 Node.js **>= 20**。

### 1.1 首次创建虚拟环境并安装后端依赖

**macOS / Linux：**
```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**Windows PowerShell：**
```powershell
python -m venv .venv   
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 1.2 Web 前端依赖安装与生产打包
```bash
# 首次安装前端依赖
npm --prefix web install

# 构建生产静态产物到 web/dist/（FastAPI 会自动托管该目录）
npm --prefix web run build
```

### 1.3 项目目录移动/重命名后重建虚拟环境
如果遇到 `Fatal error in launcher: Unable to create process using ...`，说明 `.venv` 中硬编码了旧目录路径，删除重建即可：
```powershell
deactivate
Remove-Item -Recurse -Force .\.venv
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 1.4 运行全量单元测试（采集管道 + REST API）
```bash
# macOS / Linux
.venv/bin/pytest -v

# Windows PowerShell
.\.venv\Scripts\python.exe -m pytest -v
```

---

## 2. 采集雷达启停与运行模式

### 2.1 冷启动初始化（推荐首次运行）
仅将当前存量项目写入数据库去重，**不消耗 AI Token、不触发推送刷屏**：
```bash
python -m src.main --once --dry-run
```

### 2.2 单次采集与完整处理（适合调试或配合系统定时任务）
```bash
python -m src.main --once
```

### 2.3 常驻定时监控（按 `config/config.yaml` 间隔持续运行）
```bash
python -m src.main
```
> 按 `Ctrl + C` 可触发优雅退出，自动停止调度器并安全关闭 SQLite 连接。

### 2.4 指定自定义配置文件路径
```bash
python -m src.main --config config/config.yaml --env .env --once
```

---

## 3. Web 控制台与多端 REST API 服务

BidScout 采用 **FastAPI 纯 JSON API（`/api/v1/*`）+ React/TypeScript/Tailwind/PWA** 前后端解耦架构，默认单端口同时提供 Web 界面与标准 OpenAPI 接口（未来可直接对接移动端 App / 桌面端）。

### 3.1 启动 Web 控制台（生产单端口模式）
```bash
# 默认监听 http://127.0.0.1:8080（API 文档：http://127.0.0.1:8080/docs）
python -m src.web

# 指定监听地址与端口（如局域网/云服务器访问或避开 8080 端口冲突）
python -m src.web --host 0.0.0.0 --port 8088
```

### 3.2 前后端分离热重载开发模式
需要频繁调试前端页面时，可分别启动后端 API 与 Vite 开发服务器：
```bash
# 终端 1：启动后端 API（:8080）
python -m src.web

# 终端 2：启动 Vite 前端（:5173，自动将 /api 代理至 :8080）
npm --prefix web run dev
```

### 3.3 远程访问鉴权与跨域配置（可选）
- 本地个人使用默认免登录；
- 若需暴露到公网或远程服务器，可在 `.env` 中配置以下环境变量自动启用鉴权与自定义跨域：
  ```dotenv
  # 设置后所有 /api/v1/* 请求必须携带 X-API-Key 或 Authorization: Bearer <key>
  BIDSCOUT_API_KEY=your-strong-random-token

  # 自定义允许跨域访问的客户端来源（逗号分隔，已内置 localhost:5173 与 capacitor://localhost）
  BIDSCOUT_CORS_ORIGINS=https://your-domain.com,capacitor://localhost
  ```

### 3.4 Web 控制台日常核心模块
| 页面 | 日常用途 |
| --- | --- |
| **数据概览** | 支持 `今日 / 昨日 / 近 7 天 / 近 30 天 / 全部历史` 及自定义日期区间（UTC+8）查询，提供环比对照、**每日趋势柱状图（点击柱子直接下钻查看当日项目）**、转化漏斗、Skill A/B 回复率与中标率对比表 |
| **接单工作台** | 按视角/关键词/平台/Skill/日期筛选项目，展示预算、客户国家、**源发布时间与本地采集时间**；点击卡片滑出详情抽屉，一键复制完整英文提案、核对译文、即时切换 Skill 重写对比并更新投标跟进状态 |
| **投标跟进** | 5 列跟进看板（已投递 / 客户已回 / 沟通面试 / 已中标 / 未中标），记录报价与复盘备注 |
| **Skill 实验室** | 一键热切换默认竞标 Skill，支持在线编辑各 `SKILL.md` 及个人能力画像 `config/profile.md` |
| **规则与配置** | 可视化管理 `config/config.yaml`（黑白名单 Tag 编辑器、预算与 AI 阈值、译文目标语言、推送渠道开关 + **一键发送测试推送**） |
| **雷达监控** | 查看数据源/推送状态与数据库统计、一键「立即抓取一轮」（支持 Dry-Run）、预览昨日总结、实时查看运行日志 |

### 3.5 BidScout Chrome 接单剪藏助手（本地与线上部署）

项目内置零构建 Chrome Manifest V3 剪藏插件（位于 `extension/` 目录），适合在浏览器浏览 **Upwork / 猿急送 / Freelancer / 电鸭** 详情页时一键剪藏入库并生成完整英文提案与中文译文。

1. **安装到 Chrome**：打开 `chrome://extensions/` → 开启右上角「开发者模式」→ 点击「加载已解压的扩展程序」→ 选择项目根目录下的 `extension/` 文件夹。
2. **连接本地服务（默认）**：启动 `python -m src.web`（默认 `http://127.0.0.1:8080`），无需额外配置即可直接使用。
3. **连接线上服务器部署步骤**：
   - **服务端开启鉴权**：在服务器 `.env` 中配置强密钥 `BIDSCOUT_API_KEY=<随机长密钥>` 并重启 `python -m src.web --host 0.0.0.0 --port 8080`（后端已默认放行 `chrome-extension://` 跨域）；
   - **配置 HTTPS 反向代理（强烈推荐）**：使用 Nginx + Let's Encrypt 或 Cloudflare Tunnel 将 `https://bidscout.your-domain.com` 反代到本机 `127.0.0.1:8080`，避免密钥与项目内容明文传输；
   - **插件端切换线上地址**：点击 Chrome 右上角插件图标 → 点击弹窗右上角 **⚙️** → 填入线上地址（如 `https://bidscout.your-domain.com`）和同一个 `BIDSCOUT_API_KEY` → 点击「保存设置」即可无缝切换。
   - **权限说明**：`extension/manifest.json` 已预配置 `https://*/*` 与 `http://*/*` 权限；若此前已加载过旧版插件，更新代码后需在 `chrome://extensions/` 点击卡片上的「刷新」图标生效。

---

## 4. 多竞标 Skill 与提案译文运维

### 4.1 切换默认竞标 Skill（支持 A/B 效果对比）
项目内置 4 个海外竞标提案 Skill（位于 `.agents/skills/`），可在 Web「Skill 实验室」一键热切换，或直接修改 `config/config.yaml` 中的 `ai.proposal_skill`：
- `bid-proposal`：默认内置综合五步法
- `upwork-proposal-writing-skill`：`fahadqaseem` 风格（痛点/故障模式开篇 + 内行技术细节 + 低门槛去风险 + 零感叹号）
- `upwork-proposal-generator`：`bilaltahseen` 风格（需求门禁评估 + 量化取证 + Writer/Judge 内部自审闭环）
- `upwork-skills`：`abullaisi` 风格（Top Rated Plus 前两行预览区决胜 + 投标性价比风控）

> 每次生成的英文提案都会在推送消息标题与 SQLite `jobs.proposal_skill` 字段中自动标注所用 Skill，便于在「数据概览」直接对比各 Skill 的回复率与中标率。

### 4.2 提案完整性与多语种译文配置
在 `config/config.yaml` 的 `ai` 节点下配置：
```yaml
ai:
  max_proposal_chars: 1200             # 仅作 Prompt 精炼度引导，后处理绝不做 "..." 硬截断
  proposal_translation_language: "中文" # 支持 "中文" / "繁體中文" / "日本語" / "한국어" 等；留空 "" 关闭翻译
```

---

## 5. Docker 7×24 容器化运维

```bash
# 构建镜像并后台启动（挂载 ./config 与 ./data，重启不丢配置与数据库）
docker compose up -d --build

# 查看实时运行日志（Ctrl+C 退出查看，不影响后台运行）
docker compose logs -f --tail=100

# 修改 config/config.yaml 或 .env 后重启生效
docker compose restart

# 停止并移除容器（本地 ./data/bidscout.db 保留）
docker compose down
```

---

## 6. 全链路测试与推送自检

### 6.1 快捷推送测试（推荐）
- 方式一：打开 Web 控制台 → **规则与配置** → 点击 **「发送测试推送」**；
- 方式二：命令行执行单条模拟项目走完「L1 过滤 → L2 AI 分析 → 真实推送」（使用 `:memory:` 内存库，不污染本地数据）：
```bash
python -c "
from src.ai.analyzer import AIJobAnalyzer
from src.config import load_config
from src.filters.rule_filter import RuleFilter
from src.main import build_notifiers, setup_logging
from src.models import JobItem
from src.pipeline import RadarPipeline
from src.storage import JobStorage

cfg = load_config()
setup_logging(cfg.storage.log_dir)
pipeline = RadarPipeline(
    config=cfg,
    storage=JobStorage(':memory:'),
    rule_filter=RuleFilter(cfg.filters),
    analyzer=AIJobAnalyzer(cfg.ai, cfg.secrets) if cfg.ai.enabled else None,
    notifiers=build_notifiers(cfg),
    dry_run=False,
)
mock_job = JobItem(
    platform='freelancer',
    external_id='test-verify-001',
    title='Optimize slow MySQL queries and build Python ETL pipeline',
    description='Looking for a senior engineer to tune MySQL indexes and automate daily Python ETL reports.',
    url='https://www.freelancer.com/projects/test-verify-001',
    budget_type='fixed',
    budget_min=300,
    budget_max=600,
    skills=['MySQL', 'Python', 'SQL'],
    bid_count=3,
    payment_verified=True,
    client_country='United States',
)
print('测试统计:', pipeline.process_batch([mock_job]))
"
```

### 6.2 释放数据库最近 5 条记录进行真实数据端到端测试
```bash
python -c "import sqlite3; c=sqlite3.connect('data/bidscout.db'); c.execute('DELETE FROM jobs WHERE id IN (SELECT id FROM jobs ORDER BY id DESC LIMIT 5)'); c.commit(); print('已释放 5 条记录')"
python -m src.main --once
```

---

## 7. 官方技能关键字统计与每日采集总结

系统会在每轮新项目入库及执行 `--stats-skills` 时，自动按平台汇总并保存各平台高频技能 **Top 50** 至 SQLite 的 `skill_stats` 表。

```bash
# 按平台分组查看并刷新保存各平台 Top 50 官方技能
python -m src.main --stats-skills

# 仅查看指定平台（如 freelancer / upwork_email）
python -m src.main --stats-skills --platform freelancer --top 30

# 组合按平台 + 处理状态筛选
python -m src.main --stats-skills --platform freelancer --status notified --top 20
```

### 7.1 每日采集总结（默认每天 07:00 UTC+8 自动推送）
```bash
# 仅在终端预览昨日采集总结（不触发推送）
python -m src.main --daily-summary --dry-run

# 立即生成并推送昨日采集总结到已启用的推送渠道
python -m src.main --daily-summary

# 指定统计某一天（东八区日期 YYYY-MM-DD）
python -m src.main --daily-summary --summary-date 2026-12-16 --dry-run
```

---

## 8. SQLite 数据库查询、导出与备份

数据库文件位于 `data/bidscout.db`（启动时自动兼容旧库执行 `ALTER TABLE` 平滑迁移），包含三张核心表：
- `jobs`：项目明细（含 `client_country`、`published_at`、`proposal_skill`、`bid_status`、`bid_amount`、`bid_notes` 等）
- `proposal_variants`：单项目多 Skill 重写提案历史版本
- `skill_stats`：各平台高频官方技能 Top 50 汇总

### 8.1 查看各平台与状态的数量统计
```bash
python -c "import sqlite3; c=sqlite3.connect('data/bidscout.db'); print('总计:', c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]); [print(r) for r in c.execute('SELECT platform, status, COUNT(*) FROM jobs GROUP BY platform, status')]"
```

### 8.2 按竞标 Skill 统计生成量、平均分与回复情况
```bash
python -c "import sqlite3; c=sqlite3.connect('data/bidscout.db'); [print(r) for r in c.execute(\"SELECT COALESCE(proposal_skill,'未标注'), COUNT(*), ROUND(AVG(match_score),1), SUM(CASE WHEN bid_status IN ('replied','interviewing','won') THEN 1 ELSE 0 END) FROM jobs WHERE match_score IS NOT NULL GROUP BY COALESCE(proposal_skill,'未标注')\")]"
```

### 8.3 查看 AI 评分最高的前 10 条项目
```bash
python -c "import sqlite3; c=sqlite3.connect('data/bidscout.db'); [print(f'[{r[0]}分][{r[1]}][{r[2] or \"未知\"}] {r[3]}\n  链接: {r[4]}\n  摘要: {r[5]}\n') for r in c.execute('SELECT match_score, status, client_country, title, url, summary_zh FROM jobs WHERE match_score IS NOT NULL ORDER BY match_score DESC LIMIT 10')]"
```

### 8.4 一键导出 `jobs` 表为 CSV（可用 Excel 直接打开）
```bash
python -c "import csv, sqlite3; c=sqlite3.connect('data/bidscout.db'); cur=c.execute('SELECT id, platform, status, bid_status, match_score, proposal_skill, title, budget_text, bid_count, client_country, skills, summary_zh, reject_reason, url, published_at, created_at FROM jobs ORDER BY id DESC'); f=open('data/jobs_export.csv','w',newline='',encoding='utf-8-sig'); w=csv.writer(f); w.writerow([d[0] for d in cur.description]); w.writerows(cur.fetchall()); f.close(); print('已导出到 data/jobs_export.csv')"
```

### 8.5 数据库备份与清空重置
```bash
# macOS / Linux 备份
cp data/bidscout.db "data/bidscout_backup_$(date +%Y%m%d_%H%M).db"

# 清空重建（谨慎操作：清空后建议先跑一次 --once --dry-run 防止旧单刷屏）
rm -f data/bidscout.db
python -m src.main --once --dry-run
```

---

## 9. 日志查看与常见故障排查

日志文件默认存放在 `data/logs/bidscout_YYYY-MM-DD.log`（按天轮转，自动保留 14 天），也可直接在 Web「雷达监控」页实时查看。

```bash
# macOS / Linux 实时追踪当天日志
tail -f "data/logs/bidscout_$(date +%Y-%m-%d).log"

# Windows PowerShell 实时追踪当天日志
Get-Content data\logs\bidscout_$(Get-Date -Format 'yyyy-MM-dd').log -Wait -Tail 30
```

### 常见报错速查

| 现象 / 报错信息 | 原因 | 解决方法 |
| :--- | :--- | :--- |
| 客户国家与付款验证均为空；日志提示 `users={} 且 owner_id=None` | `.env` 中的 `FREELANCER_OAUTH_TOKEN` 无效或过期，Freelancer 服务端将接口静默降级为匿名请求 | 前往 https://accounts.freelancer.com/settings/develop 重新生成有效的 OAuth2 Personal Access Token，更新 `.env` 后重启采集服务 |
| `address already in use`（启动 `python -m src.web`） | 默认 8080 端口已被占用（可能已有旧实例在运行） | 停止旧进程，或指定新端口启动：`python -m src.web --port 8088` |
| macOS 提示 `python: command not found` 或类型注解报错 | macOS 系统自带 `/usr/bin/python3` 为 3.9，低于本项目要求的 3.11 | 安装 Python 3.11+ 后用 `python3.11 -m venv .venv` 创建虚拟环境并激活 |
| `Application-specific password required` | Gmail IMAP 填写了账号主密码 | 开启 Google 两步验证后，在 https://myaccount.google.com/apppasswords 生成 16 位应用专用密码（去空格）填入 `IMAP_PASSWORD` |
| `yaml.parser.ParserError` | `config/config.yaml` 缩进错误、漏引号或误用中文全角引号 `“”` | 检查报错行号附近，统一使用英文半角双引号 `""` 与 2 空格缩进（或直接通过 Web「规则与配置」页面修改保存） |
| `[FreelancerAPI] 触发频率限制 (429)` | 轮询过密或查询词过多 | 调大 `scheduler.freelancer_interval_minutes`（建议 ≥ 2 分钟）或优先使用 `skill_ids` 单请求拉取 |
| 飞书 / 钉钉推送返回签名错误 | 后台开启了签名校验但 `.env` 未填密钥或密钥不匹配 | 核对 `.env` 中的 `FEISHU_SECRET` / `DINGTALK_SECRET` 与机器人安全设置一致，可在 Web「规则与配置」点击「发送测试推送」验证 |
| 命中高分但未推送 | 当前处于 `notifiers.quiet_hours` 静默时段，或渠道开关为 `false` | 检查 `config/config.yaml` 中对应 `*_enabled: true` 及 `quiet_hours` 设置 |

---

## 10. Git 日常提交与安全检查

提交代码前，确认 `.env`、`config/config.yaml`、`config/profile.md`、`data/`、`web/node_modules/`、`web/dist/` 均未被纳入暂存区：

```bash
git status -s
git add .
git commit -m "feat: 描述本次改动"
git push
```
