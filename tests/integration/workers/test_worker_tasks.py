"""Integration tests for Celery background compression tasks and batch orchestration."""

import uuid
from collections.abc import Generator
from pathlib import Path

import pytest
from app.core.config import get_settings
from app.database.base import Base
from app.database.models import BatchCompressionJob, BatchStatus, CompressionJob, JobStatus
from app.services.storage_service import StorageService
from app.workers import executor as executor_module
from app.workers import tasks as tasks_module
from app.workers.celery_app import celery_app
from app.workers.tasks import compress_file_task, finalize_batch_task
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker


@pytest.fixture
def worker_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[sessionmaker[Session], StorageService]]:
    """Provide an isolated SQLite DB, StorageService, and eager Celery config."""
    db_path = tmp_path / "worker_test.db"
    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(engine, expire_on_commit=False)

    storage = StorageService(base_dir=tmp_path / "worker_storage")

    monkeypatch.setattr(tasks_module, "sync_session_maker", session_factory)
    monkeypatch.setattr(executor_module, "get_storage_service", lambda: storage)

    prev_eager = celery_app.conf.task_always_eager
    prev_prop = celery_app.conf.task_eager_propagates
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = False

    try:
        yield session_factory, storage
    finally:
        celery_app.conf.task_always_eager = prev_eager
        celery_app.conf.task_eager_propagates = prev_prop
        Base.metadata.drop_all(engine)
        engine.dispose()


def _create_job(
    session_factory: sessionmaker[Session],
    storage: StorageService,
    content: bytes,
    filename: str,
    file_format: str,
    batch_id: uuid.UUID | None = None,
    options: dict | None = None,
) -> CompressionJob:
    raw_ref, _ = storage.save_file(content, filename=filename, is_output=False)
    with session_factory() as session:
        job = CompressionJob(
            batch_id=batch_id,
            original_file_reference=raw_ref,
            original_filename=filename,
            original_size=len(content),
            file_format=file_format,
            compression_preset="balanced",
            status=JobStatus.PENDING,
            job_metadata={"options": options or {}},
        )
        session.add(job)
        session.commit()
        session.refresh(job)
        return job


def test_compress_file_task_image_success(
    worker_env: tuple[sessionmaker[Session], StorageService],
    sample_rgb_bytes: bytes,
) -> None:
    session_factory, storage = worker_env
    job = _create_job(
        session_factory,
        storage,
        sample_rgb_bytes,
        "photo.jpg",
        "jpeg",
        options={"target_format": "webp", "max_dimension": 400},
    )

    result = compress_file_task.apply(args=[str(job.id)]).get()
    assert result["status"] == "COMPLETED"
    assert result["output_size"] > 0

    with session_factory() as session:
        updated = session.get(CompressionJob, job.id)
        assert updated is not None
        assert updated.status == JobStatus.COMPLETED
        assert updated.output_file_reference is not None
        assert updated.finished_at is not None
        assert updated.job_metadata["output_format"] == "webp"
        out_bytes = storage.read_file(updated.output_file_reference)
        assert out_bytes.startswith(b"RIFF")
        assert out_bytes[8:12] == b"WEBP"


def test_compress_file_task_pdf_success(
    worker_env: tuple[sessionmaker[Session], StorageService],
    sample_text_pdf_bytes: bytes,
) -> None:
    session_factory, storage = worker_env
    job = _create_job(session_factory, storage, sample_text_pdf_bytes, "doc.pdf", "pdf")

    result = compress_file_task.apply(args=[str(job.id)]).get()
    assert result["status"] == "COMPLETED"
    assert result["output_size"] > 0


def test_compress_file_task_idempotent_when_completed(
    worker_env: tuple[sessionmaker[Session], StorageService],
    sample_rgb_bytes: bytes,
) -> None:
    session_factory, storage = worker_env
    job = _create_job(session_factory, storage, sample_rgb_bytes, "photo.jpg", "jpeg")

    first = compress_file_task.apply(args=[str(job.id)]).get()
    second = compress_file_task.apply(args=[str(job.id)]).get()
    assert first["status"] == "COMPLETED"
    assert second["status"] == "COMPLETED"
    assert second["output_size"] == first["output_size"]


def test_compress_file_task_missing_job(
    worker_env: tuple[sessionmaker[Session], StorageService],
) -> None:
    random_id = str(uuid.uuid4())
    result = compress_file_task.apply(args=[random_id]).get()
    assert result["status"] == "NOT_FOUND"


def test_compress_file_task_permanent_error_isolated(
    worker_env: tuple[sessionmaker[Session], StorageService],
) -> None:
    session_factory, storage = worker_env
    corrupt_bytes = b"\xff\xd8\xff" + b"corrupted-jpeg-payload"
    job = _create_job(session_factory, storage, corrupt_bytes, "broken.jpg", "jpeg")

    result = compress_file_task.apply(args=[str(job.id)]).get()
    assert result["status"] == "FAILED"
    assert "error" in result

    with session_factory() as session:
        updated = session.get(CompressionJob, job.id)
        assert updated is not None
        assert updated.status == JobStatus.FAILED
        assert updated.error_message is not None
        assert updated.finished_at is not None


def test_compress_file_task_transient_error_retries_and_recovers(
    worker_env: tuple[sessionmaker[Session], StorageService],
    sample_rgb_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_factory, storage = worker_env
    monkeypatch.setattr(get_settings(), "CELERY_RETRY_BACKOFF_BASE", 0)
    job = _create_job(session_factory, storage, sample_rgb_bytes, "flaky.jpg", "jpeg")

    original_read = storage.read_file
    attempts = {"count": 0}

    def flaky_read(ref: str) -> bytes:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise OSError("Temporary storage I/O hiccup")
        return original_read(ref)

    monkeypatch.setattr(storage, "read_file", flaky_read)

    result = compress_file_task.apply(args=[str(job.id)]).get()
    assert attempts["count"] == 2
    assert result["status"] == "COMPLETED"


def test_compress_file_task_transient_error_exhausted_marks_failed(
    worker_env: tuple[sessionmaker[Session], StorageService],
    sample_rgb_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_factory, storage = worker_env
    monkeypatch.setattr(get_settings(), "CELERY_MAX_RETRIES", 1)
    monkeypatch.setattr(get_settings(), "CELERY_RETRY_BACKOFF_BASE", 0)
    job = _create_job(session_factory, storage, sample_rgb_bytes, "dead_io.jpg", "jpeg")

    def always_fail(ref: str) -> bytes:
        raise OSError("Persistent disk failure")

    monkeypatch.setattr(storage, "read_file", always_fail)

    result = compress_file_task.apply(args=[str(job.id)]).get()
    assert result["status"] == "FAILED"
    assert "Transient storage read error" in result["error"]

    with session_factory() as session:
        updated = session.get(CompressionJob, job.id)
        assert updated is not None
        assert updated.status == JobStatus.FAILED


def test_batch_failure_isolation_and_finalization_partial(
    worker_env: tuple[sessionmaker[Session], StorageService],
    sample_rgb_bytes: bytes,
    sample_text_pdf_bytes: bytes,
) -> None:
    session_factory, storage = worker_env

    with session_factory() as session:
        batch = BatchCompressionJob(total_files=3, status=BatchStatus.PENDING, shared_settings={})
        session.add(batch)
        session.commit()
        session.refresh(batch)
        batch_id = batch.id

    j1 = _create_job(session_factory, storage, sample_rgb_bytes, "ok1.jpg", "jpeg", batch_id)
    j2 = _create_job(session_factory, storage, b"not-valid-file-data", "bad.jpg", "jpeg", batch_id)
    j3 = _create_job(session_factory, storage, sample_text_pdf_bytes, "ok2.pdf", "pdf", batch_id)

    task_results = [
        compress_file_task.apply(args=[str(j1.id)]).get(),
        compress_file_task.apply(args=[str(j2.id)]).get(),
        compress_file_task.apply(args=[str(j3.id)]).get(),
    ]
    summary = finalize_batch_task.apply(args=[task_results, str(batch_id)]).get()

    assert summary["status"] == "PARTIAL"
    assert summary["total_files"] == 3
    assert summary["completed_files"] == 2
    assert summary["failed_files"] == 1
    assert summary["task_results_count"] == 3

    with session_factory() as session:
        final_batch = session.get(BatchCompressionJob, batch_id)
        assert final_batch is not None
        assert final_batch.status == BatchStatus.PARTIAL
        assert final_batch.finished_at is not None
        assert final_batch.aggregate_original_size > 0
        assert final_batch.aggregate_compressed_size > 0


def test_batch_all_failed_status(
    worker_env: tuple[sessionmaker[Session], StorageService],
) -> None:
    session_factory, storage = worker_env

    with session_factory() as session:
        batch = BatchCompressionJob(total_files=2, status=BatchStatus.PENDING, shared_settings={})
        session.add(batch)
        session.commit()
        session.refresh(batch)
        batch_id = batch.id

    j1 = _create_job(session_factory, storage, b"bad-1-payload", "bad1.jpg", "jpeg", batch_id)
    j2 = _create_job(session_factory, storage, b"bad-2-payload", "bad2.jpg", "jpeg", batch_id)

    task_results = [
        compress_file_task.apply(args=[str(j1.id)]).get(),
        compress_file_task.apply(args=[str(j2.id)]).get(),
    ]
    summary = finalize_batch_task.apply(args=[task_results, str(batch_id)]).get()

    assert summary["status"] == "FAILED"
    assert summary["completed_files"] == 0
    assert summary["failed_files"] == 2
