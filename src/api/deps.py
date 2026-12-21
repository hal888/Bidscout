"""
FastAPI 依赖注入与安全鉴权钩子模块。

鉴权策略：
1. 本地单人模式：未设置管理员密码与 BIDSCOUT_API_KEY 时默认免登，开箱即用；
2. 公网生产模式：只要配置了 BIDSCOUT_ADMIN_PASSWORD（或 HASH）或 BIDSCOUT_API_KEY，
   所有 /api/v1/* 业务接口均强制校验以下任一有效凭证：
   - 浏览器 HttpOnly Session Cookie（由 /api/v1/auth/login 签发）
   - X-API-Key 请求头 或 Authorization: Bearer <key>（适合插件/脚本调用）
"""

from dataclasses import dataclass
from typing import Optional

from fastapi import Header, HTTPException, Request, status

from src.api.security import (
    SESSION_COOKIE_NAME,
    get_auth_config,
    verify_api_key_value,
    verify_session_token,
)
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
    request: Request,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> None:
    """
    统一 API 鉴权依赖：
    - 未启用任何鉴权环境变量时放行（本地个人模式）；
    - 启用后依次校验 API Key 请求头与 HttpOnly Session Cookie，均无效则返回 401。
    """
    cfg = get_auth_config()
    if not cfg["auth_enabled"]:
        return

    # 1. 优先校验 X-API-Key / Authorization: Bearer（便于脚本与浏览器插件访问）
    token = (x_api_key or "").strip()
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()

    if token and verify_api_key_value(token):
        return

    # 2. 校验浏览器自动携带的 HttpOnly Session Cookie
    session_cookie = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
    if session_cookie and verify_session_token(session_cookie) is not None:
        return

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="未登录或登录已过期，请重新登录",
    )
