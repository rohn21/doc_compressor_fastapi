"""Integration tests covering end-to-end flow hardening and failure isolation."""

import uuid
from pathlib import Path

import pytest
from app.workers import tasks as tasks_module
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_single_dispatch_failure_marks_job_failed_and_returns_503(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken_dispatch(job_id: uuid.UUID) -> str:
        raise ConnectionError("Redis broker unreachable")

    monkeypatch.setattr(tasks_module, "dispatch_single_job", broken_dispatch)

    files = {"file": ("photo.jpg", sample_rgb_bytes, "image/jpeg")}
    res = await api_client.post(
        "/api/v1/compression/jobs/", files=files, data={"async_mode": "true"}
    )
    assert res.status_code == 503
    payload = res.json()
    assert payload["error"] == "TaskDispatchError"
    job_id = payload["details"]["job_id"]

    job_res = await api_client.get(f"/api/v1/compression/jobs/{job_id}/")
    assert job_res.status_code == 200
    assert job_res.json()["status"] == "FAILED"
    assert "enqueue" in job_res.json()["error_message"].lower()


@pytest.mark.asyncio
async def test_batch_dispatch_failure_marks_batch_and_jobs_failed(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken_batch_dispatch(batch_id: uuid.UUID, job_ids: list[uuid.UUID]) -> str:
        raise ConnectionError("Redis broker unreachable")

    monkeypatch.setattr(tasks_module, "dispatch_batch_jobs", broken_batch_dispatch)

    files = [("files", ("a.jpg", sample_rgb_bytes, "image/jpeg"))]
    res = await api_client.post("/api/v1/batches/", files=files, data={"async_mode": "true"})
    assert res.status_code == 503
    batch_id = res.json()["details"]["batch_id"]

    batch_res = await api_client.get(f"/api/v1/batches/{batch_id}/")
    assert batch_res.status_code == 200
    batch = batch_res.json()
    assert batch["status"] == "FAILED"
    assert batch["failed_files"] == 1
    assert batch["saved_percentage"] == 0.0
    assert batch["jobs"][0]["status"] == "FAILED"


@pytest.mark.asyncio
async def test_batch_isolates_invalid_files_and_does_not_abort(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
) -> None:
    files = [
        ("files", ("good.jpg", sample_rgb_bytes, "image/jpeg")),
        ("files", ("bad.xyz", b"not-an-image-payload-at-all", "application/octet-stream")),
        ("files", ("empty.jpg", b"", "image/jpeg")),
    ]
    res = await api_client.post("/api/v1/batches/", files=files, data={"preset": "balanced"})
    assert res.status_code == 201
    batch = res.json()
    assert batch["status"] == "PARTIAL"
    assert batch["total_files"] == 3
    assert batch["completed_files"] == 1
    assert batch["failed_files"] == 2
    assert batch["aggregate_original_size"] == len(sample_rgb_bytes)


@pytest.mark.asyncio
async def test_batch_async_all_invalid_skips_dispatch(
    api_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = False

    def spy_dispatch(batch_id: uuid.UUID, job_ids: list[uuid.UUID]) -> str:
        nonlocal called
        called = True
        return "should-not-run"

    monkeypatch.setattr(tasks_module, "dispatch_batch_jobs", spy_dispatch)

    files = [("files", ("bad.xyz", b"garbage-data-123456", "application/octet-stream"))]
    res = await api_client.post("/api/v1/batches/", files=files, data={"async_mode": "true"})
    assert res.status_code == 201
    assert called is False
    batch = res.json()
    assert batch["status"] == "FAILED"
    assert batch["failed_files"] == 1
    assert batch["saved_percentage"] == 0.0


@pytest.mark.asyncio
async def test_batch_invalid_shared_option_leaves_no_orphan_files(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
    tmp_path: Path,
) -> None:
    files = [("files", ("good.jpg", sample_rgb_bytes, "image/jpeg"))]
    res = await api_client.post("/api/v1/batches/", files=files, data={"target_size": "0KB"})
    assert res.status_code == 422

    raw_dir = tmp_path / "test_storage" / "raw"
    assert list(raw_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_quality_and_max_dimension_bounds_rejected(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
) -> None:
    files = {"file": ("photo.jpg", sample_rgb_bytes, "image/jpeg")}
    for bad_data in [{"quality": "0"}, {"quality": "101"}, {"max_dimension": "0"}]:
        res = await api_client.post("/api/v1/compression/jobs/", files=files, data=bad_data)
        assert res.status_code == 422


@pytest.mark.asyncio
async def test_magic_bytes_override_misleading_pdf_extension(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
) -> None:
    files = {"file": ("actually_jpeg.pdf", sample_rgb_bytes, "application/pdf")}
    res = await api_client.post(
        "/api/v1/compression/jobs/",
        files=files,
        data={"preset": "balanced", "target_format": "webp"},
    )
    assert res.status_code == 201
    job = res.json()
    assert job["status"] == "COMPLETED"
    assert job["file_format"] == "jpeg"
    assert job["job_metadata"]["output_format"] == "webp"


@pytest.mark.asyncio
async def test_batch_download_returns_404_when_all_output_files_missing(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
    tmp_path: Path,
) -> None:
    files = [("files", ("photo.jpg", sample_rgb_bytes, "image/jpeg"))]
    res = await api_client.post("/api/v1/batches/", files=files)
    assert res.status_code == 201
    batch = res.json()

    # Delete compressed output from disk
    out_ref = batch["jobs"][0]["output_file_reference"]
    (tmp_path / "test_storage" / out_ref).unlink()

    dl_res = await api_client.get(f"/api/v1/batches/{batch['id']}/download/")
    assert dl_res.status_code == 404
