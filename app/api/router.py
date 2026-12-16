"""Versioned /api/v1 router aggregator."""

from fastapi import APIRouter

from app.api.v1 import alerts, incidents, results, summary, targets

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(targets.router)
api_v1_router.include_router(results.router)
api_v1_router.include_router(incidents.router)
api_v1_router.include_router(summary.router)
api_v1_router.include_router(alerts.router)
