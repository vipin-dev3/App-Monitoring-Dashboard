"""Global monitoring summary aggregation service."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CheckResult, Incident, IncidentStatus, Target, TargetState
from app.schemas.summary import GlobalSummaryResponse, TargetSummaryItem


class SummaryService:
    """Builds global KPI overview and per-target live status cards."""

    async def get_global_summary(self, session: AsyncSession) -> GlobalSummaryResponse:
        """Compute platform-wide 24h KPIs and per-target health summaries."""
        targets = list(
            (await session.execute(select(Target).order_by(Target.id.asc()))).scalars().all()
        )
        since = datetime.now(UTC) - timedelta(hours=24)

        recent_results = list(
            (
                await session.execute(
                    select(CheckResult)
                    .where(CheckResult.timestamp >= since)
                    .order_by(CheckResult.timestamp.asc())
                )
            )
            .scalars()
            .all()
        )
        open_incidents = list(
            (
                await session.execute(
                    select(Incident).where(Incident.status == IncidentStatus.OPEN.value)
                )
            )
            .scalars()
            .all()
        )
        open_incident_by_target = {inc.target_id: inc.id for inc in open_incidents}

        results_by_target: dict[int, list[CheckResult]] = defaultdict(list)
        for row in recent_results:
            results_by_target[row.target_id].append(row)

        items: list[TargetSummaryItem] = []
        ok_count = 0
        degraded_count = 0
        down_count = 0
        paused_count = 0

        for target in targets:
            state = TargetState(target.current_state)
            if not target.enabled:
                paused_count += 1
            elif state == TargetState.OK:
                ok_count += 1
            elif state == TargetState.DEGRADED:
                degraded_count += 1
            elif state == TargetState.DOWN:
                down_count += 1

            t_rows = results_by_target.get(target.id, [])
            t_total = len(t_rows)
            t_ok = sum(1 for r in t_rows if r.success)
            uptime_24h = round((t_ok / t_total) * 100.0, 2) if t_total else 100.0
            avg_rt = round(sum(r.response_time_ms for r in t_rows) / t_total, 2) if t_total else 0.0
            latest = t_rows[-1] if t_rows else None
            latest_ssl = next(
                (
                    r.ssl_days_remaining
                    for r in reversed(t_rows)
                    if r.ssl_days_remaining is not None
                ),
                None,
            )

            items.append(
                TargetSummaryItem(
                    id=target.id,
                    name=target.name,
                    url=target.url,
                    enabled=target.enabled,
                    current_state=state,
                    tags=list(target.tags),
                    uptime_24h=uptime_24h,
                    avg_response_time_24h_ms=avg_rt,
                    last_checked_at=target.last_checked_at,
                    last_status_code=latest.status_code if latest else None,
                    ssl_days_remaining=latest_ssl,
                    open_incident_id=open_incident_by_target.get(target.id),
                )
            )

        total_checks = len(recent_results)
        total_ok = sum(1 for r in recent_results if r.success)
        failed_checks = total_checks - total_ok
        overall_uptime = round((total_ok / total_checks) * 100.0, 2) if total_checks else 100.0
        overall_avg_rt = (
            round(sum(r.response_time_ms for r in recent_results) / total_checks, 2)
            if total_checks
            else 0.0
        )

        overall_status: Literal["healthy", "degraded", "major_outage"] = "healthy"
        enabled_targets = len(targets) - paused_count
        if down_count > 0:
            if enabled_targets > 0 and down_count >= max(1, (enabled_targets + 1) // 2):
                overall_status = "major_outage"
            else:
                overall_status = "degraded"
        elif degraded_count > 0:
            overall_status = "degraded"

        return GlobalSummaryResponse(
            overall_status=overall_status,
            total_targets=len(targets),
            enabled_targets=enabled_targets,
            ok_targets=ok_count,
            degraded_targets=degraded_count,
            down_targets=down_count,
            paused_targets=paused_count,
            active_incidents=len(open_incidents),
            overall_uptime_24h=overall_uptime,
            avg_response_time_24h_ms=overall_avg_rt,
            total_checks_24h=total_checks,
            failed_requests_24h=failed_checks,
            targets=items,
        )
