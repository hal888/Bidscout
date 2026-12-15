# 使用轻量的 Python 3.11 官方镜像
FROM python:3.11-slim

# 避免生成 .pyc 文件并让日志实时刷新到标准输出
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 先安装依赖以充分利用 Docker 构建缓存
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 拷贝源码与示例配置
COPY src/ ./src/
COPY config/ ./config/

# 创建运行时数据目录
RUN mkdir -p /app/data/logs

# 默认启动定时守护模式
CMD ["python", "-m", "src.main"]
