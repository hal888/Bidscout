# BidScout（轻量接单雷达）运维手册

本文档汇总了 BidScout 日常启动、联调测试、技能统计、SQLite 数据查询/导出、Docker 部署与常见故障排查的常用命令（默认以 Windows PowerShell 为例，Linux/macOS 可直接替换路径分隔符）。

---

## 1. Python 虚拟环境与依赖管理

### 1.1 首次创建虚拟环境并安装依赖
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 1.2 项目目录移动/重命名后重建虚拟环境
如果遇到 `Fatal error in launcher: Unable to create process using ...`，说明 `.venv` 中硬编码了旧目录路径，删除重建即可：
```powershell
deactivate
Remove-Item -Recurse -Force .\.venv
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 1.3 运行单元测试
```powershell
pytest -v
# 或显式使用虚拟环境解释器
.\.venv\Scripts\python.exe -m pytest -v
```

---

## 2. 程序启停与运行模式

### 2.1 冷启动初始化（推荐首次运行）
仅将当前存量项目写入数据库去重，**不消耗 AI Token、不触发推送刷屏**：
```powershell
python -m src.main --once --dry-run
```

### 2.2 单次采集与完整处理（适合调试或配合系统定时任务）
```powershell
python -m src.main --once
```

### 2.3 常驻定时监控（按 `config/config.yaml` 间隔持续运行）
```powershell
python -m src.main
```
> 按 `Ctrl + C` 可触发优雅退出，自动停止调度器并安全关闭 SQLite 连接。

### 2.4 指定自定义配置文件路径
```powershell
python -m src.main --config config/config.yaml --env .env --once
```

---

## 3. Docker 7×24 容器化运维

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

## 4. 全链路测试与推送自检

### 4.1 模拟 1 条高分项目走完「L1 过滤 → L2 AI 分析 → 真实推送」（不污染数据库）
使用 `:memory:` 内存库验证 `.env`、大模型 API、个人画像与飞书/企微/钉钉/Telegram 推送是否全部打通：
```powershell
.\.venv\Scripts\python.exe -c @"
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
)

print('测试统计:', pipeline.process_batch([mock_job]))
"@
```

### 4.2 释放数据库最近 5 条记录进行真实数据端到端测试
```powershell
# 1. 删除最新 5 条记录，使其重新进入去重与分析管道
python -c "import sqlite3; c=sqlite3.connect('data/bidscout.db'); c.execute('DELETE FROM jobs WHERE id IN (SELECT id FROM jobs ORDER BY id DESC LIMIT 5)'); c.commit(); print('已释放 5 条记录')"

# 2. 执行单轮正式处理
python -m src.main --once
```

---

## 5. 官方技能关键字统计（按平台保存 Top 50）

系统会在每轮新项目入库及执行 `--stats-skills` 时，自动按平台汇总并保存各平台高频技能 **Top 50** 至 SQLite 的 `skill_stats` 表。

```powershell
# 按平台分组查看并刷新保存各平台 Top 50 官方技能
python -m src.main --stats-skills

# 仅查看指定平台（如 freelancer / upwork_email）
python -m src.main --stats-skills --platform freelancer --top 30

# 组合按平台 + 处理状态筛选（如仅看进入 AI 精筛或已推送的项目）
python -m src.main --stats-skills --platform freelancer --status filtered_ai --top 20
python -m src.main --stats-skills --platform freelancer --status notified --top 20
```

### 5.1 每日采集总结（默认每天 07:00 UTC+8 自动推送）
```powershell
# 仅在终端预览昨日采集总结（不触发推送）
python -m src.main --daily-summary --dry-run

# 立即生成并推送昨日采集总结到已启用的推送渠道
python -m src.main --daily-summary

# 指定统计某一天（东八区日期 YYYY-MM-DD）
python -m src.main --daily-summary --summary-date 2026-12-15 --dry-run
```

---

## 6. SQLite 数据库查询、导出与备份

数据库文件位于 `data/bidscout.db`，包含两张表：`jobs`（项目明细）与 `skill_stats`（各平台 Top 50 技能汇总）。

### 6.1 查看各平台与状态的数量统计
```powershell
python -c "import sqlite3; c=sqlite3.connect('data/bidscout.db'); print('总计:', c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]); [print(r) for r in c.execute('SELECT platform, status, COUNT(*) FROM jobs GROUP BY platform, status')]"
```

### 6.2 查看最新采集的 10 条项目
```powershell
python -c "import sqlite3; c=sqlite3.connect('data/bidscout.db'); [print(f'[{r[0]}][{r[1]}] score={r[2]} | {r[3]} | {r[4]}') for r in c.execute('SELECT platform, status, match_score, title, budget_text FROM jobs ORDER BY id DESC LIMIT 10')]"
```

### 6.3 查看 AI 评分最高的前 10 条项目（含直达链接与中文摘要）
```powershell
python -c "import sqlite3; c=sqlite3.connect('data/bidscout.db'); [print(f'[{r[0]}分][{r[1]}] {r[2]}\n  链接: {r[3]}\n  摘要: {r[4]}\n') for r in c.execute('SELECT match_score, status, title, url, summary_zh FROM jobs WHERE match_score IS NOT NULL ORDER BY match_score DESC LIMIT 10')]"
```

### 6.4 直接查询 `skill_stats` 表（已保存的各平台 Top 50）
```powershell
python -c "import sqlite3; c=sqlite3.connect('data/bidscout.db'); [print(f'[{r[0]}] #{r[1]:>2} {r[2]:<28} {r[3]:>4}次 ({r[4]}%)') for r in c.execute('SELECT platform, rank, skill_name, job_count, ratio FROM skill_stats ORDER BY platform, rank')]"
```

### 6.5 一键导出 `jobs` 表为 CSV（可用 Excel 直接打开）
```powershell
python -c "import csv, sqlite3; c=sqlite3.connect('data/bidscout.db'); cur=c.execute('SELECT id, platform, status, match_score, title, budget_text, bid_count, skills, summary_zh, reject_reason, url, created_at FROM jobs ORDER BY id DESC'); f=open('data/jobs_export.csv','w',newline='',encoding='utf-8-sig'); w=csv.writer(f); w.writerow([d[0] for d in cur.description]); w.writerows(cur.fetchall()); f.close(); print('已导出到 data/jobs_export.csv')"
```

### 6.6 数据库备份与清空重置
```powershell
# 备份数据库（按日期命名）
Copy-Item data\bidscout.db "data\bidscout_backup_$(Get-Date -Format 'yyyyMMdd_HHmm').db"

# 清空重建（谨慎操作：清空后建议先跑一次 --once --dry-run 防止旧单刷屏）
Remove-Item data\bidscout.db
python -m src.main --once --dry-run
```

---

## 7. 日志查看与常见故障排查

日志文件默认存放在 `data/logs/bidscout_YYYY-MM-DD.log`（按天轮转，自动保留 14 天）。

```powershell
# 查看最新 50 行日志
Get-Content data\logs\bidscout_$(Get-Date -Format 'yyyy-MM-dd').log -Tail 50

# 实时追踪当天日志
Get-Content data\logs\bidscout_$(Get-Date -Format 'yyyy-MM-dd').log -Wait -Tail 30

# 仅过滤 ERROR 级别日志
Select-String -Path data\logs\*.log -Pattern '\| ERROR'
```

### 常见报错速查

| 现象 / 报错信息 | 原因 | 解决方法 |
| :--- | :--- | :--- |
| `Application-specific password required` | Gmail IMAP 填写了账号主密码 | 开启 Google 两步验证后，在 https://myaccount.google.com/apppasswords 生成 16 位应用专用密码（去空格）填入 `IMAP_PASSWORD` |
| `yaml.parser.ParserError` | `config/config.yaml` 缩进错误、漏引号或误用中文全角引号 `“”` | 检查报错行号附近，统一使用英文半角双引号 `""` 与 2 空格缩进 |
| `[FreelancerAPI] 触发频率限制 (429)` | 轮询过密或查询词过多 | 调大 `scheduler.freelancer_interval_minutes`（建议 ≥ 2 分钟）或精简 `queries` |
| 飞书 / 钉钉推送返回签名错误 | 后台开启了签名校验但 `.env` 未填密钥或密钥不匹配 | 核对 `.env` 中的 `FEISHU_SECRET` / `DINGTALK_SECRET` 与机器人安全设置一致 |
| 命中高分但未推送 | 当前处于 `notifiers.quiet_hours` 静默时段，或渠道开关为 `false` | 检查 `config/config.yaml` 中对应 `*_enabled: true` 及 `quiet_hours` 设置 |

---

## 8. Git 日常提交与安全检查

提交代码前，确认 `.env`、`config/config.yaml`、`config/profile.md`、`data/` 均未被纳入暂存区：

```powershell
git status -s
git add .
git commit -m "feat: 描述本次改动"
git push
```
