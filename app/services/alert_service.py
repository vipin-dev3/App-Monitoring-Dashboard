"""Business logic for alert channels, alert events, and test alert delivery."""

from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerting.channels import deliver_to_channel
from app.core.exceptions import ConflictError, NotFoundError, ValidationDomainError
from app.core.metrics import ALERTS_SENT_TOTAL
from app.db.models import (
    AlertChannel,
    AlertChannelType,
    AlertDeliveryStatus,
    AlertEvent,
    AlertEventType,
)
from app.schemas.alert import (
    AlertChannelCreate,
    AlertChannelUpdate,
    TestAlertResponse,
    _validate_channel_config,
)


class AlertService:
    """CRUD for alert channels, alert event history, and test alert dispatch."""

    async def list_channels(
        self,
        session: AsyncSession,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AlertChannel], int]:
        """Return paginated alert channels."""
        total = int(
            (await session.execute(select(func.count()).select_from(AlertChannel))).scalar_one()
        )
        rows = list(
            (
                await session.execute(
                    select(AlertChannel).order_by(AlertChannel.id.asc()).limit(limit).offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

    async def get_channel(self, session: AsyncSession, channel_id: int) -> AlertChannel:
        """Fetch an alert channel by ID or raise NotFoundError."""
        channel = (
            await session.execute(select(AlertChannel).where(AlertChannel.id == channel_id))
        ).scalar_one_or_none()
        if channel is None:
            raise NotFoundError(f"Alert channel {channel_id} was not found")
        return channel

    async def create_channel(
        self, session: AsyncSession, payload: AlertChannelCreate
    ) -> AlertChannel:
        """Create a new alert channel after enforcing unique name."""
        dup = (
            await session.execute(
                select(func.count())
                .select_from(AlertChannel)
                .where(AlertChannel.name == payload.name)
            )
        ).scalar_one()
        if dup > 0:
            raise ConflictError(f"Alert channel '{payload.name}' already exists")

        channel = AlertChannel(
            name=payload.name,
            channel_type=payload.channel_type.value,
            config=payload.config,
            enabled=payload.enabled,
        )
        session.add(channel)
        await session.commit()
        await session.refresh(channel)
        return channel

    async def update_channel(
        self, session: AsyncSession, channel_id: int, payload: AlertChannelUpdate
    ) -> AlertChannel:
        """Partially update an alert channel."""
        channel = await self.get_channel(session, channel_id)
        updates = payload.model_dump(exclude_unset=True)

        if "name" in updates and updates["name"] != channel.name:
            dup = (
                await session.execute(
                    select(func.count())
                    .select_from(AlertChannel)
                    .where(AlertChannel.name == updates["name"], AlertChannel.id != channel_id)
                )
            ).scalar_one()
            if dup > 0:
                raise ConflictError(f"Alert channel '{updates['name']}' already exists")

        if "config" in updates:
            try:
                _validate_channel_config(AlertChannelType(channel.channel_type), updates["config"])
            except ValueError as exc:
                raise ValidationDomainError(str(exc)) from exc

        for field_name, value in updates.items():
            setattr(channel, field_name, value)

        await session.commit()
        await session.refresh(channel)
        return channel

    async def delete_channel(self, session: AsyncSession, channel_id: int) -> None:
        """Delete an alert channel."""
        channel = await self.get_channel(session, channel_id)
        await session.delete(channel)
        await session.commit()

    async def list_events(
        self,
        session: AsyncSession,
        *,
        channel_id: int | None = None,
        incident_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AlertEvent], int]:
        """Return paginated alert delivery events ordered newest-first."""
        base = select(AlertEvent)
        count_stmt = select(func.count()).select_from(AlertEvent)

        if channel_id is not None:
            base = base.where(AlertEvent.channel_id == channel_id)
            count_stmt = count_stmt.where(AlertEvent.channel_id == channel_id)
        if incident_id is not None:
            base = base.where(AlertEvent.incident_id == incident_id)
            count_stmt = count_stmt.where(AlertEvent.incident_id == incident_id)

        total = int((await session.execute(count_stmt)).scalar_one())
        rows = list(
            (
                await session.execute(
                    base.order_by(AlertEvent.sent_at.desc(), AlertEvent.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

    async def send_test_alert(
        self,
        session: AsyncSession,
        channel_id: int,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> TestAlertResponse:
        """Send a test notification to the specified channel and persist the event."""
        channel = await self.get_channel(session, channel_id)
        payload: dict[str, Any] = {
            "event_type": AlertEventType.TEST.value,
            "channel_name": channel.name,
            "title": f"[PulseWatch] Test alert for '{channel.name}'",
            "message": "This is a test notification from PulseWatch monitoring platform.",
            "timestamp": datetime.now(UTC).isoformat(),
        }

        delivery_status = AlertDeliveryStatus.SENT
        error_msg: str | None = None
        try:
            await deliver_to_channel(
                channel_type=channel.channel_type,
                config=dict(channel.config),
                payload=payload,
                http_client=http_client,
            )
        except Exception as exc:
            delivery_status = AlertDeliveryStatus.FAILED
            error_msg = str(exc)

        event = AlertEvent(
            incident_id=None,
            channel_id=channel.id,
            event_type=AlertEventType.TEST.value,
            sent_at=datetime.now(UTC),
            delivery_status=delivery_status.value,
            error_message=error_msg,
            payload=payload,
        )
        session.add(event)
        await session.commit()
        await session.refresh(event)

        ALERTS_SENT_TOTAL.labels(
            channel_type=channel.channel_type,
            event_type=AlertEventType.TEST.value,
            delivery_status=delivery_status.value,
        ).inc()

        return TestAlertResponse(
            channel_id=channel.id,
            delivery_status=delivery_status,
            error_message=error_msg,
            event_id=event.id,
        )
