from __future__ import annotations

import asyncio
from datetime import timedelta
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from PIL import Image

from mr_fridge.api import create_app
from mr_fridge.camera_activity import CameraActivityManager, MockVideoRecorder
from mr_fridge.config import Settings
from mr_fridge.models import BoundingBox, Detection, utc_now
from mr_fridge.recognition import RecognitionFrame
from mr_fridge.vision import OpenRouterVisionClient


def settings_for(tmp_path: Path, **overrides) -> Settings:
    values = {
        "database_path": tmp_path / "camera.db",
        "capture_directory": tmp_path / "captures",
        "recording_directory": tmp_path / "recordings",
        "web_directory": tmp_path / "web",
        "camera_backend": "mock",
        "video_backend": "phone",
        "vision_backend": "mock",
        "llm_backend": "mock",
        "serial_port": None,
        "capture_delay_seconds": 0,
    }
    values.update(overrides)
    return Settings(**values)


def jpeg_frame() -> bytes:
    output = BytesIO()
    Image.new("RGB", (64, 36), "green").save(output, format="JPEG")
    return output.getvalue()


@pytest.mark.asyncio
async def test_mock_pi_recording_lifecycle_and_event_scan(tmp_path: Path) -> None:
    recorder = MockVideoRecorder()
    manager = CameraActivityManager(settings_for(tmp_path), recorder=recorder)

    started = await manager.start("door_opened")
    await asyncio.sleep(0.02)
    stopped = await manager.stop("door_closed")
    scan = await manager.scan_image()

    assert started["mode"] == "recording"
    assert started["recording_profile"] == {"width": 1920, "height": 1080, "fps": 15}
    assert stopped["mode"] == "sleep"
    assert stopped["stop_reason"] == "door_closed"
    assert recorder.active is False
    assert recorder.output_path is not None and recorder.output_path.is_file()
    assert scan is not None and scan.is_file()


@pytest.mark.asyncio
async def test_phone_frames_and_chunks_require_current_session(tmp_path: Path) -> None:
    manager = CameraActivityManager(settings_for(tmp_path))
    state = await manager.start("door_opened")
    session_id = state["session_id"]
    assert session_id

    assert await manager.accept_phone_preview("wrong", jpeg_frame()) is False
    assert await manager.accept_phone_preview(session_id, jpeg_frame()) is True
    chunk = await manager.store_phone_chunk(session_id, 1, b"video-data", ".webm")
    assert chunk is not None and chunk.read_bytes() == b"video-data"

    await manager.stop("door_closed")
    assert await manager.accept_phone_preview(session_id, jpeg_frame()) is False


@pytest.mark.asyncio
async def test_phone_and_esp32_share_the_recognition_frame_buffer(
    tmp_path: Path,
) -> None:
    manager = CameraActivityManager(
        settings_for(
            tmp_path,
            video_backend="esp32",
            recognition_sample_interval_seconds=0.25,
            recognition_frame_count=3,
        )
    )
    started = await manager.start("door_opened")
    session_id = started["session_id"]
    assert session_id

    assert await manager.accept_phone_preview(session_id, jpeg_frame()) is True
    assert await manager.store_esp32_frame(session_id, 1, jpeg_frame()) is not None
    await asyncio.sleep(0.26)
    assert await manager.accept_phone_preview(session_id, jpeg_frame()) is True

    frames = await manager.recognition_frames()
    state = manager.state()

    assert len(frames) == 3
    assert {frame.source for frame in frames} == {"phone", "esp32"}
    assert all(frame.path.is_file() for frame in frames)
    assert state["recognition"]["candidate_frames"] == 3
    assert state["recognition"]["received_frames"] == {"esp32": 1, "phone": 2}

    await manager.stop("door_closed")
    assert len(await manager.recognition_frames()) == 3


@pytest.mark.asyncio
async def test_recognition_uses_latest_state_not_sharper_preplacement_frames(
    tmp_path: Path,
) -> None:
    manager = CameraActivityManager(settings_for(tmp_path, recognition_frame_count=3))
    now = utc_now()
    frames = [
        RecognitionFrame(
            path=tmp_path / f"frame-{index}.jpg",
            source="phone",
            captured_at=now - timedelta(seconds=10 - index),
            quality=1.0 if index < 3 else 0.2,
        )
        for index in range(6)
    ]
    for frame in frames:
        frame.path.write_bytes(b"frame")
    manager._recognition_candidates = frames

    selected = await manager.recognition_frames()

    assert [frame.path.name for frame in selected] == [
        "frame-3.jpg",
        "frame-4.jpg",
        "frame-5.jpg",
    ]


@pytest.mark.asyncio
async def test_zero_session_timeout_stays_active_until_explicit_close(
    tmp_path: Path,
) -> None:
    manager = CameraActivityManager(settings_for(tmp_path, max_recording_seconds=0))

    await manager.start("door_opened")
    await asyncio.sleep(0.02)

    assert manager.state()["active"] is True
    assert manager.state()["session_timeout_seconds"] is None
    await manager.stop("door_closed")
    assert manager.state()["active"] is False


@pytest.mark.asyncio
async def test_esp32_frame_is_one_upload_for_recording_and_live_preview(
    tmp_path: Path,
) -> None:
    manager = CameraActivityManager(settings_for(tmp_path, video_backend="esp32"))
    started = await manager.start("door_opened")
    session_id = started["session_id"]
    assert session_id

    frame_path = await manager.store_esp32_frame(session_id, 7, jpeg_frame())
    state = manager.state()

    assert frame_path is not None
    assert frame_path.name == "frame-0000007.jpg"
    assert frame_path.read_bytes() == jpeg_frame()
    assert state["source"] == "esp32"
    assert state["esp32_connected"] is True
    assert state["latest_preview_source"] == "esp32"
    assert manager.latest_preview() is not None

    await manager.stop("door_closed")
    assert await manager.store_esp32_frame(session_id, 8, jpeg_frame()) is None


@pytest.mark.asyncio
async def test_esp32_camera_api_returns_event_session_and_validates_frame(
    tmp_path: Path,
) -> None:
    app = create_app(
        settings_for(
            tmp_path,
            video_backend="esp32",
            phone_camera_token="camera-secret",
            access_token="hub-secret",
        )
    )
    hub_headers = {"X-Mr-Fridge-Token": "hub-secret"}
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            event = await client.post(
                "/api/events",
                json={
                    "event": "door_opened",
                    "device_id": "esp32s3-test",
                    "door_open": True,
                    "wake_reason": "gpio",
                    "camera_sensor": "OV3660",
                },
                headers=hub_headers,
            )
            session_id = event.json()["camera"]["session_id"]
            frame = await client.post(
                "/api/camera/esp32/frame",
                content=jpeg_frame(),
                headers={
                    **hub_headers,
                    "Content-Type": "image/jpeg",
                    "X-Camera-Token": "camera-secret",
                    "X-Session-Id": session_id,
                    "X-Sequence": "0",
                },
            )
            state = await client.get("/api/camera/state", headers=hub_headers)
            live_scan = await client.post("/api/scan/live", headers=hub_headers)
            bad_frame = await client.post(
                "/api/camera/esp32/frame",
                content=b"not-a-jpeg",
                headers={
                    **hub_headers,
                    "Content-Type": "image/jpeg",
                    "X-Camera-Token": "camera-secret",
                    "X-Session-Id": session_id,
                    "X-Sequence": "1",
                },
            )
            closed = await client.post(
                "/api/events",
                json={
                    "event": "door_closed",
                    "device_id": "esp32s3-test",
                    "door_open": False,
                    "wake_reason": "gpio",
                },
                headers=hub_headers,
            )
            stale_scan = await client.post("/api/scan/live", headers=hub_headers)

    assert event.status_code == 200
    assert event.json()["camera"]["active"] is True
    assert frame.status_code == 200
    assert frame.json()["width"] == 64
    assert frame.json()["height"] == 36
    assert state.json()["source"] == "esp32"
    assert live_scan.status_code == 200
    assert live_scan.json()["source"] == "live_camera"
    assert live_scan.json()["detection_count"] > 0
    assert bad_frame.status_code == 422
    assert closed.status_code == 200
    assert stale_scan.status_code == 409


@pytest.mark.asyncio
async def test_phone_camera_api_enforces_token_and_sleeps_after_close(
    tmp_path: Path,
) -> None:
    app = create_app(settings_for(tmp_path, phone_camera_token="pair-code"))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            start = await client.post("/api/simulate/door/open")
            session_id = start.json()["session_id"]
            generated_preview = await client.get("/api/camera/preview.jpg")
            unauthorized = await client.post("/api/camera/phone/heartbeat")
            heartbeat = await client.post(
                "/api/camera/phone/heartbeat",
                headers={"X-Camera-Token": "pair-code"},
            )
            preview_upload = await client.post(
                "/api/camera/phone/preview",
                params={"session_id": session_id},
                content=jpeg_frame(),
                headers={
                    "Content-Type": "image/jpeg",
                    "X-Camera-Token": "pair-code",
                },
            )
            live_preview = await client.get("/api/camera/preview.jpg")
            chunk = await client.post(
                "/api/camera/phone/chunk",
                params={"session_id": session_id, "sequence": 0},
                content=b"webm-chunk",
                headers={
                    "Content-Type": "video/webm;codecs=vp8",
                    "X-Camera-Token": "pair-code",
                },
            )
            await client.post("/api/simulate/door/close")
            sleeping_preview = await client.get("/api/camera/preview.jpg")

    assert unauthorized.status_code == 401
    assert start.json()["preview_available"] is True
    assert start.json()["latest_preview_source"] == "demo"
    assert generated_preview.status_code == 200
    assert generated_preview.headers["content-type"] == "image/jpeg"
    assert heartbeat.status_code == 200
    assert heartbeat.json()["phone_connected"] is True
    assert preview_upload.status_code == 200
    assert live_preview.status_code == 200
    assert live_preview.headers["cache-control"].startswith("no-store")
    assert chunk.status_code == 200
    assert sleeping_preview.status_code == 409


@pytest.mark.asyncio
async def test_real_vision_manual_test_session_requires_explicit_enable(
    tmp_path: Path,
) -> None:
    disabled = create_app(
        settings_for(
            tmp_path / "disabled",
            vision_backend="http",
            manual_test_sessions_enabled=False,
        )
    )
    enabled = create_app(
        settings_for(
            tmp_path / "enabled",
            vision_backend="http",
            manual_test_sessions_enabled=True,
        )
    )

    async with disabled.router.lifespan_context(disabled):
        transport = httpx.ASGITransport(app=disabled)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            blocked = await client.post("/api/simulate/door/open")

    async with enabled.router.lifespan_context(enabled):
        transport = httpx.ASGITransport(app=enabled)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            opened = await client.post("/api/simulate/door/open")
            waiting_preview = await client.get("/api/camera/preview.jpg")
            status = await client.get("/api/status")
            closed = await client.post("/api/simulate/door/close")
            sleeping_preview = await client.get("/api/camera/preview.jpg")

    assert blocked.status_code == 409
    assert opened.status_code == 200
    assert opened.json()["active"] is True
    assert opened.json()["preview_available"] is False
    assert waiting_preview.status_code == 404
    assert status.json()["manual_test_sessions_enabled"] is True
    assert closed.status_code == 200
    assert closed.json()["active"] is False
    assert sleeping_preview.status_code == 409


@pytest.mark.asyncio
async def test_phone_frames_reach_real_backend_and_update_inventory_on_first_consensus(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake_openrouter_detect(self, image_path: Path, labels: list[str]):
        del self
        assert "apple" in labels
        calls.append(image_path.name)
        return [
            Detection(
                label="apple",
                confidence=0.94,
                box=BoundingBox(x1=0.1, y1=0.1, x2=0.5, y2=0.7),
            )
        ]

    monkeypatch.setattr(OpenRouterVisionClient, "detect", fake_openrouter_detect)
    app = create_app(
        settings_for(
            tmp_path,
            vision_backend="openrouter",
            manual_test_sessions_enabled=True,
            recognition_sample_interval_seconds=0.25,
            OPENROUTER_API_KEY="test-only-key",
        )
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            opened = await client.post("/api/simulate/door/open")
            session_id = opened.json()["session_id"]
            for _ in range(3):
                uploaded = await client.post(
                    "/api/camera/phone/preview",
                    params={"session_id": session_id},
                    content=jpeg_frame(),
                    headers={"Content-Type": "image/jpeg"},
                )
                assert uploaded.status_code == 200
                await asyncio.sleep(0.26)
            scan = await client.post("/api/scan/live")
            inventory = await client.get("/api/inventory")
            recognition = await client.get("/api/recognition/state")

    assert scan.status_code == 200
    assert scan.json()["vision_backend"] == "openrouter"
    assert scan.json()["recognition_mode"] == "multi_frame_consensus"
    assert scan.json()["frames_analyzed"] == 3
    assert scan.json()["detections"] == [
        {
            "label": "apple",
            "observed_name": None,
            "quantity": 1,
            "unit": "item",
            "confidence": 0.94,
            "box": {"x1": 0.1, "y1": 0.1, "x2": 0.5, "y2": 0.7},
            "visible_condition": {
                "ripeness": "unknown",
                "browning": "unknown",
                "wilting": "unknown",
                "visible_spoilage": "unknown",
                "notes": None,
            },
            "printed_date": None,
            "shelf_life_source": None,
        }
    ]
    assert scan.json()["changes"] == [
        {"label": "apple", "before": 0, "after": 1, "confidence": 0.94}
    ]
    assert len(calls) == 3
    assert {item["label"]: item["quantity"] for item in inventory.json()} == {
        "apple": 1
    }
    assert recognition.json()["configuration"] == {
        "backend": "openrouter",
        "ready": True,
        "real_image": True,
        "model": "google/gemini-2.5-flash",
        "reason": None,
    }
    assert recognition.json()["run"]["status"] == "completed"


@pytest.mark.asyncio
async def test_missing_real_vision_key_keeps_hub_online_and_scan_fails_clearly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(
        settings_for(
            tmp_path,
            vision_backend="openrouter",
            manual_test_sessions_enabled=True,
            OPENROUTER_API_KEY=None,
        )
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            status = await client.get("/api/status")
            scan = await client.post("/api/scan")
            recognition = await client.get("/api/recognition/state")

    assert status.status_code == 200
    assert status.json()["recognition"]["configuration"]["ready"] is False
    assert scan.status_code == 502
    assert (
        scan.json()["detail"] == "OPENROUTER_API_KEY is not configured on the server."
    )
    assert recognition.json()["run"]["status"] == "failed"
