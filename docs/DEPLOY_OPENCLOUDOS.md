# BidScout 腾讯云 OpenCloudOS Docker 生产部署文档（含 Web 安全加固）

本文档面向已部署多个 Web 服务的 **腾讯云 OpenCloudOS（8 / 9）** 线上服务器，提供 **后台定时采集服务（`bidscout`）+ Web 控制台（`bidscout-web`）** 的 Docker 生产级安全部署方案，确保与同机现有 Web 服务**零端口冲突、低资源占用、安全隔离**。

---

## 1. 部署架构与安全防线

仓库根目录的 `Dockerfile`（多阶段构建 + 非 root 用户 `appuser`）与 `docker-compose.yml` 已原生支持双服务编排：

```text
用户浏览器 (HTTPS)
   │
   ▼
宿主机现有 Nginx (80 / 443)
   ├── 强制 HTTPS + HSTS + 安全响应头
   ├── limit_req_zone 接口限流（登录/AI/普通 API 分级限流）
   ├── 可选 HTTP Basic Auth 双保险
   └── proxy_pass http://127.0.0.1:18080
   │
   ▼
┌────────────────────────────────────────────────────────┐
│ Docker Compose (/opt/bid-scout, 非 root UID 1000)       │
│                                                        │
│  ┌──────────────────────┐   ┌───────────────────────┐  │
│  │ bidscout-web         │   │ bidscout (Worker)     │  │
│  │ FastAPI + React SPA  │   │ APScheduler 定时采集   │  │
│  │ HttpOnly Cookie 鉴权  │   │ 无入站端口，仅出站请求 │  │
│  │ 127.0.0.1:18080->8080│   │                       │  │
│  └──────────┬───────────┘   └───────────┬───────────┘  │
│             └──────────┬────────────────┘              │
│                        ▼                               │
│    共享宿主机挂载卷 ./config / ./.agents/skills / ./data│
└────────────────────────────────────────────────────────┘
```

### 已内置的应用层安全能力
- **账号密码登录 + `HttpOnly; Secure; SameSite=Lax` 签名 Cookie**：前端不打包任何静态密钥，支持 PBKDF2-HMAC-SHA256 密码哈希与恒定时间比对。
- **登录暴力破解防护**：单 IP 15 分钟内失败 5 次自动锁定并返回 `429 Too Many Requests`。
- **SSRF 防护**：`POST /api/v1/jobs/parse-url` 严格校验协议、DNS 解析结果与重定向目标，封堵 `127.0.0.1`、私有内网网段与腾讯云元数据地址 `169.254.169.254`，并限制响应体上限 `2MB`。
- **路径穿越与配置篡改防护**：SPA 静态文件与 Skill 文档均使用 `.resolve().is_relative_to(...)` 严格校验；`PUT /api/v1/config` 锁定 `profile_path`、`skills_dir` 与 `storage.*` 不可被前端修改。
- **生产环境收敛**：`BIDSCOUT_ENV=production` 自动关闭 `/docs`、`/redoc`、`/openapi.json` 并收紧 CORS；`POST /api/v1/radar/run-once` 内置互斥锁防并发刷接口。

---

## 2. 服务器环境检查与准备

### 2.1 检查系统、Docker、空闲端口与资源余量

```bash
# 1. 查看 OpenCloudOS 版本
cat /etc/os-release

# 2. 检查 Docker 与 Docker Compose 版本
docker -v
docker compose version

# 3. 检查 18080 端口是否未被其他服务占用（无输出即空闲）
ss -tlnp | grep 18080 || echo "18080 端口空闲可用"

# 4. 检查内存与磁盘余量
free -h
df -h /opt

# 5. 检查 SELinux 状态
getenforce 2>/dev/null || echo "SELinux 未安装"
```

### 2.2 若未安装 Docker（OpenCloudOS 8 / 9）

> 服务器已有 Docker 与 `docker compose`（v2）可跳过本节。

```bash
sudo dnf install -y dnf-utils
sudo dnf config-manager --add-repo https://mirrors.cloud.tencent.com/docker-ce/linux/centos/docker-ce.repo
sudo dnf install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo systemctl enable --now docker
```

### 2.3 配置腾讯云内网 Docker 镜像加速（推荐）

请先查看现有 `/etc/docker/daemon.json`，避免覆盖原有配置或误重启同机生产容器：

```bash
sudo cat /etc/docker/daemon.json 2>/dev/null || echo "{}"
```

如未配置加速，建议在低峰期合并写入 `"registry-mirrors": ["https://mirror.ccs.tencentyun.com"]`。

---

## 3. 拉取代码与配置安全凭证

### 3.1 拉取代码到独立目录

```bash
sudo mkdir -p /opt/bid-scout
sudo chown -R $USER:$USER /opt/bid-scout
cd /opt/bid-scout

git clone <你的仓库地址> .
```

### 3.2 上传配置与可选历史数据库

在本地 Windows PowerShell 执行（将本地调通的配置同步至服务器）：

```powershell
scp D:\github\AI\bid-scout\.env root@<服务器IP>:/opt/bid-scout/.env
scp D:\github\AI\bid-scout\config\config.yaml root@<服务器IP>:/opt/bid-scout/config/config.yaml
scp D:\github\AI\bid-scout\config\profile.md root@<服务器IP>:/opt/bid-scout/config/profile.md

# （可选）迁移本地历史数据库，避免重复推送旧单
ssh root@<服务器IP> "mkdir -p /opt/bid-scout/data/logs"
scp D:\github\AI\bid-scout\data\bidscout.db root@<服务器IP>:/opt/bid-scout/data/bidscout.db
```

### 3.3 生成线上登录密码哈希与 Session 密钥

在服务器上生成强随机密钥与 PBKDF2 密码哈希（不把明文密码写入 `.env`）：

```bash
# 1. 生成 64 位十六进制 Session 签名密钥
openssl rand -hex 32

# 2. 生成 PBKDF2-HMAC-SHA256 管理员密码哈希（将 'YourStrongPassword!' 替换为你自己的强密码）
python3 -c "import hashlib, secrets; s=secrets.token_bytes(16); dk=hashlib.pbkdf2_hmac('sha256', b'YourStrongPassword!', s, 200000); print(f'pbkdf2_sha256\$200000\${s.hex()}\${dk.hex()}')"
```

将以下配置写入 `/opt/bid-scout/.env`：

```env
# Web 控制台线上安全配置
BIDSCOUT_ENV=production
BIDSCOUT_ADMIN_USER=admin
BIDSCOUT_ADMIN_PASSWORD_HASH=粘贴上面生成的pbkdf2_sha256$200000$...
BIDSCOUT_SESSION_SECRET=粘贴上面生成的64位随机密钥
BIDSCOUT_SESSION_TTL_HOURS=168
BIDSCOUT_COOKIE_SECURE=true
# 如需给 Chrome 剪藏插件或自动化脚本调用，可选配置 API Key
BIDSCOUT_API_KEY=
# 线上前端访问域名
BIDSCOUT_CORS_ORIGINS=https://bid.yourdomain.com
```

> **提示**：如果上线初期尚未配置 HTTPS 证书、暂时用 HTTP 访问，请先把 `BIDSCOUT_COOKIE_SECURE=false`，等 HTTPS 就绪后再改回 `true`。

### 3.4 宿主机目录与非 root 容器权限对齐

生产镜像以非 root 用户 `appuser`（UID `1000` / GID `1000`）运行，请对齐挂载目录权限：

```bash
cd /opt/bid-scout
mkdir -p data/logs
chmod 600 .env
sudo chown -R 1000:1000 /opt/bid-scout/config /opt/bid-scout/data /opt/bid-scout/.agents/skills

# 若 OpenCloudOS 开启了 SELinux (getenforce 输出 Enforcing)，额外执行：
sudo chcon -Rt svirt_sandbox_file_t /opt/bid-scout/config /opt/bid-scout/data /opt/bid-scout/.agents/skills
```

---

## 4. 构建镜像与首次上线

```bash
cd /opt/bid-scout

# 1. 多阶段构建镜像（已默认使用腾讯云 npm 与 PyPI 镜像加速）
docker compose build

# 2. 若未上传历史数据库，先执行冷启动去重，防止旧单刷屏推送
docker compose run --rm bidscout python -m src.main --once --dry-run

# 3. 启动后台采集器与 Web 控制台
docker compose up -d

# 4. 验证健康状态
docker compose ps
curl -s http://127.0.0.1:18080/api/v1/health
# 预期返回：{"status":"ok","service":"bidscout-api"}

# 5. 验证鉴权已生效（未登录访问业务接口应返回 401）
curl -i -s http://127.0.0.1:18080/api/v1/jobs | head -n 1
# 预期返回：HTTP/1.1 401 Unauthorized

# 6. 验证生产文档已关闭（应返回 404 或被 SPA 接管而非 Swagger JSON）
curl -i -s http://127.0.0.1:18080/openapi.json | head -n 1
```

---

## 5. 接入宿主机现有 Nginx（多 Web 服务共存 + 限流 + 安全头）

### 5.1 在 Nginx `http {}` 块配置限流区域

在 `/etc/nginx/conf.d/bidscout_ratelimit.conf` 中新增限流区（不改动现有站点）：

```nginx
# 登录接口严格限流：每分钟 5 次
limit_req_zone $binary_remote_addr zone=bidscout_login:10m rate=5r/m;
# AI 重写/导入/手动触发抓取限流：每分钟 15 次
limit_req_zone $binary_remote_addr zone=bidscout_heavy:10m rate=15r/m;
# 普通 API 限流：每秒 20 次
limit_req_zone $binary_remote_addr zone=bidscout_api:10m rate=20r/s;
```

### 5.2 新建独立子域名站点配置

在 `/etc/nginx/conf.d/bidscout.conf` 中新建站点（替换为你的域名和 SSL 证书路径）：

```nginx
server {
    listen 80;
    server_name bid.yourdomain.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name bid.yourdomain.com;

    ssl_certificate     /etc/nginx/ssl/bid.yourdomain.com.pem;
    ssl_certificate_key /etc/nginx/ssl/bid.yourdomain.com.key;
    ssl_protocols       TLSv1.2 TLSv1.3;

    # 安全响应头与请求体大小限制
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Frame-Options "DENY" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    client_max_body_size 2m;

    # （可选）如仅个人使用，可再加一层 Nginx Basic Auth 或 IP 白名单
    # auth_basic "BidScout Console";
    # auth_basic_user_file /etc/nginx/.htpasswd_bidscout;

    # 登录接口独立限流
    location = /api/v1/auth/login {
        limit_req zone=bidscout_login burst=3 nodelay;
        proxy_pass http://127.0.0.1:18080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # 高成本 AI / 抓取接口限流并放宽超时
    location ~ ^/api/v1/(jobs/\d+/rewrite|jobs/import|jobs/parse-url|radar/run-once)$ {
        limit_req zone=bidscout_heavy burst=5 nodelay;
        proxy_pass http://127.0.0.1:18080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_connect_timeout 30s;
        proxy_read_timeout 120s;
        proxy_send_timeout 120s;
    }

    # 其余页面与普通 API
    location / {
        limit_req zone=bidscout_api burst=40 nodelay;
        proxy_pass http://127.0.0.1:18080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
    }
}
```

### 5.3 校验并平滑重载 Nginx

```bash
sudo nginx -t && sudo nginx -s reload
```

> **腾讯云安全组提醒**：无需开放 `18080` 端口，只需保持现有的 `80` / `443` 入站规则即可。

---

## 6. 日常运维与变更发布

| 变更内容 | 生效命令 | 说明 |
| :--- | :--- | :--- |
| 在 Web 端保存了新规则（`config.yaml`） | `docker compose restart bidscout` | Web 端自动热更新，后台采集容器需重启加载 |
| 修改 `.env`（密钥、密码哈希等） | `docker compose up -d --force-recreate` | `restart` 不会重载 `env_file`，必须重建容器 |
| 拉取新代码（前端或后端更新） | `git pull && docker compose up -d --build` | 重新执行多阶段构建并平滑替换容器 |

常用容器运维命令：

```bash
cd /opt/bid-scout

# 查看双服务实时日志
docker compose logs -f --tail=100 bidscout
docker compose logs -f --tail=100 bidscout-web

# 查看高频技能 Top 50 / 手动推送每日总结
docker compose exec bidscout python -m src.main --stats-skills
docker compose exec bidscout python -m src.main --daily-summary

# 查看资源占用
docker stats --no-stream bidscout bidscout-web
```

---

## 7. SQLite 数据每日热备份

```bash
mkdir -p /opt/bid-scout/backups

(crontab -l 2>/dev/null; echo '30 3 * * * docker exec bidscout python -c "import sqlite3; src=sqlite3.connect(\"/app/data/bidscout.db\"); dst=sqlite3.connect(\"/app/data/backup_tmp.db\"); src.backup(dst); dst.close(); src.close()" && mv /opt/bid-scout/data/backup_tmp.db /opt/bid-scout/backups/bidscout_$(date +\%Y\%m\%d).db && find /opt/bid-scout/backups -name "bidscout_*.db" -mtime +14 -delete') | crontab -
```

---

## 8. 常见问题排查

| 现象 | 可能原因 | 解决方法 |
| :--- | :--- | :--- |
| 登录后刷新页面又跳回登录页 | 用 HTTP 访问但 `BIDSCOUT_COOKIE_SECURE=true` | 配置 HTTPS 证书，或临时在 `.env` 设置 `BIDSCOUT_COOKIE_SECURE=false` 后执行 `docker compose up -d --force-recreate` |
| 容器启动报 `Permission denied` 读写 `data/` 或 `config/` | 宿主机目录属主非 UID 1000 或 SELinux 拦截 | 执行 `sudo chown -R 1000:1000 /opt/bid-scout/config /opt/bid-scout/data /opt/bid-scout/.agents/skills` 与 `chcon` |
| 登录接口返回 `429 Too Many Requests` | 连续输错密码 5 次触发防爆破锁定 | 等待 15 分钟自动解锁，或重启 `bidscout-web` 清除内存限流记录 |
| `parse-url` 提示链接未通过安全校验 | 目标 URL 指向内网 IP、localhost 或非 http(s) 协议 | 仅支持公开可访问的公网 `http://` / `https://` 网页链接 |
| Web 端修改 `config.yaml` 时 `profile_path` 不生效 | 后端已锁定敏感文件路径防篡改 | 如需调整文件路径，请直接在服务器修改 `config/config.yaml` 并重启容器 |
