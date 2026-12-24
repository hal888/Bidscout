"""
BidScout Web 控制台启动入口。

运行方式：
    python -m src.web                  # 默认监听 http://127.0.0.1:8080
    python -m src.web --host 0.0.0.0 --port 8080 --reload
"""

import argparse

import uvicorn

from src.api.app import create_app
from src.main import setup_logging


def parse_args() -> argparse.Namespace:
    """解析 Web 服务启动参数。"""
    parser = argparse.ArgumentParser(description="BidScout Web 控制台与 REST API 服务")
    parser.add_argument("--config", default="config/config.yaml", help="业务配置文件路径")
    parser.add_argument("--env", default=".env", help="环境变量文件路径")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=18080, help="监听端口（默认 18080）")
    parser.add_argument("--reload", action="store_true", help="开发模式自动热重载")
    return parser.parse_args()


def main() -> None:
    """启动 Uvicorn HTTP 服务。"""
    args = parse_args()
    app = create_app(config_path=args.config, env_path=args.env)
    # 同步启用按天轮转日志，使批量导入与推送诊断日志也可在「雷达监控」页面直接查看
    setup_logging(app.state.runtime.config.storage.log_dir)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()

