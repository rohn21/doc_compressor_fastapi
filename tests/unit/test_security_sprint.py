"""Unit tests for Sprint 1-4 security and hygiene fixes."""

import io
import zipfile

import pymupdf
import pytest
from app.core.config import Settings
from app.core.http import build_content_disposition
from app.core.security import hash_api_key, verify_api_key
from app.engines.exceptions import DecompressionBombError
from app.engines.image.metadata import auto_orient_image
from app.engines.image.processor import ImageCompressionEngine
from app.engines.pdf.processor import PDFCompressionEngine
from app.services.storage_service import StorageService
from PIL import Image


@pytest.mark.parametrize(
    "filename",
    [
        "compressed_фото.jpg",
        "compressed_写真.webp",
        'evil"quote;semi\r\n.png',
        "plain_ascii.pdf",
    ],
)
def test_build_content_disposition_is_latin1_safe(filename: str) -> None:
    header = build_content_disposition(filename)
    # Must encode cleanly as latin-1 so Starlette/ASGI never raises UnicodeEncodeError
    header.encode("latin-1")
    assert header.startswith('attachment; filename="')
    assert "filename*=UTF-8''" in header


def test_spooled_zip_streams_and_closes() -> None:
    spooled = StorageService.create_zip_file(
        [("a.txt", b"alpha"), ("../../b.txt", b"beta")],
        max_memory_bytes=16,
    )
    chunks = list(StorageService.iter_spooled_file(spooled, chunk_size=8))
    assert spooled.closed is True

    with zipfile.ZipFile(io.BytesIO(b"".join(chunks)), "r") as zf:
        assert zf.namelist() == ["a.txt", "b.txt"]
        assert zf.read("a.txt") == b"alpha"
        assert zf.read("b.txt") == b"beta"


def test_pdf_engine_enforces_max_pages() -> None:
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page()
    pdf_bytes = doc.tobytes()
    doc.close()

    engine = PDFCompressionEngine(max_pages=2)
    with pytest.raises(DecompressionBombError, match="page count"):
        engine.compress(pdf_bytes)


def test_image_engine_enforces_configurable_max_pixels(sample_rgb_bytes: bytes) -> None:
    engine = ImageCompressionEngine(max_pixels=100)
    with pytest.raises(DecompressionBombError):
        engine.compress(sample_rgb_bytes)


def test_auto_orient_false_without_exif_orientation() -> None:
    img = Image.new("RGB", (64, 32), (10, 20, 30))
    oriented, changed = auto_orient_image(img)
    assert changed is False
    assert oriented.size == (64, 32)


def test_verify_api_key_supports_plaintext_and_sha256_hashes() -> None:
    key_plain = "secret-key-alpha"
    key_hashed = "secret-key-beta"
    settings = Settings(
        AUTH_ENABLED=True,
        API_KEYS=[key_plain],
        API_KEY_HASHES=[hash_api_key(key_hashed)],
    )
    assert verify_api_key(key_plain, settings) == hash_api_key(key_plain)
    assert verify_api_key(key_hashed, settings) == hash_api_key(key_hashed)
    assert verify_api_key("wrong-key", settings) is None
    assert verify_api_key("", settings) is None
