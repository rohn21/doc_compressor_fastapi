"""Integration tests for production hardening: CORS and rate limiting."""

import uuid

import pytest
from app.core.config import get_settings
from app.core.rate_limit import RateLimitMiddleware
from app.main import app
from httpx import AsyncClient


def _find_rate_limit_middleware() -> RateLimitMiddleware | None:
    curr = app.middleware_stack
    while curr is not None:
        if isinstance(curr, RateLimitMiddleware):
            return curr
        curr = getattr(curr, "app", None)
    return None


@pytest.mark.asyncio
async def test_cors_uses_configured_origins_without_wildcard_credentials(
    api_client: AsyncClient,
) -> None:
    allowed_origin = get_settings().CORS_ALLOWED_ORIGINS[0]

    allowed_res = await api_client.get(
        "/api/v1/health/",
        headers={"Origin": allowed_origin},
    )
    assert allowed_res.headers.get("access-control-allow-origin") == allowed_origin
    assert allowed_res.headers.get("access-control-allow-credentials") is None

    disallowed_res = await api_client.get(
        "/api/v1/health/",
        headers={"Origin": "https://evil.example.com"},
    )
    assert disallowed_res.headers.get("access-control-allow-origin") is None


@pytest.mark.asyncio
async def test_rate_limiting_returns_429_and_exempts_health(
    api_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_REQUESTS", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_WINDOW_SECONDS", 60)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", ["127.0.0.1"])

    # Ensure middleware stack is initialized before resetting state
    await api_client.get("/api/v1/health/")
    limiter = _find_rate_limit_middleware()
    assert limiter is not None
    limiter.reset()

    try:
        headers = {"X-Forwarded-For": "203.0.113.10"}
        url = f"/api/v1/compression/jobs/{uuid.uuid4()}/"

        r1 = await api_client.get(url, headers=headers)
        r2 = await api_client.get(url, headers=headers)
        r3 = await api_client.get(url, headers=headers)

        assert r1.status_code == 404
        assert r2.status_code == 404
        assert r3.status_code == 429
        assert r3.json()["error"] == "RateLimitExceeded"
        assert int(r3.headers["retry-after"]) >= 1

        # Health endpoint stays accessible even when client is rate-limited
        health_res = await api_client.get("/api/v1/health/", headers=headers)
        assert health_res.status_code == 200
    finally:
        limiter.reset()


@pytest.mark.asyncio
async def test_redis_rate_limiting_uses_atomic_eval_and_returns_429(
    api_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeAsyncRedis:
        def __init__(self) -> None:
            self.calls: list[tuple[str, int, str, int, int, int, str]] = []
            self.buckets: dict[str, list[tuple[int, str]]] = {}

        async def eval(
            self,
            script: str,
            numkeys: int,
            key: str,
            now_ms: int,
            window_ms: int,
            limit: int,
            member: str,
        ) -> list[int]:
            self.calls.append((script, numkeys, key, now_ms, window_ms, limit, member))
            cutoff = now_ms - window_ms
            bucket = [(ts, m) for ts, m in self.buckets.get(key, []) if ts > cutoff]
            if len(bucket) >= limit:
                oldest_ts = bucket[0][0]
                retry_ms = max(1, (oldest_ts + window_ms) - now_ms)
                self.buckets[key] = bucket
                return [0, retry_ms]
            bucket.append((now_ms, member))
            self.buckets[key] = bucket
            return [1, 0]

    settings = get_settings()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_BACKEND", "redis")
    monkeypatch.setattr(settings, "RATE_LIMIT_KEY_PREFIX", "testrl")
    monkeypatch.setattr(settings, "RATE_LIMIT_REQUESTS", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_WINDOW_SECONDS", 60)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", ["127.0.0.1"])

    await api_client.get("/api/v1/health/")
    limiter = _find_rate_limit_middleware()
    assert limiter is not None
    fake_redis = FakeAsyncRedis()
    limiter.set_redis_client(fake_redis)
    limiter.reset()

    try:
        headers = {"X-Forwarded-For": "198.51.100.42"}
        url = f"/api/v1/compression/jobs/{uuid.uuid4()}/"

        r1 = await api_client.get(url, headers=headers)
        r2 = await api_client.get(url, headers=headers)
        r3 = await api_client.get(url, headers=headers)

        assert r1.status_code == 404
        assert r2.status_code == 404
        assert r3.status_code == 429
        assert r3.json()["error"] == "RateLimitExceeded"
        assert int(r3.headers["retry-after"]) >= 1
        assert len(fake_redis.calls) == 3
        assert fake_redis.calls[0][2] == "testrl:198.51.100.42"
        assert fake_redis.calls[0][1] == 1
        assert fake_redis.calls[0][4] == 60_000
        assert fake_redis.calls[0][5] == 2

        # Health endpoint bypasses Redis rate limiter
        health_res = await api_client.get("/api/v1/health/", headers=headers)
        assert health_res.status_code == 200
        assert len(fake_redis.calls) == 3
    finally:
        limiter.set_redis_client(None)
        limiter.reset()


@pytest.mark.asyncio
async def test_redis_rate_limiting_falls_back_to_memory_when_redis_unavailable(
    api_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BrokenAsyncRedis:
        async def eval(self, *args: object, **kwargs: object) -> None:
            raise ConnectionError("Redis unreachable")

    settings = get_settings()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_BACKEND", "redis")
    monkeypatch.setattr(settings, "RATE_LIMIT_REQUESTS", 1)
    monkeypatch.setattr(settings, "RATE_LIMIT_WINDOW_SECONDS", 60)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", ["127.0.0.1"])

    await api_client.get("/api/v1/health/")
    limiter = _find_rate_limit_middleware()
    assert limiter is not None
    limiter.set_redis_client(BrokenAsyncRedis())
    limiter.reset()

    try:
        headers = {"X-Forwarded-For": "198.51.100.99"}
        url = f"/api/v1/compression/jobs/{uuid.uuid4()}/"

        r1 = await api_client.get(url, headers=headers)
        r2 = await api_client.get(url, headers=headers)

        assert r1.status_code == 404
        assert r2.status_code == 429
        assert r2.json()["error"] == "RateLimitExceeded"
    finally:
        limiter.set_redis_client(None)
        limiter.reset()
