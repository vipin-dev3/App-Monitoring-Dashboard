"""SQLAlchemy 2.0 ORM models for PulseWatch."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utc_now

JSONType = JSON().with_variant(JSONB(), "postgresql")
BigIntPK = BigInteger().with_variant(Integer(), "sqlite")


class TargetState(StrEnum):
    """Live health state of a monitored target."""

    OK = "ok"
    DEGRADED = "degraded"
    DOWN = "down"


class IncidentStatus(StrEnum):
    """Lifecycle status of an incident."""

    OPEN = "open"
    RESOLVED = "resolved"


class AlertChannelType(StrEnum):
    """Supported alert notification channels."""

    EMAIL = "email"
    SLACK = "slack"
    WEBHOOK = "webhook"


class AlertEventType(StrEnum):
    """Alert trigger event types."""

    DOWN = "down"
    RECOVERED = "recovered"
    TEST = "test"


class AlertDeliveryStatus(StrEnum):
    """Delivery outcome of a dispatched alert."""

    SENT = "sent"
    FAILED = "failed"


class Target(Base):
    """Monitored HTTP/HTTPS endpoint configuration and current health state."""

    __tablename__ = "targets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False, default="GET")
    headers: Mapped[dict[str, str]] = mapped_column(JSONType, nullable=False, default=dict)
    expected_status: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    keyword: Mapped[str | None] = mapped_column(String(500), nullable=True)
    interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    timeout_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    tags: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    consecutive_failure_threshold: Mapped[int | None] = mapped_column(Integer, nullable=True)

    current_state: Mapped[str] = mapped_column(
        String(20), nullable=False, default=TargetState.OK.value
    )
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    check_results: Mapped[list["CheckResult"]] = relationship(
        back_populates="target", cascade="all, delete-orphan", passive_deletes=True
    )
    hourly_rollups: Mapped[list["HourlyRollup"]] = relationship(
        back_populates="target", cascade="all, delete-orphan", passive_deletes=True
    )
    incidents: Mapped[list["Incident"]] = relationship(
        back_populates="target", cascade="all, delete-orphan", passive_deletes=True
    )


class CheckResult(Base):
    """Individual probe execution result for a target."""

    __tablename__ = "check_results"
    __table_args__ = (
        Index("ix_check_results_target_timestamp", "target_id", "timestamp"),
        Index("ix_check_results_timestamp", "timestamp"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    target_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("targets.id", ondelete="CASCADE"), nullable=False
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_time_ms: Mapped[float] = mapped_column(Float, nullable=False)
    dns_time_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    connect_time_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    error_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    ssl_days_remaining: Mapped[int | None] = mapped_column(Integer, nullable=True)

    target: Mapped[Target] = relationship(back_populates="check_results")


class HourlyRollup(Base):
    """Pre-aggregated hourly metrics for fast long-range dashboard queries."""

    __tablename__ = "hourly_rollups"
    __table_args__ = (
        UniqueConstraint("target_id", "bucket_hour", name="uq_hourly_rollups_target_bucket"),
        Index("ix_hourly_rollups_target_bucket", "target_id", "bucket_hour"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    target_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("targets.id", ondelete="CASCADE"), nullable=False
    )
    bucket_hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    total_checks: Mapped[int] = mapped_column(Integer, nullable=False)
    success_count: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    avg_response_time_ms: Mapped[float] = mapped_column(Float, nullable=False)
    p50_response_time_ms: Mapped[float] = mapped_column(Float, nullable=False)
    p95_response_time_ms: Mapped[float] = mapped_column(Float, nullable=False)
    p99_response_time_ms: Mapped[float] = mapped_column(Float, nullable=False)
    min_response_time_ms: Mapped[float] = mapped_column(Float, nullable=False)
    max_response_time_ms: Mapped[float] = mapped_column(Float, nullable=False)
    status_code_counts: Mapped[dict[str, int]] = mapped_column(
        JSONType, nullable=False, default=dict
    )

    target: Mapped[Target] = relationship(back_populates="hourly_rollups")


class Incident(Base):
    """Detected outage incident spanning from failure threshold breach to recovery."""

    __tablename__ = "incidents"
    __table_args__ = (Index("ix_incidents_target_status", "target_id", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("targets.id", ondelete="CASCADE"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=IncidentStatus.OPEN.value, index=True
    )
    cause: Mapped[str] = mapped_column(Text, nullable=False)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_alert_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    target: Mapped[Target] = relationship(back_populates="incidents")
    alert_events: Mapped[list["AlertEvent"]] = relationship(back_populates="incident")


class AlertChannel(Base):
    """Configured alert destination (SMTP email, Slack webhook, or generic webhook)."""

    __tablename__ = "alert_channels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    channel_type: Mapped[str] = mapped_column(String(20), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    alert_events: Mapped[list["AlertEvent"]] = relationship(
        back_populates="channel", cascade="all, delete-orphan", passive_deletes=True
    )


class AlertEvent(Base):
    """Audit log of alert notifications sent or attempted."""

    __tablename__ = "alert_events"
    __table_args__ = (Index("ix_alert_events_channel_sent", "channel_id", "sent_at"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    incident_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True
    )
    channel_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("alert_channels.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    delivery_status: Mapped[str] = mapped_column(String(20), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)

    incident: Mapped[Incident | None] = relationship(back_populates="alert_events")
    channel: Mapped[AlertChannel] = relationship(back_populates="alert_events")
