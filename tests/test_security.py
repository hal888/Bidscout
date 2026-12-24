"""
BidScout Web 安全防护与认证机制专项单元测试。

覆盖：
1. 管理员 PBKDF2 密码哈希登录、HttpOnly Session Cookie 鉴权与登出；
2. 登录暴力破解限流（连续 5 次失败返回 429）；
3. SSRF 防护（拦截 127.0.0.1、169.254.169.254、localhost、file://）；
4. SPA 静态文件路由防目录穿越；
5. PUT /api/v1/config 锁定敏感文件路径（profile_path / skills_dir）不可篡改；
6. PUT /api/v1/skills/active 拒绝任意宿主机文件路径；
7. 生产模式关闭 /docs 与 /openapi.json 并注入安全响应头。
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.security import hash_password_pbkdf2, login_rate_limiter
from src.config import AppConfig
from src.storage import JobStorage


def _make_client(
    tmp_path: Path,
    web_dist_dir: Path | None = None,
) -> tuple[TestClient, JobStorage]:
    """创建隔离的测试应用与内存数据库。"""
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        'ai:\n  proposal_skill: "bid-proposal"\n  skills_dir: ".agents/skills"\n',
        encoding="utf-8",
    )
    cfg = AppConfig()
    storage = JobStorage(":memory:")
    app = create_app(
        config_path=str(cfg_file),
        config=cfg,
        storage=storage,
        web_dist_dir=str(web_dist_dir or (tmp_path / "no_dist")),
    )
    return TestClient(app), storage


def test_password_hash_login_cookie_and_logout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证 PBKDF2 密码哈希登录、HttpOnly Cookie 鉴权与退出登录完整闭环。"""
    pwd_hash = hash_password_pbkdf2("SuperSecret#2026")
    monkeypatch.setenv("BIDSCOUT_ADMIN_USER", "owner")
    monkeypatch.setenv("BIDSCOUT_ADMIN_PASSWORD_HASH", pwd_hash)
    monkeypatch.setenv("BIDSCOUT_SESSION_SECRET", "unit-test-session-secret-001")
    monkeypatch.setenv("BIDSCOUT_COOKIE_SECURE", "false")
    monkeypatch.delenv("BIDSCOUT_API_KEY", raising=False)
    login_rate_limiter.reset("testclient")

    client, storage = _make_client(tmp_path)
    try:
        # 1. 未登录时：auth/status 返回未认证，业务接口返回 401
        status_resp = client.get("/api/v1/auth/status")
        assert status_resp.status_code == 200
        assert status_resp.json()["auth_enabled"] is True
        assert status_resp.json()["authenticated"] is False

        assert client.get("/api/v1/jobs").status_code == 401

        # 2. 错误密码返回 401
        bad_login = client.post(
            "/api/v1/auth/login",
            json={"username": "owner", "password": "wrong-password"},
        )
        assert bad_login.status_code == 401

        # 3. 正确密码登录成功并下发 HttpOnly Cookie
        ok_login = client.post(
            "/api/v1/auth/login",
            json={"username": "owner", "password": "SuperSecret#2026"},
        )
        assert ok_login.status_code == 200
        assert ok_login.json()["authenticated"] is True
        assert ok_login.json()["username"] == "owner"
        set_cookie_header = ok_login.headers.get("set-cookie", "").lower()
        assert "bidscout_session=" in set_cookie_header
        assert "httponly" in set_cookie_header

        # 4. 携带 Cookie 可正常访问业务接口
        assert client.get("/api/v1/jobs").status_code == 200

        # 5. 退出登录后 Cookie 被清除，再次访问返回 401
        logout_resp = client.post("/api/v1/auth/logout")
        assert logout_resp.status_code == 200
        assert logout_resp.json()["authenticated"] is False
        assert client.get("/api/v1/jobs").status_code == 401
    finally:
        storage.close()


def test_login_rate_limit_blocks_brute_force(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证连续 5 次登录失败后触发 429 防暴力破解锁定。"""
    monkeypatch.setenv("BIDSCOUT_ADMIN_USER", "admin")
    monkeypatch.setenv("BIDSCOUT_ADMIN_PASSWORD", "CorrectPass!123")
    monkeypatch.delenv("BIDSCOUT_ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.delenv("BIDSCOUT_API_KEY", raising=False)
    login_rate_limiter.reset("10.9.8.7")

    client, storage = _make_client(tmp_path)
    try:
        headers = {"X-Forwarded-For": "10.9.8.7"}
        for _ in range(5):
            r = client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "bad"},
                headers=headers,
            )
            assert r.status_code == 401

        # 第 6 次应直接被限流拦截返回 429
        blocked = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "CorrectPass!123"},
            headers=headers,
        )
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
    finally:
        login_rate_limiter.reset("10.9.8.7")
        storage.close()


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "http://127.0.0.1:8080/api/v1/health",
        "http://169.254.169.254/latest/meta-data/",
        "http://localhost/admin",
        "http://192.168.1.1/",
        "file:///etc/passwd",
    ],
)
def test_parse_url_blocks_ssrf(tmp_path: Path, unsafe_url: str) -> None:
    """验证 parse-url 拦截内网 IP、云元数据地址与非 HTTP(S) 协议。"""
    client, storage = _make_client(tmp_path)
    try:
        resp = client.post("/api/v1/jobs/parse-url", json={"url": unsafe_url})
        assert resp.status_code == 400
        assert "安全校验" in resp.json()["detail"]
    finally:
        storage.close()


def test_spa_path_traversal_blocked(tmp_path: Path) -> None:
    """验证 SPA 静态文件托管严格限制在 web/dist 内，不泄露外部敏感文件。"""
    secret_file = tmp_path / ".env"
    secret_file.write_text("LLM_API_KEY=super-secret-leak", encoding="utf-8")

    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html><body>BidScout SPA</body></html>", encoding="utf-8")

    client, storage = _make_client(tmp_path, web_dist_dir=dist_dir)
    try:
        resp = client.get("/..%2F.env")
        assert resp.status_code == 200
        assert "super-secret-leak" not in resp.text
        assert "BidScout SPA" in resp.text
    finally:
        storage.close()


def test_config_update_locks_sensitive_paths_and_skill_whitelist(tmp_path: Path) -> None:
    """验证 PUT /api/v1/config 禁止篡改 profile_path/skills_dir，且 Skill 切换仅限白名单。"""
    client, storage = _make_client(tmp_path)
    try:
        orig_cfg = client.get("/api/v1/config").json()
        orig_profile_path = orig_cfg["ai"]["profile_path"]
        orig_skills_dir = orig_cfg["ai"]["skills_dir"]

        tampered_ai = dict(orig_cfg["ai"])
        tampered_ai["profile_path"] = ".env"
        tampered_ai["skills_dir"] = "/"

        update_resp = client.put(
            "/api/v1/config",
            json={
                "scheduler": orig_cfg["scheduler"],
                "sources": orig_cfg["sources"],
                "filters": orig_cfg["filters"],
                "ai": tampered_ai,
                "notifiers": orig_cfg["notifiers"],
                "daily_summary": orig_cfg["daily_summary"],
            },
        )
        assert update_resp.status_code == 200
        updated = update_resp.json()
        assert updated["ai"]["profile_path"] == orig_profile_path
        assert updated["ai"]["skills_dir"] == orig_skills_dir

        # 尝试将任意存在的文件路径作为 Skill 切换应被拒绝
        evil_file = tmp_path / "evil.md"
        evil_file.write_text("evil", encoding="utf-8")
        skill_resp = client.put(
            "/api/v1/skills/active",
            json={"proposal_skill": str(evil_file)},
        )
        assert skill_resp.status_code == 404
    finally:
        storage.close()


def test_production_mode_hides_docs_and_adds_security_headers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证生产模式下关闭 Swagger 文档并注入基础安全响应头。"""
    monkeypatch.setenv("BIDSCOUT_ENV", "production")

    client, storage = _make_client(tmp_path)
    try:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404

        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.headers.get("x-frame-options") == "DENY"
        assert health.headers.get("x-content-type-options") == "nosniff"
    finally:
        storage.close()


def test_notifier_secrets_online_update_masking_ssrf_and_clear(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    验证后台在线配置群机器人凭证：
    1. 拦截指向内网地址的 Webhook（防 SSRF）；
    2. 合法飞书 Webhook + Secret 原子落盘并立即热更新内存，接口仅返回脱敏预览不返回明文；
    3. load_config() 自动加载 notifiers.secrets.yaml 覆盖 .env；
    4. clear_feishu=True 正确清空后台覆盖。
    """
    from src.config import get_notifier_secrets_path, load_config

    monkeypatch.delenv("FEISHU_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("FEISHU_SECRET", raising=False)

    client, storage = _make_client(tmp_path)
    try:
        # 1. 内网 Webhook URL 应被 SSRF 校验拦截返回 400
        bad_resp = client.put(
            "/api/v1/config/notifiers/secrets",
            json={"feishu_webhook_url": "http://127.0.0.1:9000/hook"},
        )
        assert bad_resp.status_code == 400
        assert "安全校验" in bad_resp.json()["detail"]

        # 2. 使用合法公网 IP 的测试 Webhook URL（避免依赖外部 DNS）
        valid_hook = "https://1.1.1.1/open-apis/bot/v2/hook/secret-token-9f8e"
        ok_resp = client.put(
            "/api/v1/config/notifiers/secrets",
            json={
                "feishu_webhook_url": valid_hook,
                "feishu_secret": "my-feishu-sign-key",
            },
        )
        assert ok_resp.status_code == 200
        sec_status = ok_resp.json()["secrets_status"]
        assert sec_status["has_feishu_webhook"] is True
        assert sec_status["has_feishu_secret"] is True
        # 接口绝不返回完整明文，仅返回脱敏预览
        assert "secret-token-9f8e" not in sec_status["feishu_webhook_masked"]
        assert sec_status["feishu_webhook_masked"].endswith("9f8e")
        assert "my-feishu-sign-key" not in ok_resp.text

        # 3. 确认文件已落盘，且 load_config() 热加载时能读到最新机器人凭证
        cfg_file = tmp_path / "config.yaml"
        assert get_notifier_secrets_path(str(cfg_file)).is_file()
        reloaded = load_config(config_path=str(cfg_file), env_path=str(tmp_path / "no.env"))
        assert reloaded.secrets.feishu_webhook_url == valid_hook
        assert reloaded.secrets.feishu_secret == "my-feishu-sign-key"

        # 4. 清空后台配置后恢复未配置状态
        clear_resp = client.put(
            "/api/v1/config/notifiers/secrets",
            json={"clear_feishu": True},
        )
        assert clear_resp.status_code == 200
        assert clear_resp.json()["secrets_status"]["has_feishu_webhook"] is False
    finally:
        storage.close()
