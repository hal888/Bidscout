"""
Web 控制台认证路由模块（/api/v1/auth/*）。

提供：
- GET  /api/v1/auth/status：查询当前是否开启鉴权与是否已登录；
- POST /api/v1/auth/login ：校验管理员账号密码（或 API Key），签发 HttpOnly Session Cookie；
- POST /api/v1/auth/logout：清除 Session Cookie。
"""

from typing import Optional

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from src.api.security import (
    SESSION_COOKIE_NAME,
    create_session_token,
    get_auth_config,
    get_session_ttl_seconds,
    login_rate_limiter,
    should_use_secure_cookie,
    verify_admin_credentials,
    verify_api_key_value,
    verify_session_token,
)

router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])


class AuthStatusResponse(BaseModel):
    """当前会话认证状态响应模型。"""

    auth_enabled: bool = Field(description="服务端是否启用了登录/密钥保护")
    authenticated: bool = Field(description="当前请求是否已通过鉴权")
    username: Optional[str] = Field(default=None, description="当前登录用户名")
    password_login_enabled: bool = Field(description="是否支持管理员账号密码登录")
    api_key_login_enabled: bool = Field(description="是否支持通过 API Key 登录")


class LoginRequest(BaseModel):
    """登录请求体（支持账号密码或 API Key 登录）。"""

    username: str = Field(default="", max_length=64, description="管理员用户名")
    password: str = Field(default="", max_length=256, description="管理员密码")
    api_key: str = Field(default="", max_length=256, description="可选 API Key")


def _extract_client_ip(request: Request) -> str:
    """提取客户端 IP（优先读取反向代理透传的 X-Forwarded-For 第一跳）。"""
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


@router.get("/status", response_model=AuthStatusResponse)
def get_auth_status(request: Request) -> AuthStatusResponse:
    """获取当前认证开关与登录态，供前端启动时判断是否展示登录页。"""
    cfg = get_auth_config()
    auth_enabled = bool(cfg["auth_enabled"])
    password_enabled = bool(cfg["password_enabled"])
    api_key_enabled = bool(cfg["api_key_enabled"])

    if not auth_enabled:
        return AuthStatusResponse(
            auth_enabled=False,
            authenticated=True,
            username="local",
            password_login_enabled=False,
            api_key_login_enabled=False,
        )

    # 校验 Cookie 或请求头中的有效凭证
    session_cookie = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
    payload = verify_session_token(session_cookie) if session_cookie else None
    if payload is not None:
        return AuthStatusResponse(
            auth_enabled=True,
            authenticated=True,
            username=str(payload.get("sub") or cfg["admin_user"]),
            password_login_enabled=password_enabled,
            api_key_login_enabled=api_key_enabled,
        )

    x_api_key = request.headers.get("x-api-key", "").strip()
    if x_api_key and verify_api_key_value(x_api_key):
        return AuthStatusResponse(
            auth_enabled=True,
            authenticated=True,
            username="api-client",
            password_login_enabled=password_enabled,
            api_key_login_enabled=api_key_enabled,
        )

    return AuthStatusResponse(
        auth_enabled=True,
        authenticated=False,
        username=None,
        password_login_enabled=password_enabled,
        api_key_login_enabled=api_key_enabled,
    )


@router.post("/login", response_model=AuthStatusResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
) -> AuthStatusResponse:
    """
    校验管理员凭证并下发 HttpOnly 签名 Session Cookie。
    内置按 IP 的失败限流（15 分钟最多 5 次失败），防止暴力破解。
    """
    cfg = get_auth_config()
    if not cfg["auth_enabled"]:
        return AuthStatusResponse(
            auth_enabled=False,
            authenticated=True,
            username="local",
            password_login_enabled=False,
            api_key_login_enabled=False,
        )

    client_ip = _extract_client_ip(request)
    allowed, retry_after = login_rate_limiter.check_allowed(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"登录失败次数过多，请 {retry_after} 秒后再试",
            headers={"Retry-After": str(retry_after)},
        )

    authenticated_user: Optional[str] = None
    if cfg["password_enabled"] and payload.password:
        if verify_admin_credentials(payload.username, payload.password):
            authenticated_user = str(cfg["admin_user"])

    if authenticated_user is None and cfg["api_key_enabled"]:
        # 允许通过 api_key 字段（或在仅开启 API Key 时直接填在 password 框）完成登录
        candidate_key = payload.api_key.strip() or (
            payload.password.strip() if not cfg["password_enabled"] else ""
        )
        if candidate_key and verify_api_key_value(candidate_key):
            authenticated_user = str(cfg["admin_user"])

    if authenticated_user is None:
        login_rate_limiter.record_failure(client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名、密码或访问密钥错误",
        )

    # 登录成功：重置失败计数并签发 HttpOnly Cookie
    login_rate_limiter.reset(client_ip)
    ttl_seconds = get_session_ttl_seconds()
    token = create_session_token(authenticated_user, ttl_seconds=ttl_seconds)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=ttl_seconds,
        httponly=True,
        secure=should_use_secure_cookie(),
        samesite="lax",
        path="/",
    )

    return AuthStatusResponse(
        auth_enabled=True,
        authenticated=True,
        username=authenticated_user,
        password_login_enabled=bool(cfg["password_enabled"]),
        api_key_login_enabled=bool(cfg["api_key_enabled"]),
    )


@router.post("/logout", response_model=AuthStatusResponse)
def logout(response: Response) -> AuthStatusResponse:
    """清除浏览器中的 Session Cookie 并退出登录。"""
    cfg = get_auth_config()
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=should_use_secure_cookie(),
        samesite="lax",
    )
    return AuthStatusResponse(
        auth_enabled=bool(cfg["auth_enabled"]),
        authenticated=not bool(cfg["auth_enabled"]),
        username=None if cfg["auth_enabled"] else "local",
        password_login_enabled=bool(cfg["password_enabled"]),
        api_key_login_enabled=bool(cfg["api_key_enabled"]),
    )
