"""Shared pytest fixtures for unit and integration tests."""

from collections.abc import AsyncGenerator

import httpx
import pytest
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.models import (  # noqa: F401
    AlertChannel,
    AlertEvent,
    CheckResult,
    HourlyRollup,
    Incident,
    Target,
)
from app.db.session import get_db_session
from app.main import create_app
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated test settings."""
    return Settings(
        app_env="test",
        api_key="test-secret-key",
        database_url="sqlite+aiosqlite:///:memory:",
        test_database_url="sqlite+aiosqlite:///:memory:",
        incident_failure_threshold=3,
        alert_cooldown_seconds=300,
    )


@pytest.fixture(autouse=True)
def _override_settings_cache(monkeypatch: pytest.MonkeyPatch, test_settings: Settings) -> None:
    """Ensure get_settings returns deterministic test configuration."""
    get_settings.cache_clear()
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("API_KEY", test_settings.api_key)
    monkeypatch.setenv("DATABASE_URL", test_settings.database_url)


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide a clean in-memory async SQLAlchemy session per test."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session

    await engine.dispose()


@pytest.fixture
async def api_client(
    db_session: AsyncSession,
    test_settings: Settings,
) -> AsyncGenerator[httpx.AsyncClient, None]:
    """Provide an AsyncClient wired to the FastAPI app and isolated test DB."""
    app = create_app()

    async def override_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
