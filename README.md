# BidScout（轻量接单雷达）

一套面向独立开发者的**轻量、低成本、100% 合规（零封号风险）**全自动接单监控与 AI 辅助投标系统。

- **需求文档**：[docs/PRD.md](docs/PRD.md)
- **技术实现文档**：[docs/TECHNICAL_DESIGN.md](docs/TECHNICAL_DESIGN.md)
- **运维手册**：[docs/OPERATIONS.md](docs/OPERATIONS.md)

## 核心特性
1. **100% 合规数据源**：
   - **Freelancer.com 官方 REST API**：按关键词实时拉取最新活跃项目、预算、投标数与雇主付款状态；
   - **邮箱 IMAP 监听**：实时解析 Upwork Saved Search / Freelancer / 电鸭等平台的新单提醒邮件，绝不触发网页爬虫封号风险。
2. **双层漏斗过滤**：
   - **L1 本地硬规则**：SQLite 全局去重 + 白名单/黑名单关键词 + 预算门槛 + 投标数上限；
   - **L2 大模型精筛**：基于 `config/profile.md` 个人简历画像打分（0–100 分），只推高分项目，并自动生成**中文摘要 + 风险提示 + 无 `<`/`>` 敏感字符的定制英文提案草稿**。
3. **多渠道秒级推送**：原生支持 **企业微信群机器人**、**钉钉群机器人（支持加签）**、**飞书群机器人（支持交互卡片与签名校验）**、**Telegram Bot**，支持夜间免打扰时段。

---

## 快速开始（3 步启动）

### 1. 安装依赖
```bash
python -m venv .venv
# Windows PowerShell 激活虚拟环境：
.\.venv\Scripts\Activate.ps1
# 安装依赖：
pip install -r requirements.txt
```

### 2. 复制并填写配置
```bash
# 复制环境变量文件，填入大模型 API Key、Freelancer Token、邮箱 IMAP、企业微信/钉钉/飞书/Telegram 推送地址
copy .env.example .env

# 复制业务规则配置文件，按需调整关键词、预算门槛和推送开关
copy config\config.example.yaml config\config.yaml

# 复制个人能力画像模板，并替换为您的真实技术栈与项目案例
copy config\profile.example.md config\profile.md
```
> 个人能力画像保存在 `config/profile.md`（已被 `.gitignore` 忽略，不会上传到 Git），您可以随时更新项目案例或调整偏好方向。

### 3. 运行程序
- **推荐首次运行（冷启动初始化，仅把当前旧单入库去重，不刷屏推送）**：
  ```bash
  python -m src.main --once --dry-run
  ```
- **正式启动常驻监控（每 1–2 分钟自动检查新单并秒推手机）**：
  ```bash
  python -m src.main
  ```
- **单次运行测试**：
  ```bash
  python -m src.main --once
  ```
- **统计并持久化已采集项目的高频技能关键字排行（按平台分组保存 Top 50 到 `skill_stats` 表）**：
  ```bash
  # 按平台分组查看并保存各平台 Top 50 高频技能
  python -m src.main --stats-skills
  # 按指定平台或状态筛选（如仅看 freelancer 平台进入 AI 精筛的前 20 个技能）
  python -m src.main --stats-skills --platform freelancer --status filtered_ai --top 20
  ```

---

## Docker 一键部署（推荐云服务器 7×24 运行）
```bash
docker compose up -d --build
# 查看实时日志
docker compose logs -f
```

## 运行单元测试
```bash
pytest -v
```
