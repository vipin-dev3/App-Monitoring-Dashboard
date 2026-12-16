"""Check results and aggregated metrics endpoints for targets."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PaginationQuery, get_metrics_service, get_pagination
from app.db.session import get_db_session
from app.schemas.common import ErrorResponse, PaginatedResponse, TimeWindow
from app.schemas.result import CheckResultResponse, TargetMetricsResponse
from app.services.metrics_service import MetricsService

router = APIRouter(prefix="/targets", tags=["Results & Metrics"])


@router.get(
    "/{target_id}/results",
    response_model=PaginatedResponse[CheckResultResponse],
    responses={404: {"model": ErrorResponse}},
)
async def list_target_results(
    target_id: int,
    success: bool | None = Query(default=None, description="Filter by pass/fail outcome"),
    start_time: datetime | None = Query(default=None, description="ISO-8601 start timestamp"),
    end_time: datetime | None = Query(default=None, description="ISO-8601 end timestamp"),
    pagination: PaginationQuery = Depends(get_pagination),
    session: AsyncSession = Depends(get_db_session),
    service: MetricsService = Depends(get_metrics_service),
) -> PaginatedResponse[CheckResultResponse]:
    """List raw historical check results for a target."""
    items, total = await service.list_results(
        session,
        target_id,
        success=success,
        start_time=start_time,
        end_time=end_time,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse[CheckResultResponse](
        items=[CheckResultResponse.model_validate(r) for r in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/{target_id}/metrics",
    response_model=TargetMetricsResponse,
    responses={404: {"model": ErrorResponse}},
)
async def get_target_metrics(
    target_id: int,
    window: TimeWindow = Query(default=TimeWindow.H24, description="Aggregation window"),
    session: AsyncSession = Depends(get_db_session),
    service: MetricsService = Depends(get_metrics_service),
) -> TargetMetricsResponse:
    """Get uptime %, latency percentiles, status distribution, and trend series."""
    return await service.get_target_metrics(session, target_id, window=window)
