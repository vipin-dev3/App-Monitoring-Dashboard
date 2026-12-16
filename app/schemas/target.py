"""Target CRUD and state schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models import TargetState

HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]


def _validate_http_url(value: str) -> str:
    stripped = value.strip()
    if not stripped.startswith(("http://", "https://")):
        raise ValueError("URL must start with http:// or https://")
    return stripped


class TargetCreate(BaseModel):
    """Payload to register a new monitored target."""

    name: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=8, max_length=2048)
    method: HttpMethod = "GET"
    headers: dict[str, str] = Field(default_factory=dict)
    expected_status: int = Field(default=200, ge=100, le=599)
    keyword: str | None = Field(default=None, max_length=500)
    interval_seconds: int = Field(default=60, ge=5, le=86400)
    timeout_seconds: float = Field(default=10.0, gt=0.1, le=120.0)
    enabled: bool = True
    tags: list[str] = Field(default_factory=list, max_length=20)
    consecutive_failure_threshold: int | None = Field(default=None, ge=1, le=20)

    _check_url = field_validator("url")(_validate_http_url)

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Payments API Health",
                "url": "https://api.example.com/health",
                "method": "GET",
                "headers": {"Accept": "application/json"},
                "expected_status": 200,
                "keyword": "ok",
                "interval_seconds": 30,
                "timeout_seconds": 5.0,
                "enabled": True,
                "tags": ["production", "payments"],
                "consecutive_failure_threshold": 3,
            }
        }
    )


class TargetUpdate(BaseModel):
    """Partial update payload for an existing target."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    url: str | None = Field(default=None, min_length=8, max_length=2048)
    method: HttpMethod | None = None
    headers: dict[str, str] | None = None
    expected_status: int | None = Field(default=None, ge=100, le=599)
    keyword: str | None = Field(default=None, max_length=500)
    interval_seconds: int | None = Field(default=None, ge=5, le=86400)
    timeout_seconds: float | None = Field(default=None, gt=0.1, le=120.0)
    enabled: bool | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    consecutive_failure_threshold: int | None = Field(default=None, ge=1, le=20)

    @field_validator("url")
    @classmethod
    def validate_optional_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_http_url(value)


class TargetResponse(BaseModel):
    """Serialized monitored target returned by the API."""

    id: int
    name: str
    url: str
    method: str
    headers: dict[str, str]
    expected_status: int
    keyword: str | None
    interval_seconds: int
    timeout_seconds: float
    enabled: bool
    tags: list[str]
    consecutive_failure_threshold: int | None
    current_state: TargetState
    consecutive_failures: int
    last_checked_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
