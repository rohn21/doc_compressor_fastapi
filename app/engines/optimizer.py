"""High-level compression optimizer coordination and helpers."""

import math
from typing import Final

from app.engines.base import CompressionOptions, CompressionPreset, ImageFormat
from app.engines.image.formats import normalize_format

STANDARD_TARGET_SIZES_KB: Final[dict[str, int]] = {
    "50KB": 50 * 1024,
    "100KB": 100 * 1024,
    "200KB": 200 * 1024,
    "500KB": 500 * 1024,
}


def parse_target_size(size_val: str | int) -> int:
    """Parse standard target size strings (e.g. '50KB', '200KB', '1MB') or bytes int into bytes."""
    if isinstance(size_val, bool):
        raise ValueError(f"Invalid target size: {size_val}")

    if isinstance(size_val, int):
        if size_val <= 0:
            raise ValueError(f"Target size must be positive: {size_val}")
        return size_val

    cleaned = size_val.strip().upper()
    if cleaned in STANDARD_TARGET_SIZES_KB:
        return STANDARD_TARGET_SIZES_KB[cleaned]

    if cleaned.endswith("KB"):
        num = float(cleaned[:-2].strip())
        if not math.isfinite(num):
            raise ValueError(f"Target size must be finite: {size_val}")
        parsed = int(num * 1024)
    elif cleaned.endswith("MB"):
        num = float(cleaned[:-2].strip())
        if not math.isfinite(num):
            raise ValueError(f"Target size must be finite: {size_val}")
        parsed = int(num * 1024 * 1024)
    elif cleaned.endswith("B"):
        parsed = int(cleaned[:-1].strip())
    else:
        parsed = int(cleaned)

    if parsed <= 0:
        raise ValueError(f"Target size must be positive: {size_val}")
    return parsed


def build_compression_options(
    preset: str | CompressionPreset = CompressionPreset.BALANCED,
    target_size: str | int | None = None,
    quality: int | None = None,
    max_dimension: int | None = None,
    target_format: str | ImageFormat | None = None,
    preserve_metadata: bool = False,
    preserve_icc: bool = True,
    strict_target_size: bool = False,
) -> CompressionOptions:
    """Helper to build validated CompressionOptions."""
    parsed_preset = CompressionPreset(preset) if isinstance(preset, str) else preset
    parsed_target_size = parse_target_size(target_size) if target_size is not None else None
    parsed_format: ImageFormat | None
    if isinstance(target_format, str):
        cleaned_fmt = target_format.strip().lower().lstrip(".")
        parsed_format = ImageFormat.PDF if cleaned_fmt == "pdf" else normalize_format(target_format)
    else:
        parsed_format = target_format

    return CompressionOptions(
        preset=parsed_preset,
        target_size_bytes=parsed_target_size,
        quality=quality,
        max_dimension=max_dimension,
        target_format=parsed_format,
        preserve_metadata=preserve_metadata,
        preserve_icc=preserve_icc,
        strict_target_size=strict_target_size,
    )
