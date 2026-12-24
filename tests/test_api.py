"""
BidScout FastAPI /api/v1 后端接口单元测试。

覆盖：
1. 健康检查与可选 API Key 鉴权钩子；
2. 项目分页列表、关键词检索、单项目详情与投标跟进状态流转；
3. 仪表盘漏斗与多 Skill A/B 效果对比聚合统计；
4. 可用竞标 Skill 列表与默认 Skill 热切换（含持久化写回 YAML）。
"""

from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.config import AppConfig
from src.models import AIAnalysisResult, JobItem
from src.storage import JobStorage


def _build_test_client(tmp_path: Path) -> tuple[TestClient, JobStorage]:
    """构建使用内存数据库与临时配置文件的隔离测试客户端。"""
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        'ai:\n  proposal_skill: "bid-proposal"\n  skills_dir: ".agents/skills"\n',
        encoding="utf-8",
    )

    cfg = AppConfig()
    storage = JobStorage(":memory:")

    job1 = JobItem(
        platform="freelancer",
        external_id="api-1",
        title="Build FastAPI Analytics Service",
        description="Need Python FastAPI engineer for reporting backend.",
        url="https://www.freelancer.com/projects/api-1",
        budget_type="fixed",
        budget_min=400,
        budget_max=800,
        client_country="United States",
        skills=["Python", "FastAPI"],
        published_at=datetime(2026, 12, 18, 1, 15, 0, tzinfo=timezone.utc),
    )
    job2 = JobItem(
        platform="upwork_email",
        external_id="api-2",
        title="Optimize MySQL Slow Queries",
        description="Fix slow reporting queries on 50M rows.",
        url="https://www.upwork.com/jobs/~01test",
        budget_type="hourly",
        budget_min=40,
        budget_max=60,
        client_country="United Kingdom",
        skills=["MySQL", "SQL"],
    )

    storage.save_job(
        job1,
        status="notified",
        analysis=AIAnalysisResult(
            match_score=91,
            is_recommended=True,
            matched_skills=["Python", "FastAPI"],
            summary_zh="构建 FastAPI 数据分析后端。",
            proposal_en="Hi, I can deliver your FastAPI analytics service cleanly.",
            proposal_translation="您好，我可以高质量交付您的 FastAPI 数据分析服务。",
            proposal_skill="upwork-proposal-writing-skill",
        ),
        notified=True,
    )
    storage.save_job(
        job2,
        status="notified",
        analysis=AIAnalysisResult(
            match_score=84,
            is_recommended=True,
            matched_skills=["MySQL"],
            summary_zh="优化 MySQL 5000 万行大表慢查询。",
            proposal_en="Hi, I can optimize your slow MySQL queries under 100ms.",
            proposal_translation="您好，我可以将您的 MySQL 慢查询优化至 100ms 以内。",
            proposal_skill="bid-proposal",
        ),
        notified=True,
    )

    app = create_app(
        config_path=str(cfg_file),
        config=cfg,
        storage=storage,
        web_dist_dir=str(tmp_path / "no_dist"),
    )
    return TestClient(app), storage


def test_api_jobs_bid_flow_and_analytics(tmp_path: Path) -> None:
    """验证项目列表、详情、跟进状态更新与 Skill A/B 效果统计全链路。"""
    client, storage = _build_test_client(tmp_path)
    try:
        # 1. 健康检查
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # 2. 分页列表与搜索
        resp = client.get("/api/v1/jobs", params={"tab": "inbox"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 2
        first_id = body["items"][0]["id"]
        assert body["items"][0]["match_score"] == 91
        assert body["items"][0]["published_at"] == "2026-12-18T01:15:00+00:00"
        assert body["items"][0]["created_at"]

        search_resp = client.get("/api/v1/jobs", params={"q": "MySQL"})
        assert search_resp.status_code == 200
        assert search_resp.json()["total"] == 1

        # 3. 更新投标跟进状态并验证详情持久化
        patch_resp = client.patch(
            f"/api/v1/jobs/{first_id}/bid",
            json={
                "bid_status": "replied",
                "bid_amount": "USD 600",
                "bid_notes": "客户已回复，约明晚聊需求细节",
            },
        )
        assert patch_resp.status_code == 200
        detail = patch_resp.json()
        assert detail["bid_status"] == "replied"
        assert detail["bid_amount"] == "USD 600"

        # 4. 校验仪表盘漏斗与 Skill A/B 对比（replied 计入已投递与已回复，回复率 100%）
        analytics_resp = client.get("/api/v1/analytics/overview")
        assert analytics_resp.status_code == 200
        overview = analytics_resp.json()
        assert overview["kpi"]["total_jobs"] == 2
        assert overview["kpi"]["bid_sent"] == 1
        assert overview["kpi"]["replied"] == 1
        assert overview["kpi"]["reply_rate"] == 100.0
        skill_rows = {row["skill_name"]: row for row in overview["skill_comparison"]}
        assert skill_rows["upwork-proposal-writing-skill"]["replied"] == 1
        assert skill_rows["upwork-proposal-writing-skill"]["reply_rate"] == 100.0
    finally:
        storage.close()


def test_api_skills_listing_and_hot_switch(tmp_path: Path) -> None:
    """验证 Skill 列表接口与默认 Skill 切换持久化。"""
    client, storage = _build_test_client(tmp_path)
    try:
        list_resp = client.get("/api/v1/skills")
        assert list_resp.status_code == 200
        names = [item["name"] for item in list_resp.json()["items"]]
        assert "upwork-proposal-writing-skill" in names
        assert "upwork-proposal-generator" in names
        assert "upwork-skills" in names

        put_resp = client.put(
            "/api/v1/skills/active",
            json={"proposal_skill": "upwork-skills"},
        )
        assert put_resp.status_code == 200
        assert put_resp.json()["active_skill"] == "upwork-skills"
        assert 'proposal_skill: "upwork-skills"' in (tmp_path / "config.yaml").read_text(
            encoding="utf-8"
        )
    finally:
        storage.close()


def test_api_optional_auth_hook(tmp_path: Path, monkeypatch) -> None:
    """验证配置 BIDSCOUT_API_KEY 后自动启用接口鉴权。"""
    monkeypatch.setenv("BIDSCOUT_API_KEY", "secret-token-123")
    client, storage = _build_test_client(tmp_path)
    try:
        assert client.get("/api/v1/jobs").status_code == 401
        assert client.get("/api/v1/jobs", headers={"X-API-Key": "wrong"}).status_code == 401
        assert (
            client.get("/api/v1/jobs", headers={"X-API-Key": "secret-token-123"}).status_code == 200
        )
        assert (
            client.get(
                "/api/v1/jobs",
                headers={"Authorization": "Bearer secret-token-123"},
            ).status_code
            == 200
        )
    finally:
        storage.close()


def test_api_phase2_config_profile_skill_doc_and_radar(tmp_path: Path) -> None:
    """验证 Phase 2 新增的配置中心读写、Skill/画像在线编辑、测试推送与雷达状态/日志接口。"""
    skills_dir = tmp_path / "skills"
    (skills_dir / "demo-skill").mkdir(parents=True)
    (skills_dir / "demo-skill" / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: Demo\n---\n# Original Skill\n",
        encoding="utf-8",
    )
    profile_file = tmp_path / "profile.md"
    profile_file.write_text("# Old Profile\n", encoding="utf-8")
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True)
    (log_dir / "bidscout_test.log").write_text("line 1\nline 2\nline 3\n", encoding="utf-8")

    cfg_file = tmp_path / "config.yaml"
    cfg = AppConfig()
    cfg.ai.skills_dir = str(skills_dir)
    cfg.ai.proposal_skill = "demo-skill"
    cfg.ai.profile_path = str(profile_file)
    cfg.storage.log_dir = str(log_dir)
    cfg.notifiers.wecom_enabled = False
    cfg.notifiers.feishu_enabled = False

    storage = JobStorage(":memory:")
    app = create_app(
        config_path=str(cfg_file),
        config=cfg,
        storage=storage,
        web_dist_dir=str(tmp_path / "no_dist"),
    )
    client = TestClient(app)
    try:
        # 1. Skill 与个人画像在线读写
        doc_resp = client.get("/api/v1/skills/demo-skill/doc")
        assert doc_resp.status_code == 200
        assert "Original Skill" in doc_resp.json()["content"]

        upd_skill = client.put(
            "/api/v1/skills/demo-skill/doc",
            json={"content": "# Updated Skill\n"},
        )
        assert upd_skill.status_code == 200
        assert (skills_dir / "demo-skill" / "SKILL.md").read_text(encoding="utf-8") == "# Updated Skill\n"

        # 防止目录穿越
        assert client.get("/api/v1/skills/..%2Fsecret/doc").status_code in (400, 404)

        upd_profile = client.put(
            "/api/v1/skills/profile/doc",
            json={"content": "# Senior Full Stack Profile\n"},
        )
        assert upd_profile.status_code == 200
        assert profile_file.read_text(encoding="utf-8") == "# Senior Full Stack Profile\n"

        # 2. 业务配置中心读写与持久化
        get_cfg = client.get("/api/v1/config")
        assert get_cfg.status_code == 200
        cfg_data = get_cfg.json()
        assert "secrets_status" in cfg_data

        cfg_data["ai"]["min_push_score"] = 82
        cfg_data["ai"]["proposal_translation_language"] = "日本語"
        cfg_data["filters"]["include_keywords"] = ["python", "fastapi"]
        put_cfg = client.put(
            "/api/v1/config",
            json={
                "scheduler": cfg_data["scheduler"],
                "sources": cfg_data["sources"],
                "filters": cfg_data["filters"],
                "ai": cfg_data["ai"],
                "notifiers": cfg_data["notifiers"],
                "daily_summary": cfg_data["daily_summary"],
            },
        )
        assert put_cfg.status_code == 200
        assert put_cfg.json()["ai"]["min_push_score"] == 82
        assert put_cfg.json()["ai"]["proposal_translation_language"] == "日本語"
        assert cfg_file.is_file()

        # 3. 推送测试（未开启渠道时友好返回）
        test_push = client.post("/api/v1/config/notifiers/test")
        assert test_push.status_code == 200
        assert test_push.json()["results"][0]["success"] is False

        # 4. 雷达状态、日志读取与日报预览
        st_resp = client.get("/api/v1/radar/status")
        assert st_resp.status_code == 200
        assert st_resp.json()["active_skill"] == "demo-skill"

        logs_resp = client.get("/api/v1/radar/logs", params={"lines": 10})
        assert logs_resp.status_code == 200
        assert logs_resp.json()["lines"] == ["line 3", "line 2", "line 1"]

        summary_resp = client.get("/api/v1/radar/daily-summary/preview")
        assert summary_resp.status_code == 200
        assert "BidScout 每日采集总结" in summary_resp.json()["title"]
    finally:
        storage.close()


def test_api_analytics_historical_range_trend_and_date_drilldown(tmp_path: Path) -> None:
    """验证概览页历史时间区间查询、环比 KPI、每日趋势补零与工作台日期下钻筛选。"""
    client, storage = _build_test_client(tmp_path)
    try:
        # 手动把两条记录分到两个不同的东八区自然日：2026-12-15 与 2026-12-16
        with storage._conn:
            storage._conn.execute(
                "UPDATE jobs SET created_at = '2026-12-15T04:00:00+00:00' WHERE external_id = 'api-1'"
            )
            storage._conn.execute(
                "UPDATE jobs SET created_at = '2026-12-16T06:00:00+00:00' WHERE external_id = 'api-2'"
            )

        # 1. 查询 2026-12-16 单日：当前周期 1 条，上一周期（12-15）1 条
        day_resp = client.get(
            "/api/v1/analytics/overview",
            params={"start_date": "2026-12-16", "end_date": "2026-12-16"},
        )
        assert day_resp.status_code == 200
        day_data = day_resp.json()
        assert day_data["period"]["range"] == "custom"
        assert day_data["period"]["label"] == "2026-12-16"
        assert day_data["kpi"]["total_jobs"] == 1
        assert day_data["previous_kpi"]["total_jobs"] == 1
        assert len(day_data["daily_trend"]) == 1
        assert day_data["daily_trend"][0]["date"] == "2026-12-16"
        assert day_data["daily_trend"][0]["total"] == 1

        # 2. 查询跨 3 天区间（12-15 ~ 12-17）：应自动补齐 12-17 的 0 值记录
        span_resp = client.get(
            "/api/v1/analytics/overview",
            params={"start_date": "2026-12-15", "end_date": "2026-12-17"},
        )
        assert span_resp.status_code == 200
        trend = span_resp.json()["daily_trend"]
        assert [t["date"] for t in trend] == ["2026-12-15", "2026-12-16", "2026-12-17"]
        assert [t["total"] for t in trend] == [1, 1, 0]

        # 3. 验证工作台按单日下钻筛选仅返回该天项目
        jobs_day = client.get(
            "/api/v1/jobs",
            params={"start_date": "2026-12-15", "end_date": "2026-12-15"},
        )
        assert jobs_day.status_code == 200
        assert jobs_day.json()["total"] == 1
        assert jobs_day.json()["items"][0]["external_id"] == "api-1"

        # 4. 验证按分数倒序（默认）与按源发布时间倒序排序切换
        with storage._conn:
            storage._conn.execute(
                "UPDATE jobs SET published_at = '2026-12-15T03:00:00+00:00' WHERE external_id = 'api-1'"
            )
            storage._conn.execute(
                "UPDATE jobs SET published_at = '2026-12-16T05:00:00+00:00' WHERE external_id = 'api-2'"
            )

        by_score = client.get("/api/v1/jobs", params={"sort_by": "score_desc"}).json()["items"]
        assert [item["external_id"] for item in by_score] == ["api-1", "api-2"]

        by_published = client.get("/api/v1/jobs", params={"sort_by": "published_desc"}).json()["items"]
        assert [item["external_id"] for item in by_published] == ["api-2", "api-1"]

        # 5. 验证手动快速导入外部平台项目（Upwork / 猿急送）
        imp_resp = client.post(
            "/api/v1/jobs/import",
            json={
                "platform": "upwork",
                "title": "Build Next.js + FastAPI SaaS MVP",
                "description": "Need a senior full-stack engineer to build our SaaS MVP in 3 weeks.",
                "url": "https://www.upwork.com/jobs/SaaS-MVP_~01manual999/",
                "budget_text": "USD 2000 - 3500",
                "client_country": "United States",
                "skills": ["Next.js", "FastAPI", "PostgreSQL"],
                "run_ai": False,
            },
        )
        assert imp_resp.status_code == 200
        imported = imp_resp.json()
        assert imported["platform"] == "upwork"
        assert imported["external_id"] == "~01manual999"
        assert imported["budget_text"] == "USD 2000 - 3500"
        assert imported["client_country"] == "United States"
        assert imported["published_at"] is not None

        # 6. 验证链接解析（Upwork 自动识别平台与标题；猿急送识别平台）与整页粘贴模式免填标题
        parse_upwork = client.post(
            "/api/v1/jobs/parse-url",
            json={"url": "https://www.upwork.com/jobs/Build-RAG-Agent_~01abc888/?utm=1"},
        )
        assert parse_upwork.status_code == 200
        assert parse_upwork.json()["platform"] == "upwork"
        assert parse_upwork.json()["title"] == "Build RAG Agent"
        assert parse_upwork.json()["fetched"] is False

        parse_yjs = client.post(
            "/api/v1/jobs/parse-url",
            json={"url": "https://www.yuanjisong.com/job/123456"},
        )
        assert parse_yjs.status_code == 200
        assert parse_yjs.json()["platform"] == "yuanjisong"

        paste_resp = client.post(
            "/api/v1/jobs/import",
            json={
                "platform": "yuanjisong",
                "description": "急招全栈开发工程师搭建后台管理系统\n预算 8000 元，工期 2 周，要求 Python + Vue。",
                "auto_extract": True,
                "run_ai": False,
            },
        )
        assert paste_resp.status_code == 200
        assert "急招全栈开发工程师" in paste_resp.json()["title"]

        # 批量导入猿急送列表页卡片并验证去重
        batch_payload = {
            "items": [
                {
                    "platform": "yuanjisong",
                    "title": "Shopify跨境电商AI自动化系统",
                    "description": "项目制 全国远程 工时：10 天 预算 ¥8000元",
                    "url": "https://www.yuanjisong.com/job/900101",
                    "budget_text": "¥8000元",
                    "bid_count": 80,
                    "skills": ["猿急送", "远程"],
                },
                {
                    "platform": "yuanjisong",
                    "title": "小游戏开发",
                    "description": "问答游戏开发需求 预算 ¥4000元",
                    "url": "https://www.yuanjisong.com/job/900102",
                    "budget_text": "¥4000元",
                    "bid_count": 57,
                    "skills": ["猿急送"],
                },
                # 本批次内重复链接应自动跳过
                {
                    "platform": "yuanjisong",
                    "title": "Shopify跨境电商AI自动化系统",
                    "description": "重复项",
                    "url": "https://www.yuanjisong.com/job/900101",
                    "budget_text": "¥8000元",
                },
            ],
            "run_ai": False,
        }
        batch_resp = client.post("/api/v1/jobs/import-batch", json=batch_payload)
        assert batch_resp.status_code == 200
        bdata = batch_resp.json()
        assert bdata["total"] == 3
        assert bdata["accepted"] == 2
        assert bdata["skipped_dup"] == 1

        # 再次提交同一批应全部去重跳过
        batch_resp2 = client.post("/api/v1/jobs/import-batch", json=batch_payload)
        assert batch_resp2.status_code == 200
        assert batch_resp2.json()["accepted"] == 0
        assert batch_resp2.json()["skipped_dup"] == 3
    finally:
        storage.close()

