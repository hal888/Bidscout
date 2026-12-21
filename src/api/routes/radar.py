"""雷达运行监控、手动单轮抓取、日报预览与日志查看 API 路由。"""

from datetime import date
from pathlib import Path
import threading
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.ai.analyzer import AIJobAnalyzer
from src.api.deps import AppRuntime, get_runtime, verify_api_auth
from src.api.schemas import (
    DailySummaryPreviewResponse,
    RadarLogsResponse,
    RadarRunResult,
    RadarStatusResponse,
)
from src.filters.rule_filter import RuleFilter
from src.main import build_notifiers, build_sources
from src.notifiers.base import format_daily_summary_markdown
from src.pipeline import RadarPipeline

router = APIRouter(
    prefix="/api/v1/radar",
    tags=["Radar"],
    dependencies=[Depends(verify_api_auth)],
)

# 防止前端误连点或并发脚本同时触发多轮抓取任务
_radar_run_lock = threading.Lock()


def _find_latest_log_file(log_dir: str) -> Optional[Path]:
    """查找日志目录中按修改时间排序最新的 .log 文件。"""
    root = Path(log_dir)
    if not root.is_dir():
        return None
    logs = sorted(root.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    return logs[0] if logs else None


@router.get("/status", response_model=RadarStatusResponse)
def get_radar_status(runtime: AppRuntime = Depends(get_runtime)) -> RadarStatusResponse:
    """获取雷达当前配置摘要、数据库各状态计数与最新日志文件。"""
    cfg = runtime.config
    enabled_sources: list[str] = []
    if cfg.sources.freelancer.enabled:
        enabled_sources.append("freelancer_api")
    if cfg.sources.email_imap.enabled:
        enabled_sources.append("email_imap")
    if cfg.sources.eleduck.enabled:
        enabled_sources.append("eleduck_api")
    if cfg.sources.v2ex.enabled:
        enabled_sources.append("v2ex_api")
    if cfg.sources.hackernews.enabled:
        enabled_sources.append("hackernews_api")
    if cfg.sources.reddit.enabled:
        enabled_sources.append("reddit_rss")
    if cfg.sources.github_issues.enabled:
        enabled_sources.append("github_issues_api")

    enabled_notifiers: list[str] = []
    if cfg.notifiers.feishu_enabled:
        enabled_notifiers.append("feishu")
    if cfg.notifiers.wecom_enabled:
        enabled_notifiers.append("wecom")
    if cfg.notifiers.dingtalk_enabled:
        enabled_notifiers.append("dingtalk")
    if cfg.notifiers.telegram_enabled:
        enabled_notifiers.append("telegram")

    latest_log = _find_latest_log_file(cfg.storage.log_dir)
    return RadarStatusResponse(
        db_stats=runtime.storage.get_stats(),
        enabled_sources=enabled_sources,
        enabled_notifiers=enabled_notifiers,
        active_skill=cfg.ai.proposal_skill,
        latest_log_file=str(latest_log) if latest_log else None,
    )


@router.get("/logs", response_model=RadarLogsResponse)
def get_radar_logs(
    lines: int = Query(default=120, ge=10, le=500),
    runtime: AppRuntime = Depends(get_runtime),
) -> RadarLogsResponse:
    """读取最新运行日志的尾部 N 行。"""
    latest_log = _find_latest_log_file(runtime.config.storage.log_dir)
    if latest_log is None:
        return RadarLogsResponse(log_file=None, lines=[])
    all_lines = latest_log.read_text(encoding="utf-8", errors="replace").splitlines()
    return RadarLogsResponse(
        log_file=str(latest_log),
        lines=all_lines[-lines:],
    )


@router.get("/daily-summary/preview", response_model=DailySummaryPreviewResponse)
def preview_daily_summary(
    summary_date: Optional[str] = Query(default=None, description="可选日期 YYYY-MM-DD，默认东八区昨天"),
    runtime: AppRuntime = Depends(get_runtime),
) -> DailySummaryPreviewResponse:
    """生成并返回指定日期（默认昨日）的采集总结 Markdown 预览。"""
    target_dt: Optional[date] = None
    if summary_date and summary_date.strip():
        try:
            target_dt = date.fromisoformat(summary_date.strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="日期格式无效，应为 YYYY-MM-DD",
            ) from exc

    summary = runtime.storage.get_daily_summary(
        target_date=target_dt,
        top_jobs=runtime.config.daily_summary.top_jobs,
        top_skills=runtime.config.daily_summary.top_skills,
    )
    return DailySummaryPreviewResponse(
        date_str=summary["date_str"],
        title=f"📊 BidScout 每日采集总结 | {summary['date_str']}",
        markdown=format_daily_summary_markdown(summary),
    )


@router.post("/run-once", response_model=RadarRunResult)
def trigger_radar_run_once(
    dry_run: bool = Query(default=False, description="演练模式：仅入库去重，不调 AI 也不推送"),
    runtime: AppRuntime = Depends(get_runtime),
) -> RadarRunResult:
    """手动立即触发一轮数据源采集与过滤/AI 分析管道（带防并发重入互斥锁）。"""
    if not _radar_run_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="当前已有一轮采集任务正在执行，请稍后再试",
        )
    try:
        cfg = runtime.config
        sources = build_sources(cfg)
        if not sources:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="未启用任何数据源，请先在配置中心开启 Freelancer 或 Email IMAP",
            )

        rule_filter = RuleFilter(cfg.filters)
        analyzer = (
            AIJobAnalyzer(cfg.ai, cfg.secrets, usage_recorder=runtime.storage.record_ai_usage)
            if cfg.ai.enabled
            else None
        )
        notifiers = build_notifiers(cfg)
        pipeline = RadarPipeline(
            config=cfg,
            storage=runtime.storage,
            rule_filter=rule_filter,
            analyzer=analyzer,
            notifiers=notifiers,
            dry_run=dry_run,
        )

        sources_run: list[str] = []
        stats_by_source: dict[str, dict[str, int]] = {}
        for source, _ in sources:
            sources_run.append(source.name)
            jobs = source.fetch_jobs()
            if jobs:
                stats_by_source[source.name] = pipeline.process_batch(jobs)
            else:
                stats_by_source[source.name] = {
                    "total": 0,
                    "skipped_dup": 0,
                    "dry_run_saved": 0,
                    "filtered_l1": 0,
                    "filtered_ai": 0,
                    "notified": 0,
                    "quiet_skipped": 0,
                    "failed": 0,
                }

        return RadarRunResult(sources_run=sources_run, stats_by_source=stats_by_source)
    finally:
        _radar_run_lock.release()

