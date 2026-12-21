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

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.api.deps import AppRuntime
from src.api.routes import analytics, auth, config as config_routes, jobs, radar, skills
from src.api.security import is_path_within, is_production_env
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

    # 生产模式下关闭 Swagger / ReDoc / OpenAPI 文档端点，避免对外暴露接口结构
    prod_mode = is_production_env()
    enable_docs = not prod_mode or os.getenv("BIDSCOUT_ENABLE_DOCS", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }

    app = FastAPI(
        title="BidScout API",
        version="1.0.0",
        description="BidScout 接单雷达多端统一 REST API（支持 Web / PWA / 移动端 / 桌面端）",
        lifespan=lifespan,
        docs_url="/docs" if enable_docs else None,
        redoc_url="/redoc" if enable_docs else None,
        openapi_url="/openapi.json" if enable_docs else None,
    )
    app.state.runtime = AppRuntime(
        config=app_config,
        config_path=config_path,
        storage=app_storage,
    )

    # 配置 CORS：生产环境默认仅放行显式配置的域名，不再放行任意浏览器扩展正则
    default_origins = (
        ""
        if prod_mode
        else "http://localhost:5173,http://127.0.0.1:5173,capacitor://localhost,http://localhost"
    )
    raw_origins = os.getenv("BIDSCOUT_CORS_ORIGINS", default_origins)
    allow_origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
    allow_ext_cors = os.getenv(
        "BIDSCOUT_ALLOW_EXTENSION_CORS",
        "false" if prod_mode else "true",
    ).strip().lower() in {"1", "true", "yes"}
    origin_regex = r"^(chrome-extension|moz-extension)://.*$" if allow_ext_cors else None

    if allow_origins or origin_regex:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=allow_origins,
            allow_origin_regex=origin_regex,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "Authorization", "X-API-Key"],
        )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        """统一注入基础安全响应头，降低点击劫持、MIME 嗅探与 Referer 泄露风险。"""
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.get("/api/v1/health", tags=["System"])
    def health_check() -> dict[str, str]:
        """健康检查接口，供容器探针与客户端连通性检测使用。"""
        return {"status": "ok", "service": "bidscout-api"}

    # 注册认证与版本化业务路由
    app.include_router(auth.router)
    app.include_router(jobs.router)
    app.include_router(analytics.router)
    app.include_router(skills.router)
    app.include_router(config_routes.router)
    app.include_router(radar.router)

    # 生产态托管前端 SPA（仅当 web/dist 已构建时启用，严格防御路径穿越）
    dist_path = Path(web_dist_dir).resolve()
    index_file = dist_path / "index.html"
    if dist_path.is_dir() and index_file.is_file():
        assets_dir = dist_path / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            # 严格校验目标文件路径必须位于 dist_path 目录内，防止 ../../.env 目录穿越
            if full_path:
                candidate = dist_path / full_path
                if is_path_within(candidate, dist_path) and candidate.is_file():
                    return FileResponse(str(candidate.resolve()))
            return FileResponse(str(index_file))

    return app

