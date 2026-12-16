"""Additional integration tests for edge cases, validation errors, filtering, and readiness."""

import httpx
import pytest
from app.core.config import Settings, get_settings
from app.db.models import Target, TargetState
from app.db.session import get_db_session
from app.main import create_app
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.integration
async def test_api_validation_and_error_envelopes(api_client: httpx.AsyncClient) -> None:
    """Verify invalid payloads, missing targets, and bad alert configs return structured errors."""
    headers = {"X-API-Key": "test-secret-key"}

    # Invalid URL fails Pydantic validation -> 422 error envelope
    bad_target = await api_client.post(
        "/api/v1/targets",
        json={"name": "Bad URL", "url": "ftp://example.com/file"},
        headers=headers,
    )
    assert bad_target.status_code == 422
    assert bad_target.json()["error"]["code"] == "validation_error"

    # Missing target -> 404
    not_found = await api_client.get("/api/v1/targets/99999")
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "not_found"

    # Missing incident -> 404
    missing_inc = await api_client.get("/api/v1/incidents/99999")
    assert missing_inc.status_code == 404

    # Invalid alert channel config -> 422
    bad_channel = await api_client.post(
        "/api/v1/alerts/channels",
        json={"name": "Bad Email", "channel_type": "email", "config": {"recipients": []}},
        headers=headers,
    )
    assert bad_channel.status_code == 422


@pytest.mark.integration
async def test_alert_channel_update_and_duplicate_checks(api_client: httpx.AsyncClient) -> None:
    """Verify alert channel list/get/update/duplicate-name error handling."""
    headers = {"X-API-Key": "test-secret-key"}

    c1 = await api_client.post(
        "/api/v1/alerts/channels",
        json={
            "name": "Slack A",
            "channel_type": "slack",
            "config": {"webhook_url": "https://hooks.slack.com/services/T/B/1"},
        },
        headers=headers,
    )
    assert c1.status_code == 201
    ch_id = c1.json()["id"]

    # Duplicate channel name -> 409
    dup = await api_client.post(
        "/api/v1/alerts/channels",
        json={
            "name": "Slack A",
            "channel_type": "slack",
            "config": {"webhook_url": "https://hooks.slack.com/services/T/B/2"},
        },
        headers=headers,
    )
    assert dup.status_code == 409

    # Get & Patch
    got = await api_client.get(f"/api/v1/alerts/channels/{ch_id}")
    assert got.status_code == 200

    patched = await api_client.patch(
        f"/api/v1/alerts/channels/{ch_id}",
        json={"name": "Slack A Renamed", "enabled": False},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["enabled"] is False

    # Invalid config on patch -> 422
    bad_patch = await api_client.patch(
        f"/api/v1/alerts/channels/{ch_id}",
        json={"config": {"webhook_url": "not-a-url"}},
        headers=headers,
    )
    assert bad_patch.status_code == 422

    listed = await api_client.get("/api/v1/alerts/channels")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1


@pytest.mark.integration
async def test_summary_overall_status_and_ready_failure(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    """Verify summary healthy/degraded/major_outage logic and /ready 503 on DB error."""
    db_session.add_all(
        [
            Target(name="T1", url="https://t1.example.com", current_state=TargetState.OK.value),
            Target(
                name="T2",
                url="https://t2.example.com",
                current_state=TargetState.DEGRADED.value,
            ),
            Target(
                name="T3",
                url="https://t3.example.com",
                enabled=False,
                current_state=TargetState.OK.value,
            ),
        ]
    )
    await db_session.commit()

    app = create_app()

    async def override_db():  # type: ignore[no-untyped-def]
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        summary = await client.get("/api/v1/summary")
        assert summary.status_code == 200
        data = summary.json()
        assert data["overall_status"] == "degraded"
        assert data["paused_targets"] == 1

    # Broken DB session for /ready -> 503
    class BrokenSession:
        async def execute(self, *_args: object, **_kwargs: object) -> None:
            raise RuntimeError("DB down")

    async def broken_db():  # type: ignore[no-untyped-def]
        yield BrokenSession()

    app.dependency_overrides[get_db_session] = broken_db
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        ready = await client.get("/ready")
        assert ready.status_code == 503
        assert ready.json()["error"]["code"] == "database_unavailable"
