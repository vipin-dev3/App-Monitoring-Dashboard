"""Target CRUD and pause/resume endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PaginationQuery, get_pagination, get_target_service
from app.core.security import verify_api_key
from app.db.models import TargetState
from app.db.session import get_db_session
from app.schemas.common import ErrorResponse, PaginatedResponse
from app.schemas.target import TargetCreate, TargetResponse, TargetUpdate
from app.services.target_service import TargetService

router = APIRouter(prefix="/targets", tags=["Targets"])

_WRITE_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "Missing or invalid API key"},
    404: {"model": ErrorResponse, "description": "Target not found"},
    409: {"model": ErrorResponse, "description": "Duplicate target name"},
}


@router.get("", response_model=PaginatedResponse[TargetResponse])
async def list_targets(
    enabled: bool | None = Query(default=None, description="Filter by enabled status"),
    state: TargetState | None = Query(default=None, description="Filter by live state"),
    tag: str | None = Query(default=None, description="Filter by exact tag"),
    search: str | None = Query(default=None, description="Search by name or URL"),
    pagination: PaginationQuery = Depends(get_pagination),
    session: AsyncSession = Depends(get_db_session),
    service: TargetService = Depends(get_target_service),
) -> PaginatedResponse[TargetResponse]:
    """List monitored targets with optional filtering and pagination."""
    items, total = await service.list_targets(
        session,
        enabled=enabled,
        state=state.value if state is not None else None,
        tag=tag,
        search=search,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse[TargetResponse](
        items=[TargetResponse.model_validate(t) for t in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post(
    "",
    response_model=TargetResponse,
    status_code=status.HTTP_201_CREATED,
    responses=_WRITE_RESPONSES,
    dependencies=[Depends(verify_api_key)],
)
async def create_target(
    payload: TargetCreate,
    session: AsyncSession = Depends(get_db_session),
    service: TargetService = Depends(get_target_service),
) -> TargetResponse:
    """Register a new monitored HTTP/HTTPS target."""
    target = await service.create_target(session, payload)
    return TargetResponse.model_validate(target)


@router.get(
    "/{target_id}",
    response_model=TargetResponse,
    responses={404: {"model": ErrorResponse}},
)
async def get_target(
    target_id: int,
    session: AsyncSession = Depends(get_db_session),
    service: TargetService = Depends(get_target_service),
) -> TargetResponse:
    """Get a single monitored target by ID."""
    target = await service.get_target(session, target_id)
    return TargetResponse.model_validate(target)


@router.patch(
    "/{target_id}",
    response_model=TargetResponse,
    responses=_WRITE_RESPONSES,
    dependencies=[Depends(verify_api_key)],
)
async def update_target(
    target_id: int,
    payload: TargetUpdate,
    session: AsyncSession = Depends(get_db_session),
    service: TargetService = Depends(get_target_service),
) -> TargetResponse:
    """Update configuration fields for an existing target."""
    target = await service.update_target(session, target_id, payload)
    return TargetResponse.model_validate(target)


@router.delete(
    "/{target_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_WRITE_RESPONSES,
    dependencies=[Depends(verify_api_key)],
)
async def delete_target(
    target_id: int,
    session: AsyncSession = Depends(get_db_session),
    service: TargetService = Depends(get_target_service),
) -> Response:
    """Delete a monitored target and its historical check results."""
    await service.delete_target(session, target_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{target_id}/pause",
    response_model=TargetResponse,
    responses=_WRITE_RESPONSES,
    dependencies=[Depends(verify_api_key)],
)
async def pause_target(
    target_id: int,
    session: AsyncSession = Depends(get_db_session),
    service: TargetService = Depends(get_target_service),
) -> TargetResponse:
    """Pause scheduled checks for a target."""
    target = await service.set_enabled(session, target_id, enabled=False)
    return TargetResponse.model_validate(target)


@router.post(
    "/{target_id}/resume",
    response_model=TargetResponse,
    responses=_WRITE_RESPONSES,
    dependencies=[Depends(verify_api_key)],
)
async def resume_target(
    target_id: int,
    session: AsyncSession = Depends(get_db_session),
    service: TargetService = Depends(get_target_service),
) -> TargetResponse:
    """Resume scheduled checks for a target."""
    target = await service.set_enabled(session, target_id, enabled=True)
    return TargetResponse.model_validate(target)
