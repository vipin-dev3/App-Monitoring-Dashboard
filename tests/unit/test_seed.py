"""Unit tests for the idempotent database seed script."""

import pytest
from app.db.models import CheckResult, HourlyRollup, Incident, Target
from scripts.seed import seed_database
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.unit
async def test_seed_database_populates_and_is_idempotent(db_session: AsyncSession) -> None:
    """Verify seed_database creates realistic records and skips duplicate runs."""
    first = await seed_database(db_session, days_of_rollups=1, hours_of_raw=2)
    assert first["targets"] == 5
    assert first["incidents"] == 3
    assert first["hourly_rollups"] > 0
    assert first["check_results"] > 0

    second = await seed_database(db_session, days_of_rollups=1, hours_of_raw=2)
    assert second == {"targets": 0, "check_results": 0, "hourly_rollups": 0, "incidents": 0}

    assert (await db_session.execute(select(func.count()).select_from(Target))).scalar_one() == 5
    assert (await db_session.execute(select(func.count()).select_from(Incident))).scalar_one() == 3
    assert (
        await db_session.execute(select(func.count()).select_from(HourlyRollup))
    ).scalar_one() > 0
    assert (
        await db_session.execute(select(func.count()).select_from(CheckResult))
    ).scalar_one() > 0
