"""
FastAPI 依赖注入与轻量鉴权钩子模块。

设计原则：
1. 本地单用户默认免登录，开箱即用；
2. 若在环境变量中配置了 BIDSCOUT_API_KEY，则所有 /api/v1/* 请求必须携带
   X-API-Key 或 Authorization: Bearer <key>，便于后期公网部署与向 JWT 多租户平滑演进。
"""

import os
from dataclasses import dataclass
from typing import Optional

from fastapi import Header, HTTPException, Request, status

from src.config import AppConfig
from src.storage import JobStorage


@dataclass
class AppRuntime:
    """挂在 FastAPI app.state 上的运行时上下文。"""

    config: AppConfig
    config_path: str
    storage: JobStorage


def get_runtime(request: Request) -> AppRuntime:
    """获取全局运行时上下文（配置与 SQLite 存储）。"""
    return request.app.state.runtime


def verify_api_auth(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> None:
    """
    可选 API 鉴权钩子：
    - 未设置 BIDSCOUT_API_KEY 环境变量时直接放行（本地个人模式）；
    - 设置后校验请求头，保障远程访问安全。
    """
    expected = os.getenv("BIDSCOUT_API_KEY", "").strip()
    if not expected:
        return

    token = (x_api_key or "").strip()
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()

    if token != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )

