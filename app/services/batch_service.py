"""Service for managing batch compression operations and status calculations."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database.models import BatchCompressionJob, BatchStatus, CompressionJob, JobStatus
from app.schemas.batch import BatchCreate


def apply_batch_metrics(batch: BatchCompressionJob, jobs: list[CompressionJob]) -> None:
    """Update batch counts, aggregate sizes (completed jobs only), and status from its jobs."""
    total = max(batch.total_files or 0, len(jobs))
    completed_jobs = [j for j in jobs if j.status == JobStatus.COMPLETED]
    completed = len(completed_jobs)
    failed = sum(1 for j in jobs if j.status == JobStatus.FAILED)
    processing = sum(1 for j in jobs if j.status == JobStatus.PROCESSING)

    batch.total_files = total
    batch.completed_files = completed
    batch.failed_files = failed

    # Aggregate only completed jobs so pending/failed files never inflate saved_percentage
    batch.aggregate_original_size = sum(j.original_size for j in completed_jobs)
    batch.aggregate_compressed_size = sum(
        j.output_size if j.output_size is not None else j.original_size for j in completed_jobs
    )

    if total == 0:
        batch.status = BatchStatus.PENDING
    elif completed == total:
        batch.status = BatchStatus.COMPLETED
        batch.finished_at = batch.finished_at or datetime.now(UTC)
    elif failed == total:
        batch.status = BatchStatus.FAILED
        batch.finished_at = batch.finished_at or datetime.now(UTC)
    elif (completed + failed) == total:
        batch.status = BatchStatus.PARTIAL
        batch.finished_at = batch.finished_at or datetime.now(UTC)
    elif processing > 0 or (completed + failed) > 0:
        batch.status = BatchStatus.PROCESSING
    else:
        batch.status = BatchStatus.PENDING


class BatchService:
    """Manages batch orchestration, persistence, and state transitions."""

    @staticmethod
    async def create_batch(
        session: AsyncSession,
        batch_data: BatchCreate,
    ) -> BatchCompressionJob:
        """Create and persist a new batch compression record."""
        batch = BatchCompressionJob(
            owner_key_hash=batch_data.owner_key_hash,
            shared_settings=batch_data.shared_settings,
            total_files=batch_data.total_files,
            status=BatchStatus.PENDING,
        )
        session.add(batch)
        await session.flush()
        return batch

    @staticmethod
    async def get_batch(
        session: AsyncSession,
        batch_id: uuid.UUID,
        load_jobs: bool = False,
        owner_key_hash: str | None = None,
    ) -> BatchCompressionJob | None:
        """Retrieve a batch record by UUID, optionally loading jobs and scoping by owner."""
        stmt = select(BatchCompressionJob).where(BatchCompressionJob.id == batch_id)
        if owner_key_hash is not None:
            stmt = stmt.where(BatchCompressionJob.owner_key_hash == owner_key_hash)
        if load_jobs:
            stmt = stmt.options(selectinload(BatchCompressionJob.jobs))

        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def recalculate_batch(
        session: AsyncSession,
        batch_id: uuid.UUID,
    ) -> BatchCompressionJob | None:
        """Recalculate batch status, counts, and aggregate file sizes from its jobs."""
        lock_stmt = (
            select(BatchCompressionJob).where(BatchCompressionJob.id == batch_id).with_for_update()
        )
        batch_res = await session.execute(lock_stmt)
        batch = batch_res.scalar_one_or_none()
        if not batch:
            return None

        # Query all jobs directly to avoid stale relationship caching in the identity map
        stmt = (
            select(CompressionJob)
            .where(CompressionJob.batch_id == batch_id)
            .order_by(CompressionJob.created_at)
        )
        result = await session.execute(stmt)
        jobs = list(result.scalars().all())

        apply_batch_metrics(batch, jobs)

        await session.flush()
        # Expire jobs collection on batch instance so any relationship access refreshes
        session.expire(batch, ["jobs"])
        return batch
