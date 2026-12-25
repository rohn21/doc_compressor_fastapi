"""Unit tests for the independent format conversion engine."""

import io
import zipfile

import pymupdf
import pytest
from app.engines.converter import (
    convert_docx_to_pdf,
    convert_files,
    convert_image_format,
    convert_images_to_pdf,
    convert_pdf_to_docx,
    convert_pdf_to_images,
)
from app.engines.converter.engine import _docx_to_pdf_fallback
from app.engines.exceptions import UnsupportedFormatError
from docx import Document
from PIL import Image


def _make_docx_bytes(text: str = "Hello Word to PDF!") -> bytes:
    doc = Document()
    doc.add_heading("Sample Title", level=1)
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_image_format_conversions(sample_rgb_bytes: bytes) -> None:
    png_res = convert_image_format(sample_rgb_bytes, "png", stem="photo")
    assert png_res.target_format == "png"
    assert png_res.filename == "photo.png"
    assert png_res.data.startswith(b"\x89PNG")

    webp_res = convert_image_format(png_res.data, "webp", stem="photo", quality=75)
    assert webp_res.target_format == "webp"
    assert webp_res.filename == "photo.webp"
    assert webp_res.data[:4] == b"RIFF" and webp_res.data[8:12] == b"WEBP"

    bmp_res = convert_image_format(webp_res.data, "bmp", stem="photo")
    assert bmp_res.target_format == "bmp"
    assert bmp_res.data.startswith(b"BM")


def test_transparent_png_to_jpeg_composites_cleanly() -> None:
    buf = io.BytesIO()
    Image.new("RGBA", (80, 60), (255, 0, 0, 128)).save(buf, format="PNG")
    res = convert_image_format(buf.getvalue(), "jpeg", stem="alpha")
    assert res.filename == "alpha.jpg"
    with Image.open(io.BytesIO(res.data)) as out:
        assert out.format == "JPEG"
        assert out.mode == "RGB"


def test_images_to_pdf_merges_multiple_pages(sample_rgb_bytes: bytes) -> None:
    res = convert_images_to_pdf(
        [("p1.jpg", sample_rgb_bytes), ("p2.jpg", sample_rgb_bytes)],
        stem="merged",
    )
    assert res.filename == "merged.pdf"
    assert res.metadata["page_count"] == 2
    assert res.data.startswith(b"%PDF")
    with pymupdf.open(stream=res.data, filetype="pdf") as doc:
        assert len(doc) == 2


def test_pdf_to_images_single_and_multipage() -> None:
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Page 1")
    one_page_pdf = doc.tobytes()

    single = convert_pdf_to_images(one_page_pdf, target_format="jpeg", stem="one")
    assert single.media_type == "image/jpeg"
    assert single.filename == "one_page_1.jpg"
    assert single.data.startswith(b"\xff\xd8\xff")

    p2 = doc.new_page()
    p2.insert_text((72, 72), "Page 2")
    two_page_pdf = doc.tobytes()
    doc.close()

    multi = convert_pdf_to_images(two_page_pdf, target_format="png", stem="multi")
    assert multi.media_type == "application/zip"
    assert multi.filename == "multi_pages.zip"
    with zipfile.ZipFile(io.BytesIO(multi.data), "r") as zf:
        assert sorted(zf.namelist()) == ["multi_page_1.png", "multi_page_2.png"]


def test_pdf_to_docx_and_docx_to_pdf_roundtrip() -> None:
    # PDF -> DOCX
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Roundtrip Document Text")
    pdf_bytes = pdf.tobytes()
    pdf.close()

    docx_res = convert_pdf_to_docx(pdf_bytes, stem="report")
    assert docx_res.filename == "report.docx"
    parsed_doc = Document(io.BytesIO(docx_res.data))
    combined = "\n".join(p.text for p in parsed_doc.paragraphs)
    assert "Roundtrip Document Text" in combined

    # DOCX -> PDF (auto-uses LibreOffice if installed, else fallback)
    src_docx = _make_docx_bytes("Converted from Word")
    pdf_res = convert_docx_to_pdf(src_docx, stem="memo")
    assert pdf_res.filename == "memo.pdf"
    assert pdf_res.data.startswith(b"%PDF")
    with pymupdf.open(stream=pdf_res.data, filetype="pdf") as out_pdf:
        assert len(out_pdf) >= 1

    # Pure-Python fallback directly
    fb_bytes = _docx_to_pdf_fallback(src_docx)
    assert fb_bytes.startswith(b"%PDF")


def test_convert_files_rejects_multi_non_pdf_target(sample_rgb_bytes: bytes) -> None:
    with pytest.raises(UnsupportedFormatError):
        convert_files(
            [("a.jpg", sample_rgb_bytes), ("b.jpg", sample_rgb_bytes)],
            target_format="png",
        )
