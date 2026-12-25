"""Integration tests for async Celery task dispatch via REST API endpoints."""

import uuid

import pytest
from app.api.v1 import health as health_module
from app.core.config import get_settings
from app.workers import tasks as tasks_module
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_single_job_async_dispatch_returns_202(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dispatched: list[uuid.UUID] = []

    def fake_dispatch_single(job_id: uuid.UUID) -> str:
        dispatched.append(job_id)
        return "fake-task-id-1"

    monkeypatch.setattr(tasks_module, "dispatch_single_job", fake_dispatch_single)

    files = {"file": ("async_photo.jpg", sample_rgb_bytes, "image/jpeg")}
    data = {"preset": "balanced", "target_format": "webp", "async_mode": "true"}

    response = await api_client.post("/api/v1/compression/jobs/", files=files, data=data)
    assert response.status_code == 202
    job = response.json()

    assert job["status"] == "PENDING"
    assert job["output_size"] is None
    assert job["job_metadata"]["options"]["target_format"] == "webp"
    assert dispatched == [uuid.UUID(job["id"])]


@pytest.mark.asyncio
async def test_batch_async_dispatch_returns_202(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
    sample_text_pdf_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dispatched_batches: list[tuple[uuid.UUID, list[uuid.UUID]]] = []

    def fake_dispatch_batch(batch_id: uuid.UUID, job_ids: list[uuid.UUID]) -> str:
        dispatched_batches.append((batch_id, job_ids))
        return "fake-chord-id-1"

    monkeypatch.setattr(tasks_module, "dispatch_batch_jobs", fake_dispatch_batch)

    files = [
        ("files", ("a.jpg", sample_rgb_bytes, "image/jpeg")),
        ("files", ("b.pdf", sample_text_pdf_bytes, "application/pdf")),
    ]
    data = {"preset": "balanced", "async_mode": "true"}

    response = await api_client.post("/api/v1/batches/", files=files, data=data)
    assert response.status_code == 202
    batch = response.json()

    assert batch["status"] == "PENDING"
    assert batch["total_files"] == 2
    assert batch["completed_files"] == 0
    assert len(batch["jobs"]) == 2
    assert all(j["status"] == "PENDING" for j in batch["jobs"])

    assert len(dispatched_batches) == 1
    dispatched_batch_id, dispatched_job_ids = dispatched_batches[0]
    assert dispatched_batch_id == uuid.UUID(batch["id"])
    assert len(dispatched_job_ids) == 2


@pytest.mark.asyncio
async def test_health_check_reports_redis_when_celery_enabled(
    api_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "CELERY_ENABLED", True)

    monkeypatch.setattr(health_module, "_check_redis_connectivity", lambda _: "connected")
    ok_res = await api_client.get("/api/v1/health/")
    assert ok_res.status_code == 200
    assert ok_res.json()["status"] == "healthy"
    assert ok_res.json()["redis"] == "connected"

    monkeypatch.setattr(health_module, "_check_redis_connectivity", lambda _: "disconnected")
    fail_res = await api_client.get("/api/v1/health/")
    assert fail_res.status_code == 503
    assert fail_res.json()["status"] == "unhealthy"
    assert fail_res.json()["redis"] == "disconnected"
