"""Tests for request-ID correlation, structured JSON logging, and Prometheus metrics."""

import json
import logging
import uuid

import pytest
from app.core.logging import JSONLogFormatter
from app.core.metrics import metrics_registry
from app.core.request_context import normalize_request_id, request_id_var
from httpx import AsyncClient


def test_normalize_request_id_sanitizes_untrusted_values() -> None:
    assert normalize_request_id("req-abc_123.4") == "req-abc_123.4"
    # Invalid characters or overly long headers are replaced with a fresh UUID hex
    bad = normalize_request_id("bad\r\nheader value!")
    assert len(bad) == 32
    assert bad.isalnum()
    too_long = normalize_request_id("a" * 100)
    assert len(too_long) == 32


def test_json_log_formatter_includes_request_id_and_fields() -> None:
    formatter = JSONLogFormatter()
    token = request_id_var.set("trace-42")
    try:
        record = logging.LogRecord(
            name="app.access",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="GET /api/v1/health/live -> 200 (1.23ms)",
            args=(),
            exc_info=None,
        )
        record.method = "GET"
        record.status_code = 200
        record.duration_ms = 1.23
        payload = json.loads(formatter.format(record))
        assert payload["level"] == "INFO"
        assert payload["logger"] == "app.access"
        assert payload["request_id"] == "trace-42"
        assert payload["method"] == "GET"
        assert payload["status_code"] == 200
        assert payload["duration_ms"] == 1.23
    finally:
        request_id_var.reset(token)


@pytest.mark.asyncio
async def test_request_id_echoed_and_generated(api_client: AsyncClient) -> None:
    # Incoming safe ID is echoed
    r1 = await api_client.get("/api/v1/health/live", headers={"X-Request-ID": "client-req-99"})
    assert r1.status_code == 200
    assert r1.headers["x-request-id"] == "client-req-99"

    # Missing ID generates a fresh UUID4 hex
    r2 = await api_client.get("/api/v1/health/live")
    assert r2.status_code == 200
    assert len(r2.headers["x-request-id"]) == 32


@pytest.mark.asyncio
async def test_prometheus_metrics_endpoint_uses_route_templates(
    api_client: AsyncClient,
) -> None:
    metrics_registry.reset()

    await api_client.get("/api/v1/health/live")
    # Hit a UUID route twice with different IDs; labels must collapse to the template
    await api_client.get(f"/api/v1/compression/jobs/{uuid.uuid4()}/")
    await api_client.get(f"/api/v1/compression/jobs/{uuid.uuid4()}/")

    res = await api_client.get("/metrics")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/plain; version=0.0.4")
    body = res.text

    assert "# TYPE http_requests_total counter" in body
    assert "# TYPE http_request_duration_seconds histogram" in body
    assert "# TYPE http_requests_in_progress gauge" in body
    assert 'path="/api/v1/health/live",status="200"} 1' in body
    assert 'path="/api/v1/compression/jobs/{job_id}/",status="404"} 2' in body
