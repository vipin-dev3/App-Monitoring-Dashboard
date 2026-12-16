"""Incident state machine, alert-trigger transitions, and incident query helpers."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.checker.client import CheckOutput
from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.core.metrics import ACTIVE_INCIDENTS_GAUGE, MONITORED_TARGETS_GAUGE
from app.db.models import Incident, IncidentStatus, Target, TargetState
from app.schemas.incident import IncidentResponse

logger = get_logger(__name__)

TransitionKind = Literal["unchanged", "degraded", "down", "still_down", "recovered"]


@dataclass(slots=True, frozen=True)
class StateTransitionOutcome:
    """Result of applying a health check to a target's incident state machine."""

    previous_state: TargetState
    new_state: TargetState
    transition: TransitionKind
    incident: Incident | None
    should_alert_down: bool
    should_alert_recovered: bool


def build_incident_response(incident: Incident, target_name: str) -> IncidentResponse:
    """Convert an Incident ORM model into an IncidentResponse with computed duration."""
    started = (
        incident.started_at.replace(tzinfo=UTC)
        if incident.started_at.tzinfo is None
        else incident.started_at
    )
    end_ref = (
        incident.resolved_at.replace(tzinfo=UTC)
        if incident.resolved_at is not None and incident.resolved_at.tzinfo is None
        else (incident.resolved_at or datetime.now(UTC))
    )
    duration = max(0.0, round((end_ref - started).total_seconds(), 2))
    return IncidentResponse(
        id=incident.id,
        target_id=incident.target_id,
        target_name=target_name,
        started_at=incident.started_at,
        resolved_at=incident.resolved_at,
        status=IncidentStatus(incident.status),
        cause=incident.cause,
        failure_count=incident.failure_count,
        duration_seconds=duration,
        last_alert_sent_at=incident.last_alert_sent_at,
    )


class IncidentQueryService:
    """Read and filter incidents with target context."""

    async def list_incidents(
        self,
        session: AsyncSession,
        *,
        status: IncidentStatus | None = None,
        target_id: int | None = None,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[IncidentResponse], int]:
        """Return filtered, paginated incidents sorted newest-first."""
        base = select(Incident, Target.name).join(Target, Incident.target_id == Target.id)
        count_stmt = select(func.count()).select_from(Incident)

        if status is not None:
            base = base.where(Incident.status == status.value)
            count_stmt = count_stmt.where(Incident.status == status.value)
        if target_id is not None:
            base = base.where(Incident.target_id == target_id)
            count_stmt = count_stmt.where(Incident.target_id == target_id)
        if start_date is not None:
            base = base.where(Incident.started_at >= start_date)
            count_stmt = count_stmt.where(Incident.started_at >= start_date)
        if end_date is not None:
            base = base.where(Incident.started_at <= end_date)
            count_stmt = count_stmt.where(Incident.started_at <= end_date)

        total = int((await session.execute(count_stmt)).scalar_one())
        rows = (
            await session.execute(
                base.order_by(Incident.started_at.desc(), Incident.id.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()

        items = [build_incident_response(inc, t_name) for inc, t_name in rows]
        return items, total

    async def get_incident(self, session: AsyncSession, incident_id: int) -> IncidentResponse:
        """Fetch a single incident by ID or raise NotFoundError."""
        row = (
            await session.execute(
                select(Incident, Target.name)
                .join(Target, Incident.target_id == Target.id)
                .where(Incident.id == incident_id)
            )
        ).one_or_none()
        if row is None:
            raise NotFoundError(f"Incident {incident_id} was not found")
        inc, target_name = row
        return build_incident_response(inc, target_name)


class IncidentStateMachine:
    """Manages target health transitions (OK -> DEGRADED -> DOWN -> RECOVERED)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    async def process_check_result(
        self,
        session: AsyncSession,
        target: Target,
        output: CheckOutput,
    ) -> StateTransitionOutcome:
        """Apply ``output`` to ``target`` and open/update/resolve incidents accordingly."""
        previous_state = TargetState(target.current_state)
        threshold = (
            target.consecutive_failure_threshold or self._settings.incident_failure_threshold
        )

        open_incident = (
            await session.execute(
                select(Incident)
                .where(
                    Incident.target_id == target.id,
                    Incident.status == IncidentStatus.OPEN.value,
                )
                .order_by(Incident.started_at.desc())
            )
        ).scalar_one_or_none()

        if output.success:
            outcome = await self._handle_success(target, output, previous_state, open_incident)
        else:
            outcome = await self._handle_failure(
                session, target, output, previous_state, threshold, open_incident
            )

        await self._refresh_gauges(session)
        return outcome

    async def _handle_success(
        self,
        target: Target,
        output: CheckOutput,
        previous_state: TargetState,
        open_incident: Incident | None,
    ) -> StateTransitionOutcome:
        target.consecutive_failures = 0
        target.current_state = TargetState.OK.value

        if open_incident is not None:
            open_incident.status = IncidentStatus.RESOLVED.value
            open_incident.resolved_at = output.timestamp
            logger.info(
                "Incident resolved after target recovery",
                extra={"target_id": target.id, "incident_id": open_incident.id},
            )
            return StateTransitionOutcome(
                previous_state=previous_state,
                new_state=TargetState.OK,
                transition="recovered",
                incident=open_incident,
                should_alert_down=False,
                should_alert_recovered=True,
            )

        return StateTransitionOutcome(
            previous_state=previous_state,
            new_state=TargetState.OK,
            transition="unchanged" if previous_state == TargetState.OK else "recovered",
            incident=None,
            should_alert_down=False,
            should_alert_recovered=False,
        )

    async def _handle_failure(
        self,
        session: AsyncSession,
        target: Target,
        output: CheckOutput,
        previous_state: TargetState,
        threshold: int,
        open_incident: Incident | None,
    ) -> StateTransitionOutcome:
        target.consecutive_failures += 1
        cause = output.error_message or output.error_type or "Target health check failed"

        if target.consecutive_failures < threshold:
            target.current_state = TargetState.DEGRADED.value
            return StateTransitionOutcome(
                previous_state=previous_state,
                new_state=TargetState.DEGRADED,
                transition="degraded",
                incident=open_incident,
                should_alert_down=False,
                should_alert_recovered=False,
            )

        target.current_state = TargetState.DOWN.value
        if open_incident is None:
            incident = Incident(
                target_id=target.id,
                started_at=output.timestamp,
                status=IncidentStatus.OPEN.value,
                cause=cause,
                failure_count=target.consecutive_failures,
            )
            session.add(incident)
            await session.flush()
            logger.warning(
                "Incident opened for target",
                extra={
                    "target_id": target.id,
                    "incident_id": incident.id,
                    "failure_count": incident.failure_count,
                    "cause": cause,
                },
            )
            return StateTransitionOutcome(
                previous_state=previous_state,
                new_state=TargetState.DOWN,
                transition="down",
                incident=incident,
                should_alert_down=True,
                should_alert_recovered=False,
            )

        open_incident.failure_count += 1
        open_incident.cause = cause
        return StateTransitionOutcome(
            previous_state=previous_state,
            new_state=TargetState.DOWN,
            transition="still_down",
            incident=open_incident,
            should_alert_down=True,
            should_alert_recovered=False,
        )

    @staticmethod
    async def _refresh_gauges(session: AsyncSession) -> None:
        open_count = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(Incident)
                    .where(Incident.status == IncidentStatus.OPEN.value)
                )
            ).scalar_one()
        )
        ACTIVE_INCIDENTS_GAUGE.set(open_count)

        state_rows = (
            await session.execute(
                select(Target.current_state, func.count()).group_by(Target.current_state)
            )
        ).all()
        counts = {state.value: 0 for state in TargetState}
        for state_name, cnt in state_rows:
            counts[str(state_name)] = int(cnt)
        for state_name, cnt in counts.items():
            MONITORED_TARGETS_GAUGE.labels(state=state_name).set(cnt)
