"""Unit tests for AlertDispatcher, cooldowns, and Slack/Webhook/Email senders."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx
from app.alerting.dispatcher import AlertDispatcher
from app.checker.client import CheckOutput
from app.core.config import Settings
from app.db.models import (
    AlertChannel,
    AlertChannelType,
    AlertDeliveryStatus,
    AlertEvent,
    AlertEventType,
    Target,
)
from app.services.incident_service import IncidentStateMachine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.unit
@respx.mock
async def test_dispatcher_sends_down_respects_cooldown_and_sends_recovery(
    db_session: AsyncSession,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Slack, Webhook, and Email dispatch, cooldown suppression, and recovery delivery."""
    sent_emails: list[dict[str, Any]] = []

    async def fake_smtp_send(message: Any, **kwargs: Any) -> None:
        sent_emails.append({"subject": message["Subject"], "to": message["To"], "kwargs": kwargs})

    monkeypatch.setattr("app.alerting.channels.aiosmtplib.send", fake_smtp_send)

    slack_route = respx.post("https://hooks.slack.com/services/T1/B1/KEY").mock(
        return_value=httpx.Response(200, text="ok")
    )
    webhook_route = respx.post("https://hooks.example.com/inc").mock(
        return_value=httpx.Response(202, json={"accepted": True})
    )

    target = Target(
        name="Billing API",
        url="https://billing.example.com/health",
        consecutive_failure_threshold=1,
    )
    slack_ch = AlertChannel(
        name="Slack Ops",
        channel_type=AlertChannelType.SLACK.value,
        config={"webhook_url": "https://hooks.slack.com/services/T1/B1/KEY"},
        enabled=True,
    )
    webhook_ch = AlertChannel(
        name="Pager Webhook",
        channel_type=AlertChannelType.WEBHOOK.value,
        config={"url": "https://hooks.example.com/inc", "headers": {"X-Source": "pulsewatch"}},
        enabled=True,
    )
    email_ch = AlertChannel(
        name="OnCall Email",
        channel_type=AlertChannelType.EMAIL.value,
        config={"recipients": ["oncall@example.com"]},
        enabled=True,
    )
    disabled_ch = AlertChannel(
        name="Disabled Webhook",
        channel_type=AlertChannelType.WEBHOOK.value,
        config={"url": "https://disabled.example.com/hook"},
        enabled=False,
    )
    db_session.add_all([target, slack_ch, webhook_ch, email_ch, disabled_ch])
    await db_session.flush()

    sm = IncidentStateMachine(settings=test_settings)
    dispatcher = AlertDispatcher(settings=test_settings)
    t0 = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)

    # 1. First failure triggers DOWN alert across 3 enabled channels
    fail1 = CheckOutput(
        target_id=target.id,
        timestamp=t0,
        status_code=500,
        response_time_ms=250.0,
        dns_time_ms=None,
        connect_time_ms=None,
        success=False,
        error_type="UnexpectedStatus",
        error_message="Expected HTTP 200, got 500",
        ssl_days_remaining=None,
    )
    outcome1 = await sm.process_check_result(db_session, target, fail1)
    events1 = await dispatcher.dispatch_for_transition(db_session, target, outcome1, now=t0)
    assert len(events1) == 3
    assert all(e.delivery_status == AlertDeliveryStatus.SENT.value for e in events1)
    assert slack_route.call_count == 1
    assert webhook_route.call_count == 1
    assert len(sent_emails) == 1

    # 2. Second failure 60s later (cooldown=300s) is suppressed
    fail2 = CheckOutput(
        target_id=target.id,
        timestamp=t0 + timedelta(seconds=60),
        status_code=500,
        response_time_ms=250.0,
        dns_time_ms=None,
        connect_time_ms=None,
        success=False,
        error_type="UnexpectedStatus",
        error_message="Expected HTTP 200, got 500",
        ssl_days_remaining=None,
    )
    outcome2 = await sm.process_check_result(db_session, target, fail2)
    events2 = await dispatcher.dispatch_for_transition(
        db_session, target, outcome2, now=t0 + timedelta(seconds=60)
    )
    assert events2 == []

    # 3. Third failure 301s after first alert -> cooldown expired -> re-alerts
    fail3 = CheckOutput(
        target_id=target.id,
        timestamp=t0 + timedelta(seconds=301),
        status_code=500,
        response_time_ms=250.0,
        dns_time_ms=None,
        connect_time_ms=None,
        success=False,
        error_type="UnexpectedStatus",
        error_message="Expected HTTP 200, got 500",
        ssl_days_remaining=None,
    )
    outcome3 = await sm.process_check_result(db_session, target, fail3)
    events3 = await dispatcher.dispatch_for_transition(
        db_session, target, outcome3, now=t0 + timedelta(seconds=301)
    )
    assert len(events3) == 3

    # 4. Recovery immediately sends RECOVERED alerts regardless of cooldown
    ok = CheckOutput(
        target_id=target.id,
        timestamp=t0 + timedelta(seconds=330),
        status_code=200,
        response_time_ms=95.0,
        dns_time_ms=None,
        connect_time_ms=None,
        success=True,
        error_type=None,
        error_message=None,
        ssl_days_remaining=None,
    )
    outcome4 = await sm.process_check_result(db_session, target, ok)
    events4 = await dispatcher.dispatch_for_transition(
        db_session, target, outcome4, now=t0 + timedelta(seconds=330)
    )
    assert len(events4) == 3
    assert all(e.event_type == AlertEventType.RECOVERED.value for e in events4)


@pytest.mark.unit
@respx.mock
async def test_dispatcher_records_failed_delivery_without_raising(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    """Verify HTTP 500 from webhook is persisted as FAILED AlertEvent cleanly."""
    respx.post("https://broken.example.com/hook").mock(return_value=httpx.Response(500))

    target = Target(
        name="Search API",
        url="https://search.example.com/health",
        consecutive_failure_threshold=1,
    )
    channel = AlertChannel(
        name="Broken Hook",
        channel_type=AlertChannelType.WEBHOOK.value,
        config={"url": "https://broken.example.com/hook"},
        enabled=True,
    )
    db_session.add_all([target, channel])
    await db_session.flush()

    sm = IncidentStateMachine(settings=test_settings)
    dispatcher = AlertDispatcher(settings=test_settings)
    now = datetime.now(UTC)

    fail = CheckOutput(
        target_id=target.id,
        timestamp=now,
        status_code=503,
        response_time_ms=400.0,
        dns_time_ms=None,
        connect_time_ms=None,
        success=False,
        error_type="UnexpectedStatus",
        error_message="503",
        ssl_days_remaining=None,
    )
    outcome = await sm.process_check_result(db_session, target, fail)
    events = await dispatcher.dispatch_for_transition(db_session, target, outcome, now=now)
    await db_session.commit()

    assert len(events) == 1
    assert events[0].delivery_status == AlertDeliveryStatus.FAILED.value
    assert events[0].error_message is not None

    stored = list((await db_session.execute(select(AlertEvent))).scalars().all())
    assert len(stored) == 1
