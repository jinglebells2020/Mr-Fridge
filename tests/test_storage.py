from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from mr_fridge.api import create_app
from mr_fridge.config import Settings
from mr_fridge.recognition import RecognitionFrame
from mr_fridge.storage import StorageRetention


def write_at(path: Path, size: int, modified_at: datetime) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    timestamp = modified_at.timestamp()
    os.utime(path, (timestamp, timestamp))
    return path


def retention(tmp_path: Path, *, cap: int = 10 * 1024 * 1024) -> StorageRetention:
    return StorageRetention(
        recording_directory=tmp_path / "recordings",
        capture_directory=tmp_path / "captures",
        database_path=tmp_path / "mr-fridge.db",
        raw_retention_minutes=15,
        hard_cap_bytes=cap,
        enforce_interval_seconds=30,
    )


def test_four_hour_equivalent_raw_ring_keeps_oldest_session_keyframes(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 7, 22, 12, tzinfo=UTC)
    manager = retention(tmp_path)
    for hour in range(4):
        session = tmp_path / "recordings" / f"session-{hour}"
        write_at(session / "keyframe.jpg", 128, now - timedelta(hours=4 - hour))
        for minute in range(60):
            write_at(
                session / "esp32" / f"frame-{minute:04d}.jpg",
                1024,
                now - timedelta(hours=4 - hour, minutes=-minute),
            )
    write_at(
        tmp_path / "recordings" / "session-3" / "consumed" / "scan-00.jpg",
        256,
        now - timedelta(hours=1),
    )

    usage = manager.enforce(now=now)

    assert usage["under_cap"] is True
    assert usage["categories"]["raw"]["files"] <= 16
    assert usage["categories"]["consumed"]["files"] == 1
    assert usage["categories"]["keyframe"]["files"] == 4
    assert (tmp_path / "recordings" / "session-0" / "keyframe.jpg").is_file()


def test_hard_cap_evicts_raw_lru_before_consumed_and_keyframes(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 7, 22, 12, tzinfo=UTC)
    manager = retention(tmp_path, cap=10 * 1024 * 1024)
    session = tmp_path / "recordings" / "session"
    write_at(session / "keyframe.jpg", 1024 * 1024, now - timedelta(hours=3))
    write_at(
        session / "consumed" / "scan.jpg",
        4 * 1024 * 1024,
        now - timedelta(hours=2),
    )
    write_at(
        session / "esp32" / "oldest.jpg",
        4 * 1024 * 1024,
        now - timedelta(minutes=10),
    )
    write_at(
        session / "esp32" / "newest.jpg",
        4 * 1024 * 1024,
        now - timedelta(minutes=5),
    )

    usage = manager.enforce(now=now)

    assert usage["managed_bytes"] <= 10 * 1024 * 1024
    assert not (session / "esp32" / "oldest.jpg").exists()
    assert (session / "consumed" / "scan.jpg").exists()
    assert (session / "keyframe.jpg").exists()


def test_usage_reports_database_and_category_breakdown(tmp_path: Path) -> None:
    manager = retention(tmp_path)
    (tmp_path / "mr-fridge.db").write_bytes(b"database")
    write_at(
        tmp_path / "recordings" / "session" / "keyframe.jpg",
        20,
        datetime.now(UTC),
    )

    usage = manager.usage()

    assert usage["database_bytes"] == 8
    assert usage["categories"]["keyframe"] == {"files": 1, "bytes": 20}
    assert usage["hard_cap_bytes"] == 10 * 1024 * 1024


def test_each_scan_retains_its_exact_consumed_frame(tmp_path: Path) -> None:
    manager = retention(tmp_path)
    source = write_at(
        tmp_path / "recordings" / "session" / "recognition" / "sample.jpg",
        64,
        datetime.now(UTC),
    )
    frame = RecognitionFrame(
        path=source,
        source="phone",
        captured_at=datetime.now(UTC),
        quality=0.8,
    )

    first = manager.retain_scan_frames("session", [frame])[0]
    second = manager.retain_scan_frames("session", [frame])[0]

    assert first.path != second.path
    assert first.path.read_bytes() == source.read_bytes()
    assert second.path.read_bytes() == source.read_bytes()


@pytest.mark.asyncio
async def test_owner_ops_endpoint_exposes_current_storage_usage(tmp_path: Path) -> None:
    settings = Settings(
        database_path=tmp_path / "api.db",
        recording_directory=tmp_path / "recordings",
        capture_directory=tmp_path / "captures",
        web_directory=tmp_path / "web",
        camera_backend="mock",
        video_backend="phone",
        vision_backend="mock",
        llm_backend="mock",
        access_token="owner",
    )
    app = create_app(settings)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="https://test"
        ) as client:
            response = await client.get(
                "/api/ops/storage",
                headers={"X-Mr-Fridge-Token": "owner"},
            )

    assert response.status_code == 200
    payload = response.json()
    assert payload["under_cap"] is True
    assert payload["raw_retention_minutes"] == 15
    assert set(payload["categories"]) == {"raw", "consumed", "keyframe"}
