"""
核心项目处理管道模块（RadarPipeline）。

串联完整的数据处理链路：
1. SQLite 全局去重（避免重复处理与重复推送）；
2. 冷启动 dry-run 保护（仅入库不推送）；
3. L1 本地硬规则初筛（零成本剔除不匹配/内卷单）；
4. L2 大模型语义评分与定制提案生成；
5. 夜间免打扰时段判断；
6. 多渠道并发/逐一推送与最终状态落库。
"""

from datetime import datetime
from typing import Optional

from loguru import logger

from src.ai.analyzer import AIJobAnalyzer
from src.config import AppConfig
from src.filters.rule_filter import RuleFilter
from src.models import JobItem
from src.notifiers.base import BaseNotifier
from src.storage import JobStorage


class RadarPipeline:
    """接单雷达核心处理管道。"""

    def __init__(
        self,
        config: AppConfig,
        storage: JobStorage,
        rule_filter: RuleFilter,
        analyzer: Optional[AIJobAnalyzer],
        notifiers: list[BaseNotifier],
        dry_run: bool = False,
    ) -> None:
        """
        初始化处理管道。

        参数：
            config: 全局应用配置
            storage: SQLite 持久化存储实例
            rule_filter: L1 本地规则过滤器
            analyzer: L2 大模型分析器（可为 None）
            notifiers: 已启用的推送渠道列表
            dry_run: 若为 True，则仅入库去重不调用推送（适合首次启动防旧单刷屏）
        """
        self.config = config
        self.storage = storage
        self.rule_filter = rule_filter
        self.analyzer = analyzer
        self.notifiers = notifiers
        self.dry_run = dry_run

    def process_batch(self, jobs: list[JobItem]) -> dict[str, int]:
        """
        批量处理一批采集到的标准化项目，并返回本轮统计指标。
        """
        stats = {
            "total": len(jobs),
            "skipped_dup": 0,
            "dry_run_saved": 0,
            "filtered_l1": 0,
            "filtered_ai": 0,
            "notified": 0,
            "quiet_skipped": 0,
            "failed": 0,
        }

        for job in jobs:
            try:
                outcome = self._process_single(job)
                if outcome in stats:
                    stats[outcome] += 1
            except Exception as exc:
                logger.exception(f"[Pipeline] 处理项目异常 ({job.platform}:{job.external_id}): {exc}")
                stats["failed"] += 1

        # 本轮有新项目入库时，同步刷新各平台高频技能 Top 50 汇总表
        if stats["total"] > stats["skipped_dup"]:
            self.storage.refresh_top_skills(limit=50)

        logger.info(f"[Pipeline] 本轮处理完成，统计={stats}")
        return stats

    def _process_single(self, job: JobItem) -> str:
        """处理单个项目并返回结果分类标识。"""
        # 1. 全局去重检查
        if self.storage.exists(job.platform, job.external_id):
            return "skipped_dup"

        # 2. 冷启动演练模式：仅入库标记已见，不消耗 AI Token 也不推送
        if self.dry_run:
            self.storage.save_job(job, status="dry_run", reject_reason="冷启动仅入库不推送")
            return "dry_run_saved"

        # 3. L1 本地硬规则初筛
        passed, reason = self.rule_filter.check(job)
        if not passed:
            logger.debug(f"[L1过滤] 淘汰 ({job.title[:40]}): {reason}")
            self.storage.save_job(job, status="filtered_l1", reject_reason=reason)
            return "filtered_l1"

        # 4. L2 大模型语义评分与定制提案生成
        analysis = None
        if self.config.ai.enabled and self.analyzer is not None:
            analysis = self.analyzer.analyze(job)
            if analysis is None:
                # AI 调用异常时记录状态，但不阻断后续处理
                self.storage.save_job(job, status="ai_failed", reject_reason="大模型调用失败")
                return "failed"

            if analysis.match_score < self.config.ai.min_push_score:
                logger.info(
                    f"[L2过滤] 分数不足 ({analysis.match_score} < {self.config.ai.min_push_score}): {job.title[:50]}"
                )
                self.storage.save_job(
                    job,
                    status="filtered_ai",
                    reject_reason=f"AI评分低于阈值 ({analysis.match_score})",
                    analysis=analysis,
                )
                return "filtered_ai"

        # 5. 免打扰时段判断
        if self._is_quiet_time():
            logger.info(f"[Pipeline] 当前处于夜间免打扰时段，暂不推送: {job.title[:50]}")
            self.storage.save_job(
                job,
                status="quiet_skipped",
                reject_reason="处于夜间静默免打扰时段",
                analysis=analysis,
            )
            return "quiet_skipped"

        # 6. 多渠道即时推送
        if not self.notifiers:
            logger.warning("[Pipeline] 未启用任何推送渠道，仅落库记录")
            self.storage.save_job(job, status="notify_failed", reject_reason="未配置推送渠道", analysis=analysis)
            return "failed"

        any_success = False
        for notifier in self.notifiers:
            ok = notifier.send(job, analysis)
            if ok:
                any_success = True
                logger.success(f"[推送成功] 渠道={notifier.name} | 标题={job.title[:50]}")

        if any_success:
            self.storage.save_job(job, status="notified", analysis=analysis, notified=True)
            return "notified"

        self.storage.save_job(job, status="notify_failed", reject_reason="所有推送渠道均失败", analysis=analysis)
        return "failed"

    def _is_quiet_time(self, now: Optional[datetime] = None) -> bool:
        """
        判断当前本地时间是否落在配置的静默免打扰区间内（支持跨午夜，如 23:30-07:30）。
        """
        spec = self.config.notifiers.quiet_hours.strip()
        if not spec or "-" not in spec:
            return False

        try:
            start_str, end_str = [part.strip() for part in spec.split("-", 1)]
            start_h, start_m = [int(x) for x in start_str.split(":")]
            end_h, end_m = [int(x) for x in end_str.split(":")]
        except ValueError:
            logger.warning(f"[Pipeline] quiet_hours 格式错误（应为 HH:MM-HH:MM）: {spec}")
            return False

        current = now or datetime.now()
        cur_minutes = current.hour * 60 + current.minute
        start_minutes = start_h * 60 + start_m
        end_minutes = end_h * 60 + end_m

        if start_minutes <= end_minutes:
            return start_minutes <= cur_minutes < end_minutes
        # 跨午夜区间（例如 23:00-07:30）
        return cur_minutes >= start_minutes or cur_minutes < end_minutes
