"""Cooldown-aware alert dispatching and event persistence."""

from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerting.channels import deliver_to_channel
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.metrics import ALERTS_SENT_TOTAL
from app.db.models import (
    AlertChannel,
    AlertDeliveryStatus,
    AlertEvent,
    AlertEventType,
    Incident,
    Target,
)
from app.services.incident_service import StateTransitionOutcome

logger = get_logger(__name__)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class AlertDispatcher:
    """Dispatches incident and recovery alerts with cooldown enforcement."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def is_in_cooldown(self, incident: Incident, *, now: datetime | None = None) -> bool:
        """Return True if a repeat DOWN alert is within the configured cooldown window."""
        if incident.last_alert_sent_at is None or self._settings.alert_cooldown_seconds <= 0:
            return False
        reference = _ensure_utc(now or datetime.now(UTC))
        last_sent = _ensure_utc(incident.last_alert_sent_at)
        elapsed = (reference - last_sent).total_seconds()
        return elapsed < self._settings.alert_cooldown_seconds

    async def dispatch_for_transition(
        self,
        session: AsyncSession,
        target: Target,
        outcome: StateTransitionOutcome,
        *,
        http_client: httpx.AsyncClient | None = None,
        now: datetime | None = None,
    ) -> list[AlertEvent]:
        """Send DOWN or RECOVERED notifications for a state transition."""
        if outcome.incident is None:
            return []

        current_time = _ensure_utc(now or datetime.now(UTC))
        incident = outcome.incident

        if outcome.should_alert_down:
            if self.is_in_cooldown(incident, now=current_time):
                logger.debug(
                    "Alert suppressed by cooldown",
                    extra={"target_id": target.id, "incident_id": incident.id},
                )
                return []
            event_type = AlertEventType.DOWN
            payload = self._build_payload(
                event_type=event_type,
                target=target,
                incident=incident,
                timestamp=current_time,
            )
            events = await self._broadcast(
                session,
                incident=incident,
                event_type=event_type,
                payload=payload,
                sent_at=current_time,
                http_client=http_client,
            )
            if events:
                incident.last_alert_sent_at = current_time
            return events

        if outcome.should_alert_recovered:
            event_type = AlertEventType.RECOVERED
            payload = self._build_payload(
                event_type=event_type,
                target=target,
                incident=incident,
                timestamp=current_time,
            )
            return await self._broadcast(
                session,
                incident=incident,
                event_type=event_type,
                payload=payload,
                sent_at=current_time,
                http_client=http_client,
            )

        return []

    async def _broadcast(
        self,
        session: AsyncSession,
        *,
        incident: Incident,
        event_type: AlertEventType,
        payload: dict[str, Any],
        sent_at: datetime,
        http_client: httpx.AsyncClient | None,
    ) -> list[AlertEvent]:
        channels = list(
            (await session.execute(select(AlertChannel).where(AlertChannel.enabled.is_(True))))
            .scalars()
            .all()
        )
        events: list[AlertEvent] = []
        for channel in channels:
            delivery_status = AlertDeliveryStatus.SENT
            error_msg: str | None = None
            try:
                await deliver_to_channel(
                    channel_type=channel.channel_type,
                    config=dict(channel.config),
                    payload=payload,
                    settings=self._settings,
                    http_client=http_client,
                )
            except Exception as exc:
                delivery_status = AlertDeliveryStatus.FAILED
                error_msg = str(exc)
                logger.error(
                    "Failed to deliver alert",
                    extra={
                        "channel_id": channel.id,
                        "channel_type": channel.channel_type,
                        "incident_id": incident.id,
                        "error": error_msg,
                    },
                )

            event = AlertEvent(
                incident_id=incident.id,
                channel_id=channel.id,
                event_type=event_type.value,
                sent_at=sent_at,
                delivery_status=delivery_status.value,
                error_message=error_msg,
                payload=payload,
            )
            session.add(event)
            events.append(event)
            ALERTS_SENT_TOTAL.labels(
                channel_type=channel.channel_type,
                event_type=event_type.value,
                delivery_status=delivery_status.value,
            ).inc()

        await session.flush()
        return events

    @staticmethod
    def _build_payload(
        *,
        event_type: AlertEventType,
        target: Target,
        incident: Incident,
        timestamp: datetime,
    ) -> dict[str, Any]:
        if event_type == AlertEventType.DOWN:
            title = f"[DOWN] {target.name} is unreachable"
            message = (
                f"Target '{target.name}' ({target.url}) failed {incident.failure_count} "
                f"consecutive checks. Cause: {incident.cause}"
            )
        else:
            started = _ensure_utc(incident.started_at)
            resolved = _ensure_utc(incident.resolved_at or timestamp)
            duration_s = max(0, int((resolved - started).total_seconds()))
            title = f"[RECOVERED] {target.name} is back UP"
            message = (
                f"Target '{target.name}' ({target.url}) has recovered after "
                f"{duration_s}s ({incident.failure_count} failed checks)."
            )

        return {
            "event_type": event_type.value,
            "target_id": target.id,
            "target_name": target.name,
            "target_url": target.url,
            "incident_id": incident.id,
            "failure_count": incident.failure_count,
            "cause": incident.cause,
            "title": title,
            "message": message,
            "timestamp": timestamp.isoformat(),
        }
