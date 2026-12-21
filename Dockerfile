# ---------- 阶段 1：构建 React + Vite 前端 SPA ----------
FROM node:22-alpine AS web-builder

ARG NPM_REGISTRY=https://mirrors.cloud.tencent.com/npm/

WORKDIR /web

# 先安装依赖以充分利用 Docker 构建缓存
COPY web/package.json web/package-lock.json ./
RUN npm ci --registry=${NPM_REGISTRY}

# 拷贝前端源码并构建生产静态产物（生成 /web/dist）
COPY web/ ./
RUN npm run build

# ---------- 阶段 2：Python 3.11 生产运行镜像（非 root 安全运行） ----------
FROM python:3.11-slim

ARG PIP_INDEX_URL=https://mirrors.cloud.tencent.com/pypi/simple

# 避免生成 .pyc 文件、实时输出日志并统一使用东八区时区
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 安装 Python 运行依赖
COPY requirements.txt .
RUN pip install --no-cache-dir -i ${PIP_INDEX_URL} -r requirements.txt

# 拷贝后端源码、配置目录、竞标 Skill 目录及阶段 1 构建好的前端产物
COPY src/ ./src/
COPY config/ ./config/
COPY .agents/skills/ ./.agents/skills/
COPY --from=web-builder /web/dist ./web/dist

# 创建非 root 运行用户（固定 UID/GID 1000，便于宿主机挂载卷权限对齐）
RUN groupadd -g 1000 appuser \
    && useradd -u 1000 -g 1000 -m -s /bin/bash appuser \
    && mkdir -p /app/data/logs \
    && chown -R appuser:appuser /app

USER appuser

# 默认启动后台定时采集守护模式（Web 服务在 docker-compose.yml 中通过 command 启动）
CMD ["python", "-m", "src.main"]
