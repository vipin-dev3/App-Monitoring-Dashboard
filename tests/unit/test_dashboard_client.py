"""Unit tests for the Streamlit dashboard REST API client."""

import httpx
import pytest
import respx
from dashboard.api_client import ApiClientError, PulseWatchClient


@pytest.mark.unit
@respx.mock
def test_dashboard_client_reads_and_authenticates_writes() -> None:
    """Verify PulseWatchClient talks to FastAPI endpoints and sends X-API-Key on writes."""
    respx.get("http://api.local:8000/api/v1/summary").mock(
        return_value=httpx.Response(200, json={"overall_status": "healthy", "total_targets": 2})
    )
    create_route = respx.post("http://api.local:8000/api/v1/targets").mock(
        return_value=httpx.Response(201, json={"id": 1, "name": "Test"})
    )
    respx.delete("http://api.local:8000/api/v1/targets/1").mock(return_value=httpx.Response(204))

    client = PulseWatchClient(base_url="http://api.local:8000", api_key="secret-key")
    summary = client.get_summary()
    assert summary["overall_status"] == "healthy"

    created = client.create_target({"name": "Test", "url": "https://example.com"})
    assert created["id"] == 1
    assert create_route.calls.last.request.headers["X-API-Key"] == "secret-key"

    client.delete_target(1)


@pytest.mark.unit
@respx.mock
def test_dashboard_client_raises_structured_api_error() -> None:
    """Verify API error envelope messages surface cleanly as ApiClientError."""
    respx.get("http://api.local:8000/api/v1/targets/99/metrics").mock(
        return_value=httpx.Response(
            404,
            json={"error": {"code": "not_found", "message": "Target 99 was not found"}},
        )
    )

    client = PulseWatchClient(base_url="http://api.local:8000")
    with pytest.raises(ApiClientError) as exc_info:
        client.get_target_metrics(99, window="24h")
    assert exc_info.value.status_code == 404
    assert "Target 99 was not found" in exc_info.value.message
