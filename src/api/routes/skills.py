"""竞标 Skill 管理与默认 Skill 热切换 API 路由。"""

import re
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException, status

from src.ai.analyzer import list_available_skills
from src.api.deps import AppRuntime, get_runtime, verify_api_auth
from src.api.security import is_path_within
from src.config import atomic_write_text
from src.api.schemas import (
    ActiveSkillUpdateRequest,
    MarkdownDocOut,
    MarkdownDocUpdateRequest,
    SkillInfoOut,
    SkillListResponse,
)

router = APIRouter(
    prefix="/api/v1/skills",
    tags=["Skills"],
    dependencies=[Depends(verify_api_auth)],
)


def _extract_skill_description(skill_file: Path) -> str:
    """从 SKILL.md 的 YAML Frontmatter 中提取 description 简要说明。"""
    text = skill_file.read_text(encoding="utf-8")
    match = re.match(r"^---\s*\n(.*?)\n---", text.lstrip(), flags=re.DOTALL)
    if not match:
        return ""
    try:
        meta = yaml.safe_load(match.group(1)) or {}
        if isinstance(meta, dict) and meta.get("description"):
            return str(meta["description"]).strip()
    except yaml.YAMLError:
        pass
    return ""


@router.get("", response_model=SkillListResponse)
def list_skills(runtime: AppRuntime = Depends(get_runtime)) -> SkillListResponse:
    """列出全部可用竞标 Skill 及当前默认启用项。"""
    skills_dir = runtime.config.ai.skills_dir
    active_skill = runtime.config.ai.proposal_skill
    names = list_available_skills(skills_dir)

    items = []
    for name in names:
        skill_path = Path(skills_dir) / name / "SKILL.md"
        items.append(
            SkillInfoOut(
                name=name,
                description=_extract_skill_description(skill_path),
                is_active=(name == active_skill),
                path=str(skill_path),
            )
        )

    return SkillListResponse(
        active_skill=active_skill,
        skills_dir=skills_dir,
        translation_language=runtime.config.ai.proposal_translation_language,
        items=items,
    )


@router.put("/active", response_model=SkillListResponse)
def set_active_skill(
    payload: ActiveSkillUpdateRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> SkillListResponse:
    """切换当前默认竞标 Skill，并持久化写回 config.yaml。"""
    target = payload.proposal_skill.strip()
    available = list_available_skills(runtime.config.ai.skills_dir)
    # 安全加固：仅允许从已扫描的可用 Skill 白名单中选择，禁止传入任意宿主机文件路径
    if target not in available:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"未找到竞标 Skill '{target}'，可用列表: {available}",
        )

    runtime.config.ai.proposal_skill = target

    # 同步持久化到 YAML 配置文件（若文件存在）
    cfg_file = Path(runtime.config_path)
    if cfg_file.is_file():
        raw_text = cfg_file.read_text(encoding="utf-8")
        if re.search(r"^(\s*proposal_skill\s*:).*$", raw_text, flags=re.MULTILINE):
            updated_text = re.sub(
                r"^(\s*proposal_skill\s*:).*$",
                rf'\1 "{target}"',
                raw_text,
                count=1,
                flags=re.MULTILINE,
            )
            atomic_write_text(cfg_file, updated_text, encoding="utf-8")

    return list_skills(runtime)


def _resolve_safe_skill_file(skills_dir: str, skill_name: str) -> Path:
    """安全解析 Skill 文件路径，防止目录穿越。"""
    clean_name = skill_name.strip()
    if not clean_name or "/" in clean_name or "\\" in clean_name or ".." in clean_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="非法 Skill 名称")
    root = Path(skills_dir).resolve()
    target = (root / clean_name / "SKILL.md").resolve()
    if not is_path_within(target, root):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="非法 Skill 路径")
    if not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"未找到 Skill 文件: {clean_name}",
        )
    return target


@router.get("/profile/doc", response_model=MarkdownDocOut)
def get_profile_doc(runtime: AppRuntime = Depends(get_runtime)) -> MarkdownDocOut:
    """读取本地个人能力画像文件（config/profile.md）。"""
    profile_path = Path(runtime.config.ai.profile_path)
    content = profile_path.read_text(encoding="utf-8") if profile_path.is_file() else ""
    return MarkdownDocOut(name="profile.md", path=str(profile_path), content=content)


@router.put("/profile/doc", response_model=MarkdownDocOut)
def update_profile_doc(
    payload: MarkdownDocUpdateRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> MarkdownDocOut:
    """保存更新后的个人能力画像文件（config/profile.md）。"""
    profile_path = Path(runtime.config.ai.profile_path)
    atomic_write_text(profile_path, payload.content, encoding="utf-8")
    return MarkdownDocOut(name="profile.md", path=str(profile_path), content=payload.content)


@router.get("/{skill_name}/doc", response_model=MarkdownDocOut)
def get_skill_doc(
    skill_name: str,
    runtime: AppRuntime = Depends(get_runtime),
) -> MarkdownDocOut:
    """读取指定竞标 Skill 的完整 SKILL.md 原文。"""
    target = _resolve_safe_skill_file(runtime.config.ai.skills_dir, skill_name)
    return MarkdownDocOut(
        name=skill_name,
        path=str(target),
        content=target.read_text(encoding="utf-8"),
    )


@router.put("/{skill_name}/doc", response_model=MarkdownDocOut)
def update_skill_doc(
    skill_name: str,
    payload: MarkdownDocUpdateRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> MarkdownDocOut:
    """在线保存修改后的指定竞标 Skill（SKILL.md）。"""
    target = _resolve_safe_skill_file(runtime.config.ai.skills_dir, skill_name)
    atomic_write_text(target, payload.content, encoding="utf-8")
    return MarkdownDocOut(name=skill_name, path=str(target), content=payload.content)

