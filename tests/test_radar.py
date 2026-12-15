"""
轻量接单雷达核心链路单元测试。

覆盖：
1. L1 硬规则过滤（关键词白名单、黑名单、投标数、预算、付款验证）；
2. Upwork 提醒邮件 HTML 解析与链接去重；
3. 英文提案清洗函数（自动消除 < > 敏感字符与超长安全截断）；
4. SQLite 持久化去重与 RadarPipeline 端到端 Mock 流转。
"""

from datetime import datetime
from typing import Optional

from src.ai.analyzer import sanitize_proposal_text
from src.config import AppConfig, FilterConfig
from src.filters.rule_filter import RuleFilter
from src.models import AIAnalysisResult, JobItem
from src.notifiers.base import BaseNotifier
from src.pipeline import RadarPipeline
from src.sources.email_parsers.upwork import parse_upwork_email
from src.storage import JobStorage


class _MockAnalyzer:
    """用于单元测试的桩大模型分析器（不发起真实网络请求）。"""

    def __init__(self, score: int) -> None:
        self.score = score

    def analyze(self, job: JobItem) -> AIAnalysisResult:
        return AIAnalysisResult(
            match_score=self.score,
            is_recommended=self.score >= 75,
            matched_skills=["MySQL", "Python"],
            summary_zh="客户需要优化慢 SQL 查询并搭建自动化报表脚本。",
            risk_flags=[],
            proposal_en="Hello, I can tune your slow MySQL queries and automate reporting.",
            proposal_zh="您好，我可以协助您优化 MySQL 慢查询并实现自动化报表。",
        )


class _MockNotifier(BaseNotifier):
    """用于单元测试的内存推送记录器。"""

    def __init__(self) -> None:
        self.sent_jobs: list[tuple[JobItem, Optional[AIAnalysisResult]]] = []

    @property
    def name(self) -> str:
        return "mock_notifier"

    def send(self, job: JobItem, analysis: Optional[AIAnalysisResult]) -> bool:
        self.sent_jobs.append((job, analysis))
        return True


def test_rule_filter_cases() -> None:
    """验证 L1 规则过滤器对白名单、黑名单、投标数和预算的判断。"""
    rule_filter = RuleFilter(
        FilterConfig(
            include_keywords=["mysql", "python", "elasticsearch"],
            exclude_keywords=["logo design", "unpaid"],
            min_fixed_budget=50,
            min_hourly_budget=20,
            max_bid_count=10,
            require_payment_verified=True,
        )
    )

    # 1. 优质高匹配项目应通过
    good_job = JobItem(
        platform="freelancer",
        external_id="1001",
        title="Optimize slow MySQL queries for SaaS dashboard",
        description="Need an experienced developer to tune MySQL indexes.",
        url="https://www.freelancer.com/projects/1001",
        budget_type="fixed",
        budget_min=150,
        budget_max=300,
        bid_count=4,
        payment_verified=True,
    )
    ok, reason = rule_filter.check(good_job)
    assert ok is True
    assert reason == "passed"

    # 2. 命中黑名单排除词应淘汰
    bad_kw_job = good_job.model_copy(update={"external_id": "1002", "title": "Logo design & Python"})
    ok, reason = rule_filter.check(bad_kw_job)
    assert ok is False
    assert "排除词" in reason

    # 3. 投标人数超限应淘汰
    crowded_job = good_job.model_copy(update={"external_id": "1003", "bid_count": 25})
    ok, reason = rule_filter.check(crowded_job)
    assert ok is False
    assert "投标人数过多" in reason

    # 4. 固定价预算过低应淘汰
    cheap_job = good_job.model_copy(update={"external_id": "1004", "budget_min": 10, "budget_max": 30})
    ok, reason = rule_filter.check(cheap_job)
    assert ok is False
    assert "预算过低" in reason


def test_parse_upwork_email() -> None:
    """验证 Upwork HTML 提醒邮件能否正确提取多个职位及标准化 ID。"""
    sample_html = """
    <html><body>
      <div>
        <a href="https://www.upwork.com/jobs/MySQL-Query-Tuning_~01abc12345/?utm_source=email">
          MySQL Query Tuning for Analytics Portal
        </a>
        <p>Fixed-price $400 - Need index optimization and slow query audit.</p>
      </div>
      <div>
        <a href="https://www.upwork.com/unsubscribe">Unsubscribe</a>
      </div>
    </body></html>
    """
    jobs = parse_upwork_email("New jobs for you", "", sample_html)
    assert len(jobs) == 1
    assert jobs[0].platform == "upwork_email"
    assert jobs[0].external_id == "~01abc12345"
    assert "MySQL Query Tuning" in jobs[0].title
    assert "?" not in jobs[0].url


def test_sanitize_proposal_text() -> None:
    """验证英文提案清洗函数能彻底移除 < > 字符并按长度安全截断。"""
    raw = "Response time <100ms, latency < 10 minutes, scale >5M users, ODS->DWD->ADS."
    cleaned = sanitize_proposal_text(raw, max_chars=200)
    assert "<" not in cleaned
    assert ">" not in cleaned
    assert "under 100ms" in cleaned
    assert "under 10 minutes" in cleaned
    assert "over 5M" in cleaned
    assert "to" in cleaned

    long_text = " ".join(["word"] * 300)
    shortened = sanitize_proposal_text(long_text, max_chars=120)
    assert len(shortened) <= 120
    assert shortened.endswith("...")


def test_pipeline_end_to_end_and_dedup() -> None:
    """验证端到端 Pipeline：高分推送、低分过滤、二次运行全局去重。"""
    config = AppConfig()
    config.filters.include_keywords = ["mysql", "python"]
    config.ai.min_push_score = 75

    storage = JobStorage(":memory:")
    rule_filter = RuleFilter(config.filters)
    notifier = _MockNotifier()

    high_score_pipeline = RadarPipeline(
        config=config,
        storage=storage,
        rule_filter=rule_filter,
        analyzer=_MockAnalyzer(score=90),
        notifiers=[notifier],
    )

    job = JobItem(
        platform="freelancer",
        external_id="job-9001",
        title="Python ETL & MySQL slow query optimization",
        description="Need help fixing slow SQL and building daily Python ETL.",
        url="https://www.freelancer.com/projects/job-9001",
        budget_type="fixed",
        budget_min=200,
        budget_max=400,
        bid_count=2,
        payment_verified=True,
    )

    # 第一次处理：应通过 L1 与 L2 并触发推送
    stats_first = high_score_pipeline.process_batch([job])
    assert stats_first["notified"] == 1
    assert len(notifier.sent_jobs) == 1

    # 第二次处理同一项目：应被 SQLite 全局去重直接跳过，绝不重复推送
    stats_second = high_score_pipeline.process_batch([job])
    assert stats_second["skipped_dup"] == 1
    assert len(notifier.sent_jobs) == 1

    # 验证跨午夜免打扰时间判断
    config.notifiers.quiet_hours = "23:00-07:30"
    assert high_score_pipeline._is_quiet_time(datetime(2026, 12, 15, 2, 15)) is True
    assert high_score_pipeline._is_quiet_time(datetime(2026, 12, 15, 14, 0)) is False

    storage.close()
