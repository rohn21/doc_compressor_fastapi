"""Independent format conversion engine (Images, PDF, DOCX).

Completely decoupled from FastAPI/SQLAlchemy/Celery for reuse anywhere.
"""

import io
import logging
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf
from docx import Document
from docx.shared import Inches
from PIL import Image

from app.engines.exceptions import (
    CorruptImageError,
    CorruptPDFError,
    DecompressionBombError,
    EncryptedPDFError,
    UnsupportedFormatError,
)
from app.engines.image.processor import MAX_SAFE_PIXELS
from app.engines.pdf.processor import MAX_SAFE_PDF_PAGES

logger = logging.getLogger(__name__)

IMAGE_FORMATS: tuple[str, ...] = ("jpeg", "png", "webp", "bmp", "tiff", "gif")
IMAGE_EXTENSION_MAP: dict[str, str] = {
    "jpeg": ".jpg",
    "jpg": ".jpg",
    "png": ".png",
    "webp": ".webp",
    "bmp": ".bmp",
    "tiff": ".tiff",
    "tif": ".tiff",
    "gif": ".gif",
}
MIME_MAP: dict[str, str] = {
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "bmp": "image/bmp",
    "tiff": "image/tiff",
    "gif": "image/gif",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "zip": "application/zip",
}

FORMAT_ALIASES: dict[str, str] = {
    "jpg": "jpeg",
    "jpeg": "jpeg",
    "png": "png",
    "webp": "webp",
    "bmp": "bmp",
    "tif": "tiff",
    "tiff": "tiff",
    "gif": "gif",
    "pdf": "pdf",
    "doc": "docx",
    "docx": "docx",
    "word": "docx",
}

SUPPORTED_CONVERSIONS: dict[str, list[str]] = {
    "jpeg": ["png", "webp", "jpeg", "bmp", "tiff", "gif", "pdf"],
    "png": ["jpeg", "webp", "png", "bmp", "tiff", "gif", "pdf"],
    "webp": ["jpeg", "png", "webp", "bmp", "tiff", "gif", "pdf"],
    "bmp": ["jpeg", "png", "webp", "tiff", "gif", "pdf"],
    "tiff": ["jpeg", "png", "webp", "bmp", "gif", "pdf"],
    "gif": ["jpeg", "png", "webp", "bmp", "tiff", "pdf"],
    "pdf": ["png", "jpeg", "webp", "docx"],
    "docx": ["pdf"],
}

_NO_ALPHA_FORMATS = frozenset({"jpeg", "bmp"})


@dataclass
class ConversionResult:
    """Standard output payload from a format conversion operation."""

    data: bytes
    filename: str
    media_type: str
    source_format: str
    target_format: str
    metadata: dict[str, Any] = field(default_factory=dict)


def normalize_conversion_format(fmt: str) -> str:
    """Normalize format alias (e.g. 'jpg' -> 'jpeg', 'word' -> 'docx')."""
    cleaned = fmt.strip().lower().lstrip(".")
    if cleaned not in FORMAT_ALIASES:
        raise UnsupportedFormatError(f"Unsupported format: '{fmt}'")
    return FORMAT_ALIASES[cleaned]


def detect_source_format(data: bytes, filename: str = "") -> str:
    """Detect source format reliably via magic bytes, then extension fallback."""
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith(b"BM"):
        return "bmp"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    # DOCX is a ZIP archive containing word/document.xml
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
                if "word/document.xml" in zf.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            pass

    ext = Path(filename).suffix.lower().lstrip(".")
    if ext in FORMAT_ALIASES:
        return FORMAT_ALIASES[ext]
    raise UnsupportedFormatError(f"Could not detect supported format for '{filename or 'file'}'")


def _prepare_pil_mode(
    img: Image.Image,
    target_format: str,
    background_color: tuple[int, int, int] = (255, 255, 255),
) -> Image.Image:
    """Normalize image color mode safely for the target image format."""
    if target_format in _NO_ALPHA_FORMATS:
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, background_color)
            bg.paste(rgba, mask=rgba.split()[3])
            return bg
        if img.mode != "RGB":
            return img.convert("RGB")
        return img

    if target_format == "webp" and img.mode not in ("RGB", "RGBA"):
        return img.convert("RGBA" if "A" in img.mode else "RGB")

    if target_format == "gif" and img.mode not in ("P", "L"):
        return img.convert("RGBA").convert("P", palette=Image.Palette.ADAPTIVE)

    if img.mode == "CMYK":
        return img.convert("RGB")

    return img


def _encode_pil_image(img: Image.Image, target_format: str, quality: int = 85) -> bytes:
    """Encode a Pillow image into the requested target format."""
    buf = io.BytesIO()
    q = max(1, min(100, quality))
    if target_format == "jpeg":
        img.save(buf, format="JPEG", quality=q, optimize=True, progressive=True)
    elif target_format == "webp":
        img.save(buf, format="WEBP", quality=q, method=4)
    elif target_format == "png":
        img.save(buf, format="PNG", optimize=True, compress_level=6)
    elif target_format == "bmp":
        img.save(buf, format="BMP")
    elif target_format == "tiff":
        img.save(buf, format="TIFF", compression="tiff_deflate")
    elif target_format == "gif":
        img.save(buf, format="GIF")
    else:
        raise UnsupportedFormatError(f"Unsupported target image format: '{target_format}'")
    return buf.getvalue()


def convert_image_format(
    data: bytes,
    target_format: str,
    stem: str = "converted",
    quality: int = 85,
    background_color: tuple[int, int, int] = (255, 255, 255),
    max_pixels: int = MAX_SAFE_PIXELS,
) -> ConversionResult:
    """Convert an image between supported raster formats."""
    target = normalize_conversion_format(target_format)
    if target not in IMAGE_FORMATS:
        raise UnsupportedFormatError(f"Target format '{target}' is not an image format")

    source = detect_source_format(data)
    if source not in IMAGE_FORMATS:
        raise UnsupportedFormatError(f"Source format '{source}' is not an image format")

    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > max_pixels:
            raise DecompressionBombError(
                f"Image resolution {img.width}x{img.height} exceeds safe limit"
            )
        img.load()
    except (DecompressionBombError, Image.DecompressionBombError) as exc:
        raise DecompressionBombError(f"Image exceeds safe pixel limit: {exc}") from exc
    except Exception as exc:
        raise CorruptImageError(f"Could not decode image: {exc}") from exc

    try:
        prepared = _prepare_pil_mode(img, target, background_color=background_color)
        out_bytes = _encode_pil_image(prepared, target, quality=quality)
        ext = IMAGE_EXTENSION_MAP[target]
        return ConversionResult(
            data=out_bytes,
            filename=f"{stem}{ext}",
            media_type=MIME_MAP[target],
            source_format=source,
            target_format=target,
            metadata={"width": prepared.width, "height": prepared.height, "quality": quality},
        )
    finally:
        img.close()


def convert_images_to_pdf(
    images: list[tuple[str, bytes]],
    stem: str = "images",
    dpi: int = 150,
    max_pixels: int = MAX_SAFE_PIXELS,
) -> ConversionResult:
    """Combine one or more raster images into a single PDF document."""
    if not images:
        raise CorruptImageError("No images provided for PDF conversion")

    pil_pages: list[Image.Image] = []
    try:
        for name, raw in images:
            try:
                img = Image.open(io.BytesIO(raw))
                if img.width * img.height > max_pixels:
                    raise DecompressionBombError(
                        f"Image '{name}' ({img.width}x{img.height}) exceeds safe pixel limit"
                    )
                img.load()
            except (DecompressionBombError, Image.DecompressionBombError) as exc:
                raise DecompressionBombError(str(exc)) from exc
            except Exception as exc:
                raise CorruptImageError(f"Could not decode image '{name}': {exc}") from exc

            rgb = _prepare_pil_mode(img, "jpeg")
            pil_pages.append(rgb.copy())
            img.close()

        buf = io.BytesIO()
        first, rest = pil_pages[0], pil_pages[1:]
        first.save(
            buf,
            format="PDF",
            resolution=max(72, min(300, dpi)),
            save_all=bool(rest),
            append_images=rest,
        )
        return ConversionResult(
            data=buf.getvalue(),
            filename=f"{stem}.pdf",
            media_type=MIME_MAP["pdf"],
            source_format="image",
            target_format="pdf",
            metadata={"page_count": len(pil_pages), "dpi": dpi},
        )
    finally:
        for page in pil_pages:
            page.close()


def convert_pdf_to_images(
    data: bytes,
    target_format: str = "png",
    stem: str = "document",
    dpi: int = 150,
    quality: int = 85,
    max_pages: int = MAX_SAFE_PDF_PAGES,
) -> ConversionResult:
    """Render each page of a PDF to the requested image format.

    Returns the image directly for a 1-page PDF, or a ZIP archive for multi-page PDFs.
    """
    target = normalize_conversion_format(target_format)
    if target not in ("png", "jpeg", "webp"):
        raise UnsupportedFormatError(f"PDF to '{target}' is not supported; use png, jpeg, or webp")

    if not data.startswith(b"%PDF"):
        raise UnsupportedFormatError("Input file is not a valid PDF")

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise CorruptPDFError(f"Cannot open PDF document: {exc}") from exc

    try:
        if doc.is_encrypted:
            raise EncryptedPDFError("Cannot convert encrypted PDF without a password.")
        page_count = len(doc)
        if page_count == 0:
            raise CorruptPDFError("PDF document has 0 pages")
        if page_count > max_pages:
            raise DecompressionBombError(
                f"PDF page count ({page_count}) exceeds safe limit of {max_pages} pages"
            )

        safe_dpi = max(72, min(300, dpi))
        ext = IMAGE_EXTENSION_MAP[target]
        rendered: list[tuple[str, bytes]] = []

        for idx, page in enumerate(doc, start=1):
            pix = page.get_pixmap(dpi=safe_dpi, alpha=False)
            pil_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            prepared = _prepare_pil_mode(pil_img, target)
            rendered.append(
                (f"{stem}_page_{idx}{ext}", _encode_pil_image(prepared, target, quality))
            )

        if len(rendered) == 1:
            filename, img_bytes = rendered[0]
            return ConversionResult(
                data=img_bytes,
                filename=filename,
                media_type=MIME_MAP[target],
                source_format="pdf",
                target_format=target,
                metadata={"page_count": 1, "dpi": safe_dpi, "packaged_as_zip": False},
            )

        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name, content in rendered:
                zf.writestr(name, content)

        return ConversionResult(
            data=zip_buf.getvalue(),
            filename=f"{stem}_pages.zip",
            media_type=MIME_MAP["zip"],
            source_format="pdf",
            target_format=target,
            metadata={"page_count": page_count, "dpi": safe_dpi, "packaged_as_zip": True},
        )
    finally:
        doc.close()


def convert_pdf_to_docx(
    data: bytes,
    stem: str = "document",
    max_pages: int = MAX_SAFE_PDF_PAGES,
) -> ConversionResult:
    """Convert a PDF document into an editable DOCX file preserving text and images."""
    if not data.startswith(b"%PDF"):
        raise UnsupportedFormatError("Input file is not a valid PDF")

    try:
        pdf_doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise CorruptPDFError(f"Cannot open PDF document: {exc}") from exc

    try:
        if pdf_doc.is_encrypted:
            raise EncryptedPDFError("Cannot convert encrypted PDF without a password.")
        page_count = len(pdf_doc)
        if page_count == 0:
            raise CorruptPDFError("PDF document has 0 pages")
        if page_count > max_pages:
            raise DecompressionBombError(
                f"PDF page count ({page_count}) exceeds safe limit of {max_pages} pages"
            )

        word_doc = Document()
        extracted_images = 0

        for page_idx, page in enumerate(pdf_doc):
            if page_idx > 0:
                word_doc.add_page_break()

            blocks = page.get_text("blocks")
            for block in blocks:
                if len(block) >= 7 and block[6] == 0:
                    text = str(block[4]).strip()
                    if text:
                        word_doc.add_paragraph(text)

            for img_info in page.get_images(full=True):
                xref = img_info[0]
                try:
                    extracted = pdf_doc.extract_image(xref)
                    img_bytes = extracted.get("image")
                    if img_bytes:
                        word_doc.add_picture(io.BytesIO(img_bytes), width=Inches(5.5))
                        extracted_images += 1
                except Exception:
                    continue

        out_buf = io.BytesIO()
        word_doc.save(out_buf)
        return ConversionResult(
            data=out_buf.getvalue(),
            filename=f"{stem}.docx",
            media_type=MIME_MAP["docx"],
            source_format="pdf",
            target_format="docx",
            metadata={"page_count": page_count, "extracted_images": extracted_images},
        )
    finally:
        pdf_doc.close()


def _docx_to_pdf_libreoffice(data: bytes, stem: str) -> bytes | None:
    """Convert DOCX bytes to PDF via headless LibreOffice when installed."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None

    with tempfile.TemporaryDirectory() as tmp_dir:
        in_path = Path(tmp_dir) / f"{stem}.docx"
        out_path = Path(tmp_dir) / f"{stem}.pdf"
        in_path.write_bytes(data)

        try:
            proc = subprocess.run(
                [
                    soffice,
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    tmp_dir,
                    str(in_path),
                ],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if proc.returncode == 0 and out_path.is_file():
                return out_path.read_bytes()
            logger.warning(
                "LibreOffice conversion failed (rc=%d): %s", proc.returncode, proc.stderr
            )
        except subprocess.TimeoutExpired:
            logger.warning("LibreOffice DOCX->PDF conversion timed out")
    return None


def _docx_to_pdf_fallback(data: bytes) -> bytes:
    """Pure-Python fallback converting DOCX paragraphs and tables to PDF via PyMuPDF."""
    word_doc = Document(io.BytesIO(data))
    pdf_doc = pymupdf.open()

    margin = 54
    page_w, page_h = 595, 842  # A4 points
    y = margin
    page = pdf_doc.new_page(width=page_w, height=page_h)

    def ensure_space(needed: float) -> None:
        nonlocal page, y
        if y + needed > page_h - margin:
            page = pdf_doc.new_page(width=page_w, height=page_h)
            y = margin

    for para in word_doc.paragraphs:
        text = para.text.strip()
        if not text:
            y += 8
            continue
        style_name = (para.style.name if para.style else "") or ""
        font_size = 16 if "Heading 1" in style_name else 13 if "Heading" in style_name else 11
        rect = pymupdf.Rect(margin, y, page_w - margin, page_h - margin)
        rc = page.insert_textbox(rect, text, fontsize=font_size, fontname="helv")
        if rc < 0:
            ensure_space(page_h)
            rect = pymupdf.Rect(margin, y, page_w - margin, page_h - margin)
            rc = page.insert_textbox(rect, text, fontsize=font_size, fontname="helv")
        used = (rect.height - rc) if rc >= 0 else font_size * 1.5
        y += max(font_size * 1.4, used + 6)
        ensure_space(font_size * 1.5)

    for table in word_doc.tables:
        for row in table.rows:
            row_text = " | ".join(cell.text.strip().replace("\n", " ") for cell in row.cells)
            if row_text:
                ensure_space(18)
                page.insert_text((margin, y + 11), row_text[:120], fontsize=9, fontname="helv")
                y += 16

    out_bytes = pdf_doc.tobytes(deflate=True)
    pdf_doc.close()
    return out_bytes


def convert_docx_to_pdf(data: bytes, stem: str = "document") -> ConversionResult:
    """Convert a DOCX Word document to PDF (LibreOffice primary, PyMuPDF fallback)."""
    try:
        # Validate archive is readable DOCX before invoking LibreOffice
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            if "word/document.xml" not in zf.namelist():
                raise UnsupportedFormatError("Uploaded file is not a valid DOCX document")
    except zipfile.BadZipFile as exc:
        raise CorruptPDFError(f"Could not read DOCX archive: {exc}") from exc

    pdf_bytes = _docx_to_pdf_libreoffice(data, stem=stem)
    backend = "libreoffice"
    if pdf_bytes is None:
        pdf_bytes = _docx_to_pdf_fallback(data)
        backend = "pymupdf_fallback"

    return ConversionResult(
        data=pdf_bytes,
        filename=f"{stem}.pdf",
        media_type=MIME_MAP["pdf"],
        source_format="docx",
        target_format="pdf",
        metadata={"backend": backend},
    )


def convert_files(
    files: list[tuple[str, bytes]],
    target_format: str,
    quality: int = 85,
    dpi: int = 150,
    max_pixels: int = MAX_SAFE_PIXELS,
    max_pages: int = MAX_SAFE_PDF_PAGES,
) -> ConversionResult:
    """Dispatch conversion request to the appropriate converter."""
    if not files:
        raise CorruptImageError("No files provided for conversion")

    target = normalize_conversion_format(target_format)

    # Multi-image merge -> single PDF
    if len(files) > 1:
        if target != "pdf":
            raise UnsupportedFormatError(
                "Multiple files can only be combined when target_format is 'pdf'."
            )
        for name, raw in files:
            src = detect_source_format(raw, name)
            if src not in IMAGE_FORMATS:
                raise UnsupportedFormatError(
                    f"Cannot combine non-image file '{name}' ({src}) into a PDF."
                )
        first_stem = Path(files[0][0]).stem or "images"
        return convert_images_to_pdf(files, stem=first_stem, dpi=dpi, max_pixels=max_pixels)

    filename, raw = files[0]
    if len(raw) == 0:
        raise CorruptImageError("Uploaded file is empty (0 bytes)")

    source = detect_source_format(raw, filename)
    stem = Path(filename).stem or "converted"

    if source in IMAGE_FORMATS and target in IMAGE_FORMATS:
        return convert_image_format(
            raw,
            target_format=target,
            stem=stem,
            quality=quality,
            max_pixels=max_pixels,
        )
    if source in IMAGE_FORMATS and target == "pdf":
        return convert_images_to_pdf([(filename, raw)], stem=stem, dpi=dpi, max_pixels=max_pixels)
    if source == "pdf" and target in ("png", "jpeg", "webp"):
        return convert_pdf_to_images(
            raw,
            target_format=target,
            stem=stem,
            dpi=dpi,
            quality=quality,
            max_pages=max_pages,
        )
    if source == "pdf" and target == "docx":
        return convert_pdf_to_docx(raw, stem=stem, max_pages=max_pages)
    if source == "docx" and target == "pdf":
        return convert_docx_to_pdf(raw, stem=stem)

    raise UnsupportedFormatError(f"Conversion from '{source}' to '{target}' is not supported.")
