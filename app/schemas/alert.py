"""Alert channel and alert event schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.models import AlertChannelType, AlertDeliveryStatus, AlertEventType


def _validate_channel_config(channel_type: AlertChannelType, config: dict[str, Any]) -> None:
    if channel_type == AlertChannelType.EMAIL:
        recipients = config.get("recipients")
        if (
            not isinstance(recipients, list)
            or not recipients
            or not all(isinstance(r, str) and "@" in r for r in recipients)
        ):
            raise ValueError("Email channel config requires non-empty 'recipients' email list")
    elif channel_type == AlertChannelType.SLACK:
        webhook_url = config.get("webhook_url")
        if not isinstance(webhook_url, str) or not webhook_url.startswith(("http://", "https://")):
            raise ValueError("Slack channel config requires a valid 'webhook_url'")
    elif channel_type == AlertChannelType.WEBHOOK:
        url = config.get("url")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            raise ValueError("Webhook channel config requires a valid 'url'")


class AlertChannelCreate(BaseModel):
    """Payload to create a notification channel."""

    name: str = Field(min_length=1, max_length=120)
    channel_type: AlertChannelType
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True

    @model_validator(mode="after")
    def validate_config(self) -> "AlertChannelCreate":
        _validate_channel_config(self.channel_type, self.config)
        return self

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Engineering Slack",
                "channel_type": "slack",
                "config": {"webhook_url": "https://hooks.slack.com/services/T000/B000/XXXX"},
                "enabled": True,
            }
        }
    )


class AlertChannelUpdate(BaseModel):
    """Partial update payload for an alert channel."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    config: dict[str, Any] | None = None
    enabled: bool | None = None


class AlertChannelResponse(BaseModel):
    """Serialized alert channel."""

    id: int
    name: str
    channel_type: AlertChannelType
    config: dict[str, Any]
    enabled: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AlertEventResponse(BaseModel):
    """Serialized alert delivery audit event."""

    id: int
    incident_id: int | None
    channel_id: int
    event_type: AlertEventType
    sent_at: datetime
    delivery_status: AlertDeliveryStatus
    error_message: str | None
    payload: dict[str, Any]

    model_config = ConfigDict(from_attributes=True)


class TestAlertResponse(BaseModel):
    """Outcome of sending a test notification to a channel."""

    channel_id: int
    delivery_status: AlertDeliveryStatus
    error_message: str | None = None
    event_id: int
