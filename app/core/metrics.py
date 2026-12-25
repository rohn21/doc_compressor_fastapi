"""Lightweight, zero-dependency Prometheus metrics middleware and exposition."""

import threading
import time
from collections import defaultdict

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp

PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
DEFAULT_BUCKETS: tuple[float, ...] = (0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class MetricsRegistry:
    """Thread-safe in-process Prometheus counter, gauge, and histogram registry."""

    def __init__(self, buckets: tuple[float, ...] = DEFAULT_BUCKETS) -> None:
        self._lock = threading.Lock()
        self._buckets = buckets
        self._requests_total: dict[tuple[str, str, str], int] = defaultdict(int)
        self._duration_buckets: dict[tuple[str, str], list[int]] = defaultdict(
            lambda: [0] * len(self._buckets)
        )
        self._duration_count: dict[tuple[str, str], int] = defaultdict(int)
        self._duration_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._in_progress: int = 0

    def reset(self) -> None:
        """Reset all collected metrics (useful in tests)."""
        with self._lock:
            self._requests_total.clear()
            self._duration_buckets.clear()
            self._duration_count.clear()
            self._duration_sum.clear()
            self._in_progress = 0

    def inc_in_progress(self) -> None:
        with self._lock:
            self._in_progress += 1

    def dec_in_progress(self) -> None:
        with self._lock:
            self._in_progress = max(0, self._in_progress - 1)

    def observe(self, method: str, path: str, status_code: int, duration_seconds: float) -> None:
        with self._lock:
            self._requests_total[(method, path, str(status_code))] += 1
            hist_key = (method, path)
            bucket_counts = self._duration_buckets[hist_key]
            for idx, upper in enumerate(self._buckets):
                if duration_seconds <= upper:
                    bucket_counts[idx] += 1
            self._duration_count[hist_key] += 1
            self._duration_sum[hist_key] += duration_seconds

    def render_prometheus(self) -> str:
        """Render all metrics in Prometheus text exposition format 0.0.4."""
        lines: list[str] = []
        with self._lock:
            lines.append("# HELP http_requests_in_progress Active HTTP requests.")
            lines.append("# TYPE http_requests_in_progress gauge")
            lines.append(f"http_requests_in_progress {self._in_progress}")

            lines.append("# HELP http_requests_total Total HTTP requests handled.")
            lines.append("# TYPE http_requests_total counter")
            for (method, path, status_code), count in sorted(self._requests_total.items()):
                lines.append(
                    f'http_requests_total{{method="{_escape_label(method)}",'
                    f'path="{_escape_label(path)}",'
                    f'status="{_escape_label(status_code)}"}} {count}'
                )

            lines.append("# HELP http_request_duration_seconds HTTP request latency histogram.")
            lines.append("# TYPE http_request_duration_seconds histogram")
            for (method, path), bucket_counts in sorted(self._duration_buckets.items()):
                m_esc = _escape_label(method)
                p_esc = _escape_label(path)
                for upper, count in zip(self._buckets, bucket_counts, strict=True):
                    lines.append(
                        f'http_request_duration_seconds_bucket{{method="{m_esc}",'
                        f'path="{p_esc}",le="{upper}"}} {count}'
                    )
                total = self._duration_count[(method, path)]
                total_sum = self._duration_sum[(method, path)]
                lines.append(
                    f'http_request_duration_seconds_bucket{{method="{m_esc}",'
                    f'path="{p_esc}",le="+Inf"}} {total}'
                )
                lines.append(
                    f'http_request_duration_seconds_sum{{method="{m_esc}",'
                    f'path="{p_esc}"}} {total_sum:.6f}'
                )
                lines.append(
                    f'http_request_duration_seconds_count{{method="{m_esc}",'
                    f'path="{p_esc}"}} {total}'
                )

        return "\n".join(lines) + "\n"


metrics_registry = MetricsRegistry()


def _route_label(request: Request) -> str:
    route = request.scope.get("route")
    route_path = getattr(route, "path", None)
    if isinstance(route_path, str):
        full_path = request.url.path
        if route_path.startswith("/") and not full_path.endswith(route_path):
            route_parts = [p for p in route_path.split("/") if p]
            full_parts = [p for p in full_path.split("/") if p]
            if len(full_parts) >= len(route_parts):
                prefix_parts = full_parts[: len(full_parts) - len(route_parts)]
                prefix = ("/" + "/".join(prefix_parts)) if prefix_parts else ""
                return prefix + route_path
        elif full_path.endswith(route_path):
            return full_path
        return route_path
    return "unmatched"


class MetricsMiddleware(BaseHTTPMiddleware):
    """Record request count, latency histogram, and in-flight gauge for Prometheus."""

    def __init__(self, app: ASGIApp, registry: MetricsRegistry = metrics_registry) -> None:
        super().__init__(app)
        self._registry = registry

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path == "/metrics":
            return await call_next(request)

        self._registry.inc_in_progress()
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            duration = time.perf_counter() - start
            self._registry.dec_in_progress()
            self._registry.observe(request.method, _route_label(request), status_code, duration)


def metrics_response() -> PlainTextResponse:
    """Return Prometheus exposition payload."""
    return PlainTextResponse(
        content=metrics_registry.render_prometheus(),
        media_type=PROMETHEUS_CONTENT_TYPE,
    )
