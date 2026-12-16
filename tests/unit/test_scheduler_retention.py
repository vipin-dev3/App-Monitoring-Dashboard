"""Unit tests for RetentionService and MonitorScheduler."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from app.checker.client import HttpChecker
from app.core.config import Settings
from app.db.base import Base
from app.db.models import CheckResult, HourlyRollup, Target
from app.scheduler.jobs import MonitorScheduler
from app.services.retention_service import RetentionService, compute_percentile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest.mark.unit
def test_compute_percentile() -> None:
    """Verify percentile interpolation across empty, single, and multi-element lists."""
    assert compute_percentile([], 95) == 0.0
    assert compute_percentile([42.0], 99) == 42.0
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert compute_percentile(values, 50) == 30.0
    assert compute_percentile(values, 95) == pytest.approx(48.0)


@pytest.mark.unit
async def test_retention_aggregates_rollups_and_prunes_old_rows(db_session: AsyncSession) -> None:
    """Verify completed hours roll up accurately and expired raw results are pruned."""
    target = Target(name="API", url="http://api.example.com/health")
    db_session.add(target)
    await db_session.flush()

    now = datetime.now(UTC)
    two_hours_ago = now.replace(minute=15, second=0, microsecond=0) - timedelta(hours=2)
    forty_days_ago = now - timedelta(days=40)

    db_session.add_all(
        [
            CheckResult(
                target_id=target.id,
                timestamp=two_hours_ago,
                status_code=200,
                response_time_ms=100.0,
                success=True,
            ),
            CheckResult(
                target_id=target.id,
                timestamp=two_hours_ago + timedelta(minutes=5),
                status_code=200,
                response_time_ms=200.0,
                success=True,
            ),
            CheckResult(
                target_id=target.id,
                timestamp=two_hours_ago + timedelta(minutes=10),
                status_code=503,
                response_time_ms=500.0,
                success=False,
            ),
            CheckResult(
                target_id=target.id,
                timestamp=forty_days_ago,
                status_code=200,
                response_time_ms=90.0,
                success=True,
            ),
            # Current hour check must not be rolled up yet
            CheckResult(
                target_id=target.id,
                timestamp=now,
                status_code=200,
                response_time_ms=50.0,
                success=True,
            ),
        ]
    )
    await db_session.commit()

    service = RetentionService()
    upserted, pruned = await service.run_maintenance(db_session)
    assert upserted == 1
    assert pruned == 1

    rollups = list((await db_session.execute(select(HourlyRollup))).scalars().all())
    assert len(rollups) == 1
    rollup = rollups[0]
    assert rollup.total_checks == 3
    assert rollup.success_count == 2
    assert rollup.failed_count == 1
    assert rollup.p50_response_time_ms == 200.0
    assert rollup.status_code_counts == {"200": 2, "503": 1}

    remaining_results = list((await db_session.execute(select(CheckResult))).scalars().all())
    assert len(remaining_results) == 4


@pytest.mark.unit
@respx.mock
async def test_scheduler_sync_and_non_blocking_execution(test_settings: Settings) -> None:
    """Verify scheduler syncs enabled targets, executes checks, and isolates slow checks."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        t1 = Target(
            name="Fast", url="http://fast.example.com/ok", interval_seconds=30, enabled=True
        )
        t2 = Target(
            name="Slow", url="http://slow.example.com/ok", interval_seconds=30, enabled=True
        )
        t3 = Target(
            name="Paused", url="http://paused.example.com/ok", interval_seconds=30, enabled=False
        )
        session.add_all([t1, t2, t3])
        await session.commit()
        t1_id, t2_id = t1.id, t2.id

    respx.get("http://fast.example.com/ok").mock(return_value=httpx.Response(200))

    async def slow_response(_request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.15)
        return httpx.Response(200)

    respx.get("http://slow.example.com/ok").mock(side_effect=slow_response)

    checker = HttpChecker(retries=0, measure_dns=False)
    scheduler = MonitorScheduler(
        session_factory=session_factory,
        checker=checker,
        settings=test_settings,
    )

    try:
        await scheduler.start()
        assert scheduler.scheduled_target_ids == {t1_id, t2_id}

        fast_task = asyncio.create_task(scheduler.execute_target_check(t1_id))
        slow_task = asyncio.create_task(scheduler.execute_target_check(t2_id))
        fast_out, slow_out = await asyncio.gather(fast_task, slow_task)

        assert fast_out is not None and fast_out.success is True
        assert slow_out is not None and slow_out.success is True

        # Disable t2 and re-sync
        async with session_factory() as session:
            target2 = (await session.execute(select(Target).where(Target.id == t2_id))).scalar_one()
            target2.enabled = False
            await session.commit()

        await scheduler.sync_targets()
        assert scheduler.scheduled_target_ids == {t1_id}
    finally:
        await scheduler.shutdown()
        await engine.dispose()
