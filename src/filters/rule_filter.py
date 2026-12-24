"""
L1 本地硬规则过滤器模块。

在调用大模型之前执行低成本的本地硬规则初筛：
1. 排除词黑名单检查（优先拦截不感兴趣或低质类别）；
2. 关键词白名单检查（确保与目标技术方向相关）；
3. 已投标人数上限检查（避开过度内卷项目）；
4. 雇主付款验证检查；
5. 固定价/时薪最低预算门槛检查。
"""

from src.config import FilterConfig
from src.models import JobItem


class RuleFilter:
    """基于配置规则的本地项目初筛器。"""

    def __init__(self, config: FilterConfig) -> None:
        """
        初始化规则过滤器并预处理大小写关键词。

        参数：
            config: L1 过滤规则配置
        """
        self.config = config
        self._include_kw = [kw.strip().lower() for kw in config.include_keywords if kw.strip()]
        self._exclude_kw = [kw.strip().lower() for kw in config.exclude_keywords if kw.strip()]

    def check(self, job: JobItem) -> tuple[bool, str]:
        """
        检查单个项目是否通过 L1 硬规则。

        参数：
            job: 标准化后的项目对象

        返回：
            (是否通过, 原因描述)。通过时原因为 "passed"；未通过时返回具体淘汰原因。
        """
        # 拼接标题、描述与技能标签用于统一关键词检索
        searchable_text = " ".join([job.title, job.description, " ".join(job.skills)]).lower()

        # 1. 黑名单排除词校验
        for bad_kw in self._exclude_kw:
            if bad_kw in searchable_text:
                return False, f"命中排除词: {bad_kw}"

        # 2. 白名单关键词校验（若配置非空，则至少命中一个）
        # 注意：社区隐性痛点（implicit_pain）与全站求工具/微SaaS信号（tool_request）由非技术业务方发布，
        # 通常不含 Python/React 等技术栈词汇且已在采集层完成意图与商业动作初筛，因此跳过技术白名单防误杀。
        bypass_tech_whitelist = job.signal_type in {"implicit_pain", "tool_request"}
        if self._include_kw and not bypass_tech_whitelist:
            matched = any(good_kw in searchable_text for good_kw in self._include_kw)
            if not matched:
                return False, "未命中任何目标技术关键词"

        # 3. 投标人数上限校验
        if (
            self.config.max_bid_count is not None
            and job.bid_count is not None
            and job.bid_count > self.config.max_bid_count
        ):
            return False, f"投标人数过多 ({job.bid_count} > {self.config.max_bid_count})"

        # 4. 雇主付款验证校验（仅在明确为 False 时淘汰，未知信息放行给 AI 判断）
        if self.config.require_payment_verified and job.payment_verified is False:
            return False, "雇主未验证付款方式"

        # 5. 预算门槛校验（仅当明确存在预算上限且低于门槛时淘汰）
        budget_ref = job.budget_max if job.budget_max is not None else job.budget_min
        if budget_ref is not None:
            if (
                job.budget_type == "fixed"
                and self.config.min_fixed_budget is not None
                and budget_ref < self.config.min_fixed_budget
            ):
                return False, f"固定价预算过低 ({budget_ref} < {self.config.min_fixed_budget})"
            if (
                job.budget_type == "hourly"
                and self.config.min_hourly_budget is not None
                and budget_ref < self.config.min_hourly_budget
            ):
                return False, f"时薪预算过低 ({budget_ref} < {self.config.min_hourly_budget})"

        return True, "passed"
