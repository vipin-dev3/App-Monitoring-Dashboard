"""Unit tests for the incident state machine (OK -> DEGRADED -> DOWN -> RECOVERED)."""

from datetime import UTC, datetime, timedelta

import pytest
from app.checker.client import CheckOutput
from app.core.config import Settings
from app.db.models import Incident, IncidentStatus, Target, TargetState
from app.services.incident_service import IncidentStateMachine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def _make_output(
    target_id: int,
    *,
    success: bool,
    timestamp: datetime,
    error_message: str | None = None,
) -> CheckOutput:
    return CheckOutput(
        target_id=target_id,
        timestamp=timestamp,
        status_code=200 if success else 503,
        response_time_ms=80.0,
        dns_time_ms=None,
        connect_time_ms=None,
        success=success,
        error_type=None if success else "UnexpectedStatus",
        error_message=error_message,
        ssl_days_remaining=None,
    )


@pytest.mark.unit
async def test_flapping_below_threshold_never_opens_incident(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    """Failures below threshold N move OK -> DEGRADED -> OK without opening an incident."""
    target = Target(name="Flap API", url="https://flap.example.com/health")
    db_session.add(target)
    await db_session.flush()

    sm = IncidentStateMachine(settings=test_settings)
    t0 = datetime.now(UTC)

    # 2 failures (threshold=3) -> DEGRADED, no incident
    for i in range(2):
        outcome = await sm.process_check_result(
            db_session,
            target,
            _make_output(
                target.id, success=False, timestamp=t0 + timedelta(minutes=i), error_message="503"
            ),
        )
        assert outcome.new_state == TargetState.DEGRADED
        assert outcome.should_alert_down is False
        assert outcome.incident is None

    # Recovery -> OK, no recovery alert needed
    ok_outcome = await sm.process_check_result(
        db_session,
        target,
        _make_output(target.id, success=True, timestamp=t0 + timedelta(minutes=3)),
    )
    assert ok_outcome.new_state == TargetState.OK
    assert ok_outcome.should_alert_recovered is False
    assert target.consecutive_failures == 0

    incidents = list((await db_session.execute(select(Incident))).scalars().all())
    assert incidents == []


@pytest.mark.unit
async def test_full_lifecycle_ok_degraded_down_recovered(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    """Verify full OK -> DEGRADED -> DOWN -> RECOVERED state machine transitions."""
    target = Target(
        name="Checkout API",
        url="https://checkout.example.com/health",
        consecutive_failure_threshold=2,
    )
    db_session.add(target)
    await db_session.flush()

    sm = IncidentStateMachine(settings=test_settings)
    t0 = datetime.now(UTC)

    # Failure 1 -> DEGRADED
    out1 = await sm.process_check_result(
        db_session,
        target,
        _make_output(target.id, success=False, timestamp=t0, error_message="Timeout"),
    )
    assert out1.new_state == TargetState.DEGRADED
    assert out1.transition == "degraded"

    # Failure 2 -> DOWN (incident opened)
    out2 = await sm.process_check_result(
        db_session,
        target,
        _make_output(
            target.id, success=False, timestamp=t0 + timedelta(minutes=1), error_message="Timeout"
        ),
    )
    assert out2.new_state == TargetState.DOWN
    assert out2.transition == "down"
    assert out2.should_alert_down is True
    assert out2.incident is not None
    assert out2.incident.status == IncidentStatus.OPEN.value
    assert out2.incident.failure_count == 2

    # Failure 3 -> STILL DOWN (failure_count increments)
    out3 = await sm.process_check_result(
        db_session,
        target,
        _make_output(
            target.id,
            success=False,
            timestamp=t0 + timedelta(minutes=2),
            error_message="502 Bad Gateway",
        ),
    )
    assert out3.transition == "still_down"
    assert out3.incident is not None
    assert out3.incident.failure_count == 3
    assert out3.incident.cause == "502 Bad Gateway"

    # Success -> RECOVERED -> OK
    out4 = await sm.process_check_result(
        db_session,
        target,
        _make_output(target.id, success=True, timestamp=t0 + timedelta(minutes=5)),
    )
    assert out4.new_state == TargetState.OK
    assert out4.transition == "recovered"
    assert out4.should_alert_recovered is True
    assert out4.incident is not None
    assert out4.incident.status == IncidentStatus.RESOLVED.value
    assert out4.incident.resolved_at is not None
    assert target.consecutive_failures == 0
