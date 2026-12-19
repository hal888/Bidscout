"""
BidScout FastAPI 应用工厂模块。

架构原则：
1. 纯 RESTful JSON API（/api/v1/*）与前端渲染彻底解耦，天然支持 Web、PWA、Capacitor/RN 移动端与 Tauri 桌面端；
2. 生产环境下若存在 web/dist 构建产物，自动由同端口托管 SPA 静态资源，实现单容器/单命令开箱即用。
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.api.deps import AppRuntime
from src.api.routes import analytics, config as config_routes, jobs, radar, skills
from src.config import AppConfig, load_config
from src.storage import JobStorage


def create_app(
    config_path: str = "config/config.yaml",
    env_path: str = ".env",
    config: Optional[AppConfig] = None,
    storage: Optional[JobStorage] = None,
    web_dist_dir: str = "web/dist",
) -> FastAPI:
    """
    创建并装配 BidScout FastAPI 应用实例。

    参数：
        config_path: YAML 业务配置文件路径
        env_path: .env 文件路径
        config: 可选直接注入 AppConfig（便于单元测试）
        storage: 可选直接注入 JobStorage（便于单元测试使用 :memory:）
        web_dist_dir: 前端生产构建产物目录（存在时自动托管）
    """
    app_config = config or load_config(config_path=config_path, env_path=env_path)
    owns_storage = storage is None
    app_storage = storage or JobStorage(app_config.storage.db_path)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        yield
        if owns_storage:
            app_instance.state.runtime.storage.close()

    app = FastAPI(
        title="BidScout API",
        version="1.0.0",
        description="BidScout 接单雷达多端统一 REST API（支持 Web / PWA / 移动端 / 桌面端）",
        lifespan=lifespan,
    )
    app.state.runtime = AppRuntime(
        config=app_config,
        config_path=config_path,
        storage=app_storage,
    )

    # 配置 CORS，支持本地 Vite 开发服务器及未来 Capacitor / 独立域名客户端调用
    raw_origins = os.getenv(
        "BIDSCOUT_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,capacitor://localhost,http://localhost",
    )
    allow_origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_origin_regex=r"^(chrome-extension|moz-extension)://.*$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/v1/health", tags=["System"])
    def health_check() -> dict[str, str]:
        """健康检查接口，供容器探针与客户端连通性检测使用。"""
        return {"status": "ok", "service": "bidscout-api"}

    # 注册版本化业务路由
    app.include_router(jobs.router)
    app.include_router(analytics.router)
    app.include_router(skills.router)
    app.include_router(config_routes.router)
    app.include_router(radar.router)

    # 生产态托管前端 SPA（仅当 web/dist 已构建时启用，不影响纯 API 使用）
    dist_path = Path(web_dist_dir)
    if dist_path.is_dir() and (dist_path / "index.html").is_file():
        assets_dir = dist_path / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            candidate = dist_path / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(dist_path / "index.html"))

    return app

