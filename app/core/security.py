"""API key authentication helpers for write endpoints."""

import secrets

from fastapi import Depends, Security
from fastapi.security import APIKeyHeader

from app.core.config import Settings, get_settings
from app.core.exceptions import UnauthorizedError

API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)


def verify_api_key(
    api_key: str | None = Security(API_KEY_HEADER),
    settings: Settings = Depends(get_settings),
) -> str:
    """Validate the X-API-Key header for mutating API operations."""
    if not api_key or not secrets.compare_digest(api_key, settings.api_key):
        raise UnauthorizedError("Invalid or missing X-API-Key header")
    return api_key
