"""Tests for health check API endpoints."""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_check_endpoint(api_client: AsyncClient) -> None:
    response = await api_client.get("/api/v1/health/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "version" in data
    assert data["database"] == "connected"


@pytest.mark.asyncio
async def test_root_redirect(api_client: AsyncClient) -> None:
    response = await api_client.get("/", follow_redirects=False)
    assert response.status_code in (307, 302)
    assert response.headers["location"] == "/docs"


@pytest.mark.asyncio
async def test_health_check_unhealthy_when_db_fails(api_client: AsyncClient) -> None:
    from collections.abc import AsyncGenerator

    from app.api.deps import get_db_session
    from app.main import app

    class FailingSession:
        async def execute(self, *args: object, **kwargs: object) -> None:
            raise RuntimeError("DB connection lost")

    original_override = app.dependency_overrides.get(get_db_session)

    async def override_failing_db() -> AsyncGenerator[FailingSession]:
        yield FailingSession()

    app.dependency_overrides[get_db_session] = override_failing_db
    try:
        response = await api_client.get("/api/v1/health/")
        assert response.status_code == 503
        data = response.json()
        assert data["status"] == "unhealthy"
        assert data["database"] == "disconnected"
    finally:
        if original_override is not None:
            app.dependency_overrides[get_db_session] = original_override
        else:
            app.dependency_overrides.pop(get_db_session, None)
