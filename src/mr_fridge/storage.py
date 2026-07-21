from __future__ import annotations

import shutil
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from .config import Settings
from .recognition import RecognitionFrame


@dataclass(frozen=True, slots=True)
class ManagedFile:
    path: Path
    size: int
    mtime: float
    category: str


class StorageRetention:
    """Bound media storage with a raw-frame ring and LRU hard cap."""

    def __init__(
        self,
        *,
        recording_directory: Path,
        capture_directory: Path,
        database_path: Path,
        raw_retention_minutes: int,
        hard_cap_bytes: int,
        enforce_interval_seconds: float,
    ) -> None:
        self.recording_directory = recording_directory
        self.capture_directory = capture_directory
        self.database_path = database_path
        self.raw_retention_minutes = raw_retention_minutes
        self.hard_cap_bytes = hard_cap_bytes
        self.enforce_interval_seconds = enforce_interval_seconds
        self._lock = threading.Lock()
        self._last_enforced_monotonic: float | None = None
        self._estimated_managed_bytes: int | None = None
        self._last_eviction: dict[str, Any] = {
            "files": 0,
            "bytes": 0,
            "at": None,
        }

    @classmethod
    def from_settings(cls, settings: Settings) -> StorageRetention:
        return cls(
            recording_directory=settings.recording_directory,
            capture_directory=settings.capture_directory,
            database_path=settings.database_path,
            raw_retention_minutes=settings.raw_frame_retention_minutes,
            hard_cap_bytes=settings.storage_hard_cap_bytes,
            enforce_interval_seconds=settings.storage_enforce_interval_seconds,
        )

    def _category(self, path: Path) -> str:
        if path.name == "keyframe.jpg":
            return "keyframe"
        if "consumed" in path.parts or self.capture_directory in path.parents:
            return "consumed"
        return "raw"

    def _files(self) -> list[ManagedFile]:
        files: list[ManagedFile] = []
        for root in (self.recording_directory, self.capture_directory):
            if not root.exists():
                continue
            for path in root.rglob("*"):
                if not path.is_file():
                    continue
                try:
                    stat = path.stat()
                except FileNotFoundError:
                    continue
                files.append(
                    ManagedFile(
                        path=path,
                        size=stat.st_size,
                        mtime=stat.st_mtime,
                        category=self._category(path),
                    )
                )
        return files

    @staticmethod
    def _remove_file(item: ManagedFile) -> int:
        try:
            item.path.unlink()
        except FileNotFoundError:
            return 0
        return item.size

    def _clean_empty_directories(self) -> None:
        for root in (self.recording_directory, self.capture_directory):
            if not root.exists():
                continue
            directories = sorted(
                (path for path in root.rglob("*") if path.is_dir()),
                key=lambda path: len(path.parts),
                reverse=True,
            )
            for directory in directories:
                try:
                    directory.rmdir()
                except OSError:
                    pass

    def enforce(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Apply age eviction first, then LRU eviction until below the cap."""

        reference = now or datetime.now(UTC)
        cutoff = (reference - timedelta(minutes=self.raw_retention_minutes)).timestamp()
        with self._lock:
            files = self._files()
            removed_files = 0
            removed_bytes = 0
            for item in files:
                if item.category == "raw" and item.mtime < cutoff:
                    removed = self._remove_file(item)
                    if removed:
                        removed_files += 1
                        removed_bytes += removed

            files = self._files()
            total = sum(item.size for item in files)
            # Raw data is least valuable, consumed scan evidence is next, and
            # session keyframes are evicted only if they alone exceed the cap.
            eviction_order = sorted(
                files,
                key=lambda item: (
                    {"raw": 0, "consumed": 1, "keyframe": 2}[item.category],
                    item.mtime,
                    str(item.path),
                ),
            )
            for item in eviction_order:
                if total <= self.hard_cap_bytes:
                    break
                removed = self._remove_file(item)
                if removed:
                    total -= removed
                    removed_files += 1
                    removed_bytes += removed

            self._clean_empty_directories()
            self._last_enforced_monotonic = time.monotonic()
            self._estimated_managed_bytes = total
            if removed_files:
                self._last_eviction = {
                    "files": removed_files,
                    "bytes": removed_bytes,
                    "at": reference.isoformat(),
                }
            return self.usage()

    def maybe_enforce(self, *, written_bytes: int = 0) -> None:
        if self._estimated_managed_bytes is not None:
            self._estimated_managed_bytes += max(0, written_bytes)
        last = self._last_enforced_monotonic
        over_cap = (
            self._estimated_managed_bytes is not None
            and self._estimated_managed_bytes > self.hard_cap_bytes
        )
        if (
            last is None
            or over_cap
            or time.monotonic() - last >= self.enforce_interval_seconds
        ):
            self.enforce()

    def retain_scan_frames(
        self, session_id: str, frames: list[RecognitionFrame]
    ) -> list[RecognitionFrame]:
        """Copy the exact model inputs into the protected consumed-frame tier."""

        retained: list[RecognitionFrame] = []
        scan_id = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}-{uuid4().hex[:8]}"
        destination = self.recording_directory / session_id / "consumed" / scan_id
        destination.mkdir(parents=True, exist_ok=True)
        for index, frame in enumerate(frames):
            suffix = frame.path.suffix.lower() or ".jpg"
            target = destination / f"scan-{index:02d}-{frame.source}{suffix}"
            shutil.copy2(frame.path, target)
            retained.append(
                RecognitionFrame(
                    path=target,
                    source=frame.source,
                    captured_at=frame.captured_at,
                    quality=frame.quality,
                )
            )
        self.maybe_enforce(
            written_bytes=sum(frame.path.stat().st_size for frame in retained)
        )
        return retained

    def usage(self) -> dict[str, Any]:
        # ``usage`` may be called from ``enforce`` while its non-reentrant lock
        # is held, so it intentionally performs only read-only filesystem work.
        files = self._files()
        by_category: dict[str, dict[str, int]] = {
            name: {"files": 0, "bytes": 0} for name in ("raw", "consumed", "keyframe")
        }
        for item in files:
            by_category[item.category]["files"] += 1
            by_category[item.category]["bytes"] += item.size
        managed_bytes = sum(item.size for item in files)
        volume_path = self.recording_directory.resolve()
        while not volume_path.exists() and volume_path != volume_path.parent:
            volume_path = volume_path.parent
        disk = shutil.disk_usage(volume_path)
        database_bytes = 0
        for path in (
            self.database_path,
            Path(f"{self.database_path}-wal"),
            Path(f"{self.database_path}-shm"),
        ):
            try:
                database_bytes += path.stat().st_size
            except FileNotFoundError:
                pass
        return {
            "managed_bytes": managed_bytes,
            "hard_cap_bytes": self.hard_cap_bytes,
            "under_cap": managed_bytes <= self.hard_cap_bytes,
            "percent_of_cap": round(100 * managed_bytes / self.hard_cap_bytes, 2),
            "raw_retention_minutes": self.raw_retention_minutes,
            "categories": by_category,
            "database_bytes": database_bytes,
            "filesystem": {
                "total_bytes": disk.total,
                "used_bytes": disk.used,
                "free_bytes": disk.free,
            },
            "last_eviction": dict(self._last_eviction),
        }
