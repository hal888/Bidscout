"""项目工作台、投标跟进与多 Skill 提案重写 API 路由。"""

import hashlib
import re
import time
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import unquote, urlparse

import httpx
from bs4 import BeautifulSoup
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from loguru import logger

from src.ai.analyzer import AIJobAnalyzer
from src.api.deps import AppRuntime, get_runtime, verify_api_auth
from src.api.security import UnsafeUrlError, safe_fetch_public_html
from src.api.schemas import (
    BatchImportJobsRequest,
    BatchImportJobsResponse,
    BidUpdateRequest,
    JobDetailOut,
    JobListResponse,
    ManualImportJobRequest,
    ParseUrlRequest,
    ParseUrlResponse,
    ProposalVariantOut,
    RewriteProposalRequest,
)
from src.filters.rule_filter import RuleFilter
from src.main import build_notifiers
from src.models import JobItem
from src.pipeline import RadarPipeline
from src.sources.freelancer_api import FreelancerApiSource

router = APIRouter(
    prefix="/api/v1/jobs",
    tags=["Jobs"],
    dependencies=[Depends(verify_api_auth)],
)


@router.get("", response_model=JobListResponse)
def list_jobs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    tab: Optional[str] = Query(default=None, description="快捷视角: inbox / notified / active_bids / all"),
    platform: Optional[str] = Query(default=None),
    job_status: Optional[str] = Query(default=None, alias="status"),
    bid_status: Optional[str] = Query(default=None),
    proposal_skill: Optional[str] = Query(default=None),
    min_score: Optional[int] = Query(default=None, ge=0, le=100),
    q: Optional[str] = Query(default=None, description="按标题/摘要/技能/国家关键词搜索"),
    start_date: Optional[str] = Query(default=None, description="按东八区自然日起始筛选 (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(default=None, description="按东八区自然日截止筛选 (YYYY-MM-DD)"),
    sort_by: str = Query(
        default="score_desc",
        description="排序方式: score_desc（按分数倒序） / published_desc（按源发布时间倒序）",
    ),
    runtime: AppRuntime = Depends(get_runtime),
) -> JobListResponse:
    """分页筛选项目列表，供接单工作台与移动端列表视图使用。"""
    try:
        result = runtime.storage.list_jobs(
            page=page,
            page_size=page_size,
            tab=tab,
            platform=platform,
            status=job_status,
            bid_status=bid_status,
            proposal_skill=proposal_skill,
            min_score=min_score,
            query=q,
            start_date=start_date,
            end_date=end_date,
            sort_by=sort_by,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"日期格式无效（应为 YYYY-MM-DD）: {exc}",
        ) from exc
    return JobListResponse.model_validate(result)


@router.get("/{job_id}", response_model=JobDetailOut)
def get_job_detail(
    job_id: int,
    runtime: AppRuntime = Depends(get_runtime),
) -> JobDetailOut:
    """获取单个项目完整详情及历史 Skill 重写提案变体。"""
    item = runtime.storage.get_job_by_id(job_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return JobDetailOut.model_validate(item)


@router.patch("/{job_id}/bid", response_model=JobDetailOut)
def update_job_bid(
    job_id: int,
    payload: BidUpdateRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> JobDetailOut:
    """更新项目的投标跟进状态、报价与沟通备注。"""
    updated = runtime.storage.update_bid_status(
        job_id=job_id,
        bid_status=payload.bid_status,
        bid_amount=payload.bid_amount,
        bid_notes=payload.bid_notes,
    )
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return JobDetailOut.model_validate(updated)


@router.post("/{job_id}/rewrite", response_model=ProposalVariantOut)
def rewrite_job_proposal(
    job_id: int,
    payload: RewriteProposalRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> ProposalVariantOut:
    """使用指定竞标 Skill 即时重写该项目的英文提案与译文，便于横向 A/B 对比。"""
    record = runtime.storage.get_job_by_id(job_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    if not runtime.config.secrets.llm_api_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="未配置 LLM_API_KEY，无法调用大模型重写提案",
        )

    # 用户在详情页显式选择某 Skill 重写时，强制覆盖该次调用的分平台默认映射
    ai_cfg = runtime.config.ai.model_copy(
        update={
            "proposal_skill": payload.proposal_skill,
            "platform_skills": {record["platform"]: payload.proposal_skill},
        }
    )
    analyzer = AIJobAnalyzer(
        ai_cfg,
        runtime.config.secrets,
        usage_recorder=runtime.storage.record_ai_usage,
    )

    job_model = JobItem(
        platform=record["platform"],
        external_id=record["external_id"],
        title=record["title"],
        description=record.get("description") or record.get("summary_zh") or record["title"],
        url=record["url"],
        skills=record.get("skills") or [],
        bid_count=record.get("bid_count"),
        payment_verified=record.get("payment_verified"),
        client_country=record.get("client_country"),
    )
    analysis = analyzer.analyze(job_model)
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="大模型重写提案失败，请检查模型配置或稍后重试",
        )

    saved = runtime.storage.save_proposal_variant(
        job_id=job_id,
        skill_name=analysis.proposal_skill or payload.proposal_skill,
        proposal_en=analysis.proposal_en,
        proposal_translation=analysis.proposal_translation,
        translation_language=analysis.proposal_translation_language or "中文",
        match_score=analysis.match_score,
        apply_to_job=payload.apply_to_job,
    )
    return ProposalVariantOut.model_validate(saved)


@router.post("/parse-url", response_model=ParseUrlResponse)
def parse_job_url(
    payload: ParseUrlRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> ParseUrlResponse:
    """
    根据项目链接尝试自动提取标题、正文、预算与技能：
    - Freelancer.com：调用官方 REST API 精准拉取完整信息；
    - Upwork / 猿急送：识别平台与 URL 标题（因反爬保护不强行抓取，引导使用整页一键粘贴）；
    - 其他公开网页：礼貌抓取并提取页面标题与正文文本。
    """
    raw_url = payload.url.strip()
    parsed_url = urlparse(raw_url)
    host = (parsed_url.netloc or "").lower()
    path = parsed_url.path or ""

    # 1. Upwork 链接：识别平台与 URL 中的项目标题片段
    if "upwork.com" in host:
        slug_title = ""
        m = re.search(r"/jobs/([^/_?]+)", path)
        if m:
            slug_title = unquote(m.group(1)).replace("-", " ").strip()
        return ParseUrlResponse(
            platform="upwork",
            url=raw_url.split("?")[0],
            title=slug_title,
            fetched=False,
            message="Upwork 页面启用了反爬验证，无法后台直拉正文。已自动识别平台与标题，请在原页面 Cmd+A → Cmd+C 复制整页文本，粘贴到「整页一键粘贴」框即可自动拆解！",
        )

    # 2. 猿急送链接：识别平台并引导整页粘贴
    if "yuanjisong.com" in host:
        return ParseUrlResponse(
            platform="yuanjisong",
            url=raw_url.split("?")[0],
            fetched=False,
            message="猿急送页面启用了反爬网关，无法后台直拉正文。已自动识别平台，请在原页面 Cmd+A → Cmd+C 复制整页文本，粘贴到「整页一键粘贴」框即可自动拆解！",
        )

    # 2.5 小红书链接：识别平台并引导使用 Chrome 剪藏助手或整页粘贴（零封号风险）
    if "xiaohongshu.com" in host or "xhslink.com" in host:
        return ParseUrlResponse(
            platform="xiaohongshu",
            url=raw_url.split("?")[0],
            fetched=False,
            message="小红书需要登录态与签名校验，推荐使用 Chrome「BidScout 剪藏助手」在笔记详情页一键导入（自动提取标题/正文/话题标签/IP属地，0封号风险），或直接粘贴笔记文本到下方导入！",
        )

    # 3. Freelancer.com 链接：走官方 REST API 精准提取完整项目信息
    if "freelancer.com" in host:
        clean_path = path.strip("/")
        api_params: list[tuple[str, object]] = [
            ("full_description", "true"),
            ("job_details", "true"),
            ("user_details", "true"),
            ("user_status", "true"),
            ("user_country_details", "true"),
            ("location_details", "true"),
        ]
        id_match = re.search(r"/projects/(\d+)(?:/|$)", path)
        seo_match = re.search(r"/projects/(.+?)(?:/details|/proposals|$)", path)
        if id_match:
            api_params.append(("projects[]", int(id_match.group(1))))
        elif seo_match:
            seo_url = seo_match.group(1).strip("/")
            api_params.append(("seo_urls[]", seo_url))
        else:
            return ParseUrlResponse(
                platform="freelancer",
                url=raw_url,
                fetched=False,
                message="未能从该 Freelancer 链接中识别项目路径，请确认是具体项目详情页链接。",
            )

        headers = {"Accept": "application/json", "User-Agent": "BidScout/1.0"}
        if runtime.config.secrets.freelancer_oauth_token:
            headers["freelancer-oauth-v1"] = runtime.config.secrets.freelancer_oauth_token

        try:
            resp = httpx.get(
                "https://www.freelancer.com/api/projects/0.1/projects/",
                params=api_params,
                headers=headers,
                timeout=15.0,
            )
            resp.raise_for_status()
            data = resp.json().get("result") or {}
            projects = data.get("projects") or []
            users_map = data.get("users") or {}
            if projects:
                source = FreelancerApiSource(
                    runtime.config.sources.freelancer,
                    runtime.config.secrets.freelancer_oauth_token,
                )
                item = source._parse_project(projects[0], users_map)
                if item:
                    return ParseUrlResponse(
                        platform="freelancer",
                        url=item.url,
                        title=item.title,
                        description=item.description,
                        budget_text=item.format_budget(),
                        client_country=item.client_country,
                        skills=item.skills,
                        fetched=True,
                        message="已通过 Freelancer 官方 API 自动提取完整项目信息！",
                    )
        except Exception as exc:
            return ParseUrlResponse(
                platform="freelancer",
                url=raw_url,
                fetched=False,
                message=f"Freelancer API 拉取失败（{exc}），可改用下方整页粘贴模式导入。",
            )

    # 4. 其他公开网页：经 SSRF 校验后礼貌抓取 HTML 提取标题与正文
    platform = "eleduck" if "eleduck.com" in host else "manual"
    try:
        status_code, final_url, html_text = safe_fetch_public_html(
            raw_url,
            headers={"User-Agent": "BidScout/1.0 (+https://github.com/Bidscout)"},
            timeout=12.0,
        )
        if status_code != 200:
            return ParseUrlResponse(
                platform=platform,
                url=final_url,
                fetched=False,
                message=f"目标页面返回 HTTP {status_code}（可能存在访问限制），请直接复制页面文本粘贴到下方导入。",
            )
        soup = BeautifulSoup(html_text, "html.parser")
        for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
            tag.decompose()
        h1 = soup.find("h1")
        page_title = (
            h1.get_text(" ", strip=True)
            if h1 and h1.get_text(" ", strip=True)
            else (soup.title.string.strip() if soup.title and soup.title.string else "")
        )
        body_text = soup.get_text("\n", strip=True)
        lines = [line.strip() for line in body_text.splitlines() if line.strip()]
        clean_body = "\n".join(lines)[:3500]
        return ParseUrlResponse(
            platform=platform,
            url=raw_url,
            title=page_title[:200],
            description=clean_body,
            fetched=bool(clean_body),
            message="已自动提取网页标题与正文，请核对后点击导入！" if clean_body else "未提取到有效正文，请手动粘贴。",
        )
    except UnsafeUrlError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"链接未通过安全校验: {exc}",
        ) from exc
    except Exception as exc:
        return ParseUrlResponse(
            platform=platform,
            url=raw_url,
            fetched=False,
            message=f"链接访问失败（{exc}），请直接复制页面文本粘贴到下方导入。",
        )


@router.post("/import", response_model=JobDetailOut)
def import_manual_job(
    payload: ManualImportJobRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> JobDetailOut:
    """
    手动快速导入外部平台项目（支持结构化表单与整页一键粘贴模式），
    自动入库并按所选竞标 Skill 调用大模型打分与生成完整英文提案及译文。
    """
    clean_platform = payload.platform.strip().lower() or "manual"
    clean_url = payload.url.strip()
    clean_title = payload.title.strip()
    clean_desc = payload.description.strip()
    budget_text = (payload.budget_text or "").strip() or None
    client_country = (payload.client_country or "").strip() or None
    skills = [s.strip() for s in payload.skills if s and s.strip()]

    explicit_skill = (payload.proposal_skill or "").strip()
    analyzer: Optional[AIJobAnalyzer] = None
    if runtime.config.ai.enabled and runtime.config.secrets.llm_api_key:
        if explicit_skill:
            # 用户在导入弹窗/插件中明确指定了 Skill 时，优先尊重手动选择
            ai_cfg = runtime.config.ai.model_copy(
                update={
                    "proposal_skill": explicit_skill,
                    "platform_skills": {clean_platform: explicit_skill},
                }
            )
        else:
            # 未指定时，按 ai.platform_skills[platform] → 全局默认自动路由
            ai_cfg = runtime.config.ai
        analyzer = AIJobAnalyzer(
        ai_cfg,
        runtime.config.secrets,
        usage_recorder=runtime.storage.record_ai_usage,
    )

    # 整页一键粘贴模式或未填标题时，自动从原始粘贴文本抽取结构化元信息
    if payload.auto_extract or not clean_title:
        if analyzer is not None:
            extracted = analyzer.extract_job_metadata(clean_desc)
            if not clean_title:
                clean_title = str(extracted.get("title") or "").strip()
            if not budget_text and extracted.get("budget_text"):
                budget_text = str(extracted["budget_text"]).strip()
            if not client_country and extracted.get("client_country"):
                client_country = str(extracted["client_country"]).strip()
            if not skills and isinstance(extracted.get("skills"), list):
                skills = [str(s).strip() for s in extracted["skills"] if str(s).strip()]
            if extracted.get("clean_description"):
                clean_desc = str(extracted["clean_description"]).strip()
        if not clean_title:
            first_line = next((ln.strip() for ln in clean_desc.splitlines() if ln.strip()), "导入项目")
            clean_title = first_line[:120]

    # 生成稳定的 external_id（Upwork 提取 ~...，小红书提取笔记 ID，其余哈希去重）
    upwork_match = re.search(r"(~[0-9a-zA-Z]+)", clean_url) if clean_url else None
    xhs_match = (
        re.search(r"/(?:explore|discovery/item)/([0-9a-zA-Z]+)", clean_url)
        if clean_url and clean_platform == "xiaohongshu"
        else None
    )
    if upwork_match:
        external_id = upwork_match.group(1)
    elif xhs_match:
        external_id = f"xhs-{xhs_match.group(1)}"
    else:
        seed = clean_url or f"{clean_platform}:{clean_title}:{clean_desc[:120]}"
        external_id = f"manual-{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:16]}"

    proactive_platforms = {"xiaohongshu", "reddit", "hackernews", "github_issues"}
    signal_type = "implicit_pain" if clean_platform in proactive_platforms else "job_board"

    job_model = JobItem(
        platform=clean_platform,
        external_id=external_id,
        title=clean_title,
        description=clean_desc,
        url=clean_url or f"manual://{clean_platform}/{external_id}",
        skills=skills,
        client_country=client_country,
        signal_type=signal_type,
        published_at=datetime.now(timezone.utc),
    )

    analysis = None
    if payload.run_ai and analyzer is not None:
        analysis = analyzer.analyze(job_model)

    # 若用户勾选了高分同步推送且满足分数阈值，自动触发已启用的群机器人推送
    notified = False
    if (
        payload.notify_high_score
        and analysis is not None
        and analysis.match_score >= runtime.config.ai.min_push_score
    ):
        for notifier in build_notifiers(runtime.config):
            if notifier.send(job_model, analysis):
                notified = True

    job_id = runtime.storage.save_job(
        job_model,
        status="notified",
        analysis=analysis,
        notified=notified,
        budget_text_override=budget_text,
    )
    detail = runtime.storage.get_job_by_id(job_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="导入保存失败",
        )
    return JobDetailOut.model_validate(detail)


def _build_stable_external_id(platform: str, url: str, title: str, desc: str) -> str:
    """按平台特征生成稳定的跨页去重 ID（支持 Upwork / 猿急送 / 小红书 / 通用链接）。"""
    upwork_match = re.search(r"(~[0-9a-zA-Z]+)", url) if url else None
    yjs_match = (
        re.search(r"/job/(\d+)", url)
        if url and platform == "yuanjisong"
        else None
    )
    xhs_match = (
        re.search(r"/(?:explore|discovery/item)/([0-9a-zA-Z]+)", url)
        if url and platform == "xiaohongshu"
        else None
    )
    if upwork_match:
        return upwork_match.group(1)
    if yjs_match:
        return f"yjs-{yjs_match.group(1)}"
    if xhs_match:
        return f"xhs-{xhs_match.group(1)}"
    seed = url or f"{platform}:{title}:{desc[:120]}"
    return f"manual-{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:16]}"


def _run_batch_import_pipeline(
    runtime: AppRuntime,
    jobs_with_budget: list[tuple[JobItem, Optional[str]]],
    proposal_skill: Optional[str],
    apply_l1_filter: bool,
    notify_high_score: bool,
) -> None:
    """
    后台异步执行批量导入的两阶段省 Token 管道（L1 初筛 → L2a 批量快筛 → L2b 仅高分单写提案），
    避免列表页一次导入 10-30 条时阻塞 HTTP 请求触发 Nginx 504 超时。
    """
    from src.config import load_config

    try:
        # 实时同步磁盘最新配置与机器人凭证，防止手动改过 config.yaml 后 Web 进程内存陈旧
        cfg = load_config(config_path=runtime.config_path)
    except Exception:
        cfg = runtime.config

    explicit_skill = (proposal_skill or "").strip()
    if explicit_skill:
        ai_cfg = cfg.ai.model_copy(update={"proposal_skill": explicit_skill})
    else:
        ai_cfg = cfg.ai

    analyzer = (
        AIJobAnalyzer(
            ai_cfg,
            cfg.secrets,
            usage_recorder=runtime.storage.record_ai_usage,
        )
        if cfg.secrets.llm_api_key
        else None
    )
    rule_filter = RuleFilter(cfg.filters) if apply_l1_filter else None
    notifiers = build_notifiers(cfg) if notify_high_score else []
    logger.info(
        f"[BatchImport] 开始后台处理 {len(jobs_with_budget)} 条新项目 | "
        f"notify_high_score={notify_high_score} | 已启用推送渠道={[n.name for n in notifiers]} | "
        f"min_push_score={cfg.ai.min_push_score}"
    )
    if notify_high_score and not notifiers:
        logger.warning(
            "[BatchImport] 已勾选高分推送，但未检测到任何已启用的推送渠道，请检查「规则与配置」中的推送开关与机器人凭证"
        )

    l1_passed: list[tuple[JobItem, Optional[str]]] = []
    for job, budget_override in jobs_with_budget:
        try:
            if runtime.storage.exists(job.platform, job.external_id):
                continue
            if rule_filter is not None:
                passed, reason = rule_filter.check(job)
                if not passed:
                    runtime.storage.save_job(
                        job,
                        status="filtered_l1",
                        reject_reason=reason,
                        budget_text_override=budget_override,
                    )
                    continue
            l1_passed.append((job, budget_override))
        except Exception as exc:
            logger.warning(f"[BatchImport] L1 预处理异常 ({job.title[:40]}): {exc}")

    if not l1_passed:
        runtime.storage.refresh_top_skills(limit=50)
        return

    if analyzer is None:
        for job, budget_override in l1_passed:
            runtime.storage.save_job(
                job,
                status="notified",
                notified=False,
                budget_text_override=budget_override,
            )
        runtime.storage.refresh_top_skills(limit=50)
        return

    # L2a 连续轻量打分（最大化命中前缀缓存），仅高分单进入 L2b 写提案
    winners: list[tuple[JobItem, Optional[str], object]] = []
    for job, budget_override in l1_passed:
        try:
            screening = analyzer.screen(job)
            if screening is None:
                runtime.storage.save_job(
                    job,
                    status="ai_failed",
                    reject_reason="批量快筛调用失败",
                    budget_text_override=budget_override,
                )
                continue
            if screening.match_score < cfg.ai.min_push_score:
                runtime.storage.save_job(
                    job,
                    status="filtered_ai",
                    reject_reason=f"AI评分低于阈值 ({screening.match_score})",
                    analysis=screening,
                    budget_text_override=budget_override,
                )
                continue
            winners.append((job, budget_override, screening))
        except Exception as exc:
            logger.warning(f"[BatchImport] L2a 快筛异常 ({job.title[:40]}): {exc}")

    for idx, (job, budget_override, screening) in enumerate(winners):
        try:
            analysis = analyzer.generate_proposal(job, screening)  # type: ignore[arg-type]
            if analysis is None:
                runtime.storage.save_job(
                    job,
                    status="ai_failed",
                    reject_reason="高分单生成提案失败",
                    analysis=screening,  # type: ignore[arg-type]
                    budget_text_override=budget_override,
                )
                continue

            notified = False
            if notifiers:
                # 批量连续推送多条高分单时适当间隔，避免触发飞书/企微/钉钉群机器人频率限制
                if idx > 0:
                    time.sleep(0.5)
                for notifier in notifiers:
                    if notifier.send(job, analysis):
                        notified = True
                        logger.success(
                            f"[BatchImport] 推送成功 | 渠道={notifier.name} | 分数={analysis.match_score} | 标题={job.title[:50]}"
                        )
                    else:
                        logger.error(
                            f"[BatchImport] 推送失败 | 渠道={notifier.name} | 标题={job.title[:50]}"
                        )
            runtime.storage.save_job(
                job,
                status="notified",
                analysis=analysis,
                notified=notified,
                budget_text_override=budget_override,
            )
        except Exception as exc:
            logger.warning(f"[BatchImport] L2b 写提案异常 ({job.title[:40]}): {exc}")

    runtime.storage.refresh_top_skills(limit=50)
    logger.info(
        f"[BatchImport] 后台批量处理完成：通过 L1={len(l1_passed)} 条，高分生成提案={len(winners)} 条"
    )


@router.post("/import-batch", response_model=BatchImportJobsResponse)
def import_jobs_batch(
    payload: BatchImportJobsRequest,
    background_tasks: BackgroundTasks,
    runtime: AppRuntime = Depends(get_runtime),
) -> BatchImportJobsResponse:
    """
    Chrome 插件列表页一键批量导入接口：
    1. 同步去重（跳过数据库已有项目与本批次内重复项）；
    2. run_ai=False 时立即同步落库；
    3. run_ai=True 时投递后台两阶段省 Token 管道（L1 → L2a 批量快筛 → L2b 高分写提案），
       接口毫秒级返回避免浏览器与 Nginx 504 超时。
    """
    proactive_platforms = {"xiaohongshu", "reddit", "hackernews", "github_issues"}
    accepted_pairs: list[tuple[JobItem, Optional[str]]] = []
    seen_batch_keys: set[tuple[str, str]] = set()
    skipped_dup = 0

    for raw in payload.items:
        clean_platform = raw.platform.strip().lower() or "manual"
        clean_title = raw.title.strip()[:220]
        clean_desc = (raw.description or raw.title).strip()[:3500]
        clean_url = (raw.url or "").strip()
        budget_text = (raw.budget_text or "").strip() or None
        client_country = (raw.client_country or "").strip() or None
        skills = [s.strip() for s in raw.skills if s and s.strip()][:15]

        external_id = _build_stable_external_id(clean_platform, clean_url, clean_title, clean_desc)
        dedup_key = (clean_platform, external_id)
        if dedup_key in seen_batch_keys or runtime.storage.exists(clean_platform, external_id):
            skipped_dup += 1
            continue
        seen_batch_keys.add(dedup_key)

        signal_type = "implicit_pain" if clean_platform in proactive_platforms else "job_board"
        job_model = JobItem(
            platform=clean_platform,
            external_id=external_id,
            title=clean_title,
            description=clean_desc,
            url=clean_url or f"manual://{clean_platform}/{external_id}",
            skills=skills,
            bid_count=raw.bid_count,
            client_country=client_country,
            signal_type=signal_type,
            published_at=datetime.now(timezone.utc),
        )
        accepted_pairs.append((job_model, budget_text))

    if not accepted_pairs:
        return BatchImportJobsResponse(
            total=len(payload.items),
            accepted=0,
            skipped_dup=skipped_dup,
            async_processing=False,
            message=f"所选 {len(payload.items)} 条项目均已在库中（跳过 {skipped_dup} 条重复）。",
        )

    if not payload.run_ai or not runtime.config.secrets.llm_api_key:
        for job, budget_override in accepted_pairs:
            runtime.storage.save_job(
                job,
                status="notified",
                notified=False,
                budget_text_override=budget_override,
            )
        runtime.storage.refresh_top_skills(limit=50)
        return BatchImportJobsResponse(
            total=len(payload.items),
            accepted=len(accepted_pairs),
            skipped_dup=skipped_dup,
            async_processing=False,
            message=f"已直接入库 {len(accepted_pairs)} 条新项目（跳过 {skipped_dup} 条重复）。",
        )

    background_tasks.add_task(
        _run_batch_import_pipeline,
        runtime,
        accepted_pairs,
        payload.proposal_skill,
        payload.apply_l1_filter,
        payload.notify_high_score,
    )
    return BatchImportJobsResponse(
        total=len(payload.items),
        accepted=len(accepted_pairs),
        skipped_dup=skipped_dup,
        async_processing=True,
        message=(
            f"已接收 {len(accepted_pairs)} 条新项目（跳过 {skipped_dup} 条重复），"
            f"正在后台执行 L1+L2 省 Token 精筛，稍后在工作台查看结果。"
        ),
    )

