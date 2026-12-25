"""Unit tests for engine, parser, filename, storage, and Celery eager edge cases."""

import io
import zipfile
from pathlib import Path

import pytest
from app.core.config import get_settings
from app.engines.base import CompressionOptions, ImageFormat
from app.engines.exceptions import CorruptImageError
from app.engines.image.processor import ImageCompressionEngine
from app.engines.optimizer import build_compression_options, parse_target_size
from app.services.compression_service import build_output_filename, sanitize_filename
from app.services.storage_service import StorageService
from app.workers.celery_app import create_celery_app
from PIL import Image


@pytest.mark.parametrize("bad_val", [0, -100, True, False, "0", "0KB", "-5KB", "0MB", "nanKB"])
def test_parse_target_size_rejects_non_positive_and_invalid(bad_val: str | int | bool) -> None:
    with pytest.raises(ValueError):
        parse_target_size(bad_val)  # type: ignore[arg-type]


def test_build_compression_options_accepts_jpg_alias() -> None:
    opts = build_compression_options(target_format="jpg", target_size="100KB")
    assert opts.target_format == ImageFormat.JPEG
    assert opts.target_size_bytes == 100 * 1024


def test_cmyk_jpeg_to_webp_succeeds() -> None:
    cmyk_img = Image.new("CMYK", (120, 80), (0, 128, 255, 0))
    buf = io.BytesIO()
    cmyk_img.save(buf, format="JPEG")

    engine = ImageCompressionEngine()
    result = engine.compress(buf.getvalue(), CompressionOptions(target_format=ImageFormat.WEBP))
    assert result.format == "webp"
    assert result.data.startswith(b"RIFF")
    assert result.data[8:12] == b"WEBP"


def test_truncated_jpeg_raises_corrupt_image_error(sample_rgb_bytes: bytes) -> None:
    # Keep header valid while truncating pixel stream mid-scan
    truncated = sample_rgb_bytes[: max(200, len(sample_rgb_bytes) // 4)]
    engine = ImageCompressionEngine()
    with pytest.raises(CorruptImageError):
        engine.compress(truncated)


def test_sanitize_and_build_output_filename() -> None:
    assert sanitize_filename('../../evil\r\n"name.jpg') == "evilname.jpg"
    assert sanitize_filename("C:\\Users\\test\\photo.png") == "photo.png"
    assert sanitize_filename("   ") == "upload.bin"

    long_name = "a" * 300 + ".jpeg"
    sanitized = sanitize_filename(long_name)
    assert len(sanitized) == 255
    assert sanitized.endswith(".jpeg")

    assert build_output_filename("../../bad\nfile.png", "webp") == "compressed_badfile.webp"


def test_storage_service_blocks_path_traversal(tmp_path: Path) -> None:
    storage = StorageService(base_dir=tmp_path / "store")
    with pytest.raises(ValueError, match="escapes base directory"):
        storage.get_absolute_path("../outside.txt")
    with pytest.raises(ValueError, match="escapes base directory"):
        storage.get_absolute_path("/etc/passwd")

    zip_bytes = StorageService.create_zip_archive([("../../escape.txt", b"hello")])
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        assert zf.namelist() == ["escape.txt"]


def test_celery_eager_mode_defaults_to_memory_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "CELERY_TASK_ALWAYS_EAGER", True)
    monkeypatch.setattr(settings, "CELERY_BROKER_URL", None)
    monkeypatch.setattr(settings, "CELERY_RESULT_BACKEND", None)

    app = create_celery_app()
    assert app.conf.broker_url == "memory://"
    assert app.conf.result_backend == "cache+memory://"
