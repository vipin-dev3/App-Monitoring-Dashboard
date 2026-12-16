"""Unit tests for MetricsService including rollup + raw hybrid aggregation."""

from datetime import UTC, datetime, timedelta

import pytest
from app.db.models import CheckResult, HourlyRollup, Target
from app.schemas.common import TimeWindow
from app.services.metrics_service import MetricsService
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.unit
async def test_metrics_service_merges_rollups_and_recent_raw(db_session: AsyncSession) -> None:
    """Verify 7d/30d metrics merge historical HourlyRollup rows with recent raw results."""
    target = Target(name="Analytics API", url="https://analytics.example.com/health")
    db_session.add(target)
    await db_session.flush()

    now = datetime.now(UTC)
    two_days_ago_hour = (now - timedelta(days=2)).replace(minute=0, second=0, microsecond=0)

    db_session.add(
        HourlyRollup(
            target_id=target.id,
            bucket_hour=two_days_ago_hour,
            total_checks=10,
            success_count=9,
            failed_count=1,
            avg_response_time_ms=100.0,
            p50_response_time_ms=95.0,
            p95_response_time_ms=180.0,
            p99_response_time_ms=250.0,
            min_response_time_ms=50.0,
            max_response_time_ms=300.0,
            status_code_counts={"200": 9, "500": 1},
        )
    )
    db_session.add(
        CheckResult(
            target_id=target.id,
            timestamp=now - timedelta(minutes=5),
            status_code=200,
            response_time_ms=60.0,
            success=True,
        )
    )
    await db_session.commit()

    service = MetricsService()
    metrics = await service.get_target_metrics(db_session, target.id, window=TimeWindow.D7)

    assert metrics.total_checks == 11
    assert metrics.successful_checks == 10
    assert metrics.failed_checks == 1
    assert metrics.uptime_percentage == pytest.approx(90.91, abs=0.05)
    assert metrics.status_code_distribution == {"200": 10, "500": 1}
    assert len(metrics.series) == 2
