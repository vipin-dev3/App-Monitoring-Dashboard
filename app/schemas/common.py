"""Shared pagination, time-window, health, and error schemas."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TimeWindow(StrEnum):
    """Supported metric aggregation windows."""

    H24 = "24h"
    D7 = "7d"
    D30 = "30d"


class PaginatedResponse[T](BaseModel):
    """Generic paginated list response."""

    items: list[T]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class ErrorDetail(BaseModel):
    """Structured error body returned on all API errors."""

    code: str
    message: str
    details: Any = None
    request_id: str | None = None


class ErrorResponse(BaseModel):
    """Standardized error envelope."""

    error: ErrorDetail

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "error": {
                    "code": "not_found",
                    "message": "Target 42 was not found",
                    "request_id": "req-1234",
                }
            }
        }
    )


class HealthResponse(BaseModel):
    """Liveness probe response."""

    status: str = "ok"
    version: str


class ReadyResponse(BaseModel):
    """Readiness probe response including database connectivity."""

    status: str = "ready"
    database: str = "connected"
