"""Batch compression jobs API endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_compression_service,
    get_db_session,
    get_storage,
    read_upload_bounded,
)
from app.core.config import get_settings
from app.core.exceptions import FileTooLargeError, TaskDispatchError
from app.core.http import build_content_disposition
from app.core.security import require_api_key
from app.database.models import CompressionJob, JobStatus
from app.engines.base import CompressionPreset
from app.engines.exceptions import (
    CorruptImageError,
    CorruptPDFError,
    UnsupportedFormatError,
)
from app.schemas.batch import BatchCreate, BatchResponse
from app.schemas.job import JobResponse
from app.services.batch_service import BatchService
from app.services.compression_service import CompressionService, build_output_filename
from app.services.job_service import JobService
from app.services.storage_service import StorageService

router = APIRouter()


@router.post(
    "/",
    response_model=BatchResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit Batch Compression Operation",
)
async def create_batch_compression(
    files: list[UploadFile],
    response: Response,
    preset: Annotated[str, Form()] = CompressionPreset.BALANCED.value,
    target_size: Annotated[str | None, Form()] = None,
    quality: Annotated[int | None, Form(ge=1, le=100)] = None,
    max_dimension: Annotated[int | None, Form(ge=1)] = None,
    target_format: Annotated[str | None, Form()] = None,
    async_mode: Annotated[bool | None, Form()] = None,
    session: Annotated[AsyncSession, Depends(get_db_session)] = None,  # type: ignore[assignment]
    compression_service: Annotated[CompressionService, Depends(get_compression_service)] = None,  # type: ignore[assignment]
    owner_key_hash: Annotated[str | None, Depends(require_api_key)] = None,
) -> BatchResponse:
    """Upload multiple files for batch compression with shared settings."""
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No files provided for batch upload",
        )

    active_settings = get_settings()
    if active_settings.ENVIRONMENT == "production" and async_mode is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Synchronous batch compression is disabled in production; use async_mode=true.",
        )

    if len(files) > active_settings.MAX_BATCH_FILES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Batch file count ({len(files)}) exceeds maximum limit of "
                f"{active_settings.MAX_BATCH_FILES}"
            ),
        )

    # Validate shared batch options upfront before creating records or saving files
    parsed_preset, parsed_target_size, _ = CompressionService.validate_shared_options(
        preset=preset,
        target_size=target_size,
        quality=quality,
        max_dimension=max_dimension,
        target_format=target_format,
    )

    shared_settings = {
        "preset": preset,
        "target_size": target_size,
        "quality": quality,
        "max_dimension": max_dimension,
        "target_format": target_format,
    }

    batch = await BatchService.create_batch(
        session,
        BatchCreate(
            total_files=len(files),
            shared_settings=shared_settings,
            owner_key_hash=owner_key_hash,
        ),
    )

    max_bytes = active_settings.MAX_FILE_SIZE_MB * 1024 * 1024
    use_async = (
        True
        if active_settings.ENVIRONMENT == "production" and async_mode is None
        else (async_mode if async_mode is not None else active_settings.CELERY_ENABLED)
    )
    saved_refs: list[str] = []
    job_ids: list[uuid.UUID] = []

    try:
        for file in files:
            filename = file.filename or "upload.bin"
            try:
                content = await read_upload_bounded(
                    file, max_bytes, active_settings.MAX_FILE_SIZE_MB
                )
                if use_async:
                    job, _ = await compression_service.create_pending_job(
                        session=session,
                        content=content,
                        filename=filename,
                        preset=preset,
                        target_size=target_size,
                        quality=quality,
                        max_dimension=max_dimension,
                        target_format=target_format,
                        batch_id=batch.id,
                        owner_key_hash=owner_key_hash,
                    )
                    if job.original_file_reference:
                        saved_refs.append(job.original_file_reference)
                    job_ids.append(job.id)
                else:
                    job = await compression_service.process_single_file(
                        session=session,
                        content=content,
                        filename=filename,
                        preset=preset,
                        target_size=target_size,
                        quality=quality,
                        max_dimension=max_dimension,
                        target_format=target_format,
                        batch_id=batch.id,
                        owner_key_hash=owner_key_hash,
                    )
                    if job.original_file_reference:
                        saved_refs.append(job.original_file_reference)
                    if job.output_file_reference:
                        saved_refs.append(job.output_file_reference)
            except (
                FileTooLargeError,
                CorruptImageError,
                CorruptPDFError,
                UnsupportedFormatError,
            ) as exc:
                await compression_service.create_failed_job(
                    session=session,
                    filename=filename,
                    file_size=file.size or 0,
                    error_message=str(exc),
                    preset=parsed_preset,
                    target_size=parsed_target_size,
                    batch_id=batch.id,
                    owner_key_hash=owner_key_hash,
                )

        await BatchService.recalculate_batch(session, batch.id)

        if use_async and job_ids:
            from app.workers.tasks import dispatch_batch_jobs

            await session.commit()
            try:
                dispatch_batch_jobs(batch.id, job_ids)
            except Exception as exc:
                for jid in job_ids:
                    await JobService.mark_failed(
                        session,
                        jid,
                        error_message=f"Failed to enqueue batch compression job: {exc}",
                    )
                await BatchService.recalculate_batch(session, batch.id)
                await session.commit()
                raise TaskDispatchError(
                    "Background worker queue is unavailable; batch could not be enqueued.",
                    details={"batch_id": str(batch.id)},
                ) from exc
            response.status_code = status.HTTP_202_ACCEPTED
        else:
            # Commit before sending the 201 response so immediate follow-up GETs never 404
            # (FastAPI executes yield-dependency teardown after returning the response).
            await session.commit()
    except TaskDispatchError:
        raise
    except Exception:
        for ref in saved_refs:
            compression_service.storage.delete_file(ref)
        raise

    updated_batch = await BatchService.get_batch(session, batch.id, load_jobs=True)
    assert updated_batch is not None
    return BatchResponse.model_validate(updated_batch)


@router.get(
    "/{batch_id}/",
    response_model=BatchResponse,
    summary="Get Batch Status and Aggregates",
)
async def get_batch_status(
    batch_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)] = None,  # type: ignore[assignment]
    owner_key_hash: Annotated[str | None, Depends(require_api_key)] = None,
) -> BatchResponse:
    """Retrieve aggregate statistics, progress, and status for a batch."""
    batch = await BatchService.get_batch(
        session,
        batch_id,
        load_jobs=True,
        owner_key_hash=owner_key_hash,
    )
    if not batch:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Batch '{batch_id}' not found",
        )
    return BatchResponse.model_validate(batch)


@router.get(
    "/{batch_id}/files/",
    response_model=list[JobResponse],
    summary="List Individual Files in Batch",
)
async def list_batch_files(
    batch_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)] = None,  # type: ignore[assignment]
    owner_key_hash: Annotated[str | None, Depends(require_api_key)] = None,
) -> list[JobResponse]:
    """List all individual jobs and files belonging to a specific batch."""
    batch = await BatchService.get_batch(session, batch_id, owner_key_hash=owner_key_hash)
    if not batch:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Batch '{batch_id}' not found",
        )

    stmt = (
        select(CompressionJob)
        .where(CompressionJob.batch_id == batch_id)
        .order_by(CompressionJob.created_at)
    )
    result = await session.execute(stmt)
    jobs = result.scalars().all()
    return [JobResponse.model_validate(j) for j in jobs]


@router.get(
    "/{batch_id}/download/",
    summary="Download Batch as ZIP Archive",
)
async def download_batch_archive(
    batch_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)] = None,  # type: ignore[assignment]
    storage: Annotated[StorageService, Depends(get_storage)] = None,  # type: ignore[assignment]
    owner_key_hash: Annotated[str | None, Depends(require_api_key)] = None,
) -> StreamingResponse:
    """Stream all successfully compressed files from a batch as a single ZIP archive."""
    batch = await BatchService.get_batch(
        session,
        batch_id,
        load_jobs=True,
        owner_key_hash=owner_key_hash,
    )
    if not batch:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Batch '{batch_id}' not found",
        )

    completed_jobs = [
        j for j in batch.jobs if j.status == JobStatus.COMPLETED and j.output_file_reference
    ]

    if not completed_jobs:
        detail_msg = (
            f"No completed files available to download for batch '{batch_id}' "
            f"(Status: {batch.status.value})"
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail_msg,
        )

    files_to_zip: list[tuple[str, bytes]] = []
    for job in completed_jobs:
        assert job.output_file_reference is not None
        try:
            content = storage.read_file(job.output_file_reference)
            output_format = job.job_metadata.get("output_format") if job.job_metadata else None
            archive_name = build_output_filename(job.original_filename, output_format)
            files_to_zip.append((archive_name, content))
        except FileNotFoundError:
            continue

    if not files_to_zip:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Compressed output files for batch '{batch_id}' were not found on storage",
        )

    zip_file = StorageService.create_zip_file(files_to_zip)
    zip_file.seek(0, 2)
    zip_size = zip_file.tell()
    zip_file.seek(0)
    zip_filename = f"batch_{str(batch_id)[:8]}.zip"

    headers = {
        "Content-Disposition": build_content_disposition(zip_filename),
        "Content-Length": str(zip_size),
    }

    return StreamingResponse(
        StorageService.iter_spooled_file(zip_file),
        media_type="application/zip",
        headers=headers,
    )
