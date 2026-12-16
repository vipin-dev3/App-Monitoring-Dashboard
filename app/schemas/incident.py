"""Incident API response schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.db.models import IncidentStatus


class IncidentResponse(BaseModel):
    """Incident details including computed duration."""

    id: int
    target_id: int
    target_name: str
    started_at: datetime
    resolved_at: datetime | None
    status: IncidentStatus
    cause: str
    failure_count: int
    duration_seconds: float
    last_alert_sent_at: datetime | None

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": 10,
                "target_id": 1,
                "target_name": "Payments API Health",
                "started_at": "2026-12-16T10:15:00Z",
                "resolved_at": "2026-12-16T10:21:00Z",
                "status": "resolved",
                "cause": "Expected HTTP 200, got 503",
                "failure_count": 5,
                "duration_seconds": 360.0,
                "last_alert_sent_at": "2026-12-16T10:15:02Z",
            }
        }
    )
