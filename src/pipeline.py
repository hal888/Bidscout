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

    def reload_components(
        self,
        config: AppConfig,
        rule_filter: RuleFilter,
        analyzer: Optional[AIJobAnalyzer],
        notifiers: list[BaseNotifier],
    ) -> None:
        """
        热更新管道运行期配置与组件引用（供配置热重载引擎在不停机状态下原子切换）。
        """
        self.config = config
        self.rule_filter = rule_filter
        self.analyzer = analyzer
        self.notifiers = notifiers

    def process_batch(self, jobs: list[JobItem]) -> dict[str, int]:
        """
        批量处理一批采集到的标准化项目，并返回本轮统计指标。

        省 Token 优化（当分析器支持两阶段接口 screen + generate_proposal 时自动启用）：
        1. 先统一完成去重与 L1 零成本规则过滤；
        2. L2a 阶段连续对全部通过 L1 的项目执行轻量打分（共享同一固定前缀，最大化命中 Prompt Caching），
           低分淘汰单直接落库，不再消耗提案生成 Token；
        3. L2b 阶段按信号类型（外包平台 vs 社区拓客）分组连续为高分单生成定制提案与译文，避免 Skill 切换击穿缓存。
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

        use_two_stage = (
            self.config.ai.enabled
            and self.analyzer is not None
            and hasattr(self.analyzer, "screen")
            and hasattr(self.analyzer, "generate_proposal")
        )

        if not use_two_stage:
            for job in jobs:
                try:
                    outcome = self._process_single(job)
                    if outcome in stats:
                        stats[outcome] += 1
                except Exception as exc:
                    logger.exception(f"[Pipeline] 处理项目异常 ({job.platform}:{job.external_id}): {exc}")
                    stats["failed"] += 1
        else:
            self._process_batch_two_stage(jobs, stats)

        # 本轮有新项目入库时，同步刷新各平台高频技能 Top 50 汇总表
        if stats["total"] > stats["skipped_dup"]:
            self.storage.refresh_top_skills(limit=50)

        logger.info(f"[Pipeline] 本轮处理完成，统计={stats}")
        return stats

    def prefilter_batch(self, jobs: list[JobItem]) -> tuple[list[JobItem], dict[str, int]]:
        """
        快进快出前置阶段（供异步优先级调度器调用）：
        仅执行全局去重、冷启动 dry-run 入库与 L1 本地零成本硬规则过滤，
        将通过 L1 的高潜项目返回，供后台 AI 消费线程池按平台优先级插队处理。
        """
        stats = {
            "total": len(jobs),
            "skipped_dup": 0,
            "dry_run_saved": 0,
            "filtered_l1": 0,
            "queued_l2": 0,
            "failed": 0,
        }
        l1_passed: list[JobItem] = []

        for job in jobs:
            try:
                if self.storage.exists(job.platform, job.external_id):
                    stats["skipped_dup"] += 1
                    continue
                if self.dry_run:
                    self.storage.save_job(job, status="dry_run", reject_reason="冷启动仅入库不推送")
                    stats["dry_run_saved"] += 1
                    continue
                passed, reason = self.rule_filter.check(job)
                if not passed:
                    logger.debug(f"[L1过滤] 淘汰 ({job.title[:40]}): {reason}")
                    self.storage.save_job(job, status="filtered_l1", reject_reason=reason)
                    stats["filtered_l1"] += 1
                    continue
                l1_passed.append(job)
                stats["queued_l2"] += 1
            except Exception as exc:
                logger.exception(f"[Pipeline] L1前置过滤异常 ({job.platform}:{job.external_id}): {exc}")
                stats["failed"] += 1

        if stats["dry_run_saved"] or stats["filtered_l1"]:
            self.storage.refresh_top_skills(limit=50)

        return l1_passed, stats

    def process_l2_single(self, job: JobItem) -> str:
        """
        单条项目 L2 AI 精筛与推送阶段（供优先级队列 AI Worker 线程调用）。
        自动复用两阶段省 Token 策略（L2a 轻量打分 → 仅高分单执行 L2b 写提案与推送）。
        """
        # 二次去重防护：防止并发采集期间重复入队导致重复消费 Token
        if self.storage.exists(job.platform, job.external_id):
            return "skipped_dup"

        if not (self.config.ai.enabled and self.analyzer is not None):
            outcome = self._deliver_or_defer(job, None)
            self.storage.refresh_top_skills(limit=50)
            return outcome

        use_two_stage = hasattr(self.analyzer, "screen") and hasattr(
            self.analyzer, "generate_proposal"
        )
        if use_two_stage:
            screening = self.analyzer.screen(job)
            if screening is None:
                self.storage.save_job(job, status="ai_failed", reject_reason="大模型轻量打分失败")
                return "failed"

            if screening.match_score < self.config.ai.min_push_score:
                logger.info(
                    f"[L2a快筛淘汰] 分数不足 ({screening.match_score} < {self.config.ai.min_push_score})，"
                    f"已跳过写提案省 Token: {job.title[:50]}"
                )
                self.storage.save_job(
                    job,
                    status="filtered_ai",
                    reject_reason=f"AI评分低于阈值 ({screening.match_score})",
                    analysis=screening,
                )
                self.storage.refresh_top_skills(limit=50)
                return "filtered_ai"

            analysis = self.analyzer.generate_proposal(job, screening)
            if analysis is None:
                self.storage.save_job(
                    job,
                    status="ai_failed",
                    reject_reason="高分单生成提案失败",
                    analysis=screening,
                )
                return "failed"

            outcome = self._deliver_or_defer(job, analysis)
            self.storage.refresh_top_skills(limit=50)
            return outcome

        # 单阶段回退路径
        analysis = self.analyzer.analyze(job)
        if analysis is None:
            self.storage.save_job(job, status="ai_failed", reject_reason="大模型调用失败")
            return "failed"

        if analysis.match_score < self.config.ai.min_push_score:
            self.storage.save_job(
                job,
                status="filtered_ai",
                reject_reason=f"AI评分低于阈值 ({analysis.match_score})",
                analysis=analysis,
            )
            self.storage.refresh_top_skills(limit=50)
            return "filtered_ai"

        outcome = self._deliver_or_defer(job, analysis)
        self.storage.refresh_top_skills(limit=50)
        return outcome

    def _process_batch_two_stage(self, jobs: list[JobItem], stats: dict[str, int]) -> None:
        """两阶段缓存友好批处理：L1 本地初筛 → L2a 批量轻量打分 → L2b 分组高分写提案与推送。"""
        assert self.analyzer is not None

        # 阶段 1：全局去重 + 冷启动保护 + L1 零成本规则过滤
        l1_passed: list[JobItem] = []
        for job in jobs:
            try:
                if self.storage.exists(job.platform, job.external_id):
                    stats["skipped_dup"] += 1
                    continue
                if self.dry_run:
                    self.storage.save_job(job, status="dry_run", reject_reason="冷启动仅入库不推送")
                    stats["dry_run_saved"] += 1
                    continue
                passed, reason = self.rule_filter.check(job)
                if not passed:
                    logger.debug(f"[L1过滤] 淘汰 ({job.title[:40]}): {reason}")
                    self.storage.save_job(job, status="filtered_l1", reject_reason=reason)
                    stats["filtered_l1"] += 1
                    continue
                l1_passed.append(job)
            except Exception as exc:
                logger.exception(f"[Pipeline] L1阶段处理异常 ({job.platform}:{job.external_id}): {exc}")
                stats["failed"] += 1

        if not l1_passed:
            return

        # 阶段 2（L2a）：连续执行轻量打分（固定 System Prompt 前缀最大化命中 Prompt Caching）
        winners: list[tuple[JobItem, object]] = []
        for job in l1_passed:
            try:
                screening = self.analyzer.screen(job)
                if screening is None:
                    self.storage.save_job(job, status="ai_failed", reject_reason="大模型轻量打分失败")
                    stats["failed"] += 1
                    continue

                if screening.match_score < self.config.ai.min_push_score:
                    logger.info(
                        f"[L2a快筛淘汰] 分数不足 ({screening.match_score} < {self.config.ai.min_push_score})，"
                        f"已跳过写提案省 Token: {job.title[:50]}"
                    )
                    self.storage.save_job(
                        job,
                        status="filtered_ai",
                        reject_reason=f"AI评分低于阈值 ({screening.match_score})",
                        analysis=screening,
                    )
                    stats["filtered_ai"] += 1
                    continue

                winners.append((job, screening))
            except Exception as exc:
                logger.exception(f"[Pipeline] L2a轻量打分异常 ({job.platform}:{job.external_id}): {exc}")
                stats["failed"] += 1

        if not winners:
            return

        # 阶段 3（L2b）：按实际路由到的 Skill 分组连续生成提案，避免 Skill 切换导致前缀缓存失效
        winners.sort(
            key=lambda pair: (
                self.analyzer.get_effective_skill_name(pair[0])
                if hasattr(self.analyzer, "get_effective_skill_name")
                else ("1" if pair[0].signal_type in ("explicit_hiring", "implicit_pain") else "0")
            )
        )
        for job, screening in winners:
            try:
                analysis = self.analyzer.generate_proposal(job, screening)
                if analysis is None:
                    self.storage.save_job(
                        job,
                        status="ai_failed",
                        reject_reason="高分单生成提案失败",
                        analysis=screening,
                    )
                    stats["failed"] += 1
                    continue

                outcome = self._deliver_or_defer(job, analysis)
                if outcome in stats:
                    stats[outcome] += 1
            except Exception as exc:
                logger.exception(f"[Pipeline] L2b提案生成/推送异常 ({job.platform}:{job.external_id}): {exc}")
                stats["failed"] += 1

    def _deliver_or_defer(self, job: JobItem, analysis) -> str:
        """执行免打扰判断、多渠道推送与最终状态落库。"""
        if self._is_quiet_time():
            logger.info(f"[Pipeline] 当前处于夜间免打扰时段，暂不推送: {job.title[:50]}")
            self.storage.save_job(
                job,
                status="quiet_skipped",
                reject_reason="处于夜间静默免打扰时段",
                analysis=analysis,
            )
            return "quiet_skipped"

        if not self.notifiers:
            logger.warning("[Pipeline] 未启用任何推送渠道，仅落库记录")
            self.storage.save_job(
                job,
                status="notify_failed",
                reject_reason="未配置推送渠道",
                analysis=analysis,
            )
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

        self.storage.save_job(
            job,
            status="notify_failed",
            reject_reason="所有推送渠道均失败",
            analysis=analysis,
        )
        return "failed"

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
