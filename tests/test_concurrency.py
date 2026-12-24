"""
多平台并发采集、优先级插队、故障熔断与 SQLite 线程安全专项单元测试。
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
import time

from src.config import AppConfig
from src.filters.rule_filter import RuleFilter
from src.models import AIAnalysisResult, JobItem
from src.pipeline import RadarPipeline
from src.scheduler_engine import (
    PriorityPipelineDispatcher,
    SourceCircuitBreaker,
    run_source_with_guard,
    run_sources_concurrently,
)
from src.sources.base import BaseSource
from src.storage import JobStorage


class _TimedMockSource(BaseSource):
    """可模拟慢网络耗时或抛异常的测试数据源。"""

    def __init__(
        self,
        source_name: str,
        delay_seconds: float = 0.0,
        jobs: list[JobItem] | None = None,
        should_raise: bool = False,
    ) -> None:
        self._name = source_name
        self._delay = delay_seconds
        self._jobs = jobs or []
        self._should_raise = should_raise

    @property
    def name(self) -> str:
        return self._name

    def fetch_jobs(self) -> list[JobItem]:
        if self._delay > 0:
            time.sleep(self._delay)
        if self._should_raise:
            raise RuntimeError(f"{self._name} network down")
        return list(self._jobs)


class _DummyNotifier:
    """记录推送顺序的模拟推送渠道。"""

    name = "mock"

    def __init__(self) -> None:
        self.sent_ids: list[str] = []
        self._lock = threading.Lock()

    def send(self, job: JobItem, analysis) -> bool:
        with self._lock:
            self.sent_ids.append(job.external_id)
        return True


def test_concurrent_sources_slow_source_does_not_block_fast_source() -> None:
    """验证慢平台（0.35s）与快平台（0.01s）并行拉取时互不阻塞，且快平台先处理完毕。"""
    storage = JobStorage(":memory:")
    cfg = AppConfig()
    cfg.ai.enabled = False
    cfg.filters.include_keywords = []
    notifier = _DummyNotifier()
    pipeline = RadarPipeline(
        config=cfg,
        storage=storage,
        rule_filter=RuleFilter(cfg.filters),
        analyzer=None,
        notifiers=[notifier],
    )

    slow_reddit = _TimedMockSource(
        "reddit_rss",
        delay_seconds=0.35,
        jobs=[
            JobItem(
                platform="reddit",
                external_id="slow-1",
                title="Slow reddit lead",
                description="desc",
                url="https://reddit.com/1",
                signal_type="tool_request",
            )
        ],
    )
    fast_freelancer = _TimedMockSource(
        "freelancer_api",
        delay_seconds=0.01,
        jobs=[
            JobItem(
                platform="freelancer",
                external_id="fast-1",
                title="Fast freelancer lead",
                description="desc",
                url="https://freelancer.com/1",
            )
        ],
    )

    t0 = time.monotonic()
    sources_run, stats = run_sources_concurrently([(slow_reddit, 10), (fast_freelancer, 3)], pipeline)
    elapsed = time.monotonic() - t0

    assert set(sources_run) == {"reddit_rss", "freelancer_api"}
    assert stats["freelancer_api"]["notified"] == 1
    assert stats["reddit_rss"]["notified"] == 1
    # 快平台必须先于慢平台完成推送
    assert notifier.sent_ids[0] == "fast-1"
    # 并发总耗时应显著低于两个源耗时之和的明显串行开销
    assert elapsed < 0.8
    storage.close()


def test_priority_dispatcher_urgent_job_jumps_ahead_of_low_priority_backlog() -> None:
    """验证高优先级急单（freelancer）在积压队列中自动插队优先于低优先级（reddit）处理。"""
    storage = JobStorage(":memory:")
    cfg = AppConfig()
    cfg.ai.enabled = True
    cfg.ai.min_push_score = 70
    cfg.filters.include_keywords = []

    processed_order: list[str] = []
    first_started = threading.Event()
    release_first = threading.Event()

    class _OrderedMockAnalyzer:
        def screen(self, job: JobItem) -> AIAnalysisResult:
            if job.external_id == "r-1":
                first_started.set()
                release_first.wait(timeout=3.0)
            processed_order.append(job.external_id)
            return AIAnalysisResult(
                match_score=85,
                is_recommended=True,
                matched_skills=["Python"],
                summary_zh="ok",
                risk_flags=[],
                proposal_en="",
                proposal_zh="",
            )

        def generate_proposal(self, job: JobItem, screening: AIAnalysisResult) -> AIAnalysisResult:
            return screening.model_copy(update={"proposal_en": "Hi", "proposal_zh": "你好"})

    notifier = _DummyNotifier()
    pipeline = RadarPipeline(
        config=cfg,
        storage=storage,
        rule_filter=RuleFilter(cfg.filters),
        analyzer=_OrderedMockAnalyzer(),  # type: ignore[arg-type]
        notifiers=[notifier],
    )

    # 单 Worker 线程便于确定性验证队列插队顺序
    dispatcher = PriorityPipelineDispatcher(pipeline=pipeline, max_workers=1)
    dispatcher.start()
    try:
        # 先投递 3 条低优先级 reddit 帖子
        dispatcher.submit_jobs(
            "reddit_rss",
            [
                JobItem(
                    platform="reddit",
                    external_id=f"r-{i}",
                    title=f"Reddit {i}",
                    description="desc",
                    url=f"https://reddit.com/{i}",
                    signal_type="tool_request",
                )
                for i in (1, 2, 3)
            ],
        )
        # 等第 1 条开始执行后，再投递高优先级 freelancer 急单
        assert first_started.wait(timeout=3.0)
        dispatcher.submit_jobs(
            "freelancer_api",
            [
                JobItem(
                    platform="freelancer",
                    external_id="fl-urgent",
                    title="Urgent Freelancer Job",
                    description="desc",
                    url="https://freelancer.com/urgent",
                )
            ],
        )
        release_first.set()
        assert dispatcher.wait_until_empty(timeout=5.0)

        # r-1 已在执行，但 fl-urgent 必须插队排在 r-2 和 r-3 之前！
        assert processed_order[0] == "r-1"
        assert processed_order[1] == "fl-urgent"
        assert processed_order[2:] == ["r-2", "r-3"]
    finally:
        dispatcher.shutdown(wait=False)
        storage.close()


def test_source_circuit_breaker_skips_failing_source_during_cooldown() -> None:
    """验证连续失败 3 次后触发熔断跳过，冷却后恢复探测。"""
    storage = JobStorage(":memory:")
    cfg = AppConfig()
    cfg.ai.enabled = False
    pipeline = RadarPipeline(
        config=cfg,
        storage=storage,
        rule_filter=RuleFilter(cfg.filters),
        analyzer=None,
        notifiers=[],
    )
    failing_src = _TimedMockSource("broken_source", should_raise=True)
    breaker = SourceCircuitBreaker(failure_threshold=3, cooldown_seconds=0.3)

    for _ in range(3):
        st = run_source_with_guard(failing_src, pipeline, breaker=breaker)
        assert st["failed"] == 1

    allowed, remaining = breaker.allow("broken_source")
    assert allowed is False
    assert remaining > 0

    # 冷却期内直接跳过，不再抛出异常也不计为失败
    skipped_st = run_source_with_guard(failing_src, pipeline, breaker=breaker)
    assert skipped_st["failed"] == 0

    time.sleep(0.35)
    allowed_after, _ = breaker.allow("broken_source")
    assert allowed_after is True
    storage.close()


def test_sqlite_wal_and_multithread_concurrent_writes(tmp_path: Path) -> None:
    """验证文件型 SQLite 开启 WAL 与进程内 RLock 后，8 线程并发读写零锁冲突。"""
    db_file = tmp_path / "concurrent.db"
    storage = JobStorage(str(db_file))
    try:
        mode = storage._conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(mode).lower() == "wal"

        def _worker(worker_id: int) -> None:
            for idx in range(15):
                job = JobItem(
                    platform=f"plat_{worker_id}",
                    external_id=f"job-{worker_id}-{idx}",
                    title=f"Concurrent Job {worker_id}-{idx}",
                    description="desc",
                    url=f"https://example.com/{worker_id}/{idx}",
                    skills=["Python"],
                )
                storage.save_job(job, status="notified", notified=True)
                assert storage.exists(job.platform, job.external_id) is True

        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_worker, i) for i in range(8)]
            for fut in futs:
                fut.result()

        stats = storage.get_stats()
        assert stats.get("notified") == 8 * 15
    finally:
        storage.close()


def test_config_hot_reloader_updates_pipeline_and_scheduler_safely(tmp_path: Path) -> None:
    """
    验证配置热重载引擎：
    1. 修改 config.yaml（关闭 reddit、开启 v2ex、调整 min_push_score）后，无需重启自动热生效；
    2. 写入语法错误的 YAML 时，安全捕获异常并保留旧配置与旧定时任务继续运行。
    """
    from apscheduler.schedulers.background import BackgroundScheduler
    from src.config import load_config
    from src.main import build_notifiers, build_sources, parse_daily_summary_time, run_daily_summary
    from src.scheduler_engine import ConfigHotReloader

    cfg_file = tmp_path / "config.yaml"
    profile_file = tmp_path / "profile.md"
    profile_file.write_text("# Senior Fullstack Engineer v1", encoding="utf-8")

    cfg_file.write_text(
        f"""
scheduler:
  reddit_interval_minutes: 10
  v2ex_interval_minutes: 5
sources:
  freelancer:
    enabled: false
  email_imap:
    enabled: false
  reddit:
    enabled: true
  v2ex:
    enabled: false
ai:
  enabled: false
  min_push_score: 75
  profile_path: "{profile_file.as_posix()}"
notifiers:
  feishu_enabled: false
  wecom_enabled: false
daily_summary:
  enabled: true
  time: "07:00"
""",
        encoding="utf-8",
    )

    initial_cfg = load_config(config_path=str(cfg_file), env_path=str(tmp_path / "no.env"))
    storage = JobStorage(":memory:")
    pipeline = RadarPipeline(
        config=initial_cfg,
        storage=storage,
        rule_filter=RuleFilter(initial_cfg.filters),
        analyzer=None,
        notifiers=[],
    )
    dispatcher = PriorityPipelineDispatcher(pipeline=pipeline, max_workers=1)
    breaker = SourceCircuitBreaker()
    scheduler = BackgroundScheduler()

    try:
        reloader = ConfigHotReloader(
            config_path=str(cfg_file),
            env_path=str(tmp_path / "no.env"),
            initial_config=initial_cfg,
            scheduler=scheduler,
            pipeline=pipeline,
            dispatcher=dispatcher,
            breaker=breaker,
            storage=storage,
            build_sources_fn=build_sources,
            build_notifiers_fn=build_notifiers,
            build_analyzer_fn=lambda c: None,
            parse_summary_time_fn=parse_daily_summary_time,
            run_daily_summary_fn=run_daily_summary,
        )
        reloader.sync_scheduler_jobs(
            cfg=initial_cfg,
            sources=build_sources(initial_cfg),
            notifiers=[],
            initial=True,
        )
        assert scheduler.get_job("job_reddit_rss") is not None
        assert scheduler.get_job("job_v2ex_api") is None
        assert scheduler.get_job("job_daily_summary") is not None

        # 未修改文件时应返回 False
        assert reloader.check_and_reload() is False

        # 修改配置：关闭 reddit、开启 v2ex、关闭 daily_summary、将 min_push_score 改为 60
        time.sleep(0.02)
        cfg_file.write_text(
            f"""
scheduler:
  reddit_interval_minutes: 10
  v2ex_interval_minutes: 3
sources:
  freelancer:
    enabled: false
  email_imap:
    enabled: false
  reddit:
    enabled: false
  v2ex:
    enabled: true
ai:
  enabled: false
  min_push_score: 60
  profile_path: "{profile_file.as_posix()}"
notifiers:
  feishu_enabled: false
  wecom_enabled: false
daily_summary:
  enabled: false
""",
            encoding="utf-8",
        )

        assert reloader.check_and_reload() is True
        assert pipeline.config.ai.min_push_score == 60
        assert scheduler.get_job("job_reddit_rss") is None
        assert scheduler.get_job("job_v2ex_api") is not None
        assert scheduler.get_job("job_daily_summary") is None

        # 写入非法 YAML 时，应安全拒绝并保留上一份合法配置（min_push_score 仍为 60，v2ex 任务仍在）
        time.sleep(0.02)
        cfg_file.write_text("sources:\n  v2ex: [broken_yaml", encoding="utf-8")
        assert reloader.check_and_reload() is False
        assert pipeline.config.ai.min_push_score == 60
        assert scheduler.get_job("job_v2ex_api") is not None
    finally:
        storage.close()
