"""Local and adapter-ready storage service for original and compressed files."""

import io
import tempfile
import time
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

from app.core.config import get_settings


class StorageService:
    """Handles persistence, retrieval, and packaging of files."""

    def __init__(self, base_dir: str | Path | None = None) -> None:
        settings = get_settings()
        self.base_dir = Path(base_dir or settings.LOCAL_STORAGE_DIR).resolve()
        self.raw_dir = self.base_dir / "raw"
        self.compressed_dir = self.base_dir / "compressed"
        self._ensure_directories()

    def _ensure_directories(self) -> None:
        """Ensure necessary storage directories exist."""
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.compressed_dir.mkdir(parents=True, exist_ok=True)

    def save_file(
        self,
        content: bytes,
        filename: str,
        is_output: bool = False,
    ) -> tuple[str, str]:
        """Save binary content to storage.

        Returns (internal_file_reference, storage_path).
        """
        target_dir = self.compressed_dir if is_output else self.raw_dir
        safe_name = Path(filename.replace("\\", "/")).name
        raw_ext = Path(safe_name).suffix.lower()
        ext = raw_ext if raw_ext.startswith(".") and raw_ext[1:].isalnum() else ""
        unique_name = f"{uuid.uuid4().hex}{ext}"
        dest_path = target_dir / unique_name

        dest_path.write_bytes(content)
        # Internal reference is relative or string representation
        rel_ref = str(dest_path.relative_to(self.base_dir))
        return rel_ref, str(dest_path)

    def get_absolute_path(self, reference: str) -> Path:
        """Resolve a storage reference and ensure it stays within base_dir."""
        p = Path(reference)
        resolved = p.resolve() if p.is_absolute() else (self.base_dir / p).resolve()
        if not resolved.is_relative_to(self.base_dir):
            raise ValueError(f"Storage reference escapes base directory: {reference}")
        return resolved

    def read_file(self, reference: str) -> bytes:
        """Read binary contents from a storage reference."""
        path = self.get_absolute_path(reference)
        if not path.is_file():
            raise FileNotFoundError(f"Stored file not found: {reference}")
        return path.read_bytes()

    def delete_file(self, reference: str) -> bool:
        """Delete stored file if present."""
        try:
            path = self.get_absolute_path(reference)
            if path.is_file():
                path.unlink()
                return True
        except Exception:
            pass
        return False

    def cleanup_expired_files(self, ttl_seconds: int, now: float | None = None) -> int:
        """Delete files older than ttl_seconds from raw and compressed storage directories.

        Returns the number of deleted files.
        """
        if ttl_seconds <= 0:
            return 0

        cutoff = (time.time() if now is None else now) - ttl_seconds
        deleted = 0
        for directory in (self.raw_dir, self.compressed_dir):
            if not directory.is_dir():
                continue
            for entry in directory.iterdir():
                if not entry.is_file():
                    continue
                try:
                    if entry.stat().st_mtime < cutoff:
                        entry.unlink()
                        deleted += 1
                except FileNotFoundError:
                    continue
        return deleted

    @staticmethod
    def create_zip_archive(files: list[tuple[str, bytes]]) -> bytes:
        """Create a zip archive in memory from a list of (archive_filename, file_bytes).

        Handles duplicate filenames gracefully by appending numeric counters.
        """
        buffer = io.BytesIO()
        used_names: set[str] = set()

        with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zip_file:
            for original_name, data in files:
                # Strip directory components to prevent zip-slip and handle collisions
                safe_base = Path(original_name.replace("\\", "/")).name or "file.bin"
                name = safe_base
                counter = 1
                base_stem = Path(safe_base).stem
                suffix = Path(safe_base).suffix

                while name in used_names:
                    name = f"{base_stem}_{counter}{suffix}"
                    counter += 1

                used_names.add(name)
                zip_file.writestr(name, data)

        return buffer.getvalue()

    @staticmethod
    def create_zip_file(
        files: list[tuple[str, bytes]],
        max_memory_bytes: int = 8 * 1024 * 1024,
    ) -> tempfile.SpooledTemporaryFile[bytes]:
        """Write a ZIP archive into a SpooledTemporaryFile to avoid unbounded RAM usage.

        Caller is responsible for closing the returned file object.
        """
        spooled: tempfile.SpooledTemporaryFile[bytes] = tempfile.SpooledTemporaryFile(  # noqa: SIM115
            max_size=max_memory_bytes,
            mode="w+b",
        )
        used_names: set[str] = set()

        try:
            with zipfile.ZipFile(spooled, mode="w", compression=zipfile.ZIP_DEFLATED) as zip_file:
                for original_name, data in files:
                    safe_base = Path(original_name.replace("\\", "/")).name or "file.bin"
                    name = safe_base
                    counter = 1
                    base_stem = Path(safe_base).stem
                    suffix = Path(safe_base).suffix

                    while name in used_names:
                        name = f"{base_stem}_{counter}{suffix}"
                        counter += 1

                    used_names.add(name)
                    zip_file.writestr(name, data)
            spooled.seek(0)
            return spooled
        except Exception:
            spooled.close()
            raise

    @staticmethod
    def iter_spooled_file(
        file_obj: tempfile.SpooledTemporaryFile[bytes],
        chunk_size: int = 1024 * 1024,
    ) -> Iterator[bytes]:
        """Stream bytes from a spooled file and always close it afterward."""
        try:
            while True:
                chunk = file_obj.read(chunk_size)
                if not chunk:
                    break
                yield chunk
        finally:
            file_obj.close()


# Default singleton instance
_storage_service: StorageService | None = None


def get_storage_service() -> StorageService:
    """Retrieve global storage service instance."""
    global _storage_service
    if _storage_service is None:
        _storage_service = StorageService()
    return _storage_service
