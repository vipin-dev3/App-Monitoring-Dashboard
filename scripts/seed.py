"""Idempotent seed script generating realistic monitoring targets, history, rollups, and incidents."""

import asyncio
import random
from datetime import UTC, datetime, timedelta

from app.core.logging import configure_logging, get_logger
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
from app.db.session import async_session_factory, engine
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger(__name__)


async def seed_database(
    session: AsyncSession,
    *,
    days_of_rollups: int = 14,
    hours_of_raw: int = 24,
    seed: int = 42,
) -> dict[str, int]:
    """Populate realistic sample monitoring data if the database has no targets yet."""
    existing_count = int(
        (await session.execute(select(func.count()).select_from(Target))).scalar_one()
    )
    if existing_count > 0:
        logger.info("Database already seeded; skipping", extra={"existing_targets": existing_count})
        return {"targets": 0, "check_results": 0, "hourly_rollups": 0, "incidents": 0}

    rng = random.Random(seed)
    now = datetime.now(UTC).replace(second=0, microsecond=0)

    targets = [
        Target(
            name="Core Auth API",
            url="https://auth.example.com/health",
            method="GET",
            headers={"Accept": "application/json"},
            expected_status=200,
            keyword="ok",
            interval_seconds=30,
            timeout_seconds=5.0,
            enabled=True,
            tags=["prod", "auth", "tier-1"],
            current_state=TargetState.OK.value,
            consecutive_failures=0,
            last_checked_at=now - timedelta(seconds=15),
        ),
        Target(
            name="Payments Gateway",
            url="https://payments.example.com/v1/ping",
            method="GET",
            headers={"X-Monitor": "pulsewatch"},
            expected_status=200,
            keyword="healthy",
            interval_seconds=30,
            timeout_seconds=5.0,
            enabled=True,
            tags=["prod", "payments", "tier-1"],
            current_state=TargetState.DOWN.value,
            consecutive_failures=4,
            last_checked_at=now - timedelta(seconds=20),
        ),
        Target(
            name="Public Marketing Site",
            url="https://www.example.com/",
            method="GET",
            expected_status=200,
            interval_seconds=60,
            timeout_seconds=8.0,
            enabled=True,
            tags=["web", "public"],
            current_state=TargetState.OK.value,
            consecutive_failures=0,
            last_checked_at=now - timedelta(seconds=40),
        ),
        Target(
            name="Search Indexer API",
            url="https://search.example.com/ready",
            method="GET",
            expected_status=200,
            interval_seconds=45,
            timeout_seconds=6.0,
            enabled=True,
            tags=["prod", "search"],
            current_state=TargetState.DEGRADED.value,
            consecutive_failures=1,
            last_checked_at=now - timedelta(seconds=10),
        ),
        Target(
            name="Staging Webhook Relay",
            url="https://staging-hooks.example.com/healthz",
            method="GET",
            expected_status=200,
            interval_seconds=120,
            timeout_seconds=10.0,
            enabled=False,
            tags=["staging"],
            current_state=TargetState.OK.value,
            consecutive_failures=0,
            last_checked_at=now - timedelta(hours=6),
        ),
    ]
    session.add_all(targets)
    await session.flush()

    rollup_rows: list[HourlyRollup] = []
    raw_rows: list[CheckResult] = []
    current_hour = now.replace(minute=0, second=0, microsecond=0)

    for target in targets:
        base_latency = 85.0 + rng.uniform(0, 60)
        ssl_days = 78 if target.url.startswith("https://") else None

        # Historical hourly rollups
        for hour_offset in range(days_of_rollups * 24, 1, -1):
            bucket = current_hour - timedelta(hours=hour_offset)
            total = 60 if target.interval_seconds <= 60 else 30
            failed = 1 if rng.random() < 0.04 else 0
            if target.name == "Payments Gateway" and hour_offset in (48, 49):
                failed = 8
            success = total - failed
            avg_rt = round(base_latency + rng.uniform(-15, 35), 2)
            p50 = round(avg_rt * 0.92, 2)
            p95 = round(avg_rt * 1.65, 2)
            p99 = round(avg_rt * 2.3, 2)
            status_counts = {"200": success}
            if failed > 0:
                status_counts["503"] = failed

            rollup_rows.append(
                HourlyRollup(
                    target_id=target.id,
                    bucket_hour=bucket,
                    total_checks=total,
                    success_count=success,
                    failed_count=failed,
                    avg_response_time_ms=avg_rt,
                    p50_response_time_ms=p50,
                    p95_response_time_ms=p95,
                    p99_response_time_ms=p99,
                    min_response_time_ms=round(avg_rt * 0.55, 2),
                    max_response_time_ms=round(p99 * 1.1, 2),
                    status_code_counts=status_counts,
                )
            )

        # Recent raw checks over the last `hours_of_raw` hours (every 15 min)
        steps = hours_of_raw * 4
        for step in range(steps, 0, -1):
            ts = now - timedelta(minutes=step * 15)
            is_down_tail = target.name == "Payments Gateway" and step <= 4
            is_degraded_tail = target.name == "Search Indexer API" and step == 1
            is_ok = not (is_down_tail or is_degraded_tail)
            latency = round(base_latency + rng.uniform(-10, 45) + (0 if is_ok else 320), 2)
            raw_rows.append(
                CheckResult(
                    target_id=target.id,
                    timestamp=ts,
                    status_code=200 if is_ok else 503,
                    response_time_ms=latency,
                    dns_time_ms=round(rng.uniform(3.0, 14.0), 2),
                    connect_time_ms=round(rng.uniform(12.0, 35.0), 2),
                    success=is_ok,
                    error_type=None if is_ok else "UnexpectedStatus",
                    error_message=None if is_ok else "Expected HTTP 200, got 503",
                    ssl_days_remaining=ssl_days,
                )
            )

    session.add_all(rollup_rows)
    session.add_all(raw_rows)

    incidents = [
        Incident(
            target_id=targets[0].id,
            started_at=now - timedelta(days=3, hours=4),
            resolved_at=now - timedelta(days=3, hours=3, minutes=42),
            status=IncidentStatus.RESOLVED.value,
            cause="Request timed out after 5.0s",
            failure_count=6,
            last_alert_sent_at=now - timedelta(days=3, hours=4),
        ),
        Incident(
            target_id=targets[1].id,
            started_at=now - timedelta(days=2, hours=1),
            resolved_at=now - timedelta(days=2, minutes=45),
            status=IncidentStatus.RESOLVED.value,
            cause="Expected HTTP 200, got 503",
            failure_count=8,
            last_alert_sent_at=now - timedelta(days=2, hours=1),
        ),
        Incident(
            target_id=targets[1].id,
            started_at=now - timedelta(minutes=60),
            resolved_at=None,
            status=IncidentStatus.OPEN.value,
            cause="Expected HTTP 200, got 503",
            failure_count=4,
            last_alert_sent_at=now - timedelta(minutes=60),
        ),
    ]
    session.add_all(incidents)
    await session.flush()

    channels = [
        AlertChannel(
            name="Engineering Slack",
            channel_type=AlertChannelType.SLACK.value,
            config={"webhook_url": "https://hooks.slack.com/services/T000/B000/DEMO"},
            enabled=True,
        ),
        AlertChannel(
            name="OnCall Webhook",
            channel_type=AlertChannelType.WEBHOOK.value,
            config={"url": "https://oncall.example.com/webhooks/pulsewatch"},
            enabled=True,
        ),
    ]
    session.add_all(channels)
    await session.flush()

    session.add(
        AlertEvent(
            incident_id=incidents[2].id,
            channel_id=channels[0].id,
            event_type=AlertEventType.DOWN.value,
            sent_at=now - timedelta(minutes=60),
            delivery_status=AlertDeliveryStatus.SENT.value,
            payload={"target_name": targets[1].name, "cause": incidents[2].cause},
        )
    )

    await session.commit()
    summary = {
        "targets": len(targets),
        "check_results": len(raw_rows),
        "hourly_rollups": len(rollup_rows),
        "incidents": len(incidents),
    }
    logger.info("Seeded PulseWatch database", extra=summary)
    return summary


async def _run() -> None:
    configure_logging("INFO")
    try:
        async with async_session_factory() as session:
            await seed_database(session)
    finally:
        await engine.dispose()


def main() -> None:
    """CLI entrypoint for ``python -m scripts.seed``."""
    asyncio.run(_run())


if __name__ == "__main__":
    main()
