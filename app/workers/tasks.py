"""Celery task definitions and dispatch helpers for background compression."""

import logging
import uuid
from typing import Any

from celery import Task, chord

from app.core.config import get_settings
from app.database.session import sync_session_maker
from app.services.storage_service import get_storage_service
from app.workers.celery_app import celery_app
from app.workers.executor import (
    TransientWorkerError,
    execute_compression_job_sync,
    mark_job_failed_sync,
    recalculate_batch_sync,
)

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    name="app.workers.tasks.compress_file_task",
    acks_late=True,
)
def compress_file_task(self: Task, job_id: str) -> dict[str, Any]:
    """Compress a single persisted CompressionJob asynchronously.

    Transient infrastructure errors trigger exponential-backoff retries up to
    CELERY_MAX_RETRIES. Permanent compression/format errors are isolated and
    recorded on the job without failing parent batch chords.
    """
    settings = get_settings()
    parsed_job_id = uuid.UUID(job_id)

    with sync_session_maker() as session:
        try:
            return execute_compression_job_sync(session, parsed_job_id)
        except TransientWorkerError as exc:
            max_retries = settings.CELERY_MAX_RETRIES
            if self.request.retries < max_retries:
                countdown = settings.CELERY_RETRY_BACKOFF_BASE * (2**self.request.retries)
                logger.warning(
                    "Transient error on job %s (attempt %d/%d); retrying in %ds: %s",
                    job_id,
                    self.request.retries + 1,
                    max_retries,
                    countdown,
                    exc,
                )
                raise self.retry(exc=exc, countdown=countdown, max_retries=max_retries) from exc

            logger.error(
                "Job %s exhausted %d retries with transient error: %s",
                job_id,
                max_retries,
                exc,
            )
            return mark_job_failed_sync(session, parsed_job_id, str(exc))


@celery_app.task(
    name="app.workers.tasks.finalize_batch_task",
    acks_late=True,
)
def finalize_batch_task(results: list[dict[str, Any]], batch_id: str) -> dict[str, Any]:
    """Chord callback finalizing batch status and aggregate metrics."""
    parsed_batch_id = uuid.UUID(batch_id)

    with sync_session_maker() as session:
        batch = recalculate_batch_sync(session, parsed_batch_id)
        if not batch:
            logger.warning("Batch %s not found during finalization", batch_id)
            return {"batch_id": batch_id, "status": "NOT_FOUND"}

        session.commit()
        return {
            "batch_id": str(batch.id),
            "status": batch.status.value,
            "total_files": batch.total_files,
            "completed_files": batch.completed_files,
            "failed_files": batch.failed_files,
            "task_results_count": len(results),
        }


@celery_app.task(
    name="app.workers.tasks.cleanup_expired_storage_task",
    acks_late=True,
)
def cleanup_expired_storage_task(ttl_hours: int | None = None) -> dict[str, int]:
    """Delete expired raw and compressed files based on configured TTL."""
    settings = get_settings()
    effective_ttl_hours = settings.STORAGE_TTL_HOURS if ttl_hours is None else ttl_hours
    ttl_seconds = max(0, effective_ttl_hours * 3600)
    storage = get_storage_service()
    deleted_count = storage.cleanup_expired_files(ttl_seconds=ttl_seconds)
    logger.info(
        "Storage cleanup completed: removed %d expired file(s) (ttl_hours=%d)",
        deleted_count,
        effective_ttl_hours,
    )
    return {"deleted_files": deleted_count, "ttl_hours": effective_ttl_hours}


def dispatch_single_job(job_id: uuid.UUID) -> str:
    """Enqueue a single compression job onto the Celery worker queue."""
    async_result = compress_file_task.delay(str(job_id))
    return str(async_result.id)


def dispatch_batch_jobs(batch_id: uuid.UUID, job_ids: list[uuid.UUID]) -> str:
    """Enqueue a batch of compression jobs using a Celery chord for failure-isolated fan-out."""
    if not job_ids:
        async_result = finalize_batch_task.delay([], str(batch_id))
        return str(async_result.id)
    header = [compress_file_task.s(str(jid)) for jid in job_ids]
    callback = finalize_batch_task.s(str(batch_id))
    async_result = chord(header)(callback)
    return str(async_result.id)
