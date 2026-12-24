"""
多平台并发采集、优先级插队与故障熔断调度引擎。

核心设计目标：
1. 隔离慢源：多个数据源在独立线程中并行拉取，任何单一平台网络抖动或慢查询均不阻塞其他平台；
2. 急单插队：采集线程只做快进快出的「拉取 → 去重 → L1 过滤」，通过 L1 的项目按平台优先级投入
   PriorityQueue（Freelancer / Upwork 优先级最高），由独立 AI Worker 线程池消费，确保高时效急单秒推；
3. 错峰启动：常驻模式启动时高时效平台 0 秒立即采集，中/低时效平台错峰启动，避免瞬时打满网络与 CPU；
4. 故障熔断：某数据源连续异常 N 次后自动进入冷却退避，避免坏源持续占线程与刷屏报错。
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
import queue
import threading
import time
from typing import Any, Callable, Optional

from apscheduler.triggers.cron import CronTrigger
from loguru import logger

from src.config import AppConfig, get_notifier_secrets_path, load_config
from src.filters.rule_filter import RuleFilter
from src.models import JobItem, UTC_PLUS_8
from src.pipeline import RadarPipeline
from src.sources.base import BaseSource

# 平台/数据源优先级映射（数值越小优先级越高）
# 1 = 高时效抢单型（黄金 15 分钟窗口）；2 = 中时效国内远程社区；3 = 长尾拓客/微SaaS灵感型
SOURCE_PRIORITY_MAP: dict[str, int] = {
    "freelancer_api": 1,
    "freelancer": 1,
    "email_imap": 1,
    "upwork_email": 1,
    "upwork": 1,
    "eleduck_api": 2,
    "eleduck": 2,
    "v2ex_api": 2,
    "v2ex": 2,
    "reddit_rss": 3,
    "reddit": 3,
    "hackernews_api": 3,
    "hackernews": 3,
    "github_issues_api": 3,
    "github_issues": 3,
}

# 启动错峰延迟（秒）：高优先级立即启动，中/低优先级延后几秒错峰
PRIORITY_STARTUP_DELAY_SECONDS: dict[int, int] = {
    1: 0,
    2: 3,
    3: 8,
}

# 单源采集慢耗时告警阈值（秒）
SLOW_SOURCE_WARN_SECONDS = 25.0


def get_source_priority(name_or_platform: str) -> int:
    """获取数据源或平台的处理优先级（1 最高，3 最低，未知默认 2）。"""
    key = (name_or_platform or "").strip().lower()
    return SOURCE_PRIORITY_MAP.get(key, 2)


def get_startup_delay_seconds(source_name: str) -> int:
    """根据数据源优先级返回常驻模式启动时的错峰延迟秒数。"""
    priority = get_source_priority(source_name)
    return PRIORITY_STARTUP_DELAY_SECONDS.get(priority, 3)


@dataclass
class _BreakerState:
    """单个数据源的熔断器状态记录。"""

    consecutive_failures: int = 0
    cooldown_until: float = 0.0


class SourceCircuitBreaker:
    """
    线程安全的数据源熔断器。
    当某个数据源连续抛出未捕获异常达到阈值时，进入冷却窗口暂时跳过，到期后自动放行半开探测。
    """

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: float = 180.0) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._lock = threading.Lock()
        self._states: dict[str, _BreakerState] = {}

    def allow(self, source_name: str) -> tuple[bool, float]:
        """检查数据源当前是否允许执行，返回 (是否允许, 剩余冷却秒数)。"""
        now = time.monotonic()
        with self._lock:
            st = self._states.get(source_name)
            if st is None or st.cooldown_until <= now:
                return True, 0.0
            return False, round(st.cooldown_until - now, 1)

    def record_success(self, source_name: str) -> None:
        """采集成功时清空连续失败计数并解除冷却。"""
        with self._lock:
            self._states.pop(source_name, None)

    def record_failure(self, source_name: str) -> bool:
        """记录一次采集异常；若触发熔断冷却返回 True。"""
        now = time.monotonic()
        with self._lock:
            st = self._states.setdefault(source_name, _BreakerState())
            st.consecutive_failures += 1
            if st.consecutive_failures >= self.failure_threshold:
                st.cooldown_until = now + self.cooldown_seconds
                return True
            return False


@dataclass(order=True)
class _PrioritizedTask:
    """优先级队列元素：先按 priority 升序，同优先级按 seq 先进先出。"""

    priority: int
    seq: int
    job: Optional[JobItem] = field(compare=False)


class PriorityPipelineDispatcher:
    """
    基于 PriorityQueue 的异步 AI 消费调度器。

    - 采集线程调用 submit_jobs(source_name, jobs)：立即执行去重与 L1 过滤，通过的项目按优先级入队；
    - 后台 Worker 线程池按优先级取出项目执行 L2 AI 打分、提案生成与推送；
    - 即使慢源一次性涌入大量项目，高优先级急单（Freelancer / Upwork）也会直接插队处理。
    """

    def __init__(
        self,
        pipeline: RadarPipeline,
        max_workers: int = 2,
    ) -> None:
        self.pipeline = pipeline
        self.max_workers = max(1, max_workers)
        self._queue: queue.PriorityQueue[_PrioritizedTask] = queue.PriorityQueue()
        self._seq_lock = threading.Lock()
        self._seq = 0
        self._inflight_keys: set[tuple[str, str]] = set()
        self._stop_event = threading.Event()
        self._workers: list[threading.Thread] = []

    def start(self) -> None:
        """启动后台 AI 消费 Worker 线程池。"""
        if self._workers:
            return
        self._stop_event.clear()
        for idx in range(self.max_workers):
            worker = threading.Thread(
                target=self._worker_loop,
                name=f"bidscout-ai-worker-{idx + 1}",
                daemon=True,
            )
            worker.start()
            self._workers.append(worker)
        logger.info(f"[Dispatcher] 已启动 {self.max_workers} 个优先级 AI 消费线程")

    def submit_jobs(self, source_name: str, jobs: list[JobItem]) -> dict[str, int]:
        """
        在采集线程中快进快出执行去重与 L1 过滤，并将通过 L1 的项目按优先级投入异步队列。
        """
        if not jobs:
            return {
                "total": 0,
                "skipped_dup": 0,
                "dry_run_saved": 0,
                "filtered_l1": 0,
                "queued_l2": 0,
                "failed": 0,
            }

        l1_passed, stats = self.pipeline.prefilter_batch(jobs)
        enqueued = 0
        for job in l1_passed:
            key = (job.platform, job.external_id)
            with self._seq_lock:
                if key in self._inflight_keys:
                    stats["skipped_dup"] += 1
                    continue
                self._inflight_keys.add(key)
                self._seq += 1
                seq = self._seq

            priority = min(get_source_priority(source_name), get_source_priority(job.platform))
            self._queue.put(_PrioritizedTask(priority=priority, seq=seq, job=job))
            enqueued += 1

        stats["queued_l2"] = enqueued
        if enqueued > 0:
            logger.info(
                f"[Dispatcher] 数据源 {source_name} 已入队 {enqueued} 条待 AI 精筛项目 "
                f"(当前队列积压={self._queue.qsize()})"
            )
        return stats

    def wait_until_empty(self, timeout: Optional[float] = None) -> bool:
        """等待队列中所有已投递项目处理完毕（适合单元测试与优雅停机）。"""
        if timeout is None:
            self._queue.join()
            return True
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._queue.unfinished_tasks == 0:
                return True
            time.sleep(0.05)
        return self._queue.unfinished_tasks == 0

    def shutdown(self, wait: bool = True, timeout: float = 15.0) -> None:
        """优雅停止所有 AI 消费线程。"""
        if wait:
            self.wait_until_empty(timeout=timeout)
        self._stop_event.set()
        for _ in self._workers:
            with self._seq_lock:
                self._seq += 1
                seq = self._seq
            # 投递最低优先级哨兵对象唤醒阻塞中的 worker
            self._queue.put(_PrioritizedTask(priority=999, seq=seq, job=None))
        for worker in self._workers:
            worker.join(timeout=3.0)
        self._workers.clear()

    def _worker_loop(self) -> None:
        """AI 消费线程主循环：按优先级取出项目执行 L2 精筛、写提案与推送。"""
        while True:
            task = self._queue.get()
            try:
                if task.job is None:
                    return
                if self._stop_event.is_set():
                    continue
                self.pipeline.process_l2_single(task.job)
            except Exception as exc:
                job_id = task.job.external_id if task.job else "sentinel"
                logger.exception(f"[Dispatcher] AI Worker 处理异常 (job_id={job_id}): {exc}")
            finally:
                if task.job is not None:
                    key = (task.job.platform, task.job.external_id)
                    with self._seq_lock:
                        self._inflight_keys.discard(key)
                self._queue.task_done()


def run_source_with_guard(
    source: BaseSource,
    pipeline: RadarPipeline,
    dispatcher: Optional[PriorityPipelineDispatcher] = None,
    breaker: Optional[SourceCircuitBreaker] = None,
) -> dict[str, int]:
    """
    带耗时监控与熔断保护的单源执行入口：
    - 若传入 dispatcher（常驻模式），采集线程仅做拉取 + L1 过滤后按优先级入队，立即释放采集线程；
    - 若未传入 dispatcher（单次模式），直接执行 pipeline.process_batch。
    """
    empty_stats = {
        "total": 0,
        "skipped_dup": 0,
        "dry_run_saved": 0,
        "filtered_l1": 0,
        "filtered_ai": 0,
        "notified": 0,
        "quiet_skipped": 0,
        "failed": 0,
    }

    if breaker is not None:
        allowed, remaining = breaker.allow(source.name)
        if not allowed:
            logger.warning(f"[Scheduler] 数据源 {source.name} 处于异常熔断冷却中（剩余 {remaining}s），跳过本轮")
            return empty_stats

    start_ts = time.monotonic()
    logger.info(f"[Scheduler] 开始执行数据源: {source.name}")
    try:
        jobs = source.fetch_jobs()
    except Exception as exc:
        elapsed = time.monotonic() - start_ts
        logger.exception(f"[Scheduler] 数据源 {source.name} 采集异常 (耗时 {elapsed:.1f}s): {exc}")
        if breaker is not None and breaker.record_failure(source.name):
            logger.warning(
                f"[Scheduler] 数据源 {source.name} 连续失败达到阈值，已熔断冷却 {breaker.cooldown_seconds:.0f}s"
            )
        return {**empty_stats, "failed": 1}

    elapsed = time.monotonic() - start_ts
    if breaker is not None:
        breaker.record_success(source.name)
    if elapsed >= SLOW_SOURCE_WARN_SECONDS:
        logger.warning(
            f"[Scheduler] 数据源 {source.name} 本轮采集耗时较长 ({elapsed:.1f}s)，建议检查网络或调小拉取上限"
        )

    if not jobs:
        logger.info(f"[Scheduler] 数据源 {source.name} 本轮无新数据 (耗时 {elapsed:.1f}s)")
        return empty_stats

    if dispatcher is not None:
        return dispatcher.submit_jobs(source.name, jobs)
    return pipeline.process_batch(jobs)


def run_sources_concurrently(
    sources: list[tuple[BaseSource, int]],
    pipeline: RadarPipeline,
    max_workers: Optional[int] = None,
) -> tuple[list[str], dict[str, dict[str, int]]]:
    """
    多平台并发采集与按优先级处理（供 --once 与 Web 端 POST /api/v1/radar/run-once 复用）。

    执行流程：
    1. 所有数据源在独立线程中并发执行 fetch_jobs()，彻底消除慢平台串行阻塞；
    2. 哪个平台先拉回数据，先进入处理（按优先级排序），整体耗时约等于最慢单源耗时而非总和。
    """
    if not sources:
        return [], {}

    # 按优先级升序排列，高时效平台优先提交线程池
    ordered_sources = sorted(sources, key=lambda pair: get_source_priority(pair[0].name))
    worker_count = max_workers or min(8, len(ordered_sources))

    sources_run = [src.name for src, _ in ordered_sources]
    stats_by_source: dict[str, dict[str, int]] = {}

    def _fetch_one(src: BaseSource) -> tuple[str, list[JobItem], float, Optional[Exception]]:
        t0 = time.monotonic()
        try:
            items = src.fetch_jobs()
            return src.name, items, time.monotonic() - t0, None
        except Exception as exc:
            return src.name, [], time.monotonic() - t0, exc

    with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="bidscout-fetch") as pool:
        future_map = {pool.submit(_fetch_one, src): src for src, _ in ordered_sources}
        for fut in as_completed(future_map):
            src_name, jobs, elapsed, err = fut.result()
            if err is not None:
                logger.exception(f"[ConcurrentFetch] 数据源 {src_name} 采集异常 (耗时 {elapsed:.1f}s): {err}")
                stats_by_source[src_name] = {
                    "total": 0,
                    "skipped_dup": 0,
                    "dry_run_saved": 0,
                    "filtered_l1": 0,
                    "filtered_ai": 0,
                    "notified": 0,
                    "quiet_skipped": 0,
                    "failed": 1,
                }
                continue

            if not jobs:
                logger.info(f"[ConcurrentFetch] 数据源 {src_name} 本轮无新数据 (耗时 {elapsed:.1f}s)")
                stats_by_source[src_name] = {
                    "total": 0,
                    "skipped_dup": 0,
                    "dry_run_saved": 0,
                    "filtered_l1": 0,
                    "filtered_ai": 0,
                    "notified": 0,
                    "quiet_skipped": 0,
                    "failed": 0,
                }
                continue

            logger.info(f"[ConcurrentFetch] 数据源 {src_name} 拉取 {len(jobs)} 条 (耗时 {elapsed:.1f}s)，进入管道处理")
            stats_by_source[src_name] = pipeline.process_batch(jobs)

    return sources_run, stats_by_source


class ConfigHotReloader:
    """
    轻量配置热重载引擎（基于文件 mtime_ns + size 指纹，零第三方依赖，完美兼容 Docker 卷挂载）。

    监控范围：
    - config/config.yaml（数据源开关/子开关、轮询间隔、L1 规则、AI 阈值、推送开关、每日总结时间）
    - config/profile.md（个人接单画像）
    - .agents/skills/*/SKILL.md（竞标与破冰 Skill 文案）

    Web 控制台保存修改后，后台守护进程在 10 秒内自动完成校验、管道组件原子切换与
    APScheduler 定时任务增删改，无需手动 SSH 登录服务器重启容器。
    """

    def __init__(
        self,
        config_path: str,
        env_path: str,
        initial_config: AppConfig,
        scheduler: Any,
        pipeline: RadarPipeline,
        dispatcher: PriorityPipelineDispatcher,
        breaker: SourceCircuitBreaker,
        storage: Any,
        build_sources_fn: Callable[[AppConfig], list[tuple[BaseSource, int]]],
        build_notifiers_fn: Callable[[AppConfig], list[Any]],
        build_analyzer_fn: Callable[[AppConfig], Any],
        parse_summary_time_fn: Callable[[str], tuple[int, int]],
        run_daily_summary_fn: Callable[..., Any],
    ) -> None:
        self.config_path = config_path
        self.env_path = env_path
        self.current_config = initial_config
        self.scheduler = scheduler
        self.pipeline = pipeline
        self.dispatcher = dispatcher
        self.breaker = breaker
        self.storage = storage
        self._build_sources = build_sources_fn
        self._build_notifiers = build_notifiers_fn
        self._build_analyzer = build_analyzer_fn
        self._parse_summary_time = parse_summary_time_fn
        self._run_daily_summary = run_daily_summary_fn
        self._lock = threading.Lock()
        self._active_source_names: set[str] = set()
        self._last_fingerprint = self._compute_fingerprint(initial_config)

    def _compute_fingerprint(self, cfg: AppConfig) -> tuple[tuple[str, int, int], ...]:
        """计算 config.yaml、profile.md 与所有 SKILL.md 的轻量文件状态快照。"""
        watch_files: list[Path] = [
            Path(self.config_path),
            get_notifier_secrets_path(self.config_path),
            Path(cfg.ai.profile_path),
        ]
        skills_root = Path(cfg.ai.skills_dir)
        if skills_root.is_dir():
            watch_files.extend(sorted(skills_root.glob("*/SKILL.md")))

        snapshot: list[tuple[str, int, int]] = []
        for path in watch_files:
            try:
                st = path.stat()
                snapshot.append((str(path), st.st_mtime_ns, st.st_size))
            except OSError:
                snapshot.append((str(path), -1, -1))
        return tuple(snapshot)

    def sync_scheduler_jobs(
        self,
        cfg: AppConfig,
        sources: list[tuple[BaseSource, int]],
        notifiers: list[Any],
        initial: bool = False,
    ) -> tuple[list[str], list[str], list[str]]:
        """
        将最新启用的数据源与每日总结任务动态同步到 APScheduler。

        返回：(新增数据源列表, 移除数据源列表, 更新数据源列表)
        """
        now = datetime.now()
        new_source_map = {src.name: (src, interval) for src, interval in sources}
        new_names = set(new_source_map.keys())

        removed = sorted(self._active_source_names - new_names)
        added = sorted(new_names - self._active_source_names)
        updated = sorted(new_names & self._active_source_names)

        # 1. 立即移除已被后台关闭的数据源定时任务
        for name in removed:
            job_id = f"job_{name}"
            if self.scheduler.get_job(job_id) is not None:
                self.scheduler.remove_job(job_id)
            logger.info(f"[HotReload] 已停止并移除已关闭的数据源任务: {name}")

        # 2. 注册新增或替换更新已开启的数据源定时任务
        for name, (source, interval_minutes) in new_source_map.items():
            job_id = f"job_{name}"
            priority = get_source_priority(name)
            if initial:
                delay_sec = get_startup_delay_seconds(name)
                next_run = now + timedelta(seconds=delay_sec)
            elif name in added:
                delay_sec = 2
                next_run = now + timedelta(seconds=delay_sec)
            else:
                # 已有源被热更新：保留下一次触发时间（若间隔缩短则尽快生效）
                existing_job = self.scheduler.get_job(job_id)
                existing_next = getattr(existing_job, "next_run_time", None) if existing_job else None
                delay_sec = 0
                next_run = existing_next or (now + timedelta(seconds=5))

            self.scheduler.add_job(
                run_source_with_guard,
                trigger="interval",
                minutes=interval_minutes,
                next_run_time=next_run,
                args=[source, self.pipeline, self.dispatcher, self.breaker],
                id=job_id,
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
            if initial:
                logger.info(
                    f"已注册并发定时任务: {name}（优先级 P{priority} | 每 {interval_minutes} 分钟执行一次 | 启动错峰 {delay_sec}s）"
                )
            elif name in added:
                logger.info(
                    f"[HotReload] 已动态新增数据源任务: {name}（优先级 P{priority} | 每 {interval_minutes} 分钟执行一次）"
                )

        self._active_source_names = new_names

        # 3. 同步每日总结定时任务
        summary_job_id = "job_daily_summary"
        if cfg.daily_summary.enabled:
            summary_hour, summary_minute = self._parse_summary_time(cfg.daily_summary.time)
            self.scheduler.add_job(
                self._run_daily_summary,
                trigger=CronTrigger(hour=summary_hour, minute=summary_minute, timezone=UTC_PLUS_8),
                args=[cfg, self.storage, notifiers],
                id=summary_job_id,
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
            if initial:
                logger.info(
                    f"已注册定时任务: daily_summary（每天 {summary_hour:02d}:{summary_minute:02d} UTC+8 总结昨日采集项目）"
                )
        elif self.scheduler.get_job(summary_job_id) is not None:
            self.scheduler.remove_job(summary_job_id)
            logger.info("[HotReload] 已关闭每日采集总结定时任务")

        return added, removed, updated

    def check_and_reload(self) -> bool:
        """
        检测配置文件指纹是否变化；如有变化则校验并无感热更新所有运行期组件与定时任务。
        若新配置存在语法或校验错误，则保留旧配置继续稳定运行。
        """
        with self._lock:
            current_fp = self._compute_fingerprint(self.current_config)
            if current_fp == self._last_fingerprint:
                return False

            # 先更新指纹，避免同一份语法错误文件每 10 秒重复刷屏报错
            self._last_fingerprint = current_fp
            logger.info("[HotReload] 检测到配置/画像/Skill 文件变更，开始热重载...")

            try:
                new_cfg = load_config(config_path=self.config_path, env_path=self.env_path)
                new_filter = RuleFilter(new_cfg.filters)
                new_analyzer = self._build_analyzer(new_cfg)
                new_notifiers = self._build_notifiers(new_cfg)
                new_sources = self._build_sources(new_cfg)
            except Exception as exc:
                logger.error(f"[HotReload] 新配置校验或加载失败，已自动保留旧配置继续运行: {exc}")
                return False

            self.pipeline.reload_components(
                config=new_cfg,
                rule_filter=new_filter,
                analyzer=new_analyzer,
                notifiers=new_notifiers,
            )
            added, removed, updated = self.sync_scheduler_jobs(
                cfg=new_cfg,
                sources=new_sources,
                notifiers=new_notifiers,
                initial=False,
            )
            self.current_config = new_cfg
            # 若 profile_path 或 skills_dir 发生变化，刷新最新指纹基准
            self._last_fingerprint = self._compute_fingerprint(new_cfg)

            logger.success(
                f"[HotReload] 配置热重载生效！新增源={added or '无'} | 移除源={removed or '无'} | "
                f"更新源={len(updated)} 个 | AI={'开启' if new_cfg.ai.enabled else '关闭'} "
                f"(阈值={new_cfg.ai.min_push_score})"
            )
            return True
