"""Alert channel CRUD, test alert delivery, and alert event history endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PaginationQuery, get_alert_service, get_pagination
from app.core.security import verify_api_key
from app.db.session import get_db_session
from app.schemas.alert import (
    AlertChannelCreate,
    AlertChannelResponse,
    AlertChannelUpdate,
    AlertEventResponse,
    TestAlertResponse,
)
from app.schemas.common import ErrorResponse, PaginatedResponse
from app.services.alert_service import AlertService

router = APIRouter(prefix="/alerts", tags=["Alerts"])

_WRITE_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "Missing or invalid API key"},
    404: {"model": ErrorResponse, "description": "Alert channel not found"},
    409: {"model": ErrorResponse, "description": "Duplicate channel name"},
}


@router.get("/channels", response_model=PaginatedResponse[AlertChannelResponse])
async def list_alert_channels(
    pagination: PaginationQuery = Depends(get_pagination),
    session: AsyncSession = Depends(get_db_session),
    service: AlertService = Depends(get_alert_service),
) -> PaginatedResponse[AlertChannelResponse]:
    """List configured alert notification channels."""
    items, total = await service.list_channels(
        session, limit=pagination.limit, offset=pagination.offset
    )
    return PaginatedResponse[AlertChannelResponse](
        items=[AlertChannelResponse.model_validate(c) for c in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post(
    "/channels",
    response_model=AlertChannelResponse,
    status_code=status.HTTP_201_CREATED,
    responses=_WRITE_RESPONSES,
    dependencies=[Depends(verify_api_key)],
)
async def create_alert_channel(
    payload: AlertChannelCreate,
    session: AsyncSession = Depends(get_db_session),
    service: AlertService = Depends(get_alert_service),
) -> AlertChannelResponse:
    """Create a new alert channel (email, slack, or webhook)."""
    channel = await service.create_channel(session, payload)
    return AlertChannelResponse.model_validate(channel)


@router.get(
    "/channels/{channel_id}",
    response_model=AlertChannelResponse,
    responses={404: {"model": ErrorResponse}},
)
async def get_alert_channel(
    channel_id: int,
    session: AsyncSession = Depends(get_db_session),
    service: AlertService = Depends(get_alert_service),
) -> AlertChannelResponse:
    """Get a single alert channel by ID."""
    channel = await service.get_channel(session, channel_id)
    return AlertChannelResponse.model_validate(channel)


@router.patch(
    "/channels/{channel_id}",
    response_model=AlertChannelResponse,
    responses=_WRITE_RESPONSES,
    dependencies=[Depends(verify_api_key)],
)
async def update_alert_channel(
    channel_id: int,
    payload: AlertChannelUpdate,
    session: AsyncSession = Depends(get_db_session),
    service: AlertService = Depends(get_alert_service),
) -> AlertChannelResponse:
    """Update an existing alert channel."""
    channel = await service.update_channel(session, channel_id, payload)
    return AlertChannelResponse.model_validate(channel)


@router.delete(
    "/channels/{channel_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_WRITE_RESPONSES,
    dependencies=[Depends(verify_api_key)],
)
async def delete_alert_channel(
    channel_id: int,
    session: AsyncSession = Depends(get_db_session),
    service: AlertService = Depends(get_alert_service),
) -> Response:
    """Delete an alert channel."""
    await service.delete_channel(session, channel_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/channels/{channel_id}/test",
    response_model=TestAlertResponse,
    responses=_WRITE_RESPONSES,
    dependencies=[Depends(verify_api_key)],
)
async def send_test_alert(
    channel_id: int,
    session: AsyncSession = Depends(get_db_session),
    service: AlertService = Depends(get_alert_service),
) -> TestAlertResponse:
    """Trigger a test notification to the specified alert channel."""
    return await service.send_test_alert(session, channel_id)


@router.get("/events", response_model=PaginatedResponse[AlertEventResponse])
async def list_alert_events(
    channel_id: int | None = Query(default=None, description="Filter by channel ID"),
    incident_id: int | None = Query(default=None, description="Filter by incident ID"),
    pagination: PaginationQuery = Depends(get_pagination),
    session: AsyncSession = Depends(get_db_session),
    service: AlertService = Depends(get_alert_service),
) -> PaginatedResponse[AlertEventResponse]:
    """List alert delivery audit events ordered newest-first."""
    items, total = await service.list_events(
        session,
        channel_id=channel_id,
        incident_id=incident_id,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse[AlertEventResponse](
        items=[AlertEventResponse.model_validate(e) for e in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )
