"""Unit tests for configuration, logging, security, and ORM models."""

import json
import logging

import pytest
from app.core.config import Settings
from app.core.exceptions import UnauthorizedError
from app.core.logging import JsonFormatter
from app.core.security import verify_api_key
from app.db.models import (
    AlertChannel,
    AlertChannelType,
    AlertDeliveryStatus,
    AlertEvent,
    AlertEventType,
    CheckResult,
    HourlyRollup,
    Incident,
    IncidentStatus,
    Target,
    TargetState,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.unit
def test_settings_defaults() -> None:
    """Verify Settings loads sensible defaults."""
    settings = Settings(_env_file=None)
    assert settings.app_name == "PulseWatch"
    assert settings.incident_failure_threshold == 3
    assert settings.check_concurrency >= 1


@pytest.mark.unit
def test_json_formatter_outputs_valid_json() -> None:
    """Verify JsonFormatter serializes record metadata and extra fields."""
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="pulsewatch.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=42,
        msg="Target %s checked",
        args=("api-health",),
        exc_info=None,
    )
    record.target_id = 7
    formatted = formatter.format(record)
    parsed = json.loads(formatted)
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "pulsewatch.test"
    assert parsed["message"] == "Target api-health checked"
    assert parsed["target_id"] == 7


@pytest.mark.unit
def test_verify_api_key_valid_and_invalid(test_settings: Settings) -> None:
    """Verify X-API-Key validation accepts valid key and rejects missing/wrong keys."""
    assert verify_api_key(api_key="test-secret-key", settings=test_settings) == "test-secret-key"

    with pytest.raises(UnauthorizedError):
        verify_api_key(api_key=None, settings=test_settings)

    with pytest.raises(UnauthorizedError):
        verify_api_key(api_key="wrong-key", settings=test_settings)


@pytest.mark.unit
async def test_models_crud_roundtrip(db_session: AsyncSession) -> None:
    """Verify all core ORM models persist and relate cleanly."""
    target = Target(
        name="Primary API",
        url="https://api.example.com/health",
        method="GET",
        headers={"Accept": "application/json"},
        expected_status=200,
        keyword="ok",
        interval_seconds=30,
        timeout_seconds=5.0,
        enabled=True,
        tags=["prod", "core"],
        current_state=TargetState.OK.value,
    )
    db_session.add(target)
    await db_session.flush()

    result = CheckResult(
        target_id=target.id,
        status_code=200,
        response_time_ms=123.4,
        dns_time_ms=10.2,
        connect_time_ms=22.5,
        success=True,
        ssl_days_remaining=45,
    )
    rollup = HourlyRollup(
        target_id=target.id,
        bucket_hour=target.created_at.replace(minute=0, second=0, microsecond=0),
        total_checks=10,
        success_count=10,
        failed_count=0,
        avg_response_time_ms=110.0,
        p50_response_time_ms=105.0,
        p95_response_time_ms=150.0,
        p99_response_time_ms=180.0,
        min_response_time_ms=80.0,
        max_response_time_ms=190.0,
        status_code_counts={"200": 10},
    )
    incident = Incident(
        target_id=target.id,
        status=IncidentStatus.OPEN.value,
        cause="HTTP 503 Service Unavailable",
        failure_count=3,
    )
    channel = AlertChannel(
        name="Ops Slack",
        channel_type=AlertChannelType.SLACK.value,
        config={"webhook_url": "https://hooks.slack.com/services/T00/B00/XXX"},
        enabled=True,
    )
    db_session.add_all([result, rollup, incident, channel])
    await db_session.flush()

    event = AlertEvent(
        incident_id=incident.id,
        channel_id=channel.id,
        event_type=AlertEventType.DOWN.value,
        delivery_status=AlertDeliveryStatus.SENT.value,
        payload={"target": target.name},
    )
    db_session.add(event)
    await db_session.commit()

    fetched = (await db_session.execute(select(Target).where(Target.id == target.id))).scalar_one()
    assert fetched.name == "Primary API"
    assert fetched.tags == ["prod", "core"]
    assert fetched.headers == {"Accept": "application/json"}
