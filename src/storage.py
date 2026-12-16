"""
SQLite 本地持久化存储模块。

核心职责：
1. 自动创建数据库目录、表结构与查询索引；
2. 基于 (platform, external_id) 提供高性能全局去重判断；
3. 记录每个项目的流转状态（L1 淘汰、AI 淘汰、已推送、推送失败等），方便后续统计与复盘。
"""

from collections import Counter
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from src.models import AIAnalysisResult, JobItem, UTC_PLUS_8


class JobStorage:
    """基于 SQLite 的项目记录与去重存储类。"""

    def __init__(self, db_path: str = "data/bidscout.db") -> None:
        """
        初始化存储实例并确保表结构就绪。

        参数：
            db_path: SQLite 数据库文件路径（支持 ":memory:" 用于单元测试）
        """
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        """初始化数据表与索引。"""
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id                INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform          TEXT NOT NULL,
                    external_id       TEXT NOT NULL,
                    title             TEXT NOT NULL,
                    url               TEXT NOT NULL,
                    budget_text       TEXT,
                    bid_count         INTEGER,
                    payment_verified  INTEGER,
                    client_country    TEXT,
                    skills            TEXT,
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
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON jobs(created_at);
                CREATE INDEX IF NOT EXISTS idx_jobs_status_score ON jobs(status, match_score);
                CREATE INDEX IF NOT EXISTS idx_jobs_platform_status ON jobs(platform, status);

                CREATE TABLE IF NOT EXISTS skill_stats (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform    TEXT NOT NULL,
                    rank        INTEGER NOT NULL,
                    skill_name  TEXT NOT NULL,
                    job_count   INTEGER NOT NULL,
                    ratio       REAL NOT NULL,
                    updated_at  TEXT NOT NULL,
                    UNIQUE(platform, skill_name)
                );

                CREATE INDEX IF NOT EXISTS idx_skill_stats_platform_rank
                    ON skill_stats(platform, rank);
                """
            )
            # 兼容历史版本数据库：自动补充缺失的字段
            self._migrate_schema()

    def _migrate_schema(self) -> None:
        """
        平滑迁移旧版本 SQLite 表结构。

        若历史数据库创建时不包含新增列（如 skills），自动执行 ALTER TABLE 补齐，
        避免升级代码后读取或写入报错，同时完整保留历史数据。
        """
        cursor = self._conn.execute("PRAGMA table_info(jobs)")
        existing_columns = {row["name"] for row in cursor.fetchall()}

        if "skills" not in existing_columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN skills TEXT")
        if "client_country" not in existing_columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN client_country TEXT")

    def exists(self, platform: str, external_id: str) -> bool:
        """
        判断指定平台与项目 ID 是否已经入库处理过。

        返回：
            True 表示已存在（应跳过），False 表示新项目
        """
        cursor = self._conn.execute(
            "SELECT 1 FROM jobs WHERE platform = ? AND external_id = ? LIMIT 1",
            (platform, external_id),
        )
        return cursor.fetchone() is not None

    def save_job(
        self,
        job: JobItem,
        status: str,
        reject_reason: Optional[str] = None,
        analysis: Optional[AIAnalysisResult] = None,
        notified: bool = False,
    ) -> None:
        """
        写入或更新项目处理记录。

        参数：
            job: 标准化项目对象
            status: 状态标识，如 filtered_l1 / filtered_ai / notified / notify_failed / dry_run / ai_failed
            reject_reason: 被过滤或失败的原因说明
            analysis: AI 分析结果（若经过 L2 阶段）
            notified: 是否已成功推送给用户
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        notified_at = now_iso if notified else None
        payment_int = None if job.payment_verified is None else (1 if job.payment_verified else 0)

        risk_json = json.dumps(analysis.risk_flags, ensure_ascii=False) if analysis else None
        # 清洗并序列化官方技能标签列表（去除首尾空白与空字符串）
        cleaned_skills = [s.strip() for s in job.skills if s and s.strip()]
        skills_json = json.dumps(cleaned_skills, ensure_ascii=False) if cleaned_skills else None

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO jobs (
                    platform, external_id, title, url, budget_text, bid_count,
                    payment_verified, client_country, skills, status, reject_reason, match_score,
                    summary_zh, risk_flags, proposal_en, proposal_zh,
                    created_at, notified_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform, external_id) DO UPDATE SET
                    client_country = COALESCE(excluded.client_country, jobs.client_country),
                    skills = COALESCE(excluded.skills, jobs.skills),
                    status = excluded.status,
                    reject_reason = excluded.reject_reason,
                    match_score = excluded.match_score,
                    summary_zh = excluded.summary_zh,
                    risk_flags = excluded.risk_flags,
                    proposal_en = excluded.proposal_en,
                    proposal_zh = excluded.proposal_zh,
                    notified_at = COALESCE(excluded.notified_at, jobs.notified_at)
                """,
                (
                    job.platform,
                    job.external_id,
                    job.title,
                    job.url,
                    job.format_budget(),
                    job.bid_count,
                    payment_int,
                    job.client_country,
                    skills_json,
                    status,
                    reject_reason,
                    analysis.match_score if analysis else None,
                    analysis.summary_zh if analysis else None,
                    risk_json,
                    analysis.proposal_en if analysis else None,
                    analysis.proposal_zh if analysis else None,
                    now_iso,
                    notified_at,
                ),
            )

    def get_stats(self) -> dict[str, int]:
        """按状态统计当前数据库中的历史项目数量，便于运行监控。"""
        cursor = self._conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM jobs GROUP BY status"
        )
        return {row["status"]: row["cnt"] for row in cursor.fetchall()}

    def get_skill_stats(
        self,
        limit: int = 50,
        status: Optional[str] = None,
        platform: Optional[str] = None,
    ) -> dict[str, Any]:
        """
        按平台维度统计已入库项目的高频官方技能关键字排行。

        统计逻辑：
        1. 支持按平台（platform）与项目处理状态（status）组合过滤；
        2. 无论是否指定 platform，均在 by_platform 中按平台分别统计，避免不同平台技能体系混淆；
        3. 同一项目内重复的技能仅计数 1 次，且按小写归一化合并（如 Python 与 python）；
        4. 展示名称取该归一化技能出现最频繁的原始大小写拼写。

        参数：
            limit: 每个平台（及汇总）返回排行前 N 个技能，默认 30
            status: 可选状态过滤条件；为空时统计全部状态
            platform: 可选平台过滤条件（如 freelancer / upwork_email）；为空时统计全部平台

        返回：
            包含 total_jobs、jobs_with_skills、top_skills、by_platform 的统计字典
        """
        conditions: list[str] = []
        params: list[Any] = []
        if platform:
            conditions.append("platform = ?")
            params.append(platform)
        if status:
            conditions.append("status = ?")
            params.append(status)

        where_clause = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        cursor = self._conn.execute(
            f"SELECT platform, skills FROM jobs{where_clause}",
            params,
        )
        rows = cursor.fetchall()

        # 按平台分组汇总原始记录，便于独立计算各平台的技能排行
        rows_by_platform: dict[str, list[Optional[str]]] = {}
        for row in rows:
            plat = str(row["platform"] or "unknown")
            rows_by_platform.setdefault(plat, []).append(row["skills"])

        def _aggregate_skills(raw_skill_list: list[Optional[str]]) -> dict[str, Any]:
            """对单个分组的 skills JSON 列表执行去重计数与 Top N 排序。"""
            group_total = len(raw_skill_list)
            group_with_skills = 0
            normalized_counter: Counter[str] = Counter()
            display_variants: dict[str, Counter[str]] = {}

            for raw_skills in raw_skill_list:
                if not raw_skills:
                    continue
                try:
                    parsed = json.loads(raw_skills)
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(parsed, list):
                    continue

                # 单个项目内按小写去重，避免同一项目重复计数
                seen_in_job: set[str] = set()
                valid_found = False
                for item in parsed:
                    if not isinstance(item, str):
                        continue
                    skill_text = item.strip()
                    if not skill_text:
                        continue
                    valid_found = True
                    norm_key = skill_text.lower()
                    if norm_key not in seen_in_job:
                        seen_in_job.add(norm_key)
                        normalized_counter[norm_key] += 1
                        display_variants.setdefault(norm_key, Counter())[skill_text] += 1

                if valid_found:
                    group_with_skills += 1

            sorted_items = sorted(
                normalized_counter.items(),
                key=lambda kv: (-kv[1], kv[0]),
            )[: max(1, limit)]

            top_items: list[tuple[str, int]] = [
                (display_variants[norm_key].most_common(1)[0][0], count)
                for norm_key, count in sorted_items
            ]
            return {
                "total_jobs": group_total,
                "jobs_with_skills": group_with_skills,
                "top_skills": top_items,
            }

        # 按平台名称排序，生成分平台统计结果
        by_platform: dict[str, dict[str, Any]] = {
            plat: _aggregate_skills(skill_rows)
            for plat, skill_rows in sorted(rows_by_platform.items())
        }

        # 同时计算当前过滤条件下的整体汇总（保持向后兼容）
        overall = _aggregate_skills([row["skills"] for row in rows])
        overall["by_platform"] = by_platform
        return overall

    def refresh_top_skills(
        self,
        limit: int = 50,
        platform: Optional[str] = None,
    ) -> dict[str, int]:
        """
        按平台汇总并持久化每个平台的高频技能 Top N 到 skill_stats 表。

        参数：
            limit: 每个平台保留的技能条数上限，默认 50
            platform: 可选指定只刷新某个平台；留空则刷新全部平台

        返回：
            每个平台实际写入的技能条数字典，例如 {"freelancer": 50}
        """
        report = self.get_skill_stats(limit=limit, platform=platform)
        by_platform: dict[str, dict[str, Any]] = report["by_platform"]
        now_iso = datetime.now(timezone.utc).isoformat()
        saved_counts: dict[str, int] = {}

        with self._conn:
            # 清理待刷新范围的旧排行，确保表内始终只保存最新 Top N
            if platform:
                self._conn.execute("DELETE FROM skill_stats WHERE platform = ?", (platform,))
            else:
                self._conn.execute("DELETE FROM skill_stats")

            for plat_name, plat_report in by_platform.items():
                plat_with_skills = plat_report["jobs_with_skills"]
                top_skills: list[tuple[str, int]] = plat_report["top_skills"]
                rows_to_insert = [
                    (
                        plat_name,
                        rank,
                        skill_name,
                        count,
                        round((count / plat_with_skills * 100.0), 2) if plat_with_skills else 0.0,
                        now_iso,
                    )
                    for rank, (skill_name, count) in enumerate(top_skills, start=1)
                ]
                if rows_to_insert:
                    self._conn.executemany(
                        """
                        INSERT INTO skill_stats (
                            platform, rank, skill_name, job_count, ratio, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        rows_to_insert,
                    )
                saved_counts[plat_name] = len(rows_to_insert)

        return saved_counts

    def get_saved_top_skills(
        self,
        platform: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """
        读取 skill_stats 表中已持久化的分平台 Top 技能排行记录。

        参数：
            platform: 可选平台过滤条件；留空返回全部平台记录

        返回：
            按平台与排名升序排列的字典列表
        """
        if platform:
            cursor = self._conn.execute(
                """
                SELECT platform, rank, skill_name, job_count, ratio, updated_at
                FROM skill_stats
                WHERE platform = ?
                ORDER BY rank ASC
                """,
                (platform,),
            )
        else:
            cursor = self._conn.execute(
                """
                SELECT platform, rank, skill_name, job_count, ratio, updated_at
                FROM skill_stats
                ORDER BY platform ASC, rank ASC
                """
            )
        return [dict(row) for row in cursor.fetchall()]

    def get_daily_summary(
        self,
        target_date: Optional[date] = None,
        top_jobs: int = 5,
        top_skills: int = 10,
    ) -> dict[str, Any]:
        """
        按东八区（UTC+8）自然日统计指定日期（默认昨天）采集项目的完整汇总数据。

        参数：
            target_date: 统计目标日期（东八区 date 对象）；为空时默认取东八区的昨天
            top_jobs: 返回 AI 评分最高的前 N 个项目
            top_skills: 返回当日高频官方技能前 N 项

        返回：
            包含 date_str、total、by_platform、by_status、top_jobs、top_skills、top_countries 的字典
        """
        if target_date is None:
            target_date = datetime.now(UTC_PLUS_8).date() - timedelta(days=1)

        # 计算东八区当日 [00:00:00, 次日 00:00:00) 对应的 UTC 时间区间，用于准确过滤 created_at
        start_utc = datetime(
            target_date.year, target_date.month, target_date.day, 0, 0, 0, tzinfo=UTC_PLUS_8
        ).astimezone(timezone.utc)
        end_utc = start_utc + timedelta(days=1)

        cursor = self._conn.execute(
            """
            SELECT platform, external_id, title, url, budget_text, client_country,
                   skills, status, match_score, summary_zh, created_at
            FROM jobs
            ORDER BY id DESC
            """
        )

        # 解析每条记录的 created_at（兼容 +00:00 与 Z 结尾的 ISO 格式）并筛选落在目标自然日内的记录
        day_rows: list[dict[str, Any]] = []
        for row in cursor.fetchall():
            raw_ts = str(row["created_at"] or "").strip()
            if not raw_ts:
                continue
            try:
                parsed_dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
                if parsed_dt.tzinfo is None:
                    parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)
                parsed_utc = parsed_dt.astimezone(timezone.utc)
            except ValueError:
                continue

            if start_utc <= parsed_utc < end_utc:
                day_rows.append(dict(row))

        platform_counter: Counter[str] = Counter()
        status_counter: Counter[str] = Counter()
        country_counter: Counter[str] = Counter()
        skill_counter: Counter[str] = Counter()
        skill_variants: dict[str, Counter[str]] = {}
        scored_jobs: list[dict[str, Any]] = []

        for item in day_rows:
            platform_counter[str(item.get("platform") or "unknown")] += 1
            status_counter[str(item.get("status") or "unknown")] += 1

            country = (item.get("client_country") or "").strip()
            if country:
                country_counter[country] += 1

            if item.get("match_score") is not None:
                scored_jobs.append(item)

            raw_skills = item.get("skills")
            if raw_skills:
                try:
                    parsed_skills = json.loads(raw_skills)
                except (TypeError, json.JSONDecodeError):
                    parsed_skills = []
                if isinstance(parsed_skills, list):
                    seen_in_job: set[str] = set()
                    for sk in parsed_skills:
                        if not isinstance(sk, str):
                            continue
                        sk_clean = sk.strip()
                        if not sk_clean:
                            continue
                        norm = sk_clean.lower()
                        if norm not in seen_in_job:
                            seen_in_job.add(norm)
                            skill_counter[norm] += 1
                            skill_variants.setdefault(norm, Counter())[sk_clean] += 1

        # 按 AI 匹配分降序提取重点推荐项目
        scored_jobs.sort(key=lambda r: (-(r.get("match_score") or 0), r.get("title") or ""))
        top_job_list = [
            {
                "platform": r["platform"],
                "title": r["title"],
                "url": r["url"],
                "budget_text": r.get("budget_text") or "未标明预算",
                "client_country": r.get("client_country") or "未知",
                "status": r["status"],
                "match_score": r["match_score"],
                "summary_zh": r.get("summary_zh") or "",
            }
            for r in scored_jobs[: max(1, top_jobs)]
        ]

        # 按出现次数降序提取高频技能
        sorted_skills = sorted(skill_counter.items(), key=lambda kv: (-kv[1], kv[0]))[: max(1, top_skills)]
        top_skill_list = [
            (skill_variants[norm].most_common(1)[0][0], cnt)
            for norm, cnt in sorted_skills
        ]

        return {
            "date_str": target_date.strftime("%Y-%m-%d"),
            "total": len(day_rows),
            "by_platform": dict(platform_counter.most_common()),
            "by_status": dict(status_counter),
            "top_jobs": top_job_list,
            "top_skills": top_skill_list,
            "top_countries": country_counter.most_common(5),
        }

    def close(self) -> None:
        """关闭数据库连接。"""
        self._conn.close()
