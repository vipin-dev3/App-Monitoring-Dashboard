"""Domain exceptions and uniform FastAPI error response helpers."""

from typing import Any

from fastapi import HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class PulseWatchError(Exception):
    """Base domain error for PulseWatch."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "internal_error"

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code
        self.details = details


class NotFoundError(PulseWatchError):
    """Raised when a requested resource does not exist."""

    status_code = status.HTTP_404_NOT_FOUND
    error_code = "not_found"


class ConflictError(PulseWatchError):
    """Raised when an operation conflicts with existing state."""

    status_code = status.HTTP_409_CONFLICT
    error_code = "conflict"


class ValidationDomainError(PulseWatchError):
    """Raised when domain validation fails."""

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "validation_error"


class UnauthorizedError(PulseWatchError):
    """Raised when API key authentication fails."""

    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "unauthorized"


def error_payload(
    *,
    code: str,
    message: str,
    details: Any = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Build a consistent JSON error envelope."""
    body: dict[str, Any] = {
        "error": {
            "code": code,
            "message": message,
        }
    }
    if details is not None:
        body["error"]["details"] = details
    if request_id is not None:
        body["error"]["request_id"] = request_id
    return body


async def pulsewatch_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Handle PulseWatchError subclasses uniformly."""
    assert isinstance(exc, PulseWatchError)
    request_id = getattr(request.state, "request_id", None)
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(
            code=exc.error_code,
            message=exc.message,
            details=exc.details,
            request_id=request_id,
        ),
    )


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Normalize FastAPI HTTPException into the standard error envelope."""
    assert isinstance(exc, HTTPException)
    request_id = getattr(request.state, "request_id", None)
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(
            code=f"http_{exc.status_code}",
            message=str(exc.detail),
            request_id=request_id,
        ),
        headers=exc.headers,
    )


async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Normalize request validation errors into the standard error envelope."""
    assert isinstance(exc, RequestValidationError)
    request_id = getattr(request.state, "request_id", None)
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=error_payload(
            code="validation_error",
            message="Request validation failed",
            details=jsonable_encoder(exc.errors()),
            request_id=request_id,
        ),
    )
