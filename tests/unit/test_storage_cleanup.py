"""Unit tests for StorageService TTL cleanup and Celery maintenance task."""

import os
import time
from pathlib import Path

import pytest
from app.services.storage_service import StorageService
from app.workers import tasks as tasks_module


def test_cleanup_expired_files_removes_only_expired(tmp_path: Path) -> None:
    storage = StorageService(base_dir=tmp_path / "storage")
    old_raw_ref, old_raw_path = storage.save_file(b"old-raw", "old.jpg", is_output=False)
    fresh_raw_ref, fresh_raw_path = storage.save_file(b"fresh-raw", "fresh.jpg", is_output=False)
    old_out_ref, old_out_path = storage.save_file(b"old-out", "old.webp", is_output=True)
    fresh_out_ref, fresh_out_path = storage.save_file(b"fresh-out", "fresh.webp", is_output=True)

    now = time.time()
    two_hours_ago = now - 7200
    five_minutes_ago = now - 300

    os.utime(old_raw_path, (two_hours_ago, two_hours_ago))
    os.utime(old_out_path, (two_hours_ago, two_hours_ago))
    os.utime(fresh_raw_path, (five_minutes_ago, five_minutes_ago))
    os.utime(fresh_out_path, (five_minutes_ago, five_minutes_ago))

    deleted = storage.cleanup_expired_files(ttl_seconds=3600, now=now)
    assert deleted == 2
    assert not storage.get_absolute_path(old_raw_ref).exists()
    assert not storage.get_absolute_path(old_out_ref).exists()
    assert storage.get_absolute_path(fresh_raw_ref).exists()
    assert storage.get_absolute_path(fresh_out_ref).exists()


def test_cleanup_expired_files_disabled_when_ttl_non_positive(tmp_path: Path) -> None:
    storage = StorageService(base_dir=tmp_path / "storage")
    ref, _ = storage.save_file(b"keep-me", "keep.jpg", is_output=False)

    assert storage.cleanup_expired_files(ttl_seconds=0) == 0
    assert storage.cleanup_expired_files(ttl_seconds=-10) == 0
    assert storage.get_absolute_path(ref).exists()


def test_cleanup_expired_storage_task(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = StorageService(base_dir=tmp_path / "storage")
    _, old_path = storage.save_file(b"expired", "expired.pdf", is_output=True)
    old_ts = time.time() - 48 * 3600
    os.utime(old_path, (old_ts, old_ts))

    monkeypatch.setattr(tasks_module, "get_storage_service", lambda: storage)

    result = tasks_module.cleanup_expired_storage_task.apply(kwargs={"ttl_hours": 24}).get()
    assert result["deleted_files"] == 1
    assert result["ttl_hours"] == 24
    assert not Path(old_path).exists()
