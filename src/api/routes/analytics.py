"""数据复盘、转化漏斗与多 Skill 效果对比 API 路由。"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.api.deps import AppRuntime, get_runtime, verify_api_auth
from src.api.schemas import AnalyticsOverviewResponse

router = APIRouter(
    prefix="/api/v1/analytics",
    tags=["Analytics"],
    dependencies=[Depends(verify_api_auth)],
)


@router.get("/overview", response_model=AnalyticsOverviewResponse)
def get_analytics_overview(
    range_key: str = Query(
        default="all",
        alias="range",
        description="快捷时间维度: today / yesterday / 7d / 30d / all",
    ),
    start_date: Optional[str] = Query(default=None, description="自定义开始日期 (YYYY-MM-DD, UTC+8)"),
    end_date: Optional[str] = Query(default=None, description="自定义结束日期 (YYYY-MM-DD, UTC+8)"),
    runtime: AppRuntime = Depends(get_runtime),
) -> AnalyticsOverviewResponse:
    """获取仪表盘 KPI、环比对照、每日趋势、接单转化漏斗与 Skill A/B 效果对比。"""
    try:
        overview = runtime.storage.get_analytics_overview(
            range_key=range_key,
            start_date=start_date,
            end_date=end_date,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"日期格式无效（应为 YYYY-MM-DD）: {exc}",
        ) from exc
    return AnalyticsOverviewResponse.model_validate(overview)

