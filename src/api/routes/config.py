"""可视化规则与配置中心 API（支持强校验保存 config.yaml 与一键测试推送）。"""

from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError

from src.api.deps import AppRuntime, get_runtime, verify_api_auth
from src.api.schemas import (
    BusinessConfigPayload,
    ConfigResponse,
    NotifierTestResponse,
    NotifierTestResultItem,
    SecretsStatusOut,
)
from src.config import AppConfig
from src.main import build_notifiers

router = APIRouter(
    prefix="/api/v1/config",
    tags=["Config"],
    dependencies=[Depends(verify_api_auth)],
)


def _build_secrets_status(config: AppConfig) -> SecretsStatusOut:
    """汇总 .env 敏感密钥的配置就绪状态（绝不返回明文密钥）。"""
    s = config.secrets
    return SecretsStatusOut(
        has_llm_api_key=bool(s.llm_api_key),
        llm_model=s.llm_model,
        has_freelancer_token=bool(s.freelancer_oauth_token),
        has_github_token=bool(s.github_token),
        has_imap_credentials=bool(s.imap_host and s.imap_user and s.imap_password),
        has_wecom_webhook=bool(s.wecom_webhook_url),
        has_dingtalk_webhook=bool(s.dingtalk_webhook_url),
        has_feishu_webhook=bool(s.feishu_webhook_url),
        has_telegram_bot=bool(s.telegram_bot_token and s.telegram_chat_id),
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
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    cfg_file.write_text(
        yaml.safe_dump(yaml_payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    runtime.config = validated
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

