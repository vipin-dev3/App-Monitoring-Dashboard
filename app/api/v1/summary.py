"""Global platform status summary endpoint."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_summary_service
from app.db.session import get_db_session
from app.schemas.summary import GlobalSummaryResponse
from app.services.summary_service import SummaryService

router = APIRouter(tags=["Summary"])


@router.get("/summary", response_model=GlobalSummaryResponse)
async def get_summary(
    session: AsyncSession = Depends(get_db_session),
    service: SummaryService = Depends(get_summary_service),
) -> GlobalSummaryResponse:
    """Return global monitoring KPIs and per-target live status cards."""
    return await service.get_global_summary(session)
