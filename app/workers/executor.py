"""Synchronous job execution and batch recalculation for Celery background workers."""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import BatchCompressionJob, CompressionJob, JobStatus
from app.engines.base import CompressionOptions, CompressionPreset, ImageFormat
from app.engines.exceptions import CompressionError
from app.engines.image.formats import normalize_format
from app.engines.registry import get_engine_registry
from app.services.batch_service import apply_batch_metrics
from app.services.compression_service import build_output_filename
from app.services.storage_service import StorageService, get_storage_service

logger = logging.getLogger(__name__)


class TransientWorkerError(Exception):
    """Raised on transient infrastructure errors that should be retried by Celery."""


def recalculate_batch_sync(
    session: Session,
    batch_id: uuid.UUID,
) -> BatchCompressionJob | None:
    """Recalculate batch counts, aggregate sizes, and lifecycle status with row locking."""
    lock_stmt = (
        select(BatchCompressionJob).where(BatchCompressionJob.id == batch_id).with_for_update()
    )
    batch = session.execute(lock_stmt).scalar_one_or_none()
    if not batch:
        return None

    stmt = (
        select(CompressionJob)
        .where(CompressionJob.batch_id == batch_id)
        .order_by(CompressionJob.created_at)
    )
    jobs = list(session.execute(stmt).scalars().all())

    apply_batch_metrics(batch, jobs)
    session.flush()
    return batch


def mark_job_failed_sync(
    session: Session,
    job_id: uuid.UUID,
    error_message: str,
) -> dict[str, Any]:
    """Mark a job FAILED synchronously and update parent batch if present."""
    if not session.is_active:
        session.rollback()

    job = session.get(CompressionJob, job_id)
    if not job:
        return {"job_id": str(job_id), "status": "NOT_FOUND", "error": error_message}

    job.status = JobStatus.FAILED
    job.error_message = error_message
    job.finished_at = datetime.now(UTC)
    session.flush()

    if job.batch_id is not None:
        recalculate_batch_sync(session, job.batch_id)

    session.commit()
    return {
        "job_id": str(job.id),
        "status": JobStatus.FAILED.value,
        "error": error_message,
    }


def _build_options_from_job(job: CompressionJob) -> CompressionOptions:
    """Reconstruct CompressionOptions from a persisted CompressionJob record."""
    preset = (
        CompressionPreset(job.compression_preset)
        if job.compression_preset
        else CompressionPreset.BALANCED
    )
    stored_opts = (job.job_metadata or {}).get("options", {})
    raw_target_format = stored_opts.get("target_format")
    parsed_target_format: ImageFormat | None = None
    if raw_target_format and job.file_format != "pdf":
        parsed_target_format = normalize_format(raw_target_format)

    return CompressionOptions(
        preset=preset,
        target_size_bytes=job.target_size,
        quality=stored_opts.get("quality"),
        max_dimension=stored_opts.get("max_dimension"),
        target_format=parsed_target_format,
        strict_target_size=False,
    )


def execute_compression_job_sync(
    session: Session,
    job_id: uuid.UUID,
    storage: StorageService | None = None,
) -> dict[str, Any]:
    """Execute a queued compression job synchronously inside a worker.

    - Idempotent if the job is already COMPLETED.
    - Transitions job PENDING -> PROCESSING -> COMPLETED or FAILED.
    - Raises TransientWorkerError on retryable I/O errors.
    - Catches permanent domain/compression errors to isolate failures cleanly.
    """
    active_storage = storage or get_storage_service()
    job = session.get(CompressionJob, job_id)
    if not job:
        logger.warning("Compression job %s not found; skipping execution", job_id)
        return {"job_id": str(job_id), "status": "NOT_FOUND"}

    if job.status == JobStatus.COMPLETED:
        logger.info("Compression job %s already completed; skipping duplicate run", job_id)
        return {
            "job_id": str(job.id),
            "status": JobStatus.COMPLETED.value,
            "output_size": job.output_size,
        }

    # Transition to PROCESSING and commit so API callers observe progress
    job.status = JobStatus.PROCESSING
    if job.batch_id is not None:
        recalculate_batch_sync(session, job.batch_id)
    session.commit()

    # Read raw input file
    try:
        content = active_storage.read_file(job.original_file_reference)
    except FileNotFoundError as exc:
        logger.error("Source file missing for job %s: %s", job_id, exc)
        return mark_job_failed_sync(session, job_id, str(exc))
    except (OSError, TimeoutError, ConnectionError) as exc:
        raise TransientWorkerError(f"Transient storage read error: {exc}") from exc

    # Compress with appropriate engine
    try:
        opts = _build_options_from_job(job)
        engine = get_engine_registry().get_engine_for_data(content)
        result = engine.compress(content, options=opts)
    except CompressionError as exc:
        logger.warning("Compression failed for job %s: %s", job_id, exc)
        return mark_job_failed_sync(session, job_id, str(exc))
    except Exception:
        logger.exception("Unexpected compression error for job %s", job_id)
        return mark_job_failed_sync(session, job_id, "Internal compression error.")

    # Persist compressed output
    output_filename = build_output_filename(job.original_filename, result.format)
    try:
        output_ref, _ = active_storage.save_file(
            result.data,
            filename=output_filename,
            is_output=True,
        )
    except (OSError, TimeoutError, ConnectionError) as exc:
        raise TransientWorkerError(f"Transient storage write error: {exc}") from exc

    # Mark job COMPLETED
    job.status = JobStatus.COMPLETED
    job.output_file_reference = output_ref
    job.output_size = result.compressed_size
    job.target_achieved = result.target_achieved
    job.warning_message = result.warning
    job.finished_at = datetime.now(UTC)
    job.job_metadata = {
        **(job.job_metadata or {}),
        **result.metadata,
        "output_format": result.format,
    }
    session.flush()

    if job.batch_id is not None:
        recalculate_batch_sync(session, job.batch_id)

    session.commit()
    return {
        "job_id": str(job.id),
        "status": JobStatus.COMPLETED.value,
        "output_size": job.output_size,
        "output_file_reference": job.output_file_reference,
    }
