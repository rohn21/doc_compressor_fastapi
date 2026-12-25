"""Integration tests for /api/v1/convert/ REST endpoints."""

import io
import zipfile

import pymupdf
import pytest
from docx import Document
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_list_supported_conversions(api_client: AsyncClient) -> None:
    res = await api_client.get("/api/v1/convert/formats/")
    assert res.status_code == 200
    data = res.json()["conversions"]
    assert "pdf" in data["jpeg"]
    assert "docx" in data["pdf"]
    assert "pdf" in data["docx"]


@pytest.mark.asyncio
async def test_convert_image_to_png_and_multi_to_pdf(
    api_client: AsyncClient,
    sample_rgb_bytes: bytes,
) -> None:
    res = await api_client.post(
        "/api/v1/convert/",
        files=[("files", ("photo.jpg", sample_rgb_bytes, "image/jpeg"))],
        data={"target_format": "png"},
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "image/png"
    assert res.headers["x-conversion-source"] == "jpeg"
    assert res.headers["x-conversion-target"] == "png"
    assert res.headers["x-conversion-filename"] == "photo.png"
    assert res.content.startswith(b"\x89PNG")

    merge_res = await api_client.post(
        "/api/v1/convert/",
        files=[
            ("files", ("one.jpg", sample_rgb_bytes, "image/jpeg")),
            ("files", ("two.jpg", sample_rgb_bytes, "image/jpeg")),
        ],
        data={"target_format": "pdf"},
    )
    assert merge_res.status_code == 200
    assert merge_res.headers["content-type"] == "application/pdf"
    with pymupdf.open(stream=merge_res.content, filetype="pdf") as doc:
        assert len(doc) == 2


@pytest.mark.asyncio
async def test_convert_pdf_to_docx_and_images_and_docx_to_pdf(
    api_client: AsyncClient,
) -> None:
    pdf = pymupdf.open()
    p1 = pdf.new_page()
    p1.insert_text((72, 72), "API PDF to DOCX Test")
    p2 = pdf.new_page()
    p2.insert_text((72, 72), "Second page")
    pdf_bytes = pdf.tobytes()
    pdf.close()

    docx_res = await api_client.post(
        "/api/v1/convert/",
        files=[("files", ("doc.pdf", pdf_bytes, "application/pdf"))],
        data={"target_format": "docx"},
    )
    assert docx_res.status_code == 200
    assert docx_res.headers["x-conversion-target"] == "docx"
    word = Document(io.BytesIO(docx_res.content))
    assert any("API PDF to DOCX Test" in p.text for p in word.paragraphs)

    img_res = await api_client.post(
        "/api/v1/convert/",
        files=[("files", ("doc.pdf", pdf_bytes, "application/pdf"))],
        data={"target_format": "webp", "dpi": "72"},
    )
    assert img_res.status_code == 200
    assert img_res.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(img_res.content), "r") as zf:
        assert sorted(zf.namelist()) == ["doc_page_1.webp", "doc_page_2.webp"]

    pdf_back = await api_client.post(
        "/api/v1/convert/",
        files=[("files", ("doc.docx", docx_res.content, "application/octet-stream"))],
        data={"target_format": "pdf"},
    )
    assert pdf_back.status_code == 200
    assert pdf_back.headers["content-type"] == "application/pdf"
    assert pdf_back.content.startswith(b"%PDF")
