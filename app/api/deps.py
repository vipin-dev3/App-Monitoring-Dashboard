"""Shared FastAPI dependencies for pagination, services, and DB sessions."""

from dataclasses import dataclass

from fastapi import Depends, Query

from app.services.alert_service import AlertService
from app.services.incident_service import IncidentQueryService
from app.services.metrics_service import MetricsService
from app.services.summary_service import SummaryService
from app.services.target_service import TargetService


@dataclass(slots=True, frozen=True)
class PaginationQuery:
    """Validated limit/offset pagination parameters."""

    limit: int
    offset: int


def get_pagination(
    limit: int = Query(default=50, ge=1, le=500, description="Maximum items to return"),
    offset: int = Query(default=0, ge=0, description="Number of items to skip"),
) -> PaginationQuery:
    """Dependency providing bounded pagination parameters."""
    return PaginationQuery(limit=limit, offset=offset)


def get_target_service() -> TargetService:
    """Return TargetService instance."""
    return TargetService()


def get_metrics_service(
    target_service: TargetService = Depends(get_target_service),
) -> MetricsService:
    """Return MetricsService instance."""
    return MetricsService(target_service=target_service)


def get_incident_query_service() -> IncidentQueryService:
    """Return IncidentQueryService instance."""
    return IncidentQueryService()


def get_summary_service() -> SummaryService:
    """Return SummaryService instance."""
    return SummaryService()


def get_alert_service() -> AlertService:
    """Return AlertService instance."""
    return AlertService()
