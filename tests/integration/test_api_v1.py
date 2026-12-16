"""Integration tests for FastAPI v1 REST endpoints and observability routes."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from app.db.models import CheckResult, Incident, IncidentStatus, Target, TargetState
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.integration
async def test_health_ready_and_metrics_endpoints(api_client: httpx.AsyncClient) -> None:
    """Verify /health, /ready, and Prometheus /metrics endpoints."""
    health_resp = await api_client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"

    ready_resp = await api_client.get("/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json() == {"status": "ready", "database": "connected"}

    metrics_resp = await api_client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "pulsewatch_api_requests_total" in metrics_resp.text


@pytest.mark.integration
async def test_targets_crud_auth_and_pause_resume(
    api_client: httpx.AsyncClient,
    test_settings: object,
) -> None:
    """Verify write operations enforce X-API-Key and full target lifecycle works."""
    headers = {"X-API-Key": "test-secret-key"}
    payload = {
        "name": "Core API",
        "url": "https://core.example.com/health",
        "method": "GET",
        "expected_status": 200,
        "interval_seconds": 30,
        "timeout_seconds": 5.0,
        "tags": ["prod", "core"],
    }

    # Missing API key rejected
    unauth = await api_client.post("/api/v1/targets", json=payload)
    assert unauth.status_code == 401
    assert unauth.json()["error"]["code"] == "unauthorized"

    # Create
    created = await api_client.post("/api/v1/targets", json=payload, headers=headers)
    assert created.status_code == 201
    target_id = created.json()["id"]
    assert created.json()["name"] == "Core API"

    # Duplicate name returns 409
    dup = await api_client.post("/api/v1/targets", json=payload, headers=headers)
    assert dup.status_code == 409

    # List + filter
    listed = await api_client.get("/api/v1/targets?tag=prod")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    # Patch
    patched = await api_client.patch(
        f"/api/v1/targets/{target_id}",
        json={"interval_seconds": 60},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["interval_seconds"] == 60

    # Pause & resume
    paused = await api_client.post(f"/api/v1/targets/{target_id}/pause", headers=headers)
    assert paused.status_code == 200
    assert paused.json()["enabled"] is False

    resumed = await api_client.post(f"/api/v1/targets/{target_id}/resume", headers=headers)
    assert resumed.status_code == 200
    assert resumed.json()["enabled"] is True

    # Delete
    deleted = await api_client.delete(f"/api/v1/targets/{target_id}", headers=headers)
    assert deleted.status_code == 204

    missing = await api_client.get(f"/api/v1/targets/{target_id}")
    assert missing.status_code == 404


@pytest.mark.integration
async def test_results_metrics_incidents_and_summary(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify results, metrics windows, incident filtering, and global summary."""
    target = Target(
        name="Orders Service",
        url="https://orders.example.com/health",
        current_state=TargetState.DOWN.value,
        consecutive_failures=3,
    )
    db_session.add(target)
    await db_session.flush()

    now = datetime.now(UTC)
    db_session.add_all(
        [
            CheckResult(
                target_id=target.id,
                timestamp=now - timedelta(minutes=20),
                status_code=200,
                response_time_ms=100.0,
                success=True,
                ssl_days_remaining=40,
            ),
            CheckResult(
                target_id=target.id,
                timestamp=now - timedelta(minutes=10),
                status_code=200,
                response_time_ms=150.0,
                success=True,
                ssl_days_remaining=40,
            ),
            CheckResult(
                target_id=target.id,
                timestamp=now - timedelta(minutes=2),
                status_code=503,
                response_time_ms=300.0,
                success=False,
                error_type="UnexpectedStatus",
                error_message="Expected HTTP 200, got 503",
                ssl_days_remaining=40,
            ),
        ]
    )
    incident = Incident(
        target_id=target.id,
        started_at=now - timedelta(minutes=5),
        status=IncidentStatus.OPEN.value,
        cause="Expected HTTP 200, got 503",
        failure_count=3,
    )
    db_session.add(incident)
    await db_session.commit()

    results_resp = await api_client.get(f"/api/v1/targets/{target.id}/results?success=false")
    assert results_resp.status_code == 200
    assert results_resp.json()["total"] == 1
    assert results_resp.json()["items"][0]["status_code"] == 503

    metrics_resp = await api_client.get(f"/api/v1/targets/{target.id}/metrics?window=24h")
    assert metrics_resp.status_code == 200
    m = metrics_resp.json()
    assert m["total_checks"] == 3
    assert m["successful_checks"] == 2
    assert m["failed_checks"] == 1
    assert m["uptime_percentage"] == pytest.approx(66.67, abs=0.05)
    assert m["status_code_distribution"] == {"200": 2, "503": 1}
    assert m["latest_ssl_days_remaining"] == 40

    incidents_resp = await api_client.get(f"/api/v1/incidents?status=open&target_id={target.id}")
    assert incidents_resp.status_code == 200
    assert incidents_resp.json()["total"] == 1
    assert incidents_resp.json()["items"][0]["target_name"] == "Orders Service"

    summary_resp = await api_client.get("/api/v1/summary")
    assert summary_resp.status_code == 200
    s = summary_resp.json()
    assert s["active_incidents"] == 1
    assert s["down_targets"] == 1
    assert s["total_checks_24h"] == 3
    assert s["failed_requests_24h"] == 1


@pytest.mark.integration
@respx.mock
async def test_alert_channels_crud_and_test_endpoint(api_client: httpx.AsyncClient) -> None:
    """Verify alert channel CRUD, test alert delivery, and event history listing."""
    headers = {"X-API-Key": "test-secret-key"}
    webhook_route = respx.post("https://hooks.example.com/alerts").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    create_resp = await api_client.post(
        "/api/v1/alerts/channels",
        json={
            "name": "Ops Webhook",
            "channel_type": "webhook",
            "config": {"url": "https://hooks.example.com/alerts"},
            "enabled": True,
        },
        headers=headers,
    )
    assert create_resp.status_code == 201
    channel_id = create_resp.json()["id"]

    test_resp = await api_client.post(
        f"/api/v1/alerts/channels/{channel_id}/test",
        headers=headers,
    )
    assert test_resp.status_code == 200
    assert webhook_route.called
    assert test_resp.json()["delivery_status"] == "sent"

    events_resp = await api_client.get(f"/api/v1/alerts/events?channel_id={channel_id}")
    assert events_resp.status_code == 200
    assert events_resp.json()["total"] == 1
    assert events_resp.json()["items"][0]["event_type"] == "test"

    delete_resp = await api_client.delete(
        f"/api/v1/alerts/channels/{channel_id}",
        headers=headers,
    )
    assert delete_resp.status_code == 204
