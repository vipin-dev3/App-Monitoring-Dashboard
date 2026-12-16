"""Global monitoring summary schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.db.models import TargetState


class TargetSummaryItem(BaseModel):
    """Per-target snapshot for the Overview status grid."""

    id: int
    name: str
    url: str
    enabled: bool
    current_state: TargetState
    tags: list[str]
    uptime_24h: float
    avg_response_time_24h_ms: float
    last_checked_at: datetime | None
    last_status_code: int | None
    ssl_days_remaining: int | None
    open_incident_id: int | None


class GlobalSummaryResponse(BaseModel):
    """Platform-wide health banner, KPI metrics, and target status list."""

    overall_status: Literal["healthy", "degraded", "major_outage"]
    total_targets: int
    enabled_targets: int
    ok_targets: int
    degraded_targets: int
    down_targets: int
    paused_targets: int
    active_incidents: int
    overall_uptime_24h: float
    avg_response_time_24h_ms: float
    total_checks_24h: int
    failed_requests_24h: int
    targets: list[TargetSummaryItem]
