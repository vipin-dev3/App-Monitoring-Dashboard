"""Application configuration loaded from environment variables via pydantic-settings."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for PulseWatch API, scheduler, alerting, and dashboard."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "PulseWatch"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_key: str = Field(default="change-me-in-production", min_length=1)

    # Database
    database_url: str = "postgresql+asyncpg://pulsewatch:pulsewatch@localhost:5432/pulsewatch"
    test_database_url: str = "sqlite+aiosqlite:///./test_pulsewatch.db"
    db_pool_size: int = Field(default=10, ge=1)
    db_max_overflow: int = Field(default=20, ge=0)
    db_echo: bool = False

    # Scheduler & Checker
    check_concurrency: int = Field(default=50, ge=1, le=500)
    check_default_retries: int = Field(default=2, ge=0, le=10)
    check_retry_backoff_seconds: float = Field(default=0.5, ge=0.0, le=30.0)
    scheduler_sync_interval_seconds: int = Field(default=15, ge=1, le=300)
    scheduler_jitter_seconds: int = Field(default=3, ge=0, le=60)
    retention_raw_days: int = Field(default=30, ge=1, le=3650)
    retention_rollup_interval_minutes: int = Field(default=60, ge=5, le=1440)

    # Incident & Alerting
    incident_failure_threshold: int = Field(default=3, ge=1, le=20)
    alert_cooldown_seconds: int = Field(default=300, ge=0, le=86400)
    alert_http_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)

    # SMTP defaults
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = "alerts@pulsewatch.local"
    smtp_use_tls: bool = True

    # Dashboard
    api_base_url: str = "http://localhost:8000"
    dashboard_refresh_seconds: int = Field(default=30, ge=5, le=3600)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings singleton."""
    return Settings()
