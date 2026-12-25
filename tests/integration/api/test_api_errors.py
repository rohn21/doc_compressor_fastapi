"""Tests for error handling, validation, and HTTP status codes in API."""

import uuid

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_upload_empty_file_returns_400(api_client: AsyncClient) -> None:
    files = {"file": ("empty.jpg", b"", "image/jpeg")}
    response = await api_client.post("/api/v1/compression/jobs/", files=files)
    assert response.status_code == 400
    data = response.json()
    assert "error" in data
    assert "empty" in data["detail"].lower()


@pytest.mark.asyncio
async def test_upload_unsupported_format_returns_415(api_client: AsyncClient) -> None:
    garbage = b"not-an-image-or-pdf-garbage-payload-123456789"
    files = {"file": ("unknown.xyz", garbage, "application/octet-stream")}
    response = await api_client.post("/api/v1/compression/jobs/", files=files)
    assert response.status_code == 415
    data = response.json()
    assert data["error"] == "UnsupportedFormatError"


@pytest.mark.asyncio
async def test_batch_download_nonexistent_returns_404(api_client: AsyncClient) -> None:
    random_batch = uuid.uuid4()
    response = await api_client.get(f"/api/v1/batches/{random_batch}/download/")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_invalid_preset_returns_422(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
) -> None:
    files = {"file": ("sample.jpg", sample_rgb_bytes, "image/jpeg")}
    data = {"preset": "ultra_invalid_preset"}
    response = await api_client.post("/api/v1/compression/jobs/", files=files, data=data)
    assert response.status_code == 422
    payload = response.json()
    assert payload["error"] == "ValidationError"


@pytest.mark.asyncio
async def test_invalid_target_format_returns_415(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
) -> None:
    files = {"file": ("sample.jpg", sample_rgb_bytes, "image/jpeg")}
    data = {"preset": "balanced", "target_format": "bmp"}
    response = await api_client.post("/api/v1/compression/jobs/", files=files, data=data)
    assert response.status_code == 415
    payload = response.json()
    assert payload["error"] == "UnsupportedFormatError"


@pytest.mark.asyncio
async def test_file_too_large_returns_413(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "MAX_FILE_SIZE_MB", 0)
    files = {"file": ("sample.jpg", sample_rgb_bytes, "image/jpeg")}
    response = await api_client.post("/api/v1/compression/jobs/", files=files)
    assert response.status_code == 413
    payload = response.json()
    assert payload["error"] == "FileTooLargeError"
