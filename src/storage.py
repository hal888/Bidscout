"""
SQLite 本地持久化存储模块。

核心职责：
1. 自动创建数据库目录、表结构与查询索引；
2. 基于 (platform, external_id) 提供高性能全局去重判断；
3. 记录每个项目的流转状态（L1 淘汰、AI 淘汰、已推送、推送失败等），方便后续统计与复盘。
"""

from collections import Counter
from functools import wraps
import json
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

from src.models import AIAnalysisResult, JobItem, UTC_PLUS_8

_F = TypeVar("_F", bound=Callable[..., Any])


def _db_locked(func: _F) -> _F:
    """
    SQLite 共享连接进程内互斥装饰器（基于可重入锁 RLock）。
    确保多线程并发采集与 AI 消费线程同时操作同一 sqlite3.Connection 时不会出现事务交叉冲突。
    """

    @wraps(func)
    def _wrapper(self: "JobStorage", *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return func(self, *args, **kwargs)

    return _wrapper  # type: ignore[return-value]


class JobStorage:
    """基于 SQLite 的项目记录与去重存储类。"""

    def __init__(self, db_path: str = "data/bidscout.db") -> None:
        """
        初始化存储实例并确保表结构就绪。

        参数：
            db_path: SQLite 数据库文件路径（支持 ":memory:" 用于单元测试）
        """
        self.db_path = db_path
        self._lock = threading.RLock()
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, timeout=15.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        # 文件型数据库开启 WAL 并发模式与忙等待超时，兼容多平台并发写与 Web 容器并发读
        if db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA busy_timeout=15000;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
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
                    description       TEXT,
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
                    proposal_skill    TEXT,
                    bid_status        TEXT DEFAULT 'new',
                    bid_amount        TEXT,
                    bid_notes         TEXT,
                    bid_updated_at    TEXT,
                    signal_type       TEXT DEFAULT 'job_board',
                    published_at      TEXT,
                    created_at        TEXT NOT NULL,
                    notified_at       TEXT,
                    UNIQUE(platform, external_id)
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON jobs(created_at);
                CREATE INDEX IF NOT EXISTS idx_jobs_status_score ON jobs(status, match_score);
                CREATE INDEX IF NOT EXISTS idx_jobs_platform_status ON jobs(platform, status);

                CREATE TABLE IF NOT EXISTS proposal_variants (
                    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id                INTEGER NOT NULL,
                    skill_name            TEXT NOT NULL,
                    proposal_en           TEXT NOT NULL,
                    proposal_translation  TEXT,
                    translation_language  TEXT DEFAULT '中文',
                    match_score           INTEGER,
                    created_at            TEXT NOT NULL,
                    FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_proposal_variants_job_id
                    ON proposal_variants(job_id);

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

                CREATE TABLE IF NOT EXISTS ai_usage_logs (
                    id                INTEGER PRIMARY KEY AUTOINCREMENT,
                    stage             TEXT NOT NULL,
                    model             TEXT NOT NULL,
                    platform          TEXT,
                    external_id       TEXT,
                    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens      INTEGER NOT NULL DEFAULT 0,
                    cache_hit_tokens  INTEGER NOT NULL DEFAULT 0,
                    created_at        TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_ai_usage_created_at
                    ON ai_usage_logs(created_at);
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
        if "proposal_skill" not in existing_columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN proposal_skill TEXT")
        if "description" not in existing_columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN description TEXT")
        if "bid_status" not in existing_columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN bid_status TEXT DEFAULT 'new'")
        if "bid_amount" not in existing_columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN bid_amount TEXT")
        if "bid_notes" not in existing_columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN bid_notes TEXT")
        if "bid_updated_at" not in existing_columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN bid_updated_at TEXT")
        if "published_at" not in existing_columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN published_at TEXT")
        if "signal_type" not in existing_columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN signal_type TEXT DEFAULT 'job_board'")

    @_db_locked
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

    @_db_locked
    def save_job(
        self,
        job: JobItem,
        status: str,
        reject_reason: Optional[str] = None,
        analysis: Optional[AIAnalysisResult] = None,
        notified: bool = False,
        budget_text_override: Optional[str] = None,
    ) -> int:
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
        published_iso: Optional[str] = None
        if job.published_at is not None:
            pub_dt = job.published_at
            if pub_dt.tzinfo is None:
                pub_dt = pub_dt.replace(tzinfo=timezone.utc)
            published_iso = pub_dt.astimezone(timezone.utc).isoformat()
        payment_int = None if job.payment_verified is None else (1 if job.payment_verified else 0)

        risk_json = json.dumps(analysis.risk_flags, ensure_ascii=False) if analysis else None
        # 清洗并序列化官方技能标签列表（去除首尾空白与空字符串）
        cleaned_skills = [s.strip() for s in job.skills if s and s.strip()]
        skills_json = json.dumps(cleaned_skills, ensure_ascii=False) if cleaned_skills else None

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO jobs (
                    platform, external_id, title, description, url, budget_text, bid_count,
                    payment_verified, client_country, skills, status, reject_reason, match_score,
                    summary_zh, risk_flags, proposal_en, proposal_zh, proposal_skill,
                    signal_type, published_at, created_at, notified_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform, external_id) DO UPDATE SET
                    description = COALESCE(excluded.description, jobs.description),
                    client_country = COALESCE(excluded.client_country, jobs.client_country),
                    skills = COALESCE(excluded.skills, jobs.skills),
                    status = excluded.status,
                    reject_reason = excluded.reject_reason,
                    match_score = excluded.match_score,
                    summary_zh = excluded.summary_zh,
                    risk_flags = excluded.risk_flags,
                    proposal_en = excluded.proposal_en,
                    proposal_zh = excluded.proposal_zh,
                    proposal_skill = excluded.proposal_skill,
                    signal_type = COALESCE(excluded.signal_type, jobs.signal_type),
                    published_at = COALESCE(excluded.published_at, jobs.published_at),
                    notified_at = COALESCE(excluded.notified_at, jobs.notified_at)
                """,
                (
                    job.platform,
                    job.external_id,
                    job.title,
                    job.description or None,
                    job.url,
                    (budget_text_override or "").strip() or job.format_budget(),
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
                    (analysis.proposal_skill or None) if analysis else None,
                    job.signal_type or "job_board",
                    published_iso,
                    now_iso,
                    notified_at,
                ),
            )
            row = self._conn.execute(
                "SELECT id FROM jobs WHERE platform = ? AND external_id = ?",
                (job.platform, job.external_id),
            ).fetchone()
            return int(row["id"]) if row else 0

    @_db_locked
    def get_stats(self) -> dict[str, int]:
        """按状态统计当前数据库中的历史项目数量，便于运行监控。"""
        cursor = self._conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM jobs GROUP BY status"
        )
        return {row["status"]: row["cnt"] for row in cursor.fetchall()}

    @_db_locked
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

    @_db_locked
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

    @_db_locked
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

    @_db_locked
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

    @staticmethod
    def _serialize_job_row(row: sqlite3.Row) -> dict[str, Any]:
        """将 SQLite jobs 表记录规范化为前端/API 可直接消费的字典对象。"""
        item = dict(row)
        # 反序列化 JSON 字段
        for json_col in ("skills", "risk_flags"):
            raw_val = item.get(json_col)
            if isinstance(raw_val, str) and raw_val.strip():
                try:
                    parsed = json.loads(raw_val)
                    item[json_col] = parsed if isinstance(parsed, list) else []
                except json.JSONDecodeError:
                    item[json_col] = []
            else:
                item[json_col] = []

        # 规范化布尔与默认值
        pay_val = item.get("payment_verified")
        item["payment_verified"] = None if pay_val is None else bool(pay_val)
        item["bid_status"] = (item.get("bid_status") or "new").strip() or "new"
        item["proposal_translation"] = item.get("proposal_zh") or ""
        return item

    @_db_locked
    def list_jobs(
        self,
        page: int = 1,
        page_size: int = 20,
        tab: Optional[str] = None,
        platform: Optional[str] = None,
        status: Optional[str] = None,
        bid_status: Optional[str] = None,
        proposal_skill: Optional[str] = None,
        min_score: Optional[int] = None,
        query: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        sort_by: str = "score_desc",
    ) -> dict[str, Any]:
        """
        分页查询并多条件筛选项目列表，供 Web/移动端接单工作台使用（支持按东八区自然日区间筛选）。
        """
        conditions: list[str] = []
        params: list[Any] = []

        if tab == "inbox":
            conditions.append("(status = 'notified' OR match_score >= 70)")
            conditions.append("COALESCE(bid_status, 'new') = 'new'")
        elif tab == "notified":
            conditions.append("status = 'notified'")
        elif tab == "active_bids":
            conditions.append("COALESCE(bid_status, 'new') IN ('bid_sent', 'replied', 'interviewing', 'won')")
        elif tab == "proactive":
            conditions.append("COALESCE(signal_type, 'job_board') IN ('explicit_hiring', 'implicit_pain')")

        if platform:
            conditions.append("platform = ?")
            params.append(platform)
        if status:
            conditions.append("status = ?")
            params.append(status)
        if bid_status:
            conditions.append("COALESCE(bid_status, 'new') = ?")
            params.append(bid_status)
        if proposal_skill:
            conditions.append("proposal_skill = ?")
            params.append(proposal_skill)
        if min_score is not None:
            conditions.append("match_score >= ?")
            params.append(min_score)
        if query and query.strip():
            like_pattern = f"%{query.strip()}%"
            conditions.append("(title LIKE ? OR summary_zh LIKE ? OR skills LIKE ? OR client_country LIKE ?)")
            params.extend([like_pattern, like_pattern, like_pattern, like_pattern])
        if start_date and start_date.strip():
            d_start = date.fromisoformat(start_date.strip())
            start_utc = datetime(d_start.year, d_start.month, d_start.day, 0, 0, 0, tzinfo=UTC_PLUS_8).astimezone(
                timezone.utc
            )
            conditions.append("datetime(created_at) >= datetime(?)")
            params.append(start_utc.isoformat())
        if end_date and end_date.strip():
            d_end = date.fromisoformat(end_date.strip()) + timedelta(days=1)
            end_utc = datetime(d_end.year, d_end.month, d_end.day, 0, 0, 0, tzinfo=UTC_PLUS_8).astimezone(
                timezone.utc
            )
            conditions.append("datetime(created_at) < datetime(?)")
            params.append(end_utc.isoformat())

        where_clause = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        total_row = self._conn.execute(
            f"SELECT COUNT(*) AS cnt FROM jobs{where_clause}",
            params,
        ).fetchone()
        total = int(total_row["cnt"]) if total_row else 0

        safe_page = max(1, page)
        safe_size = max(1, min(100, page_size))
        offset = (safe_page - 1) * safe_size

        clean_sort = (sort_by or "score_desc").strip().lower()
        if clean_sort == "published_desc":
            order_clause = (
                "CASE WHEN published_at IS NULL THEN 1 ELSE 0 END ASC, "
                "datetime(published_at) DESC, "
                "datetime(created_at) DESC, "
                "id DESC"
            )
        elif clean_sort == "created_desc":
            order_clause = "datetime(created_at) DESC, id DESC"
        else:
            order_clause = (
                "COALESCE(match_score, -1) DESC, "
                "datetime(COALESCE(published_at, created_at)) DESC, "
                "id DESC"
            )

        cursor = self._conn.execute(
            f"""
            SELECT * FROM jobs{where_clause}
            ORDER BY {order_clause}
            LIMIT ? OFFSET ?
            """,
            [*params, safe_size, offset],
        )
        items = [self._serialize_job_row(row) for row in cursor.fetchall()]
        return {
            "items": items,
            "total": total,
            "page": safe_page,
            "page_size": safe_size,
        }

    @_db_locked
    def get_job_by_id(self, job_id: int) -> Optional[dict[str, Any]]:
        """按主键 ID 获取单个项目完整详情及其多 Skill 重写提案历史。"""
        row = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        job_dict = self._serialize_job_row(row)
        variant_rows = self._conn.execute(
            """
            SELECT id, job_id, skill_name, proposal_en, proposal_translation,
                   translation_language, match_score, created_at
            FROM proposal_variants
            WHERE job_id = ?
            ORDER BY id DESC
            """,
            (job_id,),
        ).fetchall()
        job_dict["variants"] = [dict(v) for v in variant_rows]
        return job_dict

    @_db_locked
    def update_bid_status(
        self,
        job_id: int,
        bid_status: str,
        bid_amount: Optional[str] = None,
        bid_notes: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """更新单个项目的投标跟进状态、实际报价与沟通备注。"""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._conn:
            cursor = self._conn.execute(
                """
                UPDATE jobs
                SET bid_status = ?,
                    bid_amount = COALESCE(?, bid_amount),
                    bid_notes = COALESCE(?, bid_notes),
                    bid_updated_at = ?
                WHERE id = ?
                """,
                (bid_status, bid_amount, bid_notes, now_iso, job_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_job_by_id(job_id)

    @_db_locked
    def save_proposal_variant(
        self,
        job_id: int,
        skill_name: str,
        proposal_en: str,
        proposal_translation: str = "",
        translation_language: str = "中文",
        match_score: Optional[int] = None,
        apply_to_job: bool = False,
    ) -> dict[str, Any]:
        """保存某个项目的 Skill 重写提案变体，可选同步覆盖为主提案。"""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO proposal_variants (
                    job_id, skill_name, proposal_en, proposal_translation,
                    translation_language, match_score, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    skill_name,
                    proposal_en,
                    proposal_translation,
                    translation_language,
                    match_score,
                    now_iso,
                ),
            )
            variant_id = cursor.lastrowid
            if apply_to_job:
                self._conn.execute(
                    """
                    UPDATE jobs
                    SET proposal_en = ?,
                        proposal_zh = ?,
                        proposal_skill = ?
                    WHERE id = ?
                    """,
                    (proposal_en, proposal_translation, skill_name, job_id),
                )
        return {
            "id": variant_id,
            "job_id": job_id,
            "skill_name": skill_name,
            "proposal_en": proposal_en,
            "proposal_translation": proposal_translation,
            "translation_language": translation_language,
            "match_score": match_score,
            "created_at": now_iso,
        }

    @staticmethod
    def _parse_created_at_utc8_date(raw_ts: Any) -> Optional[date]:
        """将 SQLite 中保存的 ISO 时间戳解析为东八区（UTC+8）自然日 date 对象。"""
        text = str(raw_ts or "").strip()
        if not text:
            return None
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(UTC_PLUS_8).date()
        except ValueError:
            return None

    @staticmethod
    def _compute_kpi_dict(rows: list[dict[str, Any]], today_utc8: date) -> dict[str, Any]:
        """对给定记录集合计算核心 KPI 指标字典。"""
        sent_statuses = {"bid_sent", "replied", "interviewing", "won", "lost"}
        replied_statuses = {"replied", "interviewing", "won"}

        total_jobs = len(rows)
        today_jobs = 0
        notified_cnt = 0
        inbox_pending = 0
        bid_sent_cnt = 0
        replied_cnt = 0
        won_cnt = 0

        for r in rows:
            status = str(r.get("status") or "unknown")
            bid_st = str(r.get("bid_status") or "new")
            score = r.get("match_score")
            if r.get("_utc8_date") == today_utc8:
                today_jobs += 1
            if status == "notified":
                notified_cnt += 1
            if (status == "notified" or (score is not None and score >= 70)) and bid_st == "new":
                inbox_pending += 1
            if bid_st in sent_statuses:
                bid_sent_cnt += 1
            if bid_st in replied_statuses:
                replied_cnt += 1
            if bid_st == "won":
                won_cnt += 1

        return {
            "total_jobs": total_jobs,
            "today_jobs": today_jobs,
            "notified": notified_cnt,
            "inbox_pending": inbox_pending,
            "bid_sent": bid_sent_cnt,
            "replied": replied_cnt,
            "won": won_cnt,
            "reply_rate": round(replied_cnt / bid_sent_cnt * 100.0, 1) if bid_sent_cnt else 0.0,
            "win_rate": round(won_cnt / bid_sent_cnt * 100.0, 1) if bid_sent_cnt else 0.0,
        }

    @_db_locked
    def get_analytics_overview(
        self,
        range_key: str = "all",
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        sort_by: str = "score_desc",
    ) -> dict[str, Any]:
        """
        按指定时间范围（UTC+8 自然日）汇总接单仪表盘全景数据：
        - period 元信息
        - 当前周期 KPI 与上一等长周期 previous_kpi（用于环比对照）
        - 每日趋势数组 daily_trend（自动补齐 0 值日期）
        - 转化漏斗、各 Skill A/B 效果对比、平台分布、热门技能与客户地区
        """
        all_rows: list[dict[str, Any]] = []
        for row in self._conn.execute(
            """
            SELECT platform, status, match_score, proposal_skill,
                   COALESCE(bid_status, 'new') AS bid_status,
                   client_country, skills, created_at
            FROM jobs
            """
        ).fetchall():
            item = dict(row)
            item["_utc8_date"] = self._parse_created_at_utc8_date(item.get("created_at"))
            all_rows.append(item)

        today_utc8 = datetime.now(UTC_PLUS_8).date()
        clean_range = (range_key or "all").strip().lower()
        period_start: Optional[date] = None
        period_end: Optional[date] = None
        period_label = "全部历史"

        if start_date or end_date:
            clean_range = "custom"
            period_start = date.fromisoformat(start_date.strip()) if start_date and start_date.strip() else None
            period_end = date.fromisoformat(end_date.strip()) if end_date and end_date.strip() else period_start
            if period_start is None and period_end is not None:
                period_start = period_end
            if period_start and period_end and period_start > period_end:
                period_start, period_end = period_end, period_start
            if period_start and period_end:
                period_label = (
                    period_start.isoformat()
                    if period_start == period_end
                    else f"{period_start.isoformat()} ~ {period_end.isoformat()}"
                )
        elif clean_range == "today":
            period_start = period_end = today_utc8
            period_label = f"今日 ({today_utc8.isoformat()})"
        elif clean_range == "yesterday":
            yday = today_utc8 - timedelta(days=1)
            period_start = period_end = yday
            period_label = f"昨日 ({yday.isoformat()})"
        elif clean_range == "7d":
            period_start = today_utc8 - timedelta(days=6)
            period_end = today_utc8
            period_label = "近 7 天"
        elif clean_range == "30d":
            period_start = today_utc8 - timedelta(days=29)
            period_end = today_utc8
            period_label = "近 30 天"
        else:
            clean_range = "all"
            period_label = "全部历史"

        # 过滤当前周期数据
        if period_start is not None and period_end is not None:
            rows = [
                r
                for r in all_rows
                if r["_utc8_date"] is not None and period_start <= r["_utc8_date"] <= period_end
            ]
            # 计算上一等长周期 KPI（用于环比）
            span_days = (period_end - period_start).days + 1
            prev_end = period_start - timedelta(days=1)
            prev_start = prev_end - timedelta(days=span_days - 1)
            prev_rows = [
                r
                for r in all_rows
                if r["_utc8_date"] is not None and prev_start <= r["_utc8_date"] <= prev_end
            ]
            previous_kpi: Optional[dict[str, Any]] = self._compute_kpi_dict(prev_rows, today_utc8)
        else:
            rows = all_rows
            previous_kpi = None

        kpi = self._compute_kpi_dict(rows, today_utc8)

        l1_passed = 0
        platform_counter: Counter[str] = Counter()
        country_counter: Counter[str] = Counter()
        skill_counter: Counter[str] = Counter()
        skill_variants: dict[str, Counter[str]] = {}
        skill_ab_map: dict[str, dict[str, Any]] = {}
        daily_buckets: dict[date, dict[str, int]] = {}

        sent_statuses = {"bid_sent", "replied", "interviewing", "won", "lost"}
        replied_statuses = {"replied", "interviewing", "won"}

        for r in rows:
            plat = str(r.get("platform") or "unknown")
            status = str(r.get("status") or "unknown")
            bid_st = str(r.get("bid_status") or "new")
            score = r.get("match_score")
            d_utc8: Optional[date] = r.get("_utc8_date")

            platform_counter[plat] += 1
            if status not in ("filtered_l1", "dry_run"):
                l1_passed += 1

            if d_utc8 is not None:
                day_stat = daily_buckets.setdefault(
                    d_utc8,
                    {"total": 0, "notified": 0, "bid_sent": 0, "replied": 0, "won": 0},
                )
                day_stat["total"] += 1
                if status == "notified":
                    day_stat["notified"] += 1
                if bid_st in sent_statuses:
                    day_stat["bid_sent"] += 1
                if bid_st in replied_statuses:
                    day_stat["replied"] += 1
                if bid_st == "won":
                    day_stat["won"] += 1

            country = (r.get("client_country") or "").strip()
            if country:
                country_counter[country] += 1

            if score is not None:
                p_skill = (r.get("proposal_skill") or "").strip() or "未标注(历史)"
                bucket = skill_ab_map.setdefault(
                    p_skill,
                    {
                        "skill_name": p_skill,
                        "generated": 0,
                        "score_sum": 0,
                        "bid_sent": 0,
                        "replied": 0,
                        "won": 0,
                    },
                )
                bucket["generated"] += 1
                bucket["score_sum"] += int(score)
                if bid_st in sent_statuses:
                    bucket["bid_sent"] += 1
                if bid_st in replied_statuses:
                    bucket["replied"] += 1
                if bid_st == "won":
                    bucket["won"] += 1

            raw_skills = r.get("skills")
            if raw_skills:
                try:
                    parsed = json.loads(raw_skills)
                except (TypeError, json.JSONDecodeError):
                    parsed = []
                if isinstance(parsed, list):
                    seen: set[str] = set()
                    for sk in parsed:
                        if not isinstance(sk, str) or not sk.strip():
                            continue
                        sk_clean = sk.strip()
                        norm = sk_clean.lower()
                        if norm not in seen:
                            seen.add(norm)
                            skill_counter[norm] += 1
                            skill_variants.setdefault(norm, Counter())[sk_clean] += 1

        # 组装连续的每日趋势数据（自动补齐中间 0 值日期，最多展示最近 60 天避免过长）
        daily_trend: list[dict[str, Any]] = []
        trend_start = period_start
        trend_end = period_end
        if trend_start is None or trend_end is None:
            if daily_buckets:
                trend_end = max(daily_buckets.keys())
                earliest = min(daily_buckets.keys())
                trend_start = max(earliest, trend_end - timedelta(days=29))
            else:
                trend_end = today_utc8
                trend_start = today_utc8 - timedelta(days=6)
        elif (trend_end - trend_start).days > 59:
            trend_start = trend_end - timedelta(days=59)

        cur_d = trend_start
        while cur_d <= trend_end:
            st = daily_buckets.get(cur_d) or {
                "total": 0,
                "notified": 0,
                "bid_sent": 0,
                "replied": 0,
                "won": 0,
            }
            daily_trend.append({"date": cur_d.isoformat(), **st})
            cur_d += timedelta(days=1)

        skill_comparison: list[dict[str, Any]] = []
        for bucket in skill_ab_map.values():
            gen = bucket["generated"]
            sent = bucket["bid_sent"]
            rep = bucket["replied"]
            won = bucket["won"]
            skill_comparison.append(
                {
                    "skill_name": bucket["skill_name"],
                    "generated": gen,
                    "avg_score": round(bucket["score_sum"] / gen, 1) if gen else 0.0,
                    "bid_sent": sent,
                    "replied": rep,
                    "won": won,
                    "reply_rate": round(rep / sent * 100.0, 1) if sent else 0.0,
                    "win_rate": round(won / sent * 100.0, 1) if sent else 0.0,
                }
            )
        skill_comparison.sort(key=lambda x: (-x["reply_rate"], -x["generated"], x["skill_name"]))

        top_skills = [
            {"name": skill_variants[norm].most_common(1)[0][0], "count": cnt}
            for norm, cnt in sorted(skill_counter.items(), key=lambda kv: (-kv[1], kv[0]))[:15]
        ]
        top_countries = [{"name": name, "count": cnt} for name, cnt in country_counter.most_common(8)]

        ai_usage = self.get_ai_usage_summary(start_date=period_start, end_date=period_end)

        return {
            "period": {
                "range": clean_range,
                "start_date": period_start.isoformat() if period_start else None,
                "end_date": period_end.isoformat() if period_end else None,
                "label": period_label,
            },
            "kpi": kpi,
            "previous_kpi": previous_kpi,
            "daily_trend": daily_trend,
            "funnel": [
                {"stage": "采集总量", "count": kpi["total_jobs"]},
                {"stage": "L1 通过", "count": l1_passed},
                {"stage": "AI 推荐推送", "count": kpi["notified"]},
                {"stage": "已投递", "count": kpi["bid_sent"]},
                {"stage": "客户回复", "count": kpi["replied"]},
                {"stage": "成功中标", "count": kpi["won"]},
            ],
            "skill_comparison": skill_comparison,
            "by_platform": dict(platform_counter.most_common()),
            "top_skills": top_skills,
            "top_countries": top_countries,
            "ai_usage": ai_usage,
        }

    @_db_locked
    def record_ai_usage(self, usage: dict[str, Any]) -> None:
        """记录单次大模型调用的 Token 消耗与前缀缓存命中情况。"""
        now_iso = datetime.now(timezone.utc).isoformat()
        prompt_tokens = max(0, int(usage.get("prompt_tokens") or 0))
        completion_tokens = max(0, int(usage.get("completion_tokens") or 0))
        total_tokens = max(prompt_tokens + completion_tokens, int(usage.get("total_tokens") or 0))
        cache_hit_tokens = max(0, min(prompt_tokens, int(usage.get("cache_hit_tokens") or 0)))
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO ai_usage_logs (
                    stage, model, platform, external_id,
                    prompt_tokens, completion_tokens, total_tokens, cache_hit_tokens, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(usage.get("stage") or "analyze"),
                    str(usage.get("model") or "unknown"),
                    usage.get("platform"),
                    usage.get("external_id"),
                    prompt_tokens,
                    completion_tokens,
                    total_tokens,
                    cache_hit_tokens,
                    now_iso,
                ),
            )

    @_db_locked
    def get_ai_usage_summary(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> dict[str, Any]:
        """汇总指定东八区日期区间内的 AI 调用次数、Token 消耗、缓存命中率与参考费用。"""
        rows = self._conn.execute(
            """
            SELECT stage, prompt_tokens, completion_tokens, total_tokens, cache_hit_tokens, created_at
            FROM ai_usage_logs
            """
        ).fetchall()

        total_calls = 0
        screen_calls = 0
        proposal_calls = 0
        extract_calls = 0
        prompt_tokens = 0
        completion_tokens = 0
        total_tokens = 0
        cache_hit_tokens = 0

        for row in rows:
            created_raw = row["created_at"]
            if start_date is not None or end_date is not None:
                try:
                    dt_utc = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
                    if dt_utc.tzinfo is None:
                        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
                    d_utc8 = dt_utc.astimezone(UTC_PLUS_8).date()
                except ValueError:
                    continue
                if start_date is not None and d_utc8 < start_date:
                    continue
                if end_date is not None and d_utc8 > end_date:
                    continue

            total_calls += 1
            stage = str(row["stage"] or "")
            if stage == "screen":
                screen_calls += 1
            elif stage in ("proposal", "analyze"):
                proposal_calls += 1
            elif stage == "extract":
                extract_calls += 1

            prompt_tokens += int(row["prompt_tokens"] or 0)
            completion_tokens += int(row["completion_tokens"] or 0)
            total_tokens += int(row["total_tokens"] or 0)
            cache_hit_tokens += int(row["cache_hit_tokens"] or 0)

        cache_miss_tokens = max(0, prompt_tokens - cache_hit_tokens)
        cache_hit_rate = round(cache_hit_tokens / prompt_tokens * 100.0, 1) if prompt_tokens else 0.0
        # 参考 DeepSeek-V3 官方定价估算（人民币）：缓存未命中 ¥2/1M、缓存命中 ¥0.2/1M、输出 ¥8/1M
        estimated_cost_cny = round(
            (cache_miss_tokens * 2.0 + cache_hit_tokens * 0.2 + completion_tokens * 8.0) / 1_000_000.0,
            4,
        )
        saved_proposal_calls = max(0, screen_calls - proposal_calls) if screen_calls > 0 else 0

        return {
            "total_calls": total_calls,
            "screen_calls": screen_calls,
            "proposal_calls": proposal_calls,
            "extract_calls": extract_calls,
            "saved_proposal_calls": saved_proposal_calls,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "cache_hit_tokens": cache_hit_tokens,
            "cache_hit_rate": cache_hit_rate,
            "estimated_cost_cny": estimated_cost_cny,
        }

    @_db_locked
    def close(self) -> None:
        """关闭数据库连接。"""
        self._conn.close()
