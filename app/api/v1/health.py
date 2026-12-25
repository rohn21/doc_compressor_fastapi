"""Health check endpoints."""

import asyncio
from typing import Annotated

import redis
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session
from app.core.config import get_settings
from app.core.security import require_api_key

router = APIRouter()


def _check_redis_connectivity(redis_url: str) -> str:
    """Ping Redis broker to verify queue connectivity."""
    try:
        client = redis.Redis.from_url(
            redis_url,
            socket_connect_timeout=1,
            socket_timeout=1,
        )
        try:
            client.ping()
            return "connected"
        finally:
            client.close()
    except Exception:
        return "disconnected"


@router.get("/live", summary="Liveness Probe")
async def liveness_probe() -> JSONResponse:
    """Minimal public liveness endpoint disclosing no version or environment details."""
    return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "ok"})


@router.get("/ready", summary="Readiness Probe")
@router.get("/", summary="System Health Check")
async def health_check(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _owner: Annotated[str | None, Depends(require_api_key)] = None,
) -> JSONResponse:
    """Verify application status, database, and queue connectivity."""
    active_settings = get_settings()

    db_status = "connected"
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        db_status = "disconnected"

    if active_settings.CELERY_ENABLED:
        redis_status = await asyncio.to_thread(
            _check_redis_connectivity, active_settings.celery_broker_uri
        )
        is_healthy = db_status == "connected" and redis_status == "connected"
    else:
        redis_status = "disabled"
        is_healthy = db_status == "connected"

    http_status = status.HTTP_200_OK if is_healthy else status.HTTP_503_SERVICE_UNAVAILABLE
    payload: dict[str, str] = {
        "status": "healthy" if is_healthy else "unhealthy",
        "database": db_status,
        "redis": redis_status,
    }
    if active_settings.ENVIRONMENT != "production":
        payload["app_name"] = active_settings.APP_NAME
        payload["version"] = active_settings.APP_VERSION
        payload["environment"] = active_settings.ENVIRONMENT

    return JSONResponse(status_code=http_status, content=payload)
