"""
轻量接单雷达主入口与定时调度模块。

支持以下运行模式：
1. 守护进程模式（默认）：python -m src.main
2. 单次执行模式（适合调试或配合系统 Cron）：python -m src.main --once
3. 冷启动初始化模式（存量项目仅入库不刷屏）：python -m src.main --once --dry-run
"""

import argparse
from datetime import date, datetime, timedelta
import signal
import sys
from pathlib import Path
from typing import Optional

from apscheduler.executors.pool import ThreadPoolExecutor as APSchedulerThreadPoolExecutor
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from loguru import logger

from src.ai.analyzer import AIJobAnalyzer
from src.config import AppConfig, load_config
from src.filters.rule_filter import RuleFilter
from src.models import UTC_PLUS_8
from src.notifiers.base import BaseNotifier, format_daily_summary_markdown
from src.notifiers.dingtalk import DingTalkNotifier
from src.notifiers.feishu import FeishuNotifier
from src.notifiers.telegram import TelegramNotifier
from src.notifiers.wecom import WeComNotifier
from src.pipeline import RadarPipeline
from src.scheduler_engine import (
    ConfigHotReloader,
    PriorityPipelineDispatcher,
    SourceCircuitBreaker,
    run_source_with_guard,
    run_sources_concurrently,
)
from src.sources.base import BaseSource
from src.sources.eleduck_api import EleduckApiSource
from src.sources.email_imap import EmailImapSource
from src.sources.freelancer_api import FreelancerApiSource
from src.sources.github_issues_source import GitHubIssuesSource
from src.sources.hn_source import HackerNewsSource
from src.sources.reddit_source import RedditSource
from src.sources.v2ex_api import V2exApiSource
from src.storage import JobStorage


def setup_logging(log_dir: str) -> None:
    """配置控制台与按天轮转的文件日志。"""
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    logger.remove()
    logger.add(
        sys.stdout,
        level="INFO",
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <7}</level> | {message}",
    )
    logger.add(
        str(Path(log_dir) / "bidscout_{time:YYYY-MM-DD}.log"),
        level="DEBUG",
        rotation="00:00",
        retention="14 days",
        encoding="utf-8",
    )


def build_notifiers(config: AppConfig) -> list[BaseNotifier]:
    """根据配置组装已启用的推送渠道实例列表。"""
    notifiers: list[BaseNotifier] = []
    if config.notifiers.wecom_enabled:
        notifiers.append(WeComNotifier(config.secrets.wecom_webhook_url))
    if config.notifiers.dingtalk_enabled:
        notifiers.append(
            DingTalkNotifier(config.secrets.dingtalk_webhook_url, config.secrets.dingtalk_secret)
        )
    if config.notifiers.feishu_enabled:
        notifiers.append(
            FeishuNotifier(config.secrets.feishu_webhook_url, config.secrets.feishu_secret)
        )
    if config.notifiers.telegram_enabled:
        notifiers.append(
            TelegramNotifier(config.secrets.telegram_bot_token, config.secrets.telegram_chat_id)
        )
    return notifiers


def build_sources(config: AppConfig) -> list[tuple[BaseSource, int]]:
    """
    根据配置组装已启用的数据源及其对应的轮询间隔（分钟）。
    """
    sources: list[tuple[BaseSource, int]] = []
    if config.sources.freelancer.enabled:
        sources.append(
            (
                FreelancerApiSource(config.sources.freelancer, config.secrets.freelancer_oauth_token),
                config.scheduler.freelancer_interval_minutes,
            )
        )
    if config.sources.email_imap.enabled:
        sources.append(
            (
                EmailImapSource(config.sources.email_imap, config.secrets),
                config.scheduler.email_interval_minutes,
            )
        )
    if config.sources.eleduck.enabled:
        sources.append(
            (
                EleduckApiSource(config.sources.eleduck),
                config.scheduler.eleduck_interval_minutes,
            )
        )
    if config.sources.v2ex.enabled:
        sources.append(
            (
                V2exApiSource(config.sources.v2ex),
                config.scheduler.v2ex_interval_minutes,
            )
        )
    if config.sources.hackernews.enabled:
        sources.append(
            (
                HackerNewsSource(config.sources.hackernews),
                config.scheduler.hn_interval_minutes,
            )
        )
    if config.sources.reddit.enabled:
        sources.append(
            (
                RedditSource(config.sources.reddit, config.secrets),
                config.scheduler.reddit_interval_minutes,
            )
        )
    if config.sources.github_issues.enabled:
        sources.append(
            (
                GitHubIssuesSource(config.sources.github_issues, config.secrets),
                config.scheduler.github_issues_interval_minutes,
            )
        )
    return sources


def run_source_once(source: BaseSource, pipeline: RadarPipeline) -> None:
    """执行单个数据源的一次采集与管道处理。"""
    logger.info(f"[Scheduler] 开始执行数据源: {source.name}")
    jobs = source.fetch_jobs()
    if not jobs:
        logger.info(f"[Scheduler] 数据源 {source.name} 本轮无新数据")
        return
    pipeline.process_batch(jobs)


def parse_args() -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="BidScout — 轻量接单雷达")
    parser.add_argument(
        "--config",
        default="config/config.yaml",
        help="业务配置文件路径（默认: config/config.yaml）",
    )
    parser.add_argument(
        "--env",
        default=".env",
        help="环境变量文件路径（默认: .env）",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="仅执行一轮采集处理后立即退出",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="冷启动演练模式：将拉取到的项目入库去重，但不调用 AI 与推送",
    )
    parser.add_argument(
        "--stats-skills",
        action="store_true",
        help="统计并输出数据库中已采集项目的官方技能关键字排行后立即退出",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=50,
        help="配合 --stats-skills 使用，指定输出并保存前 N 个高频技能（默认: 50）",
    )
    parser.add_argument(
        "--status",
        default="",
        help="配合 --stats-skills 使用，按项目状态筛选（如 notified / filtered_ai / filtered_l1 / dry_run）",
    )
    parser.add_argument(
        "--platform",
        default="",
        help="配合 --stats-skills 使用，按平台筛选（如 freelancer / upwork_email）；留空则按平台分组展示",
    )
    parser.add_argument(
        "--daily-summary",
        action="store_true",
        help="立即生成并推送昨日（或 --summary-date 指定日期）采集总结后退出（配合 --dry-run 仅打印不推送）",
    )
    parser.add_argument(
        "--summary-date",
        default="",
        help="配合 --daily-summary 使用，指定统计日期（格式 YYYY-MM-DD，默认东八区昨天）",
    )
    return parser.parse_args()


def parse_daily_summary_time(time_str: str) -> tuple[int, int]:
    """
    解析每日总结推送时间字符串（格式 HH:MM，24 小时制）。

    参数：
        time_str: 配置的推送时间字符串，例如 "07:00"

    返回：
        (hour, minute) 元组；若格式非法则回退为默认 (7, 0)
    """
    try:
        hour_str, minute_str = time_str.strip().split(":", maxsplit=1)
        hour, minute = int(hour_str), int(minute_str)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    except (ValueError, AttributeError):
        pass
    logger.warning(f"[DailySummary] 配置时间 '{time_str}' 格式无效，已回退默认 07:00 (UTC+8)")
    return 7, 0


def run_daily_summary(
    config: AppConfig,
    storage: JobStorage,
    notifiers: list[BaseNotifier],
    target_date: Optional[date] = None,
    dry_run: bool = False,
) -> dict:
    """
    汇总昨日（或指定日期）采集的项目数据，并推送至所有已启用渠道。

    参数：
        config: 全局应用配置
        storage: SQLite 存储实例
        notifiers: 已启用的推送渠道列表
        target_date: 可选统计日期（默认东八区昨天）
        dry_run: 若为 True，仅输出总结内容到控制台，不实际发送推送

    返回：
        JobStorage.get_daily_summary() 返回的统计字典
    """
    summary = storage.get_daily_summary(
        target_date=target_date,
        top_jobs=config.daily_summary.top_jobs,
        top_skills=config.daily_summary.top_skills,
    )
    title = f"📊 BidScout 每日采集总结 | {summary['date_str']}"
    content = format_daily_summary_markdown(summary)

    if dry_run:
        print("=" * 64)
        print(title)
        print("=" * 64)
        print(content)
        return summary

    if not notifiers:
        logger.warning("[DailySummary] 未启用任何推送渠道，跳过日报推送")
        return summary

    success_count = 0
    for notifier in notifiers:
        if notifier.send_text(title, content):
            success_count += 1
            logger.info(f"[DailySummary] 已通过 {notifier.name} 成功推送 {summary['date_str']} 采集总结")
        else:
            logger.error(f"[DailySummary] 渠道 {notifier.name} 推送每日总结失败")

    logger.info(
        f"[DailySummary] {summary['date_str']} 汇总完成（共 {summary['total']} 条），成功推送渠道数: {success_count}/{len(notifiers)}"
    )
    return summary


def print_skill_stats(
    storage: JobStorage,
    limit: int = 50,
    status: str = "",
    platform: str = "",
) -> None:
    """
    按平台维度格式化打印数据库中的高频技能关键字排行榜，
    并在未限定 status 时自动将各平台 Top N 刷新保存到 skill_stats 表。

    参数：
        storage: SQLite 存储实例
        limit: 每个平台展示与保存前 N 个高频技能（默认 50）
        status: 可选状态过滤条件
        platform: 可选平台过滤条件；为空时按平台分块独立展示
    """
    status_filter = status.strip() or None
    platform_filter = platform.strip() or None

    # 全状态统计时，同步把最新分平台 Top N 持久化写入 skill_stats 表
    saved_counts: dict[str, int] = {}
    if not status_filter:
        saved_counts = storage.refresh_top_skills(limit=limit, platform=platform_filter)

    report = storage.get_skill_stats(
        limit=limit,
        status=status_filter,
        platform=platform_filter,
    )
    by_platform: dict[str, dict] = report["by_platform"]

    scope_parts = [
        f"platform={platform_filter}" if platform_filter else "全部平台（按平台分组）",
        f"status={status_filter}" if status_filter else "全部状态",
    ]
    print("=" * 64)
    print(f"BidScout 技能关键字统计（{' | '.join(scope_parts)}）")
    print(
        f"总项目数: {report['total_jobs']} | 含官方技能标签项目数: {report['jobs_with_skills']}"
    )
    print("=" * 64)

    if not by_platform:
        print("暂无符合条件的项目数据。")
        return

    # 按平台分块输出各自的 Top N 技能排行，避免不同平台的技能命名体系混淆
    for plat_name, plat_report in by_platform.items():
        plat_total = plat_report["total_jobs"]
        plat_with_skills = plat_report["jobs_with_skills"]
        plat_top = plat_report["top_skills"]

        print(
            f"\n[平台: {plat_name}] 总项目数: {plat_total} | 含官方技能标签: {plat_with_skills}"
        )
        print("-" * 64)
        if not plat_top:
            print("  暂无已入库的官方技能标签数据。")
            continue

        for idx, (skill_name, count) in enumerate(plat_top, start=1):
            ratio = (count / plat_with_skills * 100.0) if plat_with_skills else 0.0
            print(f"  {idx:>2}. {skill_name:<32} {count:>4} 次 ({ratio:5.1f}%)")

    if saved_counts:
        print("\n" + "=" * 64)
        print(f"已同步保存至 SQLite 表 skill_stats（每平台 Top {limit}）: {saved_counts}")


def main() -> None:
    """主程序入口函数。"""
    args = parse_args()
    config = load_config(config_path=args.config, env_path=args.env)

    # 若仅查询技能统计，直接读取 SQLite 输出报表并退出，不启动采集与调度
    if args.stats_skills:
        storage = JobStorage(config.storage.db_path)
        try:
            print_skill_stats(
                storage,
                limit=args.top,
                status=args.status,
                platform=args.platform,
            )
        finally:
            storage.close()
        return

    setup_logging(config.storage.log_dir)

    # 若手动触发每日总结，执行一次后立即退出
    if args.daily_summary:
        storage = JobStorage(config.storage.db_path)
        notifiers = build_notifiers(config)
        target_dt: Optional[date] = None
        if args.summary_date.strip():
            target_dt = date.fromisoformat(args.summary_date.strip())
        try:
            run_daily_summary(
                config=config,
                storage=storage,
                notifiers=notifiers,
                target_date=target_dt,
                dry_run=args.dry_run,
            )
        finally:
            storage.close()
        return

    logger.info("==================================================")
    logger.info("🚀 BidScout（轻量接单雷达）启动中...")
    logger.info(f"运行模式: {'单次执行' if args.once else '常驻定时调度'} | dry_run={args.dry_run}")
    logger.info("==================================================")

    storage = JobStorage(config.storage.db_path)
    rule_filter = RuleFilter(config.filters)
    analyzer = (
        AIJobAnalyzer(config.ai, config.secrets, usage_recorder=storage.record_ai_usage)
        if config.ai.enabled
        else None
    )
    notifiers = build_notifiers(config)
    sources = build_sources(config)

    if not sources and args.once:
        logger.error("未启用任何数据源，请检查 config/config.yaml 中的 sources 配置")
        storage.close()
        return

    pipeline = RadarPipeline(
        config=config,
        storage=storage,
        rule_filter=rule_filter,
        analyzer=analyzer,
        notifiers=notifiers,
        dry_run=args.dry_run,
    )

    # 单次运行模式：多平台并发拉取，彻底消除单一慢平台阻塞其他平台
    if args.once:
        run_sources_concurrently(sources, pipeline)
        logger.info(f"单次运行结束，当前数据库统计: {storage.get_stats()}")
        storage.close()
        return

    # 常驻守护模式：
    # 1. 启动独立优先级 AI 消费线程池（高时效急单 Freelancer / Upwork 自动插队秒推）；
    # 2. APScheduler 为每个数据源分配独立执行线程，并按优先级错峰立即启动首轮采集；
    # 3. 注册每 10 秒一次的配置热重载检测，Web 后台保存规则/开关/画像后无需手动重启容器即可生效。
    dispatcher = PriorityPipelineDispatcher(pipeline=pipeline, max_workers=2)
    dispatcher.start()
    breaker = SourceCircuitBreaker(failure_threshold=3, cooldown_seconds=180.0)

    scheduler = BlockingScheduler(
        executors={
            "default": APSchedulerThreadPoolExecutor(max_workers=max(8, len(sources) + 4)),
        },
        job_defaults={
            "coalesce": True,
            "max_instances": 1,
            "misfire_grace_time": 60,
        },
    )

    def _build_analyzer(cfg: AppConfig) -> Optional[AIJobAnalyzer]:
        return (
            AIJobAnalyzer(cfg.ai, cfg.secrets, usage_recorder=storage.record_ai_usage)
            if cfg.ai.enabled
            else None
        )

    reloader = ConfigHotReloader(
        config_path=args.config,
        env_path=args.env,
        initial_config=config,
        scheduler=scheduler,
        pipeline=pipeline,
        dispatcher=dispatcher,
        breaker=breaker,
        storage=storage,
        build_sources_fn=build_sources,
        build_notifiers_fn=build_notifiers,
        build_analyzer_fn=_build_analyzer,
        parse_summary_time_fn=parse_daily_summary_time,
        run_daily_summary_fn=run_daily_summary,
    )
    reloader.sync_scheduler_jobs(
        cfg=config,
        sources=sources,
        notifiers=notifiers,
        initial=True,
    )
    scheduler.add_job(
        reloader.check_and_reload,
        trigger="interval",
        seconds=10,
        id="job_config_hot_reload",
        max_instances=1,
        coalesce=True,
    )
    logger.info("已启用配置自动热重载（每 10 秒检测 config.yaml / profile.md / SKILL.md 变更，免重启生效）")

    def _graceful_exit(signum, frame):
        """响应 Ctrl+C 或容器停止信号，安全关闭调度器、AI 消费队列与数据库。"""
        logger.info(f"收到退出信号 ({signum})，正在安全停止服务...")
        scheduler.shutdown(wait=False)
        dispatcher.shutdown(wait=True, timeout=10.0)
        storage.close()
        sys.exit(0)

    signal.signal(signal.SIGINT, _graceful_exit)
    signal.signal(signal.SIGTERM, _graceful_exit)

    try:
        scheduler.start()
    finally:
        dispatcher.shutdown(wait=False)
        storage.close()


if __name__ == "__main__":
    main()
