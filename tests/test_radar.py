"""
轻量接单雷达核心链路单元测试。

覆盖：
1. L1 硬规则过滤（关键词白名单、黑名单、投标数、预算、付款验证）；
2. Upwork 提醒邮件 HTML 解析与链接去重；
3. 英文提案清洗函数（自动消除 < > 敏感字符与超长安全截断）；
4. SQLite 持久化去重与 RadarPipeline 端到端 Mock 流转。
"""

import base64
import hashlib
import hmac
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

from src.ai.analyzer import (
    AIJobAnalyzer,
    lint_proposal_text,
    list_available_skills,
    sanitize_proposal_text,
)
from src.config import (
    AIConfig,
    AppConfig,
    EleduckSourceConfig,
    FilterConfig,
    FreelancerSourceConfig,
    GitHubIssuesSourceConfig,
    HackerNewsSourceConfig,
    RedditSourceConfig,
    SecretsConfig,
    V2exSourceConfig,
)
from src.filters.rule_filter import RuleFilter
from src.main import build_notifiers, parse_daily_summary_time, run_daily_summary
from src.models import AIAnalysisResult, JobItem
from src.notifiers.base import (
    BaseNotifier,
    format_daily_summary_markdown,
    format_markdown_message,
)
from src.notifiers.feishu import FeishuNotifier
from src.notifiers.telegram import TelegramNotifier
from src.pipeline import RadarPipeline
from src.sources.eleduck_api import EleduckApiSource
from src.sources.email_parsers.upwork import parse_upwork_email
from src.sources.freelancer_api import FreelancerApiSource
from src.sources.github_issues_source import GitHubIssuesSource
from src.sources.hn_source import HackerNewsSource
from src.sources.reddit_source import RedditSource
from src.sources.v2ex_api import V2exApiSource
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
        self.sent_texts: list[tuple[str, str]] = []

    @property
    def name(self) -> str:
        return "mock_notifier"

    def send(self, job: JobItem, analysis: Optional[AIAnalysisResult]) -> bool:
        self.sent_jobs.append((job, analysis))
        return True

    def send_text(self, title: str, markdown_content: str) -> bool:
        self.sent_texts.append((title, markdown_content))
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
    """验证英文提案清洗函数能彻底移除 < >、破折号与模板废话，并完整保留正文不做省略号截断。"""
    raw = (
        "Dear Hiring Manager, I hope this finds you well. "
        "Response time <100ms — latency < 10 minutes, scale >5M users, 3–5 days, ODS->DWD->ADS."
    )
    cleaned = sanitize_proposal_text(raw, max_chars=260)
    assert "<" not in cleaned
    assert ">" not in cleaned
    assert "—" not in cleaned
    assert "–" not in cleaned
    assert "dear hiring manager" not in cleaned.lower()
    assert "hope this finds you well" not in cleaned.lower()
    assert "under 100ms" in cleaned
    assert "under 10 minutes" in cleaned
    assert "over 5M" in cleaned
    assert "3-5 days" in cleaned
    assert "to" in cleaned

    # 即使超过建议 max_chars，也不得做 "..." 截断，确保推送的英文提案始终完整
    long_text = " ".join([f"word{i}" for i in range(150)])
    full_result = sanitize_proposal_text(long_text, max_chars=120)
    assert full_result == long_text
    assert not full_result.endswith("...")
    assert "word149" in full_result


def test_proposal_lint_and_five_move_prompt() -> None:
    """验证去 AI 味静态 Lint 校验与五步法 System Prompt 规范。"""
    bad_text = (
        "I am writing to apply for your cutting-edge project — let's delve into synergy. "
        "Reach me at dev@example.com or WhatsApp."
    )
    issues = lint_proposal_text(bad_text)
    assert any("破折号" in i for i in issues)
    assert any("delve" in i for i in issues)
    assert any("站外联系方式" in i for i in issues)

    clean_text = (
        "Hi, your slow checkout queries can be fixed by adding composite indexes and query caching. "
        "I previously cut MySQL latency under 100ms for a high-traffic SaaS platform. "
        "Plan: 1) Audit slow query logs; 2) Optimize indexes; 3) Benchmark load. "
        "Which MySQL version are you running?"
    )
    assert lint_proposal_text(clean_text) == []

    # 验证 System Prompt 已融入五步法、去 AI 味硬禁令与可配置提案翻译语言
    analyzer = AIJobAnalyzer(AIConfig(profile_path="nonexistent.md"), SecretsConfig())
    prompt = analyzer._build_system_prompt()
    assert "五步法" in prompt
    assert "Action Plan" in prompt
    assert "delve" in prompt
    assert "proposal_translation" in prompt
    assert "中文" in prompt

    # 验证自定义翻译目标语言（例如 日本語）与留空关闭翻译时的 Prompt 行为
    jp_analyzer = AIJobAnalyzer(
        AIConfig(profile_path="nonexistent.md", proposal_translation_language="日本語"),
        SecretsConfig(),
    )
    assert "日本語" in jp_analyzer._build_system_prompt()

    no_trans_analyzer = AIJobAnalyzer(
        AIConfig(profile_path="nonexistent.md", proposal_translation_language=""),
        SecretsConfig(),
    )
    assert "未开启提案翻译" in no_trans_analyzer._build_system_prompt()


def test_proposal_translation_sync_and_notifier_rendering() -> None:
    """验证提案译文字段双向兼容及飞书/企微钉钉/Telegram 推送完整展示英文提案与译文。"""
    job = JobItem(
        platform="freelancer",
        external_id="trans-001",
        title="Build Analytics API",
        description="Need Python FastAPI backend.",
        url="https://www.freelancer.com/projects/trans-001",
        budget_type="fixed",
        budget_min=400,
        budget_max=800,
    )

    # 1. 验证 proposal_translation 自动同步到 proposal_zh，且各渠道完整展示译文与语言标签
    analysis_jp = AIAnalysisResult(
        match_score=90,
        is_recommended=True,
        matched_skills=["Python", "FastAPI"],
        summary_zh="客户需要开发数据分析后端 API。",
        risk_flags=[],
        proposal_en="Hi, I can build your FastAPI analytics backend end to end. Which database are you using?",
        proposal_translation="こんにちは、FastAPI分析バックエンドを一貫して構築できます。ご利用のデータベースは何ですか？",
        proposal_translation_language="日本語",
    )
    assert analysis_jp.proposal_zh == analysis_jp.proposal_translation

    feishu_payload = FeishuNotifier("https://open.feishu.cn/open-apis/bot/v2/hook/test")._build_payload(
        job, analysis_jp
    )
    feishu_contents = [
        el["text"]["content"]
        for el in feishu_payload["card"]["elements"]
        if el.get("tag") == "div"
    ]
    feishu_joined = "\n".join(feishu_contents)
    assert analysis_jp.proposal_en in feishu_joined
    assert "提案翻译（日本語）" in feishu_joined
    assert analysis_jp.proposal_translation in feishu_joined

    md_text = format_markdown_message(job, analysis_jp)
    assert analysis_jp.proposal_en in md_text
    assert "提案翻译（日本語）" in md_text
    assert analysis_jp.proposal_translation in md_text

    tg_html = TelegramNotifier._format_html_message(job, analysis_jp)
    assert analysis_jp.proposal_en in tg_html
    assert "提案翻译（日本語）" in tg_html
    assert analysis_jp.proposal_translation in tg_html

    # 2. 验证历史字段 proposal_zh 也会自动回填到 proposal_translation（默认展示中文标签）
    analysis_zh = AIAnalysisResult(
        match_score=85,
        is_recommended=True,
        matched_skills=["Python"],
        summary_zh="需要 Python 脚本。",
        proposal_en="Hi, I can deliver this Python automation script cleanly.",
        proposal_zh="您好，我可以高质量交付这个 Python 自动化脚本。",
    )
    assert analysis_zh.proposal_translation == analysis_zh.proposal_zh
    assert "提案翻译（中文）" in format_markdown_message(job, analysis_zh)

    # 3. 验证译文为空时不渲染多余的翻译区块
    analysis_no_trans = AIAnalysisResult(
        match_score=82,
        is_recommended=True,
        matched_skills=["Python"],
        summary_zh="需要 Python 脚本。",
        proposal_en="Hi, I can deliver this cleanly.",
        proposal_translation="",
        proposal_translation_language="",
    )
    assert "提案翻译" not in format_markdown_message(job, analysis_no_trans)


def test_configurable_proposal_skills_loading_storage_and_display(tmp_path: Path) -> None:
    """验证多竞标 Skill 发现、动态加载切换、兜底回退、SQLite 记录与推送展示。"""
    # 1. 验证 4 个内置竞标 Skill 均已就绪
    available = list_available_skills(".agents/skills")
    for expected_skill in (
        "bid-proposal",
        "upwork-proposal-writing-skill",
        "upwork-proposal-generator",
        "upwork-skills",
    ):
        assert expected_skill in available

    # 2. 验证切换不同 Skill 时 System Prompt 正确加载对应方法论且移除 YAML Frontmatter
    skill_markers = {
        "upwork-proposal-writing-skill": "fahadqaseem/upwork-proposal-writing-skill",
        "upwork-proposal-generator": "Writer-Judge",
        "upwork-skills": "Top Rated Plus",
    }
    for skill_name, marker in skill_markers.items():
        analyzer = AIJobAnalyzer(
            AIConfig(profile_path="nonexistent.md", proposal_skill=skill_name),
            SecretsConfig(),
        )
        assert analyzer.proposal_skill_name == skill_name
        prompt = analyzer._build_system_prompt()
        assert f"【{skill_name}】" in prompt
        assert marker in prompt
        assert f"name: {skill_name}" not in prompt

    # 3. 验证不存在的 Skill 名称能安全回退至内置规则而不抛异常
    fallback_analyzer = AIJobAnalyzer(
        AIConfig(profile_path="nonexistent.md", proposal_skill="nonexistent-skill"),
        SecretsConfig(),
    )
    assert fallback_analyzer.proposal_skill_text == ""
    assert "五步法" in fallback_analyzer._build_system_prompt()

    # 4. 验证 Skill 名称在推送渠道展示与 SQLite 持久化
    job = JobItem(
        platform="freelancer",
        external_id="skill-ab-001",
        title="Optimize PostgreSQL Queries",
        description="Need query optimization.",
        url="https://www.freelancer.com/projects/skill-ab-001",
    )
    analysis = AIAnalysisResult(
        match_score=89,
        is_recommended=True,
        matched_skills=["PostgreSQL"],
        summary_zh="优化 PostgreSQL 慢查询。",
        proposal_en="Your checkout query stalls because of missing composite indexes.",
        proposal_translation="您的结账查询变慢是因为缺少联合索引。",
        proposal_skill="upwork-proposal-writing-skill",
    )

    feishu_payload = FeishuNotifier("https://open.feishu.cn/open-apis/bot/v2/hook/test")._build_payload(
        job, analysis
    )
    feishu_joined = "\n".join(
        el["text"]["content"]
        for el in feishu_payload["card"]["elements"]
        if el.get("tag") == "div"
    )
    assert "Skill: upwork-proposal-writing-skill" in feishu_joined
    assert "Skill: upwork-proposal-writing-skill" in format_markdown_message(job, analysis)
    assert "Skill: upwork-proposal-writing-skill" in TelegramNotifier._format_html_message(job, analysis)

    storage = JobStorage(str(tmp_path / "skill_ab.db"))
    storage.save_job(job, status="notified", analysis=analysis, notified=True)
    row = storage._conn.execute(
        "SELECT proposal_skill FROM jobs WHERE external_id = ?", ("skill-ab-001",)
    ).fetchone()
    assert row["proposal_skill"] == "upwork-proposal-writing-skill"
    storage.close()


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


def test_feishu_notifier_payload_sign_and_builder() -> None:
    """验证飞书群机器人卡片结构、官方 HMAC-SHA256 签名算法以及主入口渠道组装。"""
    secret = "feishu-test-secret"
    notifier = FeishuNotifier(
        webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-hook",
        secret=secret,
    )
    assert notifier.name == "feishu"

    # 1. 验证飞书官方签名算法：key = "{timestamp}\n{secret}", msg = b""
    ts = "1700000000"
    expected_sign = base64.b64encode(
        hmac.new(f"{ts}\n{secret}".encode("utf-8"), digestmod=hashlib.sha256).digest()
    ).decode("utf-8")
    assert notifier._build_sign(ts) == expected_sign

    job = JobItem(
        platform="freelancer",
        external_id="feishu-001",
        title="Build FastAPI backend for analytics",
        description="Need a senior Python engineer to build REST APIs.",
        url="https://www.freelancer.com/projects/feishu-001",
        budget_type="fixed",
        budget_min=300,
        budget_max=600,
        bid_count=3,
        payment_verified=True,
    )
    analysis = AIAnalysisResult(
        match_score=88,
        is_recommended=True,
        matched_skills=["Python", "FastAPI"],
        summary_zh="客户需要开发数据分析后端 REST API。",
        risk_flags=["工期较紧"],
        proposal_en="Hello, I can build your FastAPI analytics backend cleanly.",
        proposal_zh="您好，我可以高质量交付您的 FastAPI 后端服务。",
    )

    # 2. 验证带 AI 分析的高分交互卡片结构与签名注入
    payload = notifier._build_payload(job, analysis)
    assert payload["msg_type"] == "interactive"
    assert payload["card"]["header"]["template"] == "green"
    assert "[88分]" in payload["card"]["header"]["title"]["content"]
    assert "timestamp" in payload and "sign" in payload
    # 最后一个元素应为直达项目按钮
    assert payload["card"]["elements"][-1]["tag"] == "action"
    assert payload["card"]["elements"][-1]["actions"][0]["url"] == job.url

    # 3. 验证无 AI 分析时的降级卡片（蓝色主题）与无密钥不注入签名
    plain_notifier = FeishuNotifier(
        webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-hook",
        secret="",
    )
    fallback_payload = plain_notifier._build_payload(job, None)
    assert fallback_payload["card"]["header"]["template"] == "blue"
    assert "timestamp" not in fallback_payload
    assert "sign" not in fallback_payload

    # 4. 验证主入口 build_notifiers 正确组装飞书通知器
    cfg = AppConfig()
    cfg.notifiers.wecom_enabled = False
    cfg.notifiers.feishu_enabled = True
    cfg.secrets.feishu_webhook_url = "https://open.feishu.cn/open-apis/bot/v2/hook/test-hook"
    cfg.secrets.feishu_secret = secret
    built = build_notifiers(cfg)
    assert len(built) == 1
    assert isinstance(built[0], FeishuNotifier)


def test_storage_skills_persistence_migration_and_stats(tmp_path: Path) -> None:
    """验证 SQLite 技能标签落库、旧版本数据库自动迁移及高频技能排行统计。"""
    db_file = tmp_path / "legacy_bidscout.db"

    # 1. 模拟旧版本数据库表结构（不包含 skills 字段），验证平滑迁移能力
    legacy_conn = sqlite3.connect(db_file)
    with legacy_conn:
        legacy_conn.execute(
            """
            CREATE TABLE jobs (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                platform          TEXT NOT NULL,
                external_id       TEXT NOT NULL,
                title             TEXT NOT NULL,
                url               TEXT NOT NULL,
                budget_text       TEXT,
                bid_count         INTEGER,
                payment_verified  INTEGER,
                status            TEXT NOT NULL,
                reject_reason     TEXT,
                match_score       INTEGER,
                summary_zh        TEXT,
                risk_flags        TEXT,
                proposal_en       TEXT,
                proposal_zh       TEXT,
                created_at        TEXT NOT NULL,
                notified_at       TEXT,
                UNIQUE(platform, external_id)
            )
            """
        )
        legacy_conn.execute(
            """
            INSERT INTO jobs (platform, external_id, title, url, status, created_at)
            VALUES ('freelancer', 'legacy-1', 'Legacy job without skills', 'https://example.com/1', 'dry_run', '2026-12-15T00:00:00Z')
            """
        )
    legacy_conn.close()

    # 2. 用 JobStorage 打开旧库，应自动执行 ALTER TABLE 补充 skills 列并保留旧记录
    storage = JobStorage(str(db_file))
    assert storage.exists("freelancer", "legacy-1") is True

    # 3. 写入带官方技能标签的新项目（含大小写混合与单项目内重复标签）
    job1 = JobItem(
        platform="freelancer",
        external_id="skill-1",
        title="Python & MySQL Backend",
        description="Build API",
        url="https://example.com/s1",
        skills=["Python", "python", "MySQL", "FastAPI"],
    )
    job2 = JobItem(
        platform="freelancer",
        external_id="skill-2",
        title="Data Pipeline",
        description="ETL work",
        url="https://example.com/s2",
        skills=["Python", "SQL", "Docker"],
    )
    job3 = JobItem(
        platform="upwork_email",
        external_id="skill-3",
        title="Frontend Fix",
        description="React bug",
        url="https://example.com/s3",
        skills=["React", "TypeScript"],
    )
    storage.save_job(job1, status="notified", notified=True)
    storage.save_job(job2, status="notified", notified=True)
    storage.save_job(job3, status="filtered_l1", reject_reason="测试过滤")

    # 4. 验证全部状态统计（含 1 条无 skills 的历史记录 + 3 条新记录，且按 platform 分组）
    all_report = storage.get_skill_stats(limit=10)
    assert all_report["total_jobs"] == 4
    assert all_report["jobs_with_skills"] == 3
    # Python 跨两条记录出现 2 次，应排第 1（同项目重复 python 不重复计数）
    assert all_report["top_skills"][0] == ("Python", 2)
    assert set(all_report["by_platform"].keys()) == {"freelancer", "upwork_email"}
    assert all_report["by_platform"]["freelancer"]["jobs_with_skills"] == 2
    assert all_report["by_platform"]["upwork_email"]["jobs_with_skills"] == 1
    assert ("React", 1) in all_report["by_platform"]["upwork_email"]["top_skills"]

    # 5. 验证按 platform 精准过滤统计
    upwork_report = storage.get_skill_stats(limit=10, platform="upwork_email")
    assert upwork_report["total_jobs"] == 1
    assert list(upwork_report["by_platform"].keys()) == ["upwork_email"]
    upwork_skills = [name for name, _ in upwork_report["top_skills"]]
    assert "React" in upwork_skills
    assert "Python" not in upwork_skills

    # 6. 验证按 status 过滤统计
    notified_report = storage.get_skill_stats(limit=10, status="notified")
    assert notified_report["total_jobs"] == 2
    assert notified_report["jobs_with_skills"] == 2
    skill_names = [name for name, _ in notified_report["top_skills"]]
    assert "Python" in skill_names
    assert "React" not in skill_names

    # 7. 验证 refresh_top_skills(limit=50) 将分平台 Top 技能持久化到 skill_stats 表
    saved_counts = storage.refresh_top_skills(limit=50)
    assert saved_counts["freelancer"] == 5
    assert saved_counts["upwork_email"] == 2
    saved_freelancer = storage.get_saved_top_skills(platform="freelancer")
    assert saved_freelancer[0]["rank"] == 1
    assert saved_freelancer[0]["skill_name"] == "Python"
    assert saved_freelancer[0]["job_count"] == 2
    assert saved_freelancer[0]["ratio"] == 100.0

    # 验证超过 50 个技能时严格截断只保留 Top 50
    many_skills = [f"Skill_{i:02d}" for i in range(60)]
    storage.save_job(
        JobItem(
            platform="freelancer",
            external_id="skill-many",
            title="Many skills project",
            description="Test top 50 cap",
            url="https://example.com/many",
            skills=many_skills,
        ),
        status="dry_run",
    )
    capped_counts = storage.refresh_top_skills(limit=50, platform="freelancer")
    assert capped_counts["freelancer"] == 50
    assert len(storage.get_saved_top_skills(platform="freelancer")) == 50

    storage.close()


def test_freelancer_api_skill_ids_query_params() -> None:
    """验证 FreelancerApiSource 正确将 skill_ids 编码为多值 jobs[] 参数。"""
    cfg = FreelancerSourceConfig(
        enabled=True,
        limit_per_query=50,
        skill_ids=[3380, 7, 13],
        queries=[],
    )
    source = FreelancerApiSource(cfg, oauth_token="dummy-token")

    # 1. 不带 query 时，仅包含 jobs[] 技能 ID 且不包含 query 与 reverse_sort 参数
    params_no_query = source._build_query_params("")
    job_params = [val for key, val in params_no_query if key == "jobs[]"]
    assert job_params == [3380, 7, 13]
    assert all(key != "query" for key, _ in params_no_query)
    assert all(key != "reverse_sort" for key, _ in params_no_query)
    assert ("sort_field", "submitdate") in params_no_query

    # 2. 同时带 query 时，jobs[] 与 query 均可正确叠加，且包含国家/位置详情参数
    params_with_query = source._build_query_params("FastAPI")
    assert ("query", "FastAPI") in params_with_query
    assert ("jobs[]", 13) in params_with_query
    assert ("user_country_details", "true") in params_with_query
    assert ("location_details", "true") in params_with_query

    # 3. 验证多路径客户国家提取（优先 users[owner_id].location.country.name，缺失时回退 code / proj.location）
    proj_with_owner = {
        "id": 9001,
        "title": "Build API",
        "owner_id": 42,
        "type": "fixed",
        "budget": {"minimum": 100, "maximum": 300},
        "currency": {"code": "USD", "exchange_rate": 1.0},
    }
    users_map = {
        "42": {
            "status": {"payment_verified": True},
            "location": {"country": {"name": "United States", "code": "US"}},
        }
    }
    parsed_1 = source._parse_project(proj_with_owner, users_map)
    assert parsed_1 is not None
    assert parsed_1.client_country == "United States"
    assert parsed_1.payment_verified is True

    proj_fallback = {
        "id": 9002,
        "title": "Fallback Country",
        "owner_id": 99,
        "location": {"country": {"name": None, "code": "gb"}},
    }
    parsed_2 = source._parse_project(proj_fallback, {})
    assert parsed_2 is not None
    assert parsed_2.client_country == "GB"

    # 4. 验证 Upwork 邮件摘要中的客户国家提取
    upwork_html = """
    <html><body><div>
      <a href="https://www.upwork.com/jobs/Python-ETL_~01xyz999/">Python ETL Pipeline</a>
      <p>Client location: Australia · Fixed-price $500</p>
    </div></body></html>
    """
    upwork_jobs = parse_upwork_email("Upwork Alert", "", upwork_html)
    assert len(upwork_jobs) == 1
    assert upwork_jobs[0].client_country == "Australia"


def test_budget_usd_conversion_and_utc8_publish_time() -> None:
    """验证非美元预算自动折算美元价格、发布时间转 UTC+8，以及各推送渠道展示效果。"""
    # 1. 验证 INR 使用平台实时汇率换算 USD，以及 UTC -> UTC+8 时间转换
    inr_job = JobItem(
        platform="freelancer",
        external_id="fx-001",
        title="Build Python Data Pipeline",
        description="ETL project",
        url="https://www.freelancer.com/projects/fx-001",
        budget_type="fixed",
        budget_min=12500,
        budget_max=37500,
        currency="INR",
        exchange_rate=0.012,
        client_country="United States",
        published_at=datetime(2026, 12, 16, 2, 6, 50, tzinfo=timezone.utc),
    )
    assert inr_job.format_published_at_utc8() == "2026-12-16 10:06 (UTC+8)"
    assert inr_job.format_budget() == "INR 12500 - 37500 (≈ USD 150 - 450)"

    # 2. 验证 EUR 时薪在未提供实时汇率时自动回退内置参考汇率
    eur_job = JobItem(
        platform="freelancer",
        external_id="fx-002",
        title="Senior Java Consultant",
        description="Hourly tuning",
        url="https://www.freelancer.com/projects/fx-002",
        budget_type="hourly",
        budget_min=50,
        budget_max=80,
        currency="EUR",
    )
    assert eur_job.format_published_at_utc8() == "未知"
    assert "EUR 50 - 80/hr (≈ USD " in eur_job.format_budget()
    assert eur_job.format_budget().endswith("/hr)")

    # 3. 验证 USD 原币种不重复追加换算说明
    usd_job = inr_job.model_copy(
        update={"currency": "USD", "budget_min": 200, "budget_max": 500, "exchange_rate": 1.0}
    )
    assert usd_job.format_budget() == "USD 200 - 500"

    # 4. 验证飞书、Markdown（企微/钉钉）与 Telegram 推送内容均包含 UTC+8 发布时间、客户地区与美元换算价
    feishu_payload = FeishuNotifier("https://open.feishu.cn/open-apis/bot/v2/hook/test")._build_payload(
        inr_job, None
    )
    feishu_meta = feishu_payload["card"]["elements"][0]["text"]["content"]
    assert "2026-12-16 10:06 (UTC+8)" in feishu_meta
    assert "United States" in feishu_meta
    assert "≈ USD 150 - 450" in feishu_meta

    md_text = format_markdown_message(inr_job, None)
    assert "2026-12-16 10:06 (UTC+8)" in md_text
    assert "United States" in md_text
    assert "≈ USD 150 - 450" in md_text

    tg_html = TelegramNotifier._format_html_message(inr_job, None)
    assert "2026-12-16 10:06 (UTC+8)" in tg_html
    assert "United States" in tg_html
    assert "≈ USD 150 - 450" in tg_html


def test_daily_summary_stats_rendering_and_schedule_time() -> None:
    """验证每日采集总结的东八区自然日统计、Markdown 渲染、推送调用与时间解析。"""
    assert parse_daily_summary_time("07:00") == (7, 0)
    assert parse_daily_summary_time("08:30") == (8, 30)
    assert parse_daily_summary_time("invalid") == (7, 0)

    storage = JobStorage(":memory:")
    job_yesterday_1 = JobItem(
        platform="freelancer",
        external_id="d-1",
        title="Build RAG Chatbot",
        description="AI project",
        url="https://www.freelancer.com/projects/d-1",
        budget_type="fixed",
        budget_min=500,
        budget_max=1000,
        currency="USD",
        client_country="United Kingdom",
        skills=["Python", "AI Chatbot"],
    )
    job_yesterday_2 = JobItem(
        platform="freelancer",
        external_id="d-2",
        title="Simple Logo",
        description="Design",
        url="https://www.freelancer.com/projects/d-2",
        client_country="India",
        skills=["Graphic Design"],
    )
    job_today = JobItem(
        platform="freelancer",
        external_id="d-3",
        title="Today Project",
        description="Should not be counted in yesterday summary",
        url="https://www.freelancer.com/projects/d-3",
        client_country="Australia",
        skills=["Java"],
    )

    storage.save_job(
        job_yesterday_1,
        status="notified",
        analysis=AIAnalysisResult(
            match_score=91,
            is_recommended=True,
            matched_skills=["Python", "AI Chatbot"],
            summary_zh="构建 RAG 智能客服。",
            risk_flags=[],
            proposal_en="Hello, I can build your RAG chatbot.",
            proposal_zh="您好，我可以为您搭建 RAG 智能客服。",
        ),
        notified=True,
    )
    storage.save_job(job_yesterday_2, status="filtered_l1", reject_reason="命中排除词")
    storage.save_job(job_today, status="dry_run")

    # 手动设置 created_at 验证东八区 2026-12-15 边界（UTC 2026-12-14 16:00 ~ 2026-12-15 15:59）
    with storage._conn:
        storage._conn.execute(
            "UPDATE jobs SET created_at = '2026-12-15T02:00:00+00:00' WHERE external_id = 'd-1'"
        )
        storage._conn.execute(
            "UPDATE jobs SET created_at = '2026-12-14T16:30:00+00:00' WHERE external_id = 'd-2'"
        )
        storage._conn.execute(
            "UPDATE jobs SET created_at = '2026-12-15T16:05:00+00:00' WHERE external_id = 'd-3'"
        )

    cfg = AppConfig()
    notifier = _MockNotifier()
    summary = run_daily_summary(
        config=cfg,
        storage=storage,
        notifiers=[notifier],
        target_date=date(2026, 12, 15),
        dry_run=False,
    )

    assert summary["date_str"] == "2026-12-15"
    assert summary["total"] == 2
    assert summary["by_status"]["notified"] == 1
    assert summary["by_status"]["filtered_l1"] == 1
    assert summary["top_jobs"][0]["match_score"] == 91
    assert summary["top_jobs"][0]["client_country"] == "United Kingdom"

    assert len(notifier.sent_texts) == 1
    sent_title, sent_body = notifier.sent_texts[0]
    assert "2026-12-15" in sent_title
    assert "Build RAG Chatbot" in sent_body
    assert "United Kingdom" in sent_body
    assert "AI Chatbot" in sent_body

    # 验证无数据日期的友好提示文案
    empty_md = format_daily_summary_markdown(storage.get_daily_summary(target_date=date(2026, 1, 1)))
    assert "昨日未采集到任何新项目" in empty_md

    storage.close()


def test_eleduck_api_source_parsing_and_filtering() -> None:
    """验证电鸭社区公开 JSON API 帖子解析、城市提取、关闭过滤与标签白名单。"""
    source = EleduckApiSource(
        EleduckSourceConfig(enabled=True, category=5, pages=1, only_open=True, include_tags=["兼职"])
    )
    open_post = {
        "id": "EQfZ99",
        "title": "招聘兼职 Python + React 全栈工程师",
        "summary": "远程协作，按里程碑结算。",
        "published_at": "2026-12-18T11:06:07.393+08:00",
        "closed": False,
        "deleted": False,
        "comments_count": 4,
        "tags": [
            {"name": "兼职远程", "tag_group": {"code": "job_type"}},
            {"name": "开发", "tag_group": {"code": "skill_type"}},
            {"name": "上海", "tag_group": {"code": "city"}},
            {"name": "其它", "tag_group": {"code": "field"}},
        ],
    }
    closed_post = {**open_post, "id": "EQfZ00", "closed": True}
    unmatched_tag_post = {
        **open_post,
        "id": "EQfZ01",
        "tags": [{"name": "全职远程", "tag_group": {"code": "job_type"}}],
    }

    assert source._should_keep_post(open_post) is True
    assert source._should_keep_post(closed_post) is False
    assert source._should_keep_post(unmatched_tag_post) is False

    job = source._parse_post(open_post, detail_text="详细需求：熟悉 FastAPI 与 React。")
    assert job is not None
    assert job.platform == "eleduck"
    assert job.external_id == "EQfZ99"
    assert job.url == "https://eleduck.com/posts/EQfZ99"
    assert job.client_country == "上海"
    assert "兼职远程" in job.skills and "开发" in job.skills
    assert "其它" not in job.skills
    assert job.bid_count == 4
    assert job.published_at is not None
    assert "FastAPI" in job.description


def test_v2ex_api_source_parsing_and_filtering() -> None:
    """验证 V2EX 公开 JSON API 主题解析、已删除过滤与远程/兼职过滤逻辑。"""
    source = V2exApiSource(
        V2exSourceConfig(enabled=True, nodes=["remote", "jobs"], only_remote_or_freelance=True)
    )
    remote_topic = {
        "id": 1265716,
        "title": "招后端开发（支持远程兼职）",
        "content": "熟悉 Python FastAPI 与 PostgreSQL，按里程碑结算。",
        "url": "https://www.v2ex.com/t/1265716",
        "created": 1797577785,
        "replies": 3,
        "deleted": 0,
        "node": {"name": "jobs", "title": "酷工作"},
    }
    onsite_topic = {
        **remote_topic,
        "id": 1265717,
        "title": "上海张江全职坐班 Java 架构师",
        "content": "需现场打卡办公。",
    }
    deleted_topic = {**remote_topic, "id": 1265718, "deleted": 1}

    assert source._should_keep_topic(remote_topic, "jobs") is True
    assert source._should_keep_topic(onsite_topic, "jobs") is False
    # remote 节点天然为远程岗位，直接放行
    assert source._should_keep_topic(onsite_topic, "remote") is True
    assert source._should_keep_topic(deleted_topic, "remote") is False

    job = source._parse_topic(remote_topic, fallback_node="jobs")
    assert job is not None
    assert job.platform == "v2ex"
    assert job.external_id == "1265716"
    assert job.url == "https://www.v2ex.com/t/1265716"
    assert job.bid_count == 3
    assert "酷工作" in job.skills
    assert job.published_at is not None


def test_proactive_lead_sources_hn_reddit_and_outreach_skill() -> None:
    """验证 Hacker News、Reddit 双模式主动需求源解析与 community-outreach 破冰 Skill。"""
    # 1. 验证 community-outreach Skill 已就绪
    assert "community-outreach" in list_available_skills(".agents/skills")

    # 2. 验证 Hacker News 仅保留 SEEKING FREELANCER 一级评论
    hn = HackerNewsSource(HackerNewsSourceConfig(enabled=True, only_seeking_freelancer=True))
    seeking_freelancer = {
        "objectID": "44001122",
        "parent_id": 44000000,
        "created_at_i": 1797577785,
        "comment_text": "<p>SEEKING FREELANCER | Remote | Python &amp; FastAPI</p><p>Need help scaling ETL.</p>",
    }
    seeking_work = {
        "objectID": "44001123",
        "parent_id": 44000000,
        "comment_text": "<p>SEEKING WORK | Senior React developer available now.</p>",
    }
    nested_reply = {
        "objectID": "44001124",
        "parent_id": 44001122,
        "comment_text": "<p>SEEKING FREELANCER reply</p>",
    }
    assert hn._should_keep_comment(seeking_freelancer, 44000000) is True
    assert hn._should_keep_comment(seeking_work, 44000000) is False
    assert hn._should_keep_comment(nested_reply, 44000000) is False

    hn_job = hn._parse_comment(seeking_freelancer)
    assert hn_job is not None
    assert hn_job.platform == "hackernews"
    assert hn_job.signal_type == "explicit_hiring"
    assert hn_job.url == "https://news.ycombinator.com/item?id=44001122"
    assert "FastAPI" in hn_job.description

    # 3. 验证 Reddit Atom RSS 明牌发单区与隐性痛点区解析与过滤
    reddit = RedditSource(
        RedditSourceConfig(
            enabled=True,
            hiring_subreddits=["forhire"],
            pain_subreddits=["shopify"],
            pain_keywords=["automate", "sync"],
        )
    )
    sample_atom = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>t3_abc1</id>
        <title>[Hiring] Need Python developer to build Shopify sync script</title>
        <link href="https://www.reddit.com/r/forhire/comments/abc1/test/" />
        <published>2026-12-20T01:00:00+00:00</published>
        <content type="html">&lt;p&gt;Budget $500, need API sync.&lt;/p&gt;</content>
      </entry>
      <entry>
        <id>t3_abc2</id>
        <title>[For Hire] Senior Web Developer looking for work</title>
        <link href="https://www.reddit.com/r/forhire/comments/abc2/self/" />
        <published>2026-12-20T01:05:00+00:00</published>
        <content type="html">&lt;p&gt;Hire me.&lt;/p&gt;</content>
      </entry>
    </feed>
    """
    hiring_items = reddit._parse_atom_feed(sample_atom, subreddit="forhire", signal_type="explicit_hiring")
    assert len(hiring_items) == 1
    assert hiring_items[0].platform == "reddit"
    assert hiring_items[0].signal_type == "explicit_hiring"
    assert "r/forhire" in hiring_items[0].skills

    pain_atom = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>t3_pain1</id>
        <title>How can I automate inventory sync between Shopify and ERP?</title>
        <link href="https://www.reddit.com/r/shopify/comments/pain1/sync/" />
        <updated>2026-12-20T02:00:00+00:00</updated>
        <content type="html">&lt;p&gt;Doing CSV uploads manually every day.&lt;/p&gt;</content>
      </entry>
      <entry>
        <id>t3_noise1</id>
        <title>What is your favorite store theme color?</title>
        <link href="https://www.reddit.com/r/shopify/comments/noise1/theme/" />
        <updated>2026-12-20T02:05:00+00:00</updated>
        <content type="html">&lt;p&gt;Just curious.&lt;/p&gt;</content>
      </entry>
    </feed>
    """
    pain_items = reddit._parse_atom_feed(pain_atom, subreddit="shopify", signal_type="implicit_pain")
    assert len(pain_items) == 1
    assert pain_items[0].signal_type == "implicit_pain"
    assert pain_items[0].external_id == "t3_pain1"

    # 4. 验证 Arctic Shift 公开 API 帖子解析（含 t3_ ID 规范化与 [removed] 过滤）
    arctic_posts = [
        {
            "id": "as9988",
            "title": "[HIRING] Build FastAPI + React internal tool",
            "selftext": "Remote contract, $800 budget.",
            "permalink": "/r/forhire/comments/as9988/build_fastapi/",
            "created_utc": 1797577785,
            "num_comments": 2,
        },
        {
            "id": "as9989",
            "title": "[HIRING] Removed post",
            "selftext": "[removed]",
            "permalink": "/r/forhire/comments/as9989/removed/",
            "created_utc": 1797577790,
        },
        {
            "id": "as9990",
            "title": "[For Hire] Freelance designer",
            "selftext": "Portfolio link",
            "permalink": "/r/forhire/comments/as9990/for_hire/",
            "created_utc": 1797577795,
        },
    ]
    arctic_items = reddit._parse_post_dicts(arctic_posts, subreddit="forhire", signal_type="explicit_hiring")
    assert len(arctic_items) == 1
    assert arctic_items[0].external_id == "t3_as9988"
    assert arctic_items[0].bid_count == 2
    assert arctic_items[0].url == "https://www.reddit.com/r/forhire/comments/as9988/build_fastapi/"


def test_two_stage_pipeline_saves_tokens_and_tracks_usage() -> None:
    """验证两阶段 AI 快筛跳过低分单写提案、按信号类型分组命中缓存，以及 Token 用量统计落库。"""
    storage = JobStorage(":memory:")
    config = AppConfig()
    config.filters.include_keywords = []
    config.ai.min_push_score = 75

    class _TwoStageMockAnalyzer:
        def __init__(self) -> None:
            self.screened: list[str] = []
            self.proposed: list[str] = []

        def screen(self, job: JobItem) -> AIAnalysisResult:
            self.screened.append(job.external_id)
            score = 88 if "good" in job.external_id else 40
            storage.record_ai_usage(
                {
                    "stage": "screen",
                    "model": "deepseek-chat",
                    "platform": job.platform,
                    "external_id": job.external_id,
                    "prompt_tokens": 1000,
                    "completion_tokens": 100,
                    "total_tokens": 1100,
                    "cache_hit_tokens": 800,
                }
            )
            return AIAnalysisResult(
                match_score=score,
                is_recommended=score >= 75,
                matched_skills=["Python"],
                summary_zh="快筛摘要",
                risk_flags=[],
                proposal_en="",
                proposal_zh="",
            )

        def generate_proposal(self, job: JobItem, screening: AIAnalysisResult) -> AIAnalysisResult:
            self.proposed.append(job.external_id)
            storage.record_ai_usage(
                {
                    "stage": "proposal",
                    "model": "deepseek-chat",
                    "platform": job.platform,
                    "external_id": job.external_id,
                    "prompt_tokens": 2000,
                    "completion_tokens": 500,
                    "total_tokens": 2500,
                    "cache_hit_tokens": 1500,
                }
            )
            return screening.model_copy(
                update={
                    "proposal_en": "Hi, I can solve this quickly.",
                    "proposal_translation": "您好，我可以快速解决这个问题。",
                    "proposal_zh": "您好，我可以快速解决这个问题。",
                    "proposal_skill": "community-outreach"
                    if job.signal_type != "job_board"
                    else "upwork-skills",
                }
            )

    analyzer = _TwoStageMockAnalyzer()
    notifier = _MockNotifier()
    pipeline = RadarPipeline(
        config=config,
        storage=storage,
        rule_filter=RuleFilter(config.filters),
        analyzer=analyzer,  # type: ignore[arg-type]
        notifiers=[notifier],
    )

    jobs = [
        JobItem(
            platform="reddit",
            external_id="good-reddit-1",
            title="Need Shopify sync",
            description="Automate ERP sync",
            url="https://reddit.com/1",
            signal_type="implicit_pain",
        ),
        JobItem(
            platform="v2ex",
            external_id="low-v2ex-1",
            title="招数值策划",
            description="游戏数值",
            url="https://v2ex.com/1",
            signal_type="job_board",
        ),
        JobItem(
            platform="freelancer",
            external_id="good-fl-1",
            title="Build FastAPI backend",
            description="Python API",
            url="https://freelancer.com/1",
            signal_type="job_board",
        ),
    ]

    stats = pipeline.process_batch(jobs)
    assert stats["filtered_ai"] == 1
    assert stats["notified"] == 2
    # 全部 3 条都经过轻量快筛，但低分单 low-v2ex-1 跳过了写提案
    assert analyzer.screened == ["good-reddit-1", "low-v2ex-1", "good-fl-1"]
    # L2b 精写按 signal_type 分组（job_board 在前，implicit_pain 在后），避免 Skill 切换击穿缓存
    assert analyzer.proposed == ["good-fl-1", "good-reddit-1"]

    overview = storage.get_analytics_overview(range_key="today")
    usage = overview["ai_usage"]
    assert usage["total_calls"] == 5
    assert usage["screen_calls"] == 3
    assert usage["proposal_calls"] == 2
    assert usage["saved_proposal_calls"] == 1
    assert usage["prompt_tokens"] == 7000
    assert usage["completion_tokens"] == 1300
    assert usage["cache_hit_tokens"] == 5400
    assert usage["cache_hit_rate"] == 77.1
    assert usage["estimated_cost_cny"] > 0

    storage.close()


def test_github_issues_source_parsing_and_filtering() -> None:
    """验证 GitHub Issues 定制需求雷达的意图词初筛、PR 剔除与标准 JobItem 解析。"""
    source = GitHubIssuesSource(
        GitHubIssuesSourceConfig(
            enabled=True,
            repos=["langgenius/dify"],
            keywords=["二开", "私有化", "consultant", "paid support"],
        )
    )
    matched_issue = {
        "number": 12888,
        "title": "寻求 Dify 私有化部署与企业微信二开支持",
        "body": "我们团队希望定制私有化集群并接入内部 SSO，有预算。",
        "html_url": "https://github.com/langgenius/dify/issues/12888",
        "created_at": "2026-12-20T03:00:00Z",
        "comments": 2,
        "user": {"login": "enterprise-buyer"},
        "labels": [{"name": "enterprise"}, {"name": "deployment"}],
    }
    plain_bug = {
        "number": 12889,
        "title": "Typo in README.md",
        "body": "Small spelling mistake on line 10.",
        "html_url": "https://github.com/langgenius/dify/issues/12889",
        "created_at": "2026-12-20T03:05:00Z",
        "comments": 0,
        "labels": [{"name": "bug"}],
    }
    pr_item = {
        **matched_issue,
        "number": 12890,
        "pull_request": {"url": "https://api.github.com/repos/langgenius/dify/pulls/12890"},
    }

    assert source._matches_keywords(matched_issue) is True
    assert source._matches_keywords(plain_bug) is False
    assert source._matches_keywords(pr_item) is False

    job = source._parse_issue(matched_issue, repo="langgenius/dify")
    assert job is not None
    assert job.platform == "github_issues"
    assert job.external_id == "langgenius/dify#12888"
    assert job.signal_type == "implicit_pain"
    assert job.bid_count == 2
    assert "langgenius/dify" in job.skills
    assert "enterprise" in job.skills
    assert job.published_at is not None
    assert "@enterprise-buyer" in job.description

    # 验证全网悬赏 Bounty 模式：自动提取 $ 金额、技术栈初筛与高评论防内卷过滤
    bounty_issue = {
        "number": 402,
        "title": "[$1,200] Build Python async webhook connector",
        "body": "Paid bounty for adding FastAPI webhook support. Reward: 1200 USDC.",
        "html_url": "https://github.com/acme/sdk/issues/402",
        "repository_url": "https://api.github.com/repos/acme/sdk",
        "created_at": "2026-12-20T04:00:00Z",
        "comments": 1,
        "labels": [{"name": "bounty"}, {"name": "python"}],
    }
    crowded_bounty = {**bounty_issue, "number": 403, "comments": 35}
    non_dev_bounty = {
        **bounty_issue,
        "number": 404,
        "title": "Literature audit for biology paper",
        "body": "No coding required.",
        "labels": [{"name": "bounty"}],
    }

    assert source._matches_bounty_rules(bounty_issue) is True
    assert source._matches_bounty_rules(crowded_bounty) is False
    assert source._matches_bounty_rules(non_dev_bounty) is False

    bounty_job = source._parse_issue(
        bounty_issue,
        repo=source._extract_repo_name(bounty_issue),
        signal_type="explicit_hiring",
    )
    assert bounty_job is not None
    assert bounty_job.external_id == "acme/sdk#402"
    assert bounty_job.signal_type == "explicit_hiring"
    assert bounty_job.budget_type == "fixed"
    assert bounty_job.budget_min == 1200.0
    assert bounty_job.budget_max == 1200.0
    assert source._extract_bounty_usd("Fix bug", ["bounty"], "Reward 500 USDC") == 500.0


def test_per_platform_skill_routing() -> None:
    """验证不同平台自动路由到各自的专属竞标/破冰 Skill（含 upwork_email 复用与全局默认回退）。"""
    analyzer = AIJobAnalyzer(
        AIConfig(
            profile_path="nonexistent.md",
            proposal_skill="bid-proposal",
            platform_skills={
                "freelancer": "upwork-proposal-writing-skill",
                "upwork": "upwork-skills",
                "xiaohongshu": "community-outreach",
            },
        ),
        SecretsConfig(),
    )

    fl_job = JobItem(platform="freelancer", external_id="1", title="FL", description="d", url="https://a")
    up_email_job = JobItem(platform="upwork_email", external_id="2", title="UP", description="d", url="https://b")
    xhs_job = JobItem(platform="xiaohongshu", external_id="3", title="XHS", description="d", url="https://c")
    v2ex_job = JobItem(platform="v2ex", external_id="4", title="V2", description="d", url="https://d")

    assert analyzer.get_effective_skill_name(fl_job) == "upwork-proposal-writing-skill"
    assert analyzer.get_effective_skill_name(up_email_job) == "upwork-skills"
    assert analyzer.get_effective_skill_name(xhs_job) == "community-outreach"
    assert analyzer.get_effective_skill_name(v2ex_job) == "bid-proposal"


def test_reddit_global_tool_request_filtering_and_routing() -> None:
    """
    验证 Reddit 全站「求工具/求网站」模式：
    1. 能精准捕获 r/TattooArtists 这类长尾垂直职业板块的真实软件/网站需求；
    2. 自动过滤噪音板块（r/piracy）、NSFW 帖、过短水帖与无商业动作词的帖子；
    3. L1 规则过滤器对 tool_request 免除技术栈白名单校验（防误杀非技术老板帖）；
    4. AI 分析器自动将 tool_request 路由至 community-outreach 破冰 Skill。
    """
    cfg = RedditSourceConfig(enabled=True, enable_global_search=True)
    reddit = RedditSource(cfg)

    mock_posts = [
        # 正向案例：r/TattooArtists 纹身师求可上传图稿的网站（不含 Python/React 技术词）
        {
            "id": "1ypw0o6",
            "subreddit": "TattooArtists",
            "title": "Looking for a website where I can upload all my tattoo flash portfolio",
            "selftext": "I want my clients to browse my flash gallery and request booking appointments easily.",
            "permalink": "/r/TattooArtists/comments/1ypw0o6/looking_for_a_website/",
            "created_utc": 1766390400,
            "num_comments": 4,
            "over_18": False,
        },
        # 噪音 1：命中噪音板块黑名单 r/piracy
        {
            "id": "noise1",
            "subreddit": "Piracy",
            "title": "Looking for a website to watch movies free",
            "selftext": "Need a platform to stream movies for free with no ads for my team.",
            "permalink": "/r/Piracy/comments/noise1/movies/",
            "over_18": False,
        },
        # 噪音 2：NSFW 帖子
        {
            "id": "noise2",
            "subreddit": "TattooArtists",
            "title": "Looking for a website to upload portfolio",
            "selftext": "NSFW portfolio upload for clients and booking.",
            "permalink": "/r/TattooArtists/comments/noise2/nsfw/",
            "over_18": True,
        },
        # 噪音 3：过短水帖
        {
            "id": "noise3",
            "subreddit": "photography",
            "title": "Looking for a website",
            "selftext": "Help",
            "permalink": "/r/photography/comments/noise3/short/",
            "over_18": False,
        },
        # 噪音 4：未命中任何商业/工作流动作词
        {
            "id": "noise4",
            "subreddit": "casualconversation",
            "title": "Looking for a website with funny cat pictures",
            "selftext": "Just bored on a rainy afternoon and want to look at cute cats.",
            "permalink": "/r/casualconversation/comments/noise4/cats/",
            "over_18": False,
        },
    ]

    items = reddit._parse_global_post_dicts(mock_posts, matched_query="looking for a website")
    assert len(items) == 1
    item = items[0]
    assert item.external_id == "t3_1ypw0o6"
    assert item.signal_type == "tool_request"
    assert "r/TattooArtists" in item.skills
    assert "MicroSaaS" in item.skills
    assert "ToolRequest" in item.skills

    # L1 防误杀验证：即使 include_keywords 仅配置了 Python/Java，纯业务 tool_request 也不应被误杀
    rule_filter = RuleFilter(FilterConfig(include_keywords=["python", "java"], exclude_keywords=["casino"]))
    passed, reason = rule_filter.check(item)
    assert passed is True, f"不应误杀纯业务求工具帖，实际原因: {reason}"

    # 路由验证：tool_request 自动路由至 community-outreach Skill
    analyzer = AIJobAnalyzer(
        AIConfig(profile_path="nonexistent.md", proposal_skill="bid-proposal"),
        SecretsConfig(),
    )
    assert analyzer.get_effective_skill_name(item) == "community-outreach"


def test_reddit_alert_email_parser_f5bot_and_redditmail() -> None:
    """
    验证 F5Bot 实时关键词告警邮件与 Reddit 官方邮件（click.redditmail.com 跳转链接）
    均可正确解码提取板块、真实 URL、去重 ID (t3_xxx) 与 MicroSaaS 标签。
    """
    from src.sources.email_parsers.reddit_alert import parse_reddit_alert_email

    # 1. Reddit 官方邮件推送（还原用户真实链接格式）
    redditmail_html = (
        '<a href="https://click.redditmail.com/CL0/https:%2F%2Fwww.reddit.com%2Fr%2FTattooArtists'
        '%2Fcomments%2F1ypw0o6%2F%25E6%25B1%2582%25E6%258E%25A8%25E8%258D%2590%2F?ref=email_digest">'
        "求推荐一个可以上传所有纹身图稿的在线网站</a>"
    )
    rm_items = parse_reddit_alert_email(
        subject="Reddit: 求推荐一个可以上传所有纹身图稿的在线网站",
        text_body="",
        html_body=redditmail_html,
        sender="noreply@redditmail.com",
    )
    assert len(rm_items) == 1
    assert rm_items[0].platform == "reddit"
    assert rm_items[0].external_id == "t3_1ypw0o6"
    assert rm_items[0].url == "https://www.reddit.com/r/TattooArtists/comments/1ypw0o6/"
    assert "r/TattooArtists" in rm_items[0].skills
    assert "MicroSaaS" in rm_items[0].skills
    assert rm_items[0].signal_type == "tool_request"

    # 2. F5Bot 实时关键词告警邮件
    f5bot_text = (
        "Your keyword 'looking for a website' was mentioned on Reddit:\n"
        "Looking for a website to manage client bookings and tattoo flash\n"
        "https://www.reddit.com/r/TattooArtists/comments/abc123/looking_for_a_website/\n"
    )
    f5_items = parse_reddit_alert_email(
        subject="F5Bot: looking for a website",
        text_body=f5bot_text,
        html_body="",
        sender="admin@f5bot.com",
    )
    assert len(f5_items) == 1
    assert f5_items[0].external_id == "t3_abc123"
    assert "F5Bot" in f5_items[0].skills
    assert "r/TattooArtists" in f5_items[0].skills
    assert "manage client bookings" in f5_items[0].title
