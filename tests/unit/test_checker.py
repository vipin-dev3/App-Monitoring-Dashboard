"""Unit tests for the async HTTP checker and SSL certificate inspector."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from app.checker.client import HttpChecker, TargetProbe
from app.checker.ssl_check import inspect_ssl_expiry, parse_cert_expiry_days


@pytest.mark.unit
def test_parse_cert_expiry_days() -> None:
    """Verify OpenSSL notAfter timestamps convert accurately to days remaining."""
    now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
    future = now + timedelta(days=45, hours=3)
    not_after = future.strftime("%b %d %H:%M:%S %Y GMT")
    assert parse_cert_expiry_days(not_after, now=now) == 45


@pytest.mark.unit
async def test_inspect_ssl_expiry_returns_none_for_http() -> None:
    """Plain HTTP URLs should return None without opening a TLS socket."""
    assert await inspect_ssl_expiry("http://example.com/health") is None


@pytest.mark.unit
@respx.mock
async def test_checker_success_with_keyword_headers_and_ssl() -> None:
    """Verify successful probe validates status, keyword, custom headers, and SSL days."""
    route = respx.get("https://api.example.com/health").mock(
        return_value=httpx.Response(200, json={"status": "healthy"})
    )

    async def fake_ssl(url: str, timeout_seconds: float) -> int:
        assert url == "https://api.example.com/health"
        assert timeout_seconds > 0
        return 60

    checker = HttpChecker(retries=0, ssl_inspector=fake_ssl, measure_dns=False)
    probe = TargetProbe(
        id=1,
        name="API Health",
        url="https://api.example.com/health",
        headers={"X-Monitor": "pulsewatch"},
        expected_status=200,
        keyword="healthy",
    )

    output = await checker.check(probe)

    assert route.called
    sent_request = route.calls.last.request
    assert sent_request.headers["X-Monitor"] == "pulsewatch"
    assert output.success is True
    assert output.status_code == 200
    assert output.error_type is None
    assert output.ssl_days_remaining == 60
    assert output.response_time_ms >= 0.0


@pytest.mark.unit
@respx.mock
async def test_checker_keyword_mismatch_fails() -> None:
    """Verify missing keyword marks check as KeywordMismatch failure."""
    respx.get("http://api.example.com/status").mock(
        return_value=httpx.Response(200, text="degraded")
    )

    checker = HttpChecker(retries=0, measure_dns=False)
    probe = TargetProbe(
        id=2,
        name="Status Page",
        url="http://api.example.com/status",
        expected_status=200,
        keyword="operational",
    )

    output = await checker.check(probe)

    assert output.success is False
    assert output.status_code == 200
    assert output.error_type == "KeywordMismatch"
    assert "operational" in (output.error_message or "")


@pytest.mark.unit
@respx.mock
async def test_checker_retries_and_recovers_on_5xx() -> None:
    """Verify transient 503 followed by 200 succeeds via retry logic."""
    route = respx.get("http://api.example.com/flaky").mock(
        side_effect=[
            httpx.Response(503, text="unavailable"),
            httpx.Response(200, text="ok"),
        ]
    )

    checker = HttpChecker(retries=2, backoff_seconds=0.0, measure_dns=False)
    probe = TargetProbe(
        id=3,
        name="Flaky API",
        url="http://api.example.com/flaky",
        expected_status=200,
    )

    output = await checker.check(probe)

    assert route.call_count == 2
    assert output.success is True
    assert output.status_code == 200


@pytest.mark.unit
@respx.mock
async def test_checker_handles_timeout_and_unexpected_status() -> None:
    """Verify timeout and non-retryable 404 errors map cleanly to CheckOutput."""
    respx.get("http://api.example.com/slow").mock(side_effect=httpx.ReadTimeout("timed out"))
    respx.get("http://api.example.com/missing").mock(return_value=httpx.Response(404))

    checker = HttpChecker(retries=1, backoff_seconds=0.0, measure_dns=False)

    timeout_out = await checker.check(
        TargetProbe(id=4, name="Slow", url="http://api.example.com/slow", timeout_seconds=0.5)
    )
    assert timeout_out.success is False
    assert timeout_out.status_code is None
    assert timeout_out.error_type == "TimeoutError"

    not_found_out = await checker.check(
        TargetProbe(id=5, name="Missing", url="http://api.example.com/missing")
    )
    assert not_found_out.success is False
    assert not_found_out.status_code == 404
    assert not_found_out.error_type == "UnexpectedStatus"
