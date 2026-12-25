"""Compression jobs API endpoints."""

import asyncio
import mimetypes
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_compression_service,
    get_db_session,
    get_storage,
    read_upload_bounded,
)
from app.core.config import get_settings
from app.core.http import build_content_disposition
from app.core.security import require_api_key
from app.database.models import JobStatus
from app.engines.base import CompressionPreset
from app.schemas.job import JobResponse
from app.services.compression_service import CompressionService, build_output_filename
from app.services.job_service import JobService
from app.services.storage_service import StorageService

router = APIRouter()


@router.post(
    "/jobs/",
    response_model=JobResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit Single Compression Job",
)
async def create_compression_job(
    file: UploadFile,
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
) -> JobResponse:
    """Upload an image or PDF file to compress synchronously or via Celery workers."""
    active_settings = get_settings()
    if active_settings.ENVIRONMENT == "production" and async_mode is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Synchronous compression is disabled in production; use async_mode=true.",
        )

    max_bytes = active_settings.MAX_FILE_SIZE_MB * 1024 * 1024
    content = await read_upload_bounded(file, max_bytes, active_settings.MAX_FILE_SIZE_MB)
    filename = file.filename or "upload.bin"

    use_async = (
        True
        if active_settings.ENVIRONMENT == "production" and async_mode is None
        else (async_mode if async_mode is not None else active_settings.CELERY_ENABLED)
    )
    if use_async:
        job = await compression_service.enqueue_single_file(
            session=session,
            content=content,
            filename=filename,
            preset=preset,
            target_size=target_size,
            quality=quality,
            max_dimension=max_dimension,
            target_format=target_format,
            owner_key_hash=owner_key_hash,
        )
        response.status_code = status.HTTP_202_ACCEPTED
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
            owner_key_hash=owner_key_hash,
        )
        # Commit before sending the 201 response so immediate follow-up GETs never 404
        # (FastAPI executes yield-dependency teardown after returning the response).
        await session.commit()

    return JobResponse.model_validate(job)


@router.get(
    "/jobs/{job_id}/",
    response_model=JobResponse,
    summary="Get Compression Job Status",
)
async def get_compression_job(
    job_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)] = None,  # type: ignore[assignment]
    owner_key_hash: Annotated[str | None, Depends(require_api_key)] = None,
) -> JobResponse:
    """Retrieve detailed status, statistics, and metadata of a compression job."""
    job = await JobService.get_job(session, job_id, owner_key_hash=owner_key_hash)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Compression job '{job_id}' not found",
        )
    return JobResponse.model_validate(job)


@router.get(
    "/jobs/{job_id}/original/",
    summary="Preview Original Input File",
)
async def preview_original_job_file(
    job_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)] = None,  # type: ignore[assignment]
    storage: Annotated[StorageService, Depends(get_storage)] = None,  # type: ignore[assignment]
    owner_key_hash: Annotated[str | None, Depends(require_api_key)] = None,
) -> Response:
    """Return the original uploaded file for before/after comparison."""
    job = await JobService.get_job(session, job_id, owner_key_hash=owner_key_hash)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Compression job '{job_id}' not found",
        )

    if not job.original_file_reference:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Original file is not available for job '{job_id}'",
        )

    try:
        content = await asyncio.to_thread(storage.read_file, job.original_file_reference)
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The original file was not found on storage",
        ) from None

    media_type, _ = mimetypes.guess_type(job.original_filename)
    media_type = media_type or "application/octet-stream"
    headers = {
        "Content-Disposition": build_content_disposition(
            job.original_filename, disposition="inline"
        ),
        "Content-Length": str(len(content)),
    }
    return Response(content=content, media_type=media_type, headers=headers)


@router.get(
    "/jobs/{job_id}/download/",
    summary="Download Compressed Output File",
)
async def download_compressed_job(
    job_id: uuid.UUID,
    inline: bool = False,
    session: Annotated[AsyncSession, Depends(get_db_session)] = None,  # type: ignore[assignment]
    storage: Annotated[StorageService, Depends(get_storage)] = None,  # type: ignore[assignment]
    owner_key_hash: Annotated[str | None, Depends(require_api_key)] = None,
) -> Response:
    """Download the compressed file result for a completed job."""
    job = await JobService.get_job(session, job_id, owner_key_hash=owner_key_hash)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Compression job '{job_id}' not found",
        )

    if job.status != JobStatus.COMPLETED or not job.output_file_reference:
        detail_msg = (
            f"Job '{job_id}' has not produced an output file yet (Status: {job.status.value})"
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail_msg,
        )

    try:
        content = await asyncio.to_thread(storage.read_file, job.output_file_reference)
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The output file was not found on storage",
        ) from None

    # Derive output filename and MIME type from actual output format
    output_format = job.job_metadata.get("output_format") if job.job_metadata else None
    filename = build_output_filename(job.original_filename, output_format)
    media_type, _ = mimetypes.guess_type(filename)
    media_type = media_type or "application/octet-stream"

    disposition = "inline" if inline else "attachment"
    headers = {
        "Content-Disposition": build_content_disposition(filename, disposition=disposition),
        "Content-Length": str(len(content)),
    }

    return Response(content=content, media_type=media_type, headers=headers)
