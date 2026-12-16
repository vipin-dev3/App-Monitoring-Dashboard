"""Incident query endpoints."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PaginationQuery, get_incident_query_service, get_pagination
from app.db.models import IncidentStatus
from app.db.session import get_db_session
from app.schemas.common import ErrorResponse, PaginatedResponse
from app.schemas.incident import IncidentResponse
from app.services.incident_service import IncidentQueryService

router = APIRouter(prefix="/incidents", tags=["Incidents"])


@router.get("", response_model=PaginatedResponse[IncidentResponse])
async def list_incidents(
    status: IncidentStatus | None = Query(default=None, description="Filter by open/resolved"),
    target_id: int | None = Query(default=None, description="Filter by target ID"),
    start_date: datetime | None = Query(default=None, description="Incidents started at or after"),
    end_date: datetime | None = Query(default=None, description="Incidents started at or before"),
    pagination: PaginationQuery = Depends(get_pagination),
    session: AsyncSession = Depends(get_db_session),
    service: IncidentQueryService = Depends(get_incident_query_service),
) -> PaginatedResponse[IncidentResponse]:
    """List incidents with filtering by status, target, and date range."""
    items, total = await service.list_incidents(
        session,
        status=status,
        target_id=target_id,
        start_date=start_date,
        end_date=end_date,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse[IncidentResponse](
        items=items,
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/{incident_id}",
    response_model=IncidentResponse,
    responses={404: {"model": ErrorResponse}},
)
async def get_incident(
    incident_id: int,
    session: AsyncSession = Depends(get_db_session),
    service: IncidentQueryService = Depends(get_incident_query_service),
) -> IncidentResponse:
    """Get details of a single incident by ID."""
    return await service.get_incident(session, incident_id)
