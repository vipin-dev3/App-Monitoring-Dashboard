"""Non-blocking TLS certificate expiry inspection for HTTPS targets."""

import asyncio
import contextlib
import ssl
from datetime import UTC, datetime
from urllib.parse import urlparse

from app.core.logging import get_logger

logger = get_logger(__name__)

_CERT_DATE_FORMAT = "%b %d %H:%M:%S %Y %Z"


def parse_cert_expiry_days(not_after: str, *, now: datetime | None = None) -> int:
    """Parse an OpenSSL notAfter timestamp and return remaining days."""
    expiry_dt = datetime.strptime(not_after, _CERT_DATE_FORMAT).replace(tzinfo=UTC)
    reference = now or datetime.now(UTC)
    return (expiry_dt - reference).days


async def inspect_ssl_expiry(url: str, *, timeout_seconds: float = 5.0) -> int | None:
    """Connect over TLS to extract certificate days remaining for an HTTPS URL.

    Returns ``None`` for non-HTTPS URLs or when the TLS handshake fails.
    """
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        return None

    host = parsed.hostname
    port = parsed.port or 443
    context = ssl.create_default_context()

    writer: asyncio.StreamWriter | None = None
    try:
        async with asyncio.timeout(timeout_seconds):
            _, writer = await asyncio.open_connection(host, port, ssl=context, server_hostname=host)
        ssl_obj = writer.get_extra_info("ssl_object")
        if ssl_obj is None:
            return None
        cert = ssl_obj.getpeercert()
        if not isinstance(cert, dict):
            return None
        not_after = cert.get("notAfter")
        if not isinstance(not_after, str):
            return None
        return parse_cert_expiry_days(not_after)
    except Exception as exc:
        logger.debug("SSL expiry check skipped/failed", extra={"url": url, "error": str(exc)})
        return None
    finally:
        if writer is not None:
            writer.close()
            with contextlib.suppress(Exception):
                async with asyncio.timeout(1.0):
                    await writer.wait_closed()
