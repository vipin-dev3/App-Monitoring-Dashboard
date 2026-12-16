"""FastAPI application factory, observability endpoints, and middleware."""

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.api.router import api_v1_router
from app.core.config import get_settings
from app.core.exceptions import (
    PulseWatchError,
    error_payload,
    http_exception_handler,
    pulsewatch_exception_handler,
    validation_exception_handler,
)
from app.core.logging import configure_logging, get_logger
from app.core.metrics import API_REQUESTS_TOTAL
from app.db.session import engine, get_db_session
from app.schemas.common import HealthResponse, ReadyResponse

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Configure logging on startup and dispose DB connections on shutdown."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("PulseWatch API starting", extra={"env": settings.app_env, "version": __version__})
    yield
    await engine.dispose()
    logger.info("PulseWatch API stopped")


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application instance."""
    app = FastAPI(
        title="PulseWatch API",
        version=__version__,
        description=(
            "Production-quality uptime & API monitoring platform REST API. "
            "Read endpoints are publicly accessible; write operations require `X-API-Key`."
        ),
        lifespan=lifespan,
    )

    app.add_exception_handler(PulseWatchError, pulsewatch_exception_handler)
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)

    @app.middleware("http")
    async def observability_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        API_REQUESTS_TOTAL.labels(
            method=request.method,
            path=request.url.path,
            status_code=str(response.status_code),
        ).inc()
        return response

    @app.get("/health", response_model=HealthResponse, tags=["Observability"])
    async def health() -> HealthResponse:
        """Liveness probe indicating the API process is running."""
        return HealthResponse(status="ok", version=__version__)

    @app.get("/ready", response_model=ReadyResponse, tags=["Observability"])
    async def ready(
        session: AsyncSession = Depends(get_db_session),
    ) -> ReadyResponse | JSONResponse:
        """Readiness probe verifying PostgreSQL/database connectivity."""
        try:
            await session.execute(text("SELECT 1"))
            return ReadyResponse(status="ready", database="connected")
        except Exception as exc:
            logger.error("Readiness database check failed", extra={"error": str(exc)})
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content=error_payload(
                    code="database_unavailable",
                    message="Database connectivity check failed",
                ),
            )

    @app.get("/metrics", tags=["Observability"], include_in_schema=True)
    async def metrics() -> PlainTextResponse:
        """Expose Prometheus metrics for monitoring PulseWatch itself."""
        return PlainTextResponse(
            content=generate_latest().decode("utf-8"),
            media_type=CONTENT_TYPE_LATEST,
        )

    app.include_router(api_v1_router)
    return app


app = create_app()
