"""可视化规则与配置中心 API（支持强校验保存 config.yaml 与一键测试推送）。"""

import os
from pathlib import Path
from urllib.parse import urlparse

import yaml
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError

from src.api.deps import AppRuntime, get_runtime, verify_api_auth
from src.api.schemas import (
    BusinessConfigPayload,
    ConfigResponse,
    NotifierSecretsUpdatePayload,
    NotifierTestResponse,
    NotifierTestResultItem,
    SecretsStatusOut,
)
from src.api.security import UnsafeUrlError, validate_public_http_url
from src.config import (
    AppConfig,
    atomic_write_text,
    load_notifier_secrets_file,
    save_notifier_secrets_file,
)
from src.main import build_notifiers

router = APIRouter(
    prefix="/api/v1/config",
    tags=["Config"],
    dependencies=[Depends(verify_api_auth)],
)


def _mask_url(raw_url: str) -> str:
    """对 Webhook URL 做脱敏预览（仅保留协议+域名与末尾 4 位字符，绝不返回完整密钥）。"""
    text = (raw_url or "").strip()
    if not text:
        return ""
    parsed = urlparse(text)
    tail = text[-4:] if len(text) >= 8 else "****"
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}/...{tail}"
    return f"***{tail}"


def _mask_short(raw_val: str) -> str:
    """对 Chat ID 等短标识做脱敏预览。"""
    text = (raw_val or "").strip()
    if not text:
        return ""
    if len(text) <= 4:
        return "****"
    return f"{text[:2]}***{text[-2:]}"


def _build_secrets_status(config: AppConfig) -> SecretsStatusOut:
    """汇总 .env 与后台热配置的敏感密钥就绪状态及脱敏预览（绝不返回明文密钥）。"""
    s = config.secrets
    return SecretsStatusOut(
        has_llm_api_key=bool(s.llm_api_key),
        llm_model=s.llm_model,
        has_freelancer_token=bool(s.freelancer_oauth_token),
        has_github_token=bool(s.github_token),
        has_imap_credentials=bool(s.imap_host and s.imap_user and s.imap_password),
        has_wecom_webhook=bool(s.wecom_webhook_url),
        has_dingtalk_webhook=bool(s.dingtalk_webhook_url),
        has_dingtalk_secret=bool(s.dingtalk_secret),
        has_feishu_webhook=bool(s.feishu_webhook_url),
        has_feishu_secret=bool(s.feishu_secret),
        has_telegram_bot=bool(s.telegram_bot_token and s.telegram_chat_id),
        feishu_webhook_masked=_mask_url(s.feishu_webhook_url),
        wecom_webhook_masked=_mask_url(s.wecom_webhook_url),
        dingtalk_webhook_masked=_mask_url(s.dingtalk_webhook_url),
        telegram_chat_id_masked=_mask_short(s.telegram_chat_id),
    )


def _to_config_response(runtime: AppRuntime) -> ConfigResponse:
    """组装配置中心完整响应对象。"""
    cfg = runtime.config
    return ConfigResponse(
        config_path=runtime.config_path,
        scheduler=cfg.scheduler.model_dump(),
        sources=cfg.sources.model_dump(),
        filters=cfg.filters.model_dump(),
        ai=cfg.ai.model_dump(),
        notifiers=cfg.notifiers.model_dump(),
        daily_summary=cfg.daily_summary.model_dump(),
        secrets_status=_build_secrets_status(cfg),
    )


@router.get("", response_model=ConfigResponse)
def get_config(runtime: AppRuntime = Depends(get_runtime)) -> ConfigResponse:
    """获取当前全部业务配置及密钥就绪状态。"""
    return _to_config_response(runtime)


@router.put("", response_model=ConfigResponse)
def update_config(
    payload: BusinessConfigPayload,
    runtime: AppRuntime = Depends(get_runtime),
) -> ConfigResponse:
    """
    校验并保存更新后的业务配置到 config.yaml，同时热更新内存中的配置对象。
    """
    # 安全加固：锁定服务端敏感文件路径字段，禁止通过 Web 接口篡改 profile_path / skills_dir / storage
    safe_ai_payload = dict(payload.ai)
    safe_ai_payload["profile_path"] = runtime.config.ai.profile_path
    safe_ai_payload["skills_dir"] = runtime.config.ai.skills_dir

    merged_dict = {
        "scheduler": payload.scheduler,
        "sources": payload.sources,
        "filters": payload.filters,
        "ai": safe_ai_payload,
        "notifiers": payload.notifiers,
        "storage": runtime.config.storage.model_dump(),
        "daily_summary": payload.daily_summary,
        "secrets": runtime.config.secrets.model_dump(),
    }
    try:
        validated = AppConfig.model_validate(merged_dict)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"配置校验失败: {exc.errors()}",
        ) from exc

    # 持久化写入 YAML（不包含 secrets）
    yaml_payload = {
        "scheduler": validated.scheduler.model_dump(),
        "sources": validated.sources.model_dump(),
        "filters": validated.filters.model_dump(),
        "ai": validated.ai.model_dump(),
        "notifiers": validated.notifiers.model_dump(),
        "storage": validated.storage.model_dump(),
        "daily_summary": validated.daily_summary.model_dump(),
    }
    cfg_file = Path(runtime.config_path)
    atomic_write_text(
        cfg_file,
        yaml.safe_dump(yaml_payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    runtime.config = validated
    return _to_config_response(runtime)


@router.put("/notifiers/secrets", response_model=ConfigResponse)
def update_notifier_secrets(
    payload: NotifierSecretsUpdatePayload,
    runtime: AppRuntime = Depends(get_runtime),
) -> ConfigResponse:
    """
    在线更新群机器人 Webhook 与签名密钥：
    1. 对所有 Webhook URL 执行公网安全校验（防 SSRF）；
    2. 原子持久化至 config/notifiers.secrets.yaml（权限 0600，不纳入 Git）；
    3. 立即热更新 Web 进程内存（可马上点击“发送测试推送”），且后台采集容器 10 秒内自动热重载生效。
    """
    # 1. 校验用户提交的 Webhook URL 合法性与公网安全性
    for label, raw_url in (
        ("飞书 Webhook", payload.feishu_webhook_url),
        ("企业微信 Webhook", payload.wecom_webhook_url),
        ("钉钉 Webhook", payload.dingtalk_webhook_url),
    ):
        cleaned = (raw_url or "").strip()
        if cleaned:
            try:
                validate_public_http_url(cleaned)
            except UnsafeUrlError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"{label} 地址未通过安全校验: {exc}",
                ) from exc

    # 2. 合并现有文件覆盖项（留空保持不变，显式 clear_* 则清空）
    overrides = load_notifier_secrets_file(runtime.config_path)

    if payload.clear_feishu:
        overrides.pop("feishu_webhook_url", None)
        overrides.pop("feishu_secret", None)
    if payload.clear_wecom:
        overrides.pop("wecom_webhook_url", None)
    if payload.clear_dingtalk:
        overrides.pop("dingtalk_webhook_url", None)
        overrides.pop("dingtalk_secret", None)
    if payload.clear_telegram:
        overrides.pop("telegram_bot_token", None)
        overrides.pop("telegram_chat_id", None)

    direct_updates = {
        "feishu_webhook_url": payload.feishu_webhook_url,
        "feishu_secret": payload.feishu_secret,
        "wecom_webhook_url": payload.wecom_webhook_url,
        "dingtalk_webhook_url": payload.dingtalk_webhook_url,
        "dingtalk_secret": payload.dingtalk_secret,
        "telegram_bot_token": payload.telegram_bot_token,
        "telegram_chat_id": payload.telegram_chat_id,
    }
    for key, val in direct_updates.items():
        cleaned = (val or "").strip()
        if cleaned:
            overrides[key] = cleaned

    save_notifier_secrets_file(runtime.config_path, overrides)

    # 3. 同步热更新 Web 运行时内存中的 secrets（文件覆盖优先，清空后回退 .env）
    env_fallback_map = {
        "wecom_webhook_url": "WECOM_WEBHOOK_URL",
        "dingtalk_webhook_url": "DINGTALK_WEBHOOK_URL",
        "dingtalk_secret": "DINGTALK_SECRET",
        "feishu_webhook_url": "FEISHU_WEBHOOK_URL",
        "feishu_secret": "FEISHU_SECRET",
        "telegram_bot_token": "TELEGRAM_BOT_TOKEN",
        "telegram_chat_id": "TELEGRAM_CHAT_ID",
    }
    updated_secrets = runtime.config.secrets.model_copy(
        update={
            field: overrides.get(field) or os.getenv(env_name, "").strip()
            for field, env_name in env_fallback_map.items()
        }
    )
    runtime.config = runtime.config.model_copy(update={"secrets": updated_secrets})
    return _to_config_response(runtime)


@router.post("/notifiers/test", response_model=NotifierTestResponse)
def test_notifiers(runtime: AppRuntime = Depends(get_runtime)) -> NotifierTestResponse:
    """向当前所有已启用的推送渠道发送一条连通性测试消息。"""
    notifiers = build_notifiers(runtime.config)
    if not notifiers:
        return NotifierTestResponse(
            results=[
                NotifierTestResultItem(
                    channel="none",
                    success=False,
                    message="未启用任何推送渠道，请先在配置中打开至少一个渠道开关。",
                )
            ]
        )

    title = "✅ BidScout 推送连通性测试"
    content = (
        "**状态**：配置正常，推送链路已打通！\n"
        f"**当前默认竞标 Skill**：`{runtime.config.ai.proposal_skill}`\n"
        f"**提案译文语言**：`{runtime.config.ai.proposal_translation_language or '未开启'}`"
    )
    results: list[NotifierTestResultItem] = []
    for notifier in notifiers:
        ok = notifier.send_text(title, content)
        results.append(
            NotifierTestResultItem(
                channel=notifier.name,
                success=ok,
                message="测试消息发送成功" if ok else "发送失败，请检查 .env 中的 Webhook / Token 或网络连通性",
            )
        )
    return NotifierTestResponse(results=results)

