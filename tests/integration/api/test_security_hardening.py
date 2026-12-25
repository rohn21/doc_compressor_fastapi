"""Integration tests for Sprint 1-4 security fixes: Unicode downloads, XFF, auth, headers."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from app.core.config import get_settings
from app.core.rate_limit import RateLimitMiddleware
from app.core.security import hash_api_key
from app.database.base import Base
from app.database.models import BatchCompressionJob, BatchStatus, CompressionJob, JobStatus
from app.main import app
from app.services.storage_service import StorageService
from app.workers import tasks as tasks_module
from httpx import AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from starlette.requests import Request


def _make_request(peer_ip: str, xff: str | None = None) -> Request:
    headers = []
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode("latin-1")))
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/compression/jobs/",
        "headers": headers,
        "client": (peer_ip, 12345),
    }
    return Request(scope)


def _find_rate_limit_middleware() -> RateLimitMiddleware:
    curr = app.middleware_stack
    while curr is not None:
        if isinstance(curr, RateLimitMiddleware):
            return curr
        curr = getattr(curr, "app", None)
    raise AssertionError("RateLimitMiddleware not found")


@pytest.mark.asyncio
async def test_unicode_filename_download_does_not_crash(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
) -> None:
    files = {"file": ("фото.jpg", sample_rgb_bytes, "image/jpeg")}
    res = await api_client.post("/api/v1/compression/jobs/", files=files)
    assert res.status_code == 201
    job_id = res.json()["id"]

    dl_res = await api_client.get(f"/api/v1/compression/jobs/{job_id}/download/")
    assert dl_res.status_code == 200
    cd = dl_res.headers["content-disposition"]
    assert "filename*=UTF-8''" in cd
    assert "%D1%84%D0%BE%D1%82%D0%BE" in cd
    assert dl_res.headers["x-content-type-options"] == "nosniff"
    assert dl_res.headers["cache-control"] == "no-store, private"


def test_rate_limit_xff_trust_and_lru_cap() -> None:
    untrusted_req = _make_request("198.51.100.5", xff="203.0.113.1")
    # Default: empty trusted list ignores spoofed XFF header
    assert RateLimitMiddleware._client_key(untrusted_req, []) == "198.51.100.5"
    # Trusted proxy walks right-to-left skipping trusted hops
    proxied_req = _make_request("10.0.0.1", xff="203.0.113.9, 198.51.100.7, 10.0.0.2")
    assert RateLimitMiddleware._client_key(proxied_req, ["10.0.0.1", "10.0.0.2"]) == "198.51.100.7"

    limiter = RateLimitMiddleware(app=MagicMock())
    for i in range(10):
        limiter._check_memory(f"client-{i}", limit=5, window=60, max_keys=3)
    assert len(limiter._hits) <= 3


@pytest.mark.asyncio
async def test_api_key_auth_and_owner_scoping(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    key_a = "key-owner-a"
    key_b = "key-owner-b"
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "API_KEYS", [])
    monkeypatch.setattr(
        settings,
        "API_KEY_HASHES",
        [hash_api_key(key_a), hash_api_key(key_b)],
    )

    files = {"file": ("owned.jpg", sample_rgb_bytes, "image/jpeg")}
    assert (await api_client.post("/api/v1/compression/jobs/", files=files)).status_code == 401
    assert (
        await api_client.post(
            "/api/v1/compression/jobs/",
            files=files,
            headers={"X-API-Key": "invalid"},
        )
    ).status_code == 401

    create_res = await api_client.post(
        "/api/v1/compression/jobs/",
        files=files,
        headers={"X-API-Key": key_a},
    )
    assert create_res.status_code == 201
    job_id = create_res.json()["id"]

    # Owner A can view and download
    assert (
        await api_client.get(
            f"/api/v1/compression/jobs/{job_id}/",
            headers={"X-API-Key": key_a},
        )
    ).status_code == 200
    assert (
        await api_client.get(
            f"/api/v1/compression/jobs/{job_id}/download/",
            headers={"X-API-Key": key_a},
        )
    ).status_code == 200

    # Owner B cannot enumerate or download Owner A's job
    assert (
        await api_client.get(
            f"/api/v1/compression/jobs/{job_id}/",
            headers={"X-API-Key": key_b},
        )
    ).status_code == 404
    assert (
        await api_client.get(
            f"/api/v1/compression/jobs/{job_id}/download/",
            headers={"X-API-Key": key_b},
        )
    ).status_code == 404

    # Public liveness probe still responds minimally without API key
    live_res = await api_client.get("/api/v1/health/live")
    assert live_res.status_code == 200
    assert live_res.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_security_headers_and_production_disallows_sync(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    health_res = await api_client.get("/api/v1/health/")
    assert health_res.status_code == 200
    assert "version" not in health_res.json()
    assert "environment" not in health_res.json()
    assert health_res.headers["x-frame-options"] == "DENY"
    assert health_res.headers["referrer-policy"] == "no-referrer"

    files = {"file": ("prod.jpg", sample_rgb_bytes, "image/jpeg")}
    sync_res = await api_client.post(
        "/api/v1/compression/jobs/",
        files=files,
        data={"async_mode": "false"},
    )
    assert sync_res.status_code == 400


@pytest.fixture
def maint_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[sessionmaker[Session], StorageService]]:
    engine = create_engine(f"sqlite:///{tmp_path / 'maint.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    storage = StorageService(base_dir=tmp_path / "maint_storage")
    monkeypatch.setattr(tasks_module, "sync_session_maker", factory)
    monkeypatch.setattr(tasks_module, "get_storage_service", lambda: storage)
    try:
        yield factory, storage
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_reap_stale_jobs_and_expire_old_records(
    maint_env: tuple[sessionmaker[Session], StorageService],
) -> None:
    factory, _ = maint_env
    old_time = datetime.now(UTC) - timedelta(hours=48)

    with factory() as session:
        batch = BatchCompressionJob(total_files=1, status=BatchStatus.PROCESSING)
        session.add(batch)
        session.flush()

        stale = CompressionJob(
            batch_id=batch.id,
            original_file_reference="raw/stale.jpg",
            original_filename="stale.jpg",
            original_size=100,
            file_format="jpeg",
            status=JobStatus.PROCESSING,
            updated_at=old_time,
        )
        done_old = CompressionJob(
            original_file_reference="raw/old.jpg",
            output_file_reference="compressed/old.jpg",
            original_filename="old.jpg",
            original_size=100,
            output_size=50,
            file_format="jpeg",
            status=JobStatus.COMPLETED,
            finished_at=old_time,
        )
        session.add_all([stale, done_old])
        session.commit()
        stale_id, done_old_id, batch_id = stale.id, done_old.id, batch.id

    reap_res = tasks_module.reap_stale_jobs_task.apply(kwargs={"max_age_seconds": 300}).get()
    assert reap_res == {"reaped_jobs": 1}

    clean_res = tasks_module.cleanup_expired_storage_task.apply(kwargs={"ttl_hours": 24}).get()
    assert clean_res["expired_jobs"] == 1

    with factory() as session:
        reaped = session.get(CompressionJob, stale_id)
        expired = session.get(CompressionJob, done_old_id)
        parent_batch = session.get(BatchCompressionJob, batch_id)
        assert reaped is not None and reaped.status == JobStatus.FAILED
        assert expired is not None and expired.status == JobStatus.EXPIRED
        assert expired.output_file_reference is None
        assert parent_batch is not None and parent_batch.status == BatchStatus.FAILED
