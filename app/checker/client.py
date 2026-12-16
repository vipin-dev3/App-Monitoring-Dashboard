"""Async HTTP checker with retries, backoff, keyword assertion, timing, and SSL inspection."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from app.checker.ssl_check import inspect_ssl_expiry
from app.core.logging import get_logger
from app.core.metrics import CHECK_DURATION_SECONDS, CHECKS_TOTAL

logger = get_logger(__name__)

SSLInspector = Callable[[str, float], Awaitable[int | None]]


@dataclass(slots=True, frozen=True)
class TargetProbe:
    """Immutable snapshot of target configuration passed to the HTTP checker."""

    id: int
    name: str
    url: str
    method: str = "GET"
    headers: dict[str, str] = field(default_factory=dict)
    expected_status: int = 200
    keyword: str | None = None
    timeout_seconds: float = 10.0


@dataclass(slots=True, frozen=True)
class CheckOutput:
    """Outcome of a single target check execution."""

    target_id: int
    timestamp: datetime
    status_code: int | None
    response_time_ms: float
    dns_time_ms: float | None
    connect_time_ms: float | None
    success: bool
    error_type: str | None
    error_message: str | None
    ssl_days_remaining: int | None


async def _default_ssl_inspector(url: str, timeout_seconds: float) -> int | None:
    return await inspect_ssl_expiry(url, timeout_seconds=timeout_seconds)


async def _measure_dns_ms(url: str) -> float | None:
    """Measure DNS resolution latency for URL hostname; returns None if skipped/unavailable."""
    parsed = urlparse(url)
    host = parsed.hostname
    if not host:
        return None
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    loop = asyncio.get_running_loop()
    start = time.perf_counter()
    try:
        await asyncio.wait_for(loop.getaddrinfo(host, port), timeout=2.0)
        return round((time.perf_counter() - start) * 1000.0, 2)
    except OSError:
        return None
    except TimeoutError:
        return None


class HttpChecker:
    """Executes async HTTP probes with retries, exponential backoff, and timing."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient | None = None,
        retries: int = 2,
        backoff_seconds: float = 0.5,
        ssl_inspector: SSLInspector | None = None,
        measure_dns: bool = True,
    ) -> None:
        self._client = client
        self._retries = max(0, retries)
        self._backoff_seconds = max(0.0, backoff_seconds)
        self._ssl_inspector = ssl_inspector or _default_ssl_inspector
        self._measure_dns = measure_dns

    async def check(self, target: TargetProbe) -> CheckOutput:
        """Execute a probe against ``target`` with retries and return ``CheckOutput``."""
        if self._client is not None:
            output = await self._execute_with_client(self._client, target)
        else:
            timeout = httpx.Timeout(target.timeout_seconds)
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                output = await self._execute_with_client(client, target)

        outcome = "success" if output.success else "failure"
        CHECKS_TOTAL.labels(
            target_id=str(target.id),
            target_name=target.name,
            outcome=outcome,
        ).inc()
        CHECK_DURATION_SECONDS.labels(
            target_id=str(target.id),
            target_name=target.name,
        ).observe(output.response_time_ms / 1000.0)
        return output

    async def _execute_with_client(
        self, client: httpx.AsyncClient, target: TargetProbe
    ) -> CheckOutput:
        dns_time_ms = await _measure_dns_ms(target.url) if self._measure_dns else None

        last_output: CheckOutput | None = None
        total_attempts = self._retries + 1

        for attempt in range(total_attempts):
            output = await self._single_attempt(client, target, dns_time_ms=dns_time_ms)
            last_output = output
            if output.success:
                break

            should_retry = self._is_retryable(output, target.expected_status)
            if not should_retry or attempt >= total_attempts - 1:
                break

            delay = self._backoff_seconds * (2**attempt)
            if delay > 0:
                await asyncio.sleep(delay)

        assert last_output is not None

        ssl_days: int | None = None
        if target.url.lower().startswith("https://") and last_output.status_code is not None:
            ssl_days = await self._ssl_inspector(target.url, min(target.timeout_seconds, 5.0))

        return CheckOutput(
            target_id=last_output.target_id,
            timestamp=last_output.timestamp,
            status_code=last_output.status_code,
            response_time_ms=last_output.response_time_ms,
            dns_time_ms=last_output.dns_time_ms,
            connect_time_ms=last_output.connect_time_ms,
            success=last_output.success,
            error_type=last_output.error_type,
            error_message=last_output.error_message,
            ssl_days_remaining=ssl_days,
        )

    @staticmethod
    def _is_retryable(output: CheckOutput, expected_status: int) -> bool:
        if output.status_code is None:
            return True
        return output.status_code >= 500 and expected_status < 500

    async def _single_attempt(
        self,
        client: httpx.AsyncClient,
        target: TargetProbe,
        *,
        dns_time_ms: float | None,
    ) -> CheckOutput:
        connect_start: float | None = None
        connect_time_ms: float | None = None

        async def trace_callback(event_name: str, _info: dict[str, Any]) -> None:
            nonlocal connect_start, connect_time_ms
            if event_name == "connection.connect_tcp.started":
                connect_start = time.perf_counter()
            elif event_name == "connection.connect_tcp.complete" and connect_start is not None:
                connect_time_ms = round((time.perf_counter() - connect_start) * 1000.0, 2)

        checked_at = datetime.now(UTC)
        start = time.perf_counter()
        try:
            response = await client.request(
                method=target.method.upper(),
                url=target.url,
                headers=target.headers,
                timeout=target.timeout_seconds,
                extensions={"trace": trace_callback},
            )
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)

            if response.status_code != target.expected_status:
                return CheckOutput(
                    target_id=target.id,
                    timestamp=checked_at,
                    status_code=response.status_code,
                    response_time_ms=elapsed_ms,
                    dns_time_ms=dns_time_ms,
                    connect_time_ms=connect_time_ms,
                    success=False,
                    error_type="UnexpectedStatus",
                    error_message=(
                        f"Expected HTTP {target.expected_status}, got {response.status_code}"
                    ),
                    ssl_days_remaining=None,
                )

            if target.keyword and target.keyword not in response.text:
                return CheckOutput(
                    target_id=target.id,
                    timestamp=checked_at,
                    status_code=response.status_code,
                    response_time_ms=elapsed_ms,
                    dns_time_ms=dns_time_ms,
                    connect_time_ms=connect_time_ms,
                    success=False,
                    error_type="KeywordMismatch",
                    error_message=f"Expected keyword '{target.keyword}' not found in response body",
                    ssl_days_remaining=None,
                )

            return CheckOutput(
                target_id=target.id,
                timestamp=checked_at,
                status_code=response.status_code,
                response_time_ms=elapsed_ms,
                dns_time_ms=dns_time_ms,
                connect_time_ms=connect_time_ms,
                success=True,
                error_type=None,
                error_message=None,
                ssl_days_remaining=None,
            )
        except httpx.TimeoutException as exc:
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
            return CheckOutput(
                target_id=target.id,
                timestamp=checked_at,
                status_code=None,
                response_time_ms=elapsed_ms,
                dns_time_ms=dns_time_ms,
                connect_time_ms=connect_time_ms,
                success=False,
                error_type="TimeoutError",
                error_message=str(exc) or f"Request timed out after {target.timeout_seconds}s",
                ssl_days_remaining=None,
            )
        except httpx.RequestError as exc:
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
            return CheckOutput(
                target_id=target.id,
                timestamp=checked_at,
                status_code=None,
                response_time_ms=elapsed_ms,
                dns_time_ms=dns_time_ms,
                connect_time_ms=connect_time_ms,
                success=False,
                error_type=type(exc).__name__,
                error_message=str(exc) or "HTTP request error",
                ssl_days_remaining=None,
            )
