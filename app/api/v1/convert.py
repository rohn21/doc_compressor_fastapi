"""Format conversion REST API endpoints (Images, PDF, DOCX)."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile, status

from app.api.deps import read_upload_bounded
from app.core.config import get_settings
from app.core.http import build_content_disposition
from app.core.security import require_api_key
from app.engines.converter import SUPPORTED_CONVERSIONS, convert_files
from app.services.compression_service import sanitize_filename

router = APIRouter()


@router.get("/formats/", summary="List Supported Format Conversions")
async def list_supported_conversions() -> dict[str, dict[str, list[str]]]:
    """Return the mapping of source formats to supported target conversion formats."""
    return {"conversions": SUPPORTED_CONVERSIONS}


@router.post("/", summary="Convert File Format")
async def convert_file(
    files: list[UploadFile],
    target_format: Annotated[str, Form()],
    quality: Annotated[int, Form(ge=1, le=100)] = 85,
    dpi: Annotated[int, Form(ge=72, le=300)] = 150,
    _owner: Annotated[str | None, Depends(require_api_key)] = None,
) -> Response:
    """Convert images, PDFs, or DOCX files to the requested target format.

    - Single image -> `jpeg`, `png`, `webp`, `bmp`, `tiff`, `gif`, or `pdf`
    - Multiple images -> single merged `pdf`
    - PDF -> `png`, `jpeg`, `webp` (ZIP when > 1 page), or `docx`
    - DOCX -> `pdf` (uses LibreOffice headless with PyMuPDF fallback)
    """
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No files provided for conversion",
        )

    settings = get_settings()
    if len(files) > settings.MAX_BATCH_FILES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File count ({len(files)}) exceeds maximum limit of {settings.MAX_BATCH_FILES}",
        )

    max_bytes = settings.MAX_FILE_SIZE_MB * 1024 * 1024
    payloads: list[tuple[str, bytes]] = []
    total_input_size = 0

    for upload in files:
        safe_name = sanitize_filename(upload.filename)
        content = await read_upload_bounded(upload, max_bytes, settings.MAX_FILE_SIZE_MB)
        total_input_size += len(content)
        payloads.append((safe_name, content))

    result = await asyncio.to_thread(
        convert_files,
        payloads,
        target_format,
        quality,
        dpi,
        settings.MAX_IMAGE_PIXELS,
        settings.MAX_PDF_PAGES,
    )

    safe_out_name = sanitize_filename(result.filename)
    headers = {
        "Content-Disposition": build_content_disposition(safe_out_name),
        "Content-Length": str(len(result.data)),
        "X-Conversion-Source": result.source_format,
        "X-Conversion-Target": result.target_format,
        "X-Conversion-Original-Size": str(total_input_size),
        "X-Conversion-Output-Size": str(len(result.data)),
        "X-Conversion-Filename": safe_out_name,
    }
    return Response(content=result.data, media_type=result.media_type, headers=headers)
