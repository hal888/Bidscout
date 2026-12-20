# BidScout 腾讯云服务器部署指南（CVM / 轻量应用服务器）

本文档提供将 **BidScout（定时采集雷达 + Web 控制台 + 多端 REST API）** 部署到腾讯云服务器（推荐 Ubuntu 22.04 / 24.04）的完整生产落地步骤，覆盖服务器选型、systemd 双进程守护、Nginx + HTTPS 反向代理、API 安全鉴权与本地 Chrome 剪藏助手对接。

---

## 1. 服务器选型建议

| 项目 | 推荐配置 | 说明 |
| --- | --- | --- |
| **地域（关键）** | **中国香港 / 新加坡** | 可同时直连 Freelancer API、Gmail IMAP、V2EX、电鸭社区、飞书/企微/钉钉/Telegram Webhook，**无需配置代理**；若使用国内地域，访问 Gmail IMAP / Telegram / V2EX 可能需要额外配置网络出口 |
| **规格** | **2 核 2G**（或 2 核 4G） | 后端 + SQLite 平时仅占用 ~100MB 内存，仅在 `npm run build` 打包前端时短暂占用 ~500MB |
| **系统镜像** | Ubuntu 22.04 LTS / 24.04 LTS | 软件包新、Python 3.11+ 与 Certbot 安装最省心 |
| **硬盘** | 40GB SSD | 足够存放代码、SQLite 数据库与滚动日志 |

---

## 2. 腾讯云防火墙 / 安全组配置

登录腾讯云控制台 → 进入服务器详情 → **防火墙**（轻量应用服务器）或 **安全组**（CVM），仅放行以下入站端口：

- `22`（TCP）：SSH 远程登录
- `80`（TCP）：HTTP（用于 Certbot 申请免费 SSL 证书并自动跳转 HTTPS）
- `443`（TCP）：HTTPS（对外访问 Web 控制台与 `/api/v1/*`）

> **安全建议**：**不要**在公网防火墙直接放行 `8080` 端口；`src.web` 仅监听本机 `127.0.0.1:8080`，统一由 Nginx 通过 HTTPS 反向代理对外提供服务。

---

## 3. 服务器环境初始化（Python 3.11+、Node 20、Nginx）

SSH 登录服务器后执行：

```bash
# 1. 更新软件源并安装基础工具
sudo apt update && sudo apt install -y git curl nginx certbot python3-certbot-nginx software-properties-common

# 2. 安装 Python 3.11（Ubuntu 24.04 自带 Python 3.12 也可直接使用）
sudo add-apt-repository -y ppa:deadsnakes/ppa
sudo apt update && sudo apt install -y python3.11 python3.11-venv

# 3. 安装 Node.js 20 LTS（用于构建 Web 前端静态产物 web/dist）
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs

# 4. 验证版本
python3.11 --version
node -v && npm -v
```

---

## 4. 拉取代码并构建前后端

```bash
# 1. 克隆仓库到 /opt/Bidscout（也可放在 ~/Bidscout）
sudo mkdir -p /opt && sudo chown -R $USER:$USER /opt
cd /opt
git clone https://github.com/hal888/Bidscout.git
cd Bidscout

# 2. 创建 Python 虚拟环境并安装依赖
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# 3. 安装前端依赖并构建生产静态文件（输出至 web/dist/）
npm --prefix web install
npm --prefix web run build

# 4. 运行单元测试确认环境正常
.venv/bin/pytest -v
```

---

## 5. 准备线上配置文件与安全密钥

### 5.1 复制配置模板
```bash
cp .env.example .env
cp config/config.example.yaml config/config.yaml
cp config/profile.example.md config/profile.md
```

### 5.2 编辑 `.env`（务必开启公网 API 鉴权）
```bash
nano .env
```
除填写你的 `LLM_API_KEY`、`FREELANCER_OAUTH_TOKEN`、邮箱 IMAP 与飞书/企微/Telegram Webhook 外，**线上部署务必补充以下安全配置**：

```dotenv
# 生成一串 32 位随机强密钥（可用 `openssl rand -hex 24` 生成）
# 设置后所有 /api/v1/* 接口必须携带 X-API-Key 或 Authorization: Bearer 校验
BIDSCOUT_API_KEY=请替换为你的随机强密钥

# 填入你的线上域名（已默认放行 chrome-extension:// 供剪藏插件使用）
BIDSCOUT_CORS_ORIGINS=https://bidscout.your-domain.com,capacitor://localhost
```

> 也可直接用 `scp` 将你本地调好的 `.env`、`config/config.yaml`、`config/profile.md` 与历史数据库 `data/bidscout.db` 上传到服务器：
> ```bash
> # 在本地电脑执行（替换为你服务器的公网 IP）
> scp .env config/config.yaml config/profile.md ubuntu@<服务器IP>:/opt/Bidscout/
> scp data/bidscout.db ubuntu@<服务器IP>:/opt/Bidscout/data/
> ```

### 5.3 首次冷启动演练（仅在新库初始化时执行）
```bash
cd /opt/Bidscout
.venv/bin/python -m src.main --once --dry-run
```

---

## 6. 配置 systemd 7×24 后台常驻服务

将「采集雷达」和「Web 控制台」拆为两个独立守护进程，互不阻塞、服务器重启自动拉起、崩溃自动重启。

### 6.1 采集雷达服务（`bidscout-radar.service`）
```bash
sudo tee /etc/systemd/system/bidscout-radar.service > /dev/null <<'EOF'
[Unit]
Description=BidScout Radar Collector & Notifier
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/opt/Bidscout
Environment="TZ=Asia/Shanghai"
ExecStart=/opt/Bidscout/.venv/bin/python -m src.main
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
```

### 6.2 Web 控制台与 API 服务（`bidscout-web.service`）
```bash
sudo tee /etc/systemd/system/bidscout-web.service > /dev/null <<'EOF'
[Unit]
Description=BidScout Web Console & REST API
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/opt/Bidscout
Environment="TZ=Asia/Shanghai"
ExecStart=/opt/Bidscout/.venv/bin/python -m src.web --host 127.0.0.1 --port 8080
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
```
> 若你登录的不是 `ubuntu` 用户（例如 `root` 或 `lighthouse`），请将上面两份文件中的 `User=ubuntu` 改为 `whoami` 输出的用户名。

### 6.3 启动并设置开机自启
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now bidscout-radar bidscout-web

# 检查运行状态
sudo systemctl status bidscout-radar bidscout-web --no-pager

# 实时查看日志
journalctl -u bidscout-radar -f
journalctl -u bidscout-web -f
```

---

## 7. 配置 Nginx 反向代理与免费 HTTPS

### 7.1 域名解析
在腾讯云 DNS 解析控制台，添加一条 `A` 记录，将 `bidscout.your-domain.com` 指向服务器公网 IP。

### 7.2 写入 Nginx 站点配置
```bash
sudo tee /etc/nginx/sites-available/bidscout > /dev/null <<'EOF'
server {
    listen 80;
    server_name bidscout.your-domain.com;

    # 允许上传较长需求正文与大响应
    client_max_body_size 10m;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        # AI 重写提案可能耗时 15-45 秒，适当放宽超时
        proxy_read_timeout 120s;
    }
}
EOF

sudo ln -sf /etc/nginx/sites-available/bidscout /etc/nginx/sites-enabled/bidscout
sudo nginx -t && sudo systemctl reload nginx
```

### 7.3 一键签发 Let's Encrypt 免费 HTTPS 证书（自动续期）
```bash
sudo certbot --nginx -d bidscout.your-domain.com
```
完成后即可通过 `https://bidscout.your-domain.com` 访问 Web 控制台（支持手机浏览器「添加到主屏幕」作为 PWA 使用）。

> **提示**：若在 `.env` 开启了 `BIDSCOUT_API_KEY`，直接用浏览器访问 Web 前端页面时，建议在 Nginx 层额外加一层 `Basic Auth`（`htpasswd`）保护整个站点，或者在构建前端时通过 `web/.env.production` 注入 `VITE_API_KEY`（推荐 Nginx Basic Auth 保护 Web 端 + `BIDSCOUT_API_KEY` 保护 API/插件端）。

---

## 8. 本地 Chrome 剪藏助手对接腾讯云服务

1. 点击 Chrome 右上角 **BidScout 接单剪藏助手** 图标；
2. 点击弹窗右上角 **⚙️**；
3. 填写：
   - **BidScout 本地服务地址**：`https://bidscout.your-domain.com`（末尾不加斜杠）
   - **API Key**：与服务器 `.env` 中一致的 `BIDSCOUT_API_KEY`
4. 点击 **「保存设置」**，之后在电脑浏览 Upwork / 猿急送 / 程序员客栈时点一下图标即可直接入库到腾讯云服务器并生成提案。

---

## 9. 日常更新发版与数据库自动备份

### 9.1 一键拉取最新代码并重启
```bash
cd /opt/Bidscout
git pull
.venv/bin/pip install -r requirements.txt
npm --prefix web run build
sudo systemctl restart bidscout-radar bidscout-web
```

### 9.2 每日自动备份 SQLite 数据库（保留最近 14 天）
执行 `crontab -e` 添加以下定时任务（每天凌晨 03:30 自动备份）：
```cron
30 3 * * * mkdir -p /opt/Bidscout/data/backups && cp /opt/Bidscout/data/bidscout.db /opt/Bidscout/data/backups/bidscout_$(date +\%Y\%m\%d).db && find /opt/Bidscout/data/backups -name "bidscout_*.db" -mtime +14 -delete
```

