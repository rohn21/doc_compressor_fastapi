"""Sliding-window rate limiting middleware supporting in-memory and Redis backends."""

import logging
import math
import time
import uuid
from collections import OrderedDict, deque
from typing import Any

from fastapi import Request, status
from redis import asyncio as aioredis
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response
from starlette.types import ASGIApp

from app.core.config import get_settings
from app.core.exceptions import create_error_response

logger = logging.getLogger(__name__)

EXEMPT_PATHS: frozenset[str] = frozenset(
    {
        "/",
        "/docs",
        "/redoc",
        "/openapi.json",
        "/metrics",
    }
)

# Atomic Redis sliding-window script using a sorted set keyed by client identifier.
# KEYS[1]: rate-limit sorted set key
# ARGV[1]: current timestamp in milliseconds
# ARGV[2]: window duration in milliseconds
# ARGV[3]: maximum allowed requests within the window
# ARGV[4]: unique member value for this request
# Returns: {allowed (1 or 0), retry_after_ms}
SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local cutoff = now - window_ms

redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)

if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_after_ms = window_ms
    if #oldest >= 2 then
        local oldest_ts = tonumber(oldest[2])
        retry_after_ms = math.max(1, math.ceil((oldest_ts + window_ms) - now))
    end
    return {0, retry_after_ms}
end

redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window_ms)
return {1, 0}
"""


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-client-IP sliding-window rate limiter with optional Redis backend.

    Reads limits and backend dynamically from Settings so runtime overrides and
    tests take effect immediately without rebuilding the middleware stack.
    When RATE_LIMIT_BACKEND is "redis", requests are checked atomically across
    replicas via a Lua script; on transient Redis failures, it logs a warning
    and falls back to the local in-memory limiter.
    """

    def __init__(self, app: ASGIApp, redis_client: Any | None = None) -> None:
        super().__init__(app)
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._redis_client: Any | None = redis_client
        self._redis_url: str | None = None

    def reset(self) -> None:
        """Clear recorded in-memory request timestamps (useful in tests)."""
        self._hits.clear()

    def set_redis_client(self, client: Any | None, url: str | None = None) -> None:
        """Inject or clear the async Redis client (useful in tests)."""
        self._redis_client = client
        self._redis_url = url

    def _get_redis_client(self, redis_url: str) -> Any:
        if self._redis_client is not None and (
            self._redis_url is None or self._redis_url == redis_url
        ):
            return self._redis_client
        self._redis_client = aioredis.Redis.from_url(
            redis_url,
            socket_connect_timeout=1,
            socket_timeout=1,
            decode_responses=False,
        )
        self._redis_url = redis_url
        return self._redis_client

    def _is_exempt(self, path: str, api_v1_prefix: str) -> bool:
        if path in EXEMPT_PATHS:
            return True
        health_prefix = f"{api_v1_prefix.rstrip('/')}/health"
        return path == health_prefix or path.startswith(f"{health_prefix}/")

    @staticmethod
    def _client_key(request: Request, trusted_proxy_ips: list[str]) -> str:
        peer_ip = request.client.host if request.client and request.client.host else "unknown"
        if trusted_proxy_ips and (peer_ip in trusted_proxy_ips or "*" in trusted_proxy_ips):
            forwarded_for = request.headers.get("x-forwarded-for")
            if forwarded_for:
                hops = [hop.strip() for hop in forwarded_for.split(",") if hop.strip()]
                # Walk right-to-left and pick the first IP not in trusted proxies
                for hop in reversed(hops):
                    if hop not in trusted_proxy_ips:
                        return hop
                if hops:
                    return hops[0]
        return peer_ip

    def _evict_stale_buckets(self, cutoff: float, max_keys: int) -> None:
        stale_keys = [k for k, dq in self._hits.items() if not dq or dq[-1] <= cutoff]
        for k in stale_keys:
            self._hits.pop(k, None)
        while len(self._hits) > max_keys:
            self._hits.popitem(last=False)

    def _check_memory(
        self,
        key: str,
        limit: int,
        window: int,
        max_keys: int = 10_000,
    ) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window

        bucket = self._hits.get(key)
        if bucket is not None:
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                self._hits.pop(key, None)
                bucket = None
            else:
                self._hits.move_to_end(key)

        if bucket is None:
            if len(self._hits) >= max_keys:
                self._evict_stale_buckets(cutoff, max(0, max_keys - 1))
            bucket = deque()
            self._hits[key] = bucket

        if len(bucket) >= limit:
            retry_after = max(1, math.ceil(window - (now - bucket[0])))
            return False, retry_after

        bucket.append(now)
        return True, 0

    async def _check_redis(
        self,
        redis_url: str,
        key_prefix: str,
        client_key: str,
        limit: int,
        window: int,
    ) -> tuple[bool, int]:
        client = self._get_redis_client(redis_url)
        redis_key = f"{key_prefix}:{client_key}"
        now_ms = int(time.time() * 1000)
        window_ms = window * 1000
        member = f"{now_ms}:{uuid.uuid4().hex}"

        result = await client.eval(
            SLIDING_WINDOW_LUA,
            1,
            redis_key,
            now_ms,
            window_ms,
            limit,
            member,
        )
        allowed = int(result[0]) == 1
        retry_after_ms = int(result[1]) if len(result) > 1 else 0
        retry_after = 0 if allowed else max(1, math.ceil(retry_after_ms / 1000))
        return allowed, retry_after

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()
        if not settings.RATE_LIMIT_ENABLED or self._is_exempt(
            request.url.path, settings.API_V1_PREFIX
        ):
            return await call_next(request)

        window = max(1, settings.RATE_LIMIT_WINDOW_SECONDS)
        limit = max(1, settings.RATE_LIMIT_REQUESTS)
        max_keys = max(1, settings.RATE_LIMIT_MAX_KEYS)
        client_key = self._client_key(request, settings.TRUSTED_PROXY_IPS)

        if settings.RATE_LIMIT_BACKEND == "redis":
            try:
                allowed, retry_after = await self._check_redis(
                    redis_url=settings.rate_limit_redis_uri,
                    key_prefix=settings.RATE_LIMIT_KEY_PREFIX,
                    client_key=client_key,
                    limit=limit,
                    window=window,
                )
            except Exception as exc:
                logger.warning(
                    "Redis rate limiter unavailable (%s); falling back to in-memory limiter",
                    exc,
                )
                allowed, retry_after = self._check_memory(client_key, limit, window, max_keys)
        else:
            allowed, retry_after = self._check_memory(client_key, limit, window, max_keys)

        if not allowed:
            response = create_error_response(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                error_type="RateLimitExceeded",
                detail=(
                    f"Rate limit exceeded ({limit} requests per {window}s). "
                    f"Retry after {retry_after}s."
                ),
            )
            response.headers["Retry-After"] = str(retry_after)
            return response

        return await call_next(request)
