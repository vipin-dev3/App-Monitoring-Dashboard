"""Check result and aggregated target metrics schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import TimeWindow


class CheckResultResponse(BaseModel):
    """Individual target check result record."""

    id: int
    target_id: int
    timestamp: datetime
    status_code: int | None
    response_time_ms: float
    dns_time_ms: float | None
    connect_time_ms: float | None
    success: bool
    error_type: str | None
    error_message: str | None
    ssl_days_remaining: int | None

    model_config = ConfigDict(from_attributes=True)


class LatencyStats(BaseModel):
    """Response time summary statistics in milliseconds."""

    avg_ms: float = 0.0
    p50_ms: float = 0.0
    p95_ms: float = 0.0
    p99_ms: float = 0.0
    min_ms: float = 0.0
    max_ms: float = 0.0


class MetricsPoint(BaseModel):
    """Time-bucketed chart data point for response time and uptime trends."""

    bucket: datetime
    total_checks: int
    successful_checks: int
    failed_checks: int
    uptime_percentage: float
    avg_response_time_ms: float
    p95_response_time_ms: float


class TargetMetricsResponse(BaseModel):
    """Aggregated SLA, latency, status distribution, and trend series for a target."""

    target_id: int
    target_name: str
    window: TimeWindow
    uptime_percentage: float = Field(ge=0.0, le=100.0)
    error_rate_percentage: float = Field(ge=0.0, le=100.0)
    total_checks: int = Field(ge=0)
    successful_checks: int = Field(ge=0)
    failed_checks: int = Field(ge=0)
    latency: LatencyStats
    status_code_distribution: dict[str, int]
    latest_ssl_days_remaining: int | None
    series: list[MetricsPoint]

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "target_id": 1,
                "target_name": "Payments API Health",
                "window": "24h",
                "uptime_percentage": 99.86,
                "error_rate_percentage": 0.14,
                "total_checks": 1440,
                "successful_checks": 1438,
                "failed_checks": 2,
                "latency": {
                    "avg_ms": 118.4,
                    "p50_ms": 102.0,
                    "p95_ms": 210.5,
                    "p99_ms": 340.0,
                    "min_ms": 48.2,
                    "max_ms": 512.1,
                },
                "status_code_distribution": {"200": 1438, "503": 2},
                "latest_ssl_days_remaining": 62,
                "series": [],
            }
        }
    )
