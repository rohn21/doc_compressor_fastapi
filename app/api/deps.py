"""FastAPI dependency providers."""

from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import FileTooLargeError
from app.database.session import get_async_session
from app.services.compression_service import CompressionService
from app.services.storage_service import StorageService, get_storage_service

UPLOAD_CHUNK_SIZE = 1024 * 1024  # 1 MiB


async def read_upload_bounded(file: UploadFile, max_bytes: int, max_mb: int) -> bytes:
    """Read an UploadFile in bounded chunks, rejecting payloads larger than max_bytes."""
    if file.size is not None and file.size > max_bytes:
        raise FileTooLargeError(
            f"File size exceeds maximum allowed limit of {max_mb} MB",
            details={"file_size_bytes": file.size, "max_file_size_bytes": max_bytes},
        )

    buffer = bytearray()
    chunk_size = min(UPLOAD_CHUNK_SIZE, max(1, max_bytes + 1))
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise FileTooLargeError(
                f"File size exceeds maximum allowed limit of {max_mb} MB",
                details={"file_size_bytes": len(buffer), "max_file_size_bytes": max_bytes},
            )
    return bytes(buffer)


async def get_db_session() -> AsyncGenerator[AsyncSession]:
    """Provide transactional database session."""
    async for session in get_async_session():
        yield session


def get_storage() -> StorageService:
    """Provide storage service instance."""
    return get_storage_service()


def get_compression_service(
    storage: Annotated[StorageService, Depends(get_storage)],
) -> CompressionService:
    """Provide compression service instance."""
    return CompressionService(storage=storage)
