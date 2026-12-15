"""
轻量接单雷达主入口与定时调度模块。

支持以下运行模式：
1. 守护进程模式（默认）：python -m src.main
2. 单次执行模式（适合调试或配合系统 Cron）：python -m src.main --once
3. 冷启动初始化模式（存量项目仅入库不刷屏）：python -m src.main --once --dry-run
"""

import argparse
import signal
import sys
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler
from loguru import logger

from src.ai.analyzer import AIJobAnalyzer
from src.config import AppConfig, load_config
from src.filters.rule_filter import RuleFilter
from src.notifiers.base import BaseNotifier
from src.notifiers.dingtalk import DingTalkNotifier
from src.notifiers.telegram import TelegramNotifier
from src.notifiers.wecom import WeComNotifier
from src.pipeline import RadarPipeline
from src.sources.base import BaseSource
from src.sources.email_imap import EmailImapSource
from src.sources.freelancer_api import FreelancerApiSource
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
    return parser.parse_args()


def main() -> None:
    """主程序入口函数。"""
    args = parse_args()
    config = load_config(config_path=args.config, env_path=args.env)
    setup_logging(config.storage.log_dir)

    logger.info("==================================================")
    logger.info("🚀 BidScout（轻量接单雷达）启动中...")
    logger.info(f"运行模式: {'单次执行' if args.once else '常驻定时调度'} | dry_run={args.dry_run}")
    logger.info("==================================================")

    storage = JobStorage(config.storage.db_path)
    rule_filter = RuleFilter(config.filters)
    analyzer = AIJobAnalyzer(config.ai, config.secrets) if config.ai.enabled else None
    notifiers = build_notifiers(config)
    sources = build_sources(config)

    if not sources:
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

    # 无论是否常驻，启动时均先执行一轮立即检查
    for source, _ in sources:
        run_source_once(source, pipeline)

    if args.once:
        logger.info(f"单次运行结束，当前数据库统计: {storage.get_stats()}")
        storage.close()
        return

    # 启动 APScheduler 定时调度器（防重入 max_instances=1）
    scheduler = BlockingScheduler()
    for source, interval_minutes in sources:
        scheduler.add_job(
            run_source_once,
            trigger="interval",
            minutes=interval_minutes,
            args=[source, pipeline],
            id=f"job_{source.name}",
            max_instances=1,
            coalesce=True,
        )
        logger.info(f"已注册定时任务: {source.name}（每 {interval_minutes} 分钟执行一次）")

    def _graceful_exit(signum, frame):
        """响应 Ctrl+C 或容器停止信号，安全关闭调度器与数据库。"""
        logger.info(f"收到退出信号 ({signum})，正在安全停止服务...")
        scheduler.shutdown(wait=False)
        storage.close()
        sys.exit(0)

    signal.signal(signal.SIGINT, _graceful_exit)
    signal.signal(signal.SIGTERM, _graceful_exit)

    try:
        scheduler.start()
    finally:
        storage.close()


if __name__ == "__main__":
    main()
