"""
SQLite 本地持久化存储模块。

核心职责：
1. 自动创建数据库目录、表结构与查询索引；
2. 基于 (platform, external_id) 提供高性能全局去重判断；
3. 记录每个项目的流转状态（L1 淘汰、AI 淘汰、已推送、推送失败等），方便后续统计与复盘。
"""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from src.models import AIAnalysisResult, JobItem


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
                """
            )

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

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO jobs (
                    platform, external_id, title, url, budget_text, bid_count,
                    payment_verified, status, reject_reason, match_score,
                    summary_zh, risk_flags, proposal_en, proposal_zh,
                    created_at, notified_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform, external_id) DO UPDATE SET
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

    def close(self) -> None:
        """关闭数据库连接。"""
        self._conn.close()
