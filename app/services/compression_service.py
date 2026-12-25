"""Coordination service combining storage, database jobs, and compression engines."""

import asyncio
import logging
import uuid
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import FileTooLargeError, TaskDispatchError
from app.database.models import CompressionJob
from app.engines.base import CompressionOptions, CompressionPreset, ImageFormat
from app.engines.exceptions import (
    CompressionError,
    CorruptImageError,
    CorruptPDFError,
    EncryptedPDFError,
    TargetSizeUnachievableError,
    UnsupportedFormatError,
)
from app.engines.image.formats import detect_image_format, normalize_format
from app.engines.optimizer import parse_target_size
from app.engines.registry import get_engine_registry
from app.schemas.job import JobCreate
from app.services.batch_service import BatchService
from app.services.job_service import JobService
from app.services.storage_service import StorageService, get_storage_service

logger = logging.getLogger(__name__)

FORMAT_TO_EXTENSION: dict[str, str] = {
    "jpeg": ".jpg",
    "jpg": ".jpg",
    "png": ".png",
    "webp": ".webp",
    "pdf": ".pdf",
}


MAX_FILENAME_LENGTH = 255


def sanitize_filename(filename: str | None, max_length: int = MAX_FILENAME_LENGTH) -> str:
    """Strip path segments, quotes, and control chars; enforce max length preserving suffix."""
    raw = (filename or "").replace("\\", "/")
    base = Path(raw).name
    cleaned = "".join(ch for ch in base if ord(ch) >= 32 and ch not in {'"', "\x7f"}).strip()
    if cleaned in ("", ".", ".."):
        cleaned = "upload.bin"

    if len(cleaned) <= max_length:
        return cleaned

    p = Path(cleaned)
    suffix = p.suffix[:32]
    stem_limit = max(1, max_length - len(suffix))
    return f"{p.stem[:stem_limit]}{suffix}"


def build_output_filename(original_filename: str, output_format: str | None = None) -> str:
    """Build sanitized output filename preserving stem and applying output format extension."""
    safe_original = sanitize_filename(original_filename)
    path = Path(safe_original)
    ext = FORMAT_TO_EXTENSION.get((output_format or "").lower())
    if ext:
        return sanitize_filename(f"compressed_{path.stem}{ext}")
    return sanitize_filename(f"compressed_{safe_original}")


class CompressionService:
    """Coordinates file ingestion, engine compression, storage, and persistence."""

    def __init__(self, storage: StorageService | None = None) -> None:
        self.storage = storage or get_storage_service()
        self.registry = get_engine_registry()
        self.settings = get_settings()

    @staticmethod
    def validate_shared_options(
        preset: str | CompressionPreset = CompressionPreset.BALANCED,
        target_size: str | int | None = None,
        quality: int | None = None,
        max_dimension: int | None = None,
        target_format: str | None = None,
    ) -> tuple[CompressionPreset, int | None, str | None]:
        """Validate shared compression options independent of individual file content."""
        parsed_preset = CompressionPreset(preset) if isinstance(preset, str) else preset
        parsed_target_size = parse_target_size(target_size) if target_size is not None else None

        if quality is not None and not (1 <= quality <= 100):
            raise ValueError(f"quality must be between 1 and 100, got {quality}")
        if max_dimension is not None and max_dimension < 1:
            raise ValueError(f"max_dimension must be at least 1, got {max_dimension}")

        normalized_target_format: str | None = None
        if target_format is not None:
            cleaned = target_format.strip().lower().lstrip(".")
            if cleaned == "pdf":
                normalized_target_format = "pdf"
            else:
                normalized_target_format = normalize_format(target_format).value

        return parsed_preset, parsed_target_size, normalized_target_format

    async def create_failed_job(
        self,
        session: AsyncSession,
        filename: str,
        file_size: int,
        error_message: str,
        preset: str | CompressionPreset | None = None,
        target_size: int | None = None,
        batch_id: uuid.UUID | None = None,
        owner_key_hash: str | None = None,
    ) -> CompressionJob:
        """Persist a FAILED CompressionJob without writing invalid bytes to storage."""
        safe_filename = sanitize_filename(filename)
        ext = Path(safe_filename).suffix.lower().lstrip(".") or "unknown"
        preset_val = preset.value if isinstance(preset, CompressionPreset) else preset
        job = await JobService.create_job(
            session,
            JobCreate(
                batch_id=batch_id,
                owner_key_hash=owner_key_hash,
                original_file_reference="",
                original_filename=safe_filename,
                original_size=max(0, file_size),
                file_format=ext[:32],
                compression_preset=preset_val,
                target_size=target_size,
            ),
        )
        failed_job = await JobService.mark_failed(session, job.id, error_message=error_message)
        assert failed_job is not None
        return failed_job

    async def create_pending_job(
        self,
        session: AsyncSession,
        content: bytes,
        filename: str,
        preset: str | CompressionPreset = CompressionPreset.BALANCED,
        target_size: str | int | None = None,
        quality: int | None = None,
        max_dimension: int | None = None,
        target_format: str | None = None,
        batch_id: uuid.UUID | None = None,
        owner_key_hash: str | None = None,
    ) -> tuple[CompressionJob, CompressionOptions]:
        """Validate input, store raw file, and persist a PENDING CompressionJob."""
        safe_filename = sanitize_filename(filename)

        if len(content) == 0:
            raise CorruptImageError("Uploaded file is empty (0 bytes)")

        max_allowed_bytes = self.settings.MAX_FILE_SIZE_MB * 1024 * 1024
        if len(content) > max_allowed_bytes:
            raise FileTooLargeError(
                f"File size exceeds maximum allowed limit of {self.settings.MAX_FILE_SIZE_MB} MB",
                details={
                    "file_size_bytes": len(content),
                    "max_file_size_bytes": max_allowed_bytes,
                },
            )

        # 1. Validate format & engine support using magic bytes (not file extension)
        self.registry.get_engine_for_data(content)

        if content.startswith(b"%PDF"):
            detected_format = "pdf"
        else:
            try:
                detected_format = detect_image_format(content).value
            except Exception:
                ext = Path(safe_filename).suffix.lower().lstrip(".")
                try:
                    detected_format = normalize_format(ext).value
                except Exception:
                    detected_format = ext or "unknown"

        # 2. Validate and build options before persisting files
        parsed_preset, parsed_target_size, normalized_fmt = self.validate_shared_options(
            preset=preset,
            target_size=target_size,
            quality=quality,
            max_dimension=max_dimension,
            target_format=target_format,
        )
        parsed_target_format: ImageFormat | None = None
        if normalized_fmt is not None:
            if detected_format == "pdf":
                if normalized_fmt != "pdf":
                    raise UnsupportedFormatError(
                        f"Cannot convert PDF files to target format '{target_format}'"
                    )
            elif normalized_fmt == "pdf":
                raise UnsupportedFormatError(
                    f"Cannot convert {detected_format} files to target format 'pdf'"
                )
            else:
                parsed_target_format = normalize_format(normalized_fmt)

        opts = CompressionOptions(
            preset=parsed_preset,
            target_size_bytes=parsed_target_size,
            quality=quality,
            max_dimension=max_dimension,
            target_format=parsed_target_format,
            strict_target_size=False,
        )

        # 3. Store raw uploaded file
        raw_ref, _ = self.storage.save_file(content, filename=safe_filename, is_output=False)

        # 4. Create initial database job record in PENDING state; clean up raw file on failure
        try:
            job_create = JobCreate(
                batch_id=batch_id,
                owner_key_hash=owner_key_hash,
                original_file_reference=raw_ref,
                original_filename=safe_filename,
                original_size=len(content),
                file_format=detected_format,
                compression_preset=parsed_preset.value if parsed_preset else None,
                target_size=parsed_target_size,
                job_metadata={
                    "options": {
                        "quality": quality,
                        "max_dimension": max_dimension,
                        "target_format": (
                            parsed_target_format.value if parsed_target_format else None
                        ),
                    }
                },
            )
            job = await JobService.create_job(session, job_create)
        except Exception:
            self.storage.delete_file(raw_ref)
            raise

        return job, opts

    async def enqueue_single_file(
        self,
        session: AsyncSession,
        content: bytes,
        filename: str,
        preset: str | CompressionPreset = CompressionPreset.BALANCED,
        target_size: str | int | None = None,
        quality: int | None = None,
        max_dimension: int | None = None,
        target_format: str | None = None,
        batch_id: uuid.UUID | None = None,
        owner_key_hash: str | None = None,
    ) -> CompressionJob:
        """Persist a PENDING job, commit it, and dispatch it to Celery workers."""
        from app.workers.tasks import dispatch_single_job

        job, _ = await self.create_pending_job(
            session=session,
            content=content,
            filename=filename,
            preset=preset,
            target_size=target_size,
            quality=quality,
            max_dimension=max_dimension,
            target_format=target_format,
            batch_id=batch_id,
            owner_key_hash=owner_key_hash,
        )
        await session.commit()
        try:
            dispatch_single_job(job.id)
        except Exception as exc:
            logger.exception("Failed to enqueue compression job %s", job.id)
            await JobService.mark_failed(
                session,
                job.id,
                error_message="Failed to enqueue compression job.",
            )
            if batch_id is not None:
                await BatchService.recalculate_batch(session, batch_id)
            await session.commit()
            raise TaskDispatchError(
                "Background worker queue is unavailable; job could not be enqueued.",
                details={"job_id": str(job.id)},
            ) from exc
        return job

    async def process_single_file(
        self,
        session: AsyncSession,
        content: bytes,
        filename: str,
        preset: str | CompressionPreset = CompressionPreset.BALANCED,
        target_size: str | int | None = None,
        quality: int | None = None,
        max_dimension: int | None = None,
        target_format: str | None = None,
        batch_id: uuid.UUID | None = None,
        owner_key_hash: str | None = None,
    ) -> CompressionJob:
        """Execute full end-to-end compression pipeline synchronously for a single file."""
        job, opts = await self.create_pending_job(
            session=session,
            content=content,
            filename=filename,
            preset=preset,
            target_size=target_size,
            quality=quality,
            max_dimension=max_dimension,
            target_format=target_format,
            batch_id=batch_id,
            owner_key_hash=owner_key_hash,
        )
        engine = self.registry.get_engine_for_data(content)

        # 5. Execute compression off the async event loop
        output_ref: str | None = None
        try:
            job = await JobService.mark_processing(session, job.id)
            assert job is not None

            result = await asyncio.to_thread(engine.compress, content, opts)

            # Store compressed output with appropriate extension
            output_filename = build_output_filename(job.original_filename, result.format)
            output_ref, _ = self.storage.save_file(
                result.data,
                filename=output_filename,
                is_output=True,
            )

            metadata_update = {**result.metadata, "output_format": result.format}

            # Update job record to COMPLETED
            job = await JobService.mark_completed(
                session,
                job_id=job.id,
                output_file_reference=output_ref,
                output_size=result.compressed_size,
                target_achieved=result.target_achieved,
                warning_message=result.warning,
                metadata_update=metadata_update,
            )
            assert job is not None

        except (
            CorruptImageError,
            CorruptPDFError,
            EncryptedPDFError,
            UnsupportedFormatError,
            TargetSizeUnachievableError,
            CompressionError,
        ) as exc:
            if output_ref is not None:
                self.storage.delete_file(output_ref)
            job = await JobService.mark_failed(session, job.id, error_message=str(exc))
            assert job is not None
        except Exception:
            if output_ref is not None:
                self.storage.delete_file(output_ref)
            logger.exception("Unexpected error compressing job %s", job.id)
            job = await JobService.mark_failed(
                session,
                job.id,
                error_message="Internal compression error.",
            )
            assert job is not None

        # 6. Recalculate parent batch if associated
        if batch_id is not None:
            await BatchService.recalculate_batch(session, batch_id)

        return job
