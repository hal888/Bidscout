"""
BidScout Web 安全防护与会话鉴权核心模块。

提供以下能力（全部基于 Python 标准库，零额外第三方依赖）：
1. 管理员账号密码校验（支持明文环境变量与 PBKDF2-HMAC-SHA256 哈希，恒定时间比对）；
2. 无状态 HMAC-SHA256 签名 Session Token 签发与校验（用于 HttpOnly Cookie）；
3. 登录失败滑动窗口限流器（防暴力破解）；
4. SSRF 防护校验与安全公开网页抓取（封堵内网 IP、云元数据 169.254.169.254 及重定向绕过）；
5. 严格路径边界校验（防目录穿越读取 .env 等敏感文件）。
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import threading
import time
from collections import deque
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx

# Session Cookie 名称
SESSION_COOKIE_NAME = "bidscout_session"

# 安全网页抓取默认限制：最大 2MB，最多跟踪 3 次重定向
MAX_PUBLIC_FETCH_BYTES = 2 * 1024 * 1024
MAX_PUBLIC_FETCH_REDIRECTS = 3


def is_production_env() -> bool:
    """判断当前是否运行在生产模式（BIDSCOUT_ENV=production/prod）。"""
    return os.getenv("BIDSCOUT_ENV", "").strip().lower() in {"production", "prod"}


def is_path_within(target: Path, root: Path) -> bool:
    """
    严格校验 target 解析后的真实路径是否位于 root 目录之内，防止 ../ 路径穿越与前缀名绕过。
    """
    try:
        resolved_target = target.resolve()
        resolved_root = root.resolve()
        return resolved_target.is_relative_to(resolved_root)
    except (OSError, ValueError):
        return False


def hash_password_pbkdf2(password: str, iterations: int = 200_000) -> str:
    """
    生成 PBKDF2-HMAC-SHA256 密码哈希字符串，便于写入 BIDSCOUT_ADMIN_PASSWORD_HASH。
    格式：pbkdf2_sha256$<iterations>$<salt_hex>$<digest_hex>
    """
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def verify_password_hash(password: str, encoded_hash: str) -> bool:
    """校验明文密码是否匹配 PBKDF2-HMAC-SHA256 哈希（恒定时间比对）。"""
    try:
        scheme, iter_str, salt_hex, digest_hex = encoded_hash.strip().split("$", maxsplit=3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        if iterations < 10_000:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        computed = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(computed, expected)
    except (ValueError, TypeError):
        return False


def get_auth_config() -> dict[str, object]:
    """
    读取当前环境变量中的鉴权配置状态。

    支持三种模式：
    1. 本地免登模式：未设置任何管理员密码与 API Key；
    2. 账号密码模式：设置了 BIDSCOUT_ADMIN_PASSWORD 或 BIDSCOUT_ADMIN_PASSWORD_HASH；
    3. API Key 模式：设置了 BIDSCOUT_API_KEY（可与账号密码模式同时开启）。
    """
    admin_user = os.getenv("BIDSCOUT_ADMIN_USER", "admin").strip() or "admin"
    admin_password = os.getenv("BIDSCOUT_ADMIN_PASSWORD", "").strip()
    admin_password_hash = os.getenv("BIDSCOUT_ADMIN_PASSWORD_HASH", "").strip()
    api_key = os.getenv("BIDSCOUT_API_KEY", "").strip()

    password_enabled = bool(admin_password or admin_password_hash)
    api_key_enabled = bool(api_key)
    auth_enabled = password_enabled or api_key_enabled

    return {
        "auth_enabled": auth_enabled,
        "password_enabled": password_enabled,
        "api_key_enabled": api_key_enabled,
        "admin_user": admin_user,
        "admin_password": admin_password,
        "admin_password_hash": admin_password_hash,
        "api_key": api_key,
    }


def _get_session_secret() -> bytes:
    """
    获取 Session HMAC 签名密钥。
    优先读取 BIDSCOUT_SESSION_SECRET；未配置时基于已配置的密钥材料派生确定性密钥。
    """
    explicit = os.getenv("BIDSCOUT_SESSION_SECRET", "").strip()
    if explicit:
        return hashlib.sha256(explicit.encode("utf-8")).digest()

    cfg = get_auth_config()
    seed = "|".join(
        [
            "bidscout-session-v1",
            str(cfg["admin_user"]),
            str(cfg["admin_password_hash"]),
            str(cfg["admin_password"]),
            str(cfg["api_key"]),
        ]
    )
    return hashlib.sha256(seed.encode("utf-8")).digest()


def get_session_ttl_seconds() -> int:
    """获取 Session 有效期（秒），默认 7 天（168 小时）。"""
    raw_hours = os.getenv("BIDSCOUT_SESSION_TTL_HOURS", "168").strip()
    try:
        hours = int(raw_hours)
        if 1 <= hours <= 24 * 90:
            return hours * 3600
    except ValueError:
        pass
    return 168 * 3600


def should_use_secure_cookie() -> bool:
    """
    判断 Session Cookie 是否应设置 Secure 属性（仅 HTTPS 传输）。
    - 若显式设置 BIDSCOUT_COOKIE_SECURE=true/false 则遵循显式值；
    - 否则在生产模式（BIDSCOUT_ENV=production）下默认开启 Secure。
    """
    raw = os.getenv("BIDSCOUT_COOKIE_SECURE", "").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return is_production_env()


def verify_admin_credentials(username: str, password: str) -> bool:
    """校验管理员用户名与密码（全部使用恒定时间比对，防止时序侧信道攻击）。"""
    cfg = get_auth_config()
    if not cfg["password_enabled"]:
        return False

    user_ok = hmac.compare_digest(username.strip(), str(cfg["admin_user"]))
    if not user_ok:
        return False

    pwd_hash = str(cfg["admin_password_hash"])
    if pwd_hash:
        return verify_password_hash(password, pwd_hash)

    plain_pwd = str(cfg["admin_password"])
    return bool(plain_pwd) and hmac.compare_digest(password, plain_pwd)


def verify_api_key_value(candidate: str) -> bool:
    """恒定时间校验 API Key。"""
    cfg = get_auth_config()
    expected = str(cfg["api_key"])
    if not expected or not candidate:
        return False
    return hmac.compare_digest(candidate.strip(), expected)


def create_session_token(username: str, ttl_seconds: Optional[int] = None) -> str:
    """
    签发带过期时间的 HMAC-SHA256 Session Token。
    结构：<base64url(payload_json)>.<base64url(hmac_sha256)>
    """
    ttl = ttl_seconds if ttl_seconds is not None else get_session_ttl_seconds()
    now = int(time.time())
    payload = {
        "sub": username,
        "iat": now,
        "exp": now + ttl,
        "nonce": secrets.token_hex(8),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).rstrip(b"=").decode("ascii")

    sig = hmac.new(_get_session_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
    return f"{payload_b64}.{sig_b64}"


def verify_session_token(token: str) -> Optional[dict[str, object]]:
    """
    校验 Session Token 的签名与有效期。
    有效则返回 payload 字典，无效或过期返回 None。
    """
    if not token or "." not in token:
        return None
    parts = token.strip().split(".", maxsplit=1)
    if len(parts) != 2:
        return None

    payload_b64, sig_b64 = parts
    expected_sig = hmac.new(
        _get_session_secret(),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    expected_sig_b64 = base64.urlsafe_b64encode(expected_sig).rstrip(b"=").decode("ascii")

    if not hmac.compare_digest(sig_b64, expected_sig_b64):
        return None

    try:
        # 补齐 base64url 填充字符
        padding = "=" * (-len(payload_b64) % 4)
        raw_payload = base64.urlsafe_b64decode(payload_b64 + padding)
        payload = json.loads(raw_payload.decode("utf-8"))
        if not isinstance(payload, dict):
            return None
        exp = int(payload.get("exp", 0))
        if exp <= int(time.time()):
            return None
        return payload
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


class LoginRateLimiter:
    """
    基于滑动时间窗口的登录失败限流器（线程安全，防暴力破解）。
    默认策略：单 IP 在 15 分钟内最多允许 5 次失败尝试。
    """

    def __init__(self, max_attempts: int = 5, window_seconds: int = 900) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._failures: dict[str, deque[float]] = {}

    def _prune(self, key: str, now: float) -> deque[float]:
        """清理窗口之外的历史失败时间戳。"""
        bucket = self._failures.setdefault(key, deque())
        cutoff = now - self.window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        return bucket

    def check_allowed(self, key: str) -> tuple[bool, int]:
        """
        检查指定 IP 当前是否允许尝试登录。
        返回：(是否允许, 若被限流还需等待的秒数)。
        """
        now = time.monotonic()
        with self._lock:
            bucket = self._prune(key, now)
            if len(bucket) >= self.max_attempts:
                retry_after = max(1, int(self.window_seconds - (now - bucket[0])))
                return False, retry_after
            return True, 0

    def record_failure(self, key: str) -> None:
        """记录一次登录失败。"""
        now = time.monotonic()
        with self._lock:
            bucket = self._prune(key, now)
            bucket.append(now)

    def reset(self, key: str) -> None:
        """登录成功后清空该 IP 的失败计数。"""
        with self._lock:
            self._failures.pop(key, None)


# 全局登录限流器实例
login_rate_limiter = LoginRateLimiter(max_attempts=5, window_seconds=900)


class UnsafeUrlError(ValueError):
    """目标 URL 触发 SSRF 安全策略时抛出的异常。"""


def _is_forbidden_ip(ip_str: str) -> bool:
    """判断单个 IP 地址是否属于禁止访问的非公网网段（含内网、回环、云元数据等）。"""
    ip_obj = ipaddress.ip_address(ip_str)
    # 兼容 IPv4 映射的 IPv6 地址（如 ::ffff:127.0.0.1）
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )


def validate_public_http_url(raw_url: str) -> str:
    """
    校验 URL 是否为安全的公网 HTTP(S) 地址，防止 SSRF 攻击。

    检查项：
    1. 协议必须为 http 或 https；
    2. 拒绝 localhost / *.local / *.internal 等本机或内网域名；
    3. 解析 DNS 得到的所有 IP 必须全部属于公网可路由地址（封堵 127.0.0.1、10/172.16/192.168、169.254.169.254 等）。
    """
    cleaned = raw_url.strip()
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise UnsafeUrlError("仅允许 http 或 https 协议的公开网页链接")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise UnsafeUrlError("链接缺少有效域名")

    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(
        (".local", ".internal", ".localhost")
    ):
        raise UnsafeUrlError("禁止访问本地或内网主机地址")

    # 若直接传入 IP 字面量，直接校验网段
    try:
        if _is_forbidden_ip(hostname):
            raise UnsafeUrlError("禁止访问内网、回环或保留 IP 地址")
        return cleaned
    except ValueError:
        # 非 IP 字面量，继续通过 DNS 解析所有记录并逐一校验
        pass

    port = parsed.port or (443 if scheme == "https" else 80)
    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"无法解析目标域名: {hostname}") from exc

    if not addr_infos:
        raise UnsafeUrlError(f"目标域名未返回有效 IP: {hostname}")

    for info in addr_infos:
        sockaddr = info[4]
        ip_str = sockaddr[0]
        if _is_forbidden_ip(ip_str):
            raise UnsafeUrlError("目标域名解析到内网或受限 IP，已拒绝抓取")

    return cleaned


def safe_fetch_public_html(
    raw_url: str,
    headers: Optional[dict[str, str]] = None,
    timeout: float = 12.0,
    max_bytes: int = MAX_PUBLIC_FETCH_BYTES,
    max_redirects: int = MAX_PUBLIC_FETCH_REDIRECTS,
) -> tuple[int, str, str]:
    """
    带 SSRF 防护与体积限制的公网网页抓取器。

    特点：
    - 每次请求与每次 3xx 重定向跳转前均执行 validate_public_http_url 校验；
    - 流式读取响应体，超过 max_bytes 立即截断，防止大文件打满内存。

    返回：(HTTP 状态码, 最终 URL, 解码后的文本内容)
    """
    current_url = validate_public_http_url(raw_url)
    req_headers = headers or {"User-Agent": "BidScout/1.0"}

    with httpx.Client(follow_redirects=False, timeout=timeout) as client:
        for _ in range(max_redirects + 1):
            with client.stream("GET", current_url, headers=req_headers) as resp:
                # 处理 3xx 重定向：先校验跳转目标是否安全，再继续跟随
                if resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("location")
                    if not location:
                        return resp.status_code, current_url, ""
                    next_url = urljoin(current_url, location)
                    current_url = validate_public_http_url(next_url)
                    continue

                chunks: list[bytes] = []
                total_read = 0
                for chunk in resp.iter_bytes():
                    if not chunk:
                        continue
                    remaining = max_bytes - total_read
                    if remaining <= 0:
                        break
                    if len(chunk) > remaining:
                        chunks.append(chunk[:remaining])
                        total_read += remaining
                        break
                    chunks.append(chunk)
                    total_read += len(chunk)

                encoding = resp.encoding or "utf-8"
                text = b"".join(chunks).decode(encoding, errors="replace")
                return resp.status_code, current_url, text

    raise UnsafeUrlError("重定向次数过多，已中止抓取")
