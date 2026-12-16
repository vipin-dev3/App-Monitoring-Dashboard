"""Alert delivery adapters for SMTP Email, Slack webhooks, and generic HTTP webhooks."""

from email.message import EmailMessage
from typing import Any

import aiosmtplib
import httpx

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.models import AlertChannelType

logger = get_logger(__name__)


async def send_email_alert(
    config: dict[str, Any],
    *,
    subject: str,
    body_text: str,
    settings: Settings,
) -> None:
    """Deliver an alert email via SMTP."""
    recipients = [str(r) for r in config.get("recipients", []) if r]
    if not recipients:
        raise ValueError("Email channel has no recipients configured")

    smtp_host = str(config.get("smtp_host") or settings.smtp_host)
    smtp_port = int(config.get("smtp_port") or settings.smtp_port)
    smtp_user = str(config.get("smtp_username") or settings.smtp_username)
    smtp_pass = str(config.get("smtp_password") or settings.smtp_password)
    from_email = str(config.get("from_email") or settings.smtp_from_email)
    use_tls = bool(config.get("use_tls", settings.smtp_use_tls))

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_email
    msg["To"] = ", ".join(recipients)
    msg.set_content(body_text)

    await aiosmtplib.send(
        msg,
        hostname=smtp_host,
        port=smtp_port,
        username=smtp_user or None,
        password=smtp_pass or None,
        start_tls=use_tls,
        timeout=settings.alert_http_timeout_seconds,
    )


async def send_slack_alert(
    config: dict[str, Any],
    *,
    payload: dict[str, Any],
    timeout_seconds: float,
    client: httpx.AsyncClient | None = None,
) -> None:
    """Deliver a Slack Block/Text message to a Slack incoming webhook."""
    webhook_url = str(config.get("webhook_url", ""))
    if not webhook_url:
        raise ValueError("Slack channel is missing webhook_url")

    slack_body = {
        "text": payload.get("title", "PulseWatch Alert"),
        "blocks": [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*{payload.get('title', 'PulseWatch Alert')}*\n{payload.get('message', '')}",
                },
            }
        ],
    }

    if client is not None:
        resp = await client.post(webhook_url, json=slack_body, timeout=timeout_seconds)
        resp.raise_for_status()
        return

    async with httpx.AsyncClient(timeout=timeout_seconds) as owned_client:
        resp = await owned_client.post(webhook_url, json=slack_body)
        resp.raise_for_status()


async def send_webhook_alert(
    config: dict[str, Any],
    *,
    payload: dict[str, Any],
    timeout_seconds: float,
    client: httpx.AsyncClient | None = None,
) -> None:
    """Deliver a JSON alert payload to a generic HTTP webhook endpoint."""
    url = str(config.get("url", ""))
    if not url:
        raise ValueError("Webhook channel is missing url")

    headers: dict[str, str] = {"Content-Type": "application/json"}
    extra_headers = config.get("headers")
    if isinstance(extra_headers, dict):
        for k, v in extra_headers.items():
            headers[str(k)] = str(v)

    if client is not None:
        resp = await client.post(url, json=payload, headers=headers, timeout=timeout_seconds)
        resp.raise_for_status()
        return

    async with httpx.AsyncClient(timeout=timeout_seconds) as owned_client:
        resp = await owned_client.post(url, json=payload, headers=headers)
        resp.raise_for_status()


async def deliver_to_channel(
    *,
    channel_type: str,
    config: dict[str, Any],
    payload: dict[str, Any],
    settings: Settings | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    """Route an alert payload to the matching channel delivery implementation."""
    cfg = settings or get_settings()
    kind = AlertChannelType(channel_type)

    if kind == AlertChannelType.EMAIL:
        await send_email_alert(
            config,
            subject=str(payload.get("title", "PulseWatch Alert")),
            body_text=str(payload.get("message", "")),
            settings=cfg,
        )
    elif kind == AlertChannelType.SLACK:
        await send_slack_alert(
            config,
            payload=payload,
            timeout_seconds=cfg.alert_http_timeout_seconds,
            client=http_client,
        )
    elif kind == AlertChannelType.WEBHOOK:
        await send_webhook_alert(
            config,
            payload=payload,
            timeout_seconds=cfg.alert_http_timeout_seconds,
            client=http_client,
        )
