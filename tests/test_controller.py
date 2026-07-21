from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from mr_fridge.config import Settings
from mr_fridge.controller import FridgeController
from mr_fridge.models import (
    BoundingBox,
    Detection,
    FirmwareEvent,
    RestockPlan,
    Telemetry,
)
from mr_fridge.recognition import RecognitionFrame


class RecordingCamera:
    def __init__(
        self,
        path: Path,
        *,
        first_started: asyncio.Event | None = None,
        release_first: asyncio.Event | None = None,
    ) -> None:
        self.path = path
        self.first_started = first_started
        self.release_first = release_first
        self.capture_count = 0

    async def capture(self) -> Path:
        self.capture_count += 1
        if self.capture_count == 1 and self.first_started is not None:
            self.first_started.set()
            if self.release_first is not None:
                await self.release_first.wait()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(b"test-frame")
        return self.path


class OneAppleVision:
    async def detect(self, image_path: Path, labels: list[str]) -> list[Detection]:
        del image_path, labels
        return [
            Detection(
                label="apple",
                confidence=0.95,
                box=BoundingBox(x1=0.1, y1=0.1, x2=0.2, y2=0.2),
            )
        ]


class NoopPlanner:
    async def propose(self, inventory, profile, alerts) -> RestockPlan:
        del inventory, profile, alerts
        return RestockPlan(summary="Nothing to order", items=[])


class FlakyPlanner(NoopPlanner):
    def __init__(self) -> None:
        self.calls = 0

    async def propose(self, inventory, profile, alerts) -> RestockPlan:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("temporary planner outage")
        return await super().propose(inventory, profile, alerts)


class BufferedCameraActivity:
    def __init__(self, frames: list[RecognitionFrame]) -> None:
        self.frames = frames

    async def recognition_frames(self) -> list[RecognitionFrame]:
        return self.frames

    async def scan_image(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None


class FrameAwareVision:
    async def detect(self, image_path: Path, labels: list[str]) -> list[Detection]:
        del labels
        result = [
            Detection(
                label="apple",
                confidence=0.95,
                box=BoundingBox(x1=0.1, y1=0.1, x2=0.2, y2=0.2),
            )
        ]
        if image_path.name == "frame-1.jpg":
            result.append(
                Detection(
                    label="transient false positive",
                    confidence=0.9,
                    box=BoundingBox(x1=0.3, y1=0.3, x2=0.4, y2=0.4),
                )
            )
        return result


def controller_settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "database_path": tmp_path / "controller.db",
        "capture_directory": tmp_path / "captures",
        "web_directory": tmp_path / "web",
        "capture_delay_seconds": 0,
        "camera_backend": "mock",
        "vision_backend": "mock",
        "llm_backend": "mock",
        "serial_port": None,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.asyncio
async def test_controller_fuses_phone_and_esp32_session_frames(
    tmp_path: Path,
) -> None:
    paths = [tmp_path / f"frame-{index}.jpg" for index in range(3)]
    for path in paths:
        path.write_bytes(b"frame")
    now = FirmwareEvent(event="door_opened").recorded_at
    activity = BufferedCameraActivity(
        [
            RecognitionFrame(paths[0], "phone", now, 0.7),
            RecognitionFrame(paths[1], "esp32", now, 0.8),
            RecognitionFrame(paths[2], "phone", now, 0.9),
        ]
    )
    controller = FridgeController(
        controller_settings(tmp_path),
        camera=RecordingCamera(tmp_path / "fallback.jpg"),
        vision=FrameAwareVision(),
        planner=NoopPlanner(),
        camera_activity=activity,  # type: ignore[arg-type]
    )
    await controller.start()
    try:
        result = await controller.capture_inventory("live_session")
    finally:
        await controller.stop()

    assert result["status"] == "processed"
    assert result["vision_backend"] == "mock"
    assert result["recognition_mode"] == "multi_frame_consensus"
    assert result["frames_analyzed"] == 3
    assert result["camera_sources"] == ["esp32", "phone"]
    assert result["detection_count"] == 1
    assert result["detections"][0]["label"] == "apple"
    assert result["detections"][0]["box"] == {
        "x1": 0.1,
        "y1": 0.1,
        "x2": 0.2,
        "y2": 0.2,
    }
    assert result["per_frame_counts"][1]["counts"] == {
        "apple": 1,
        "transient false positive": 1,
    }


@pytest.mark.asyncio
async def test_direct_door_event_prevents_duplicate_telemetry_transition(tmp_path: Path) -> None:
    settings = controller_settings(tmp_path)
    controller = FridgeController(settings)
    await controller.start()
    try:
        await controller.process_firmware_event(
            FirmwareEvent(event="door_closed", seq=10),
            trigger_capture=False,
        )
        await controller.process_telemetry(
            Telemetry(
                seq=11,
                door_open=False,
                mq_raw=[100] * 6,
                mq_filtered=[100.0] * 6,
                mq_baseline=[100.0] * 6,
                warmed_up=True,
            ),
            trigger_capture=False,
        )
    finally:
        await controller.stop()

    kinds = [event["kind"] for event in controller.db.list_events()]
    assert kinds.count("door_closed") == 1
    assert controller.status()["serial_connected"] is False


@pytest.mark.asyncio
async def test_direct_reopen_cancels_delayed_door_close_capture(tmp_path: Path) -> None:
    settings = controller_settings(tmp_path, capture_delay_seconds=0.03)
    camera = RecordingCamera(tmp_path / "captures" / "frame.jpg")
    controller = FridgeController(
        settings,
        camera=camera,
        vision=OneAppleVision(),
        planner=NoopPlanner(),
    )
    await controller.start()
    try:
        await controller.process_firmware_event(
            FirmwareEvent(event="door_closed", seq=1), trigger_capture=False
        )
        capture = asyncio.create_task(controller.capture_inventory("door_closed"))
        await asyncio.sleep(0.01)
        await controller.process_firmware_event(
            FirmwareEvent(event="door_opened", seq=2), trigger_capture=False
        )
        result = await capture
    finally:
        await controller.stop()

    assert result == {"status": "cancelled", "reason": "door reopened"}
    assert camera.capture_count == 0
    status = controller.status()
    assert status["door"] == "open"
    assert status["door_source"] == "firmware_event"


@pytest.mark.asyncio
async def test_physical_capture_is_coalesced_while_scan_is_busy(tmp_path: Path) -> None:
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    camera = RecordingCamera(
        tmp_path / "captures" / "frame.jpg",
        first_started=first_started,
        release_first=release_first,
    )
    controller = FridgeController(
        controller_settings(tmp_path),
        camera=camera,
        vision=OneAppleVision(),
        planner=NoopPlanner(),
    )
    await controller.start()
    try:
        await controller.process_firmware_event(
            FirmwareEvent(event="door_closed", seq=1), trigger_capture=False
        )
        first_capture = asyncio.create_task(controller.capture_inventory("manual"))
        await first_started.wait()
        queued = await controller.capture_inventory("door_closed")
        release_first.set()
        first_result = await first_capture
    finally:
        await controller.stop()

    assert queued["status"] == "queued"
    assert first_result["queued_capture"]["status"] == "processed"
    assert camera.capture_count == 2


@pytest.mark.asyncio
async def test_failed_planning_revision_retries_on_unchanged_scan(tmp_path: Path) -> None:
    planner = FlakyPlanner()
    controller = FridgeController(
        controller_settings(tmp_path, inventory_missing_confirmations=2),
        camera=RecordingCamera(tmp_path / "captures" / "frame.jpg"),
        vision=OneAppleVision(),
        planner=planner,
    )
    await controller.start()
    try:
        # First sighting is provisional and creates no planning revision.
        provisional = await controller.capture_inventory("manual")
        failed = await controller.capture_inventory("manual")
        retried = await controller.capture_inventory("manual")
        unchanged = await controller.capture_inventory("manual")
    finally:
        await controller.stop()

    assert provisional["planning_error"] is None
    assert failed["status"] == "processed"
    assert failed["planning_error"] == "temporary planner outage"
    assert retried["planning_error"] is None
    assert unchanged["planning_error"] is None
    assert planner.calls == 2
    revision, planned_revision = controller.db.planning_revisions()
    assert revision == planned_revision == 1


@pytest.mark.asyncio
async def test_unchanged_telemetry_does_not_reset_door_changed_at(tmp_path: Path) -> None:
    controller = FridgeController(controller_settings(tmp_path))
    await controller.start()
    try:
        event = FirmwareEvent(event="door_closed", seq=1)
        await controller.process_firmware_event(event, trigger_capture=False)
        changed_at = controller.status()["door_changed_at"]
        await controller.process_telemetry(
            Telemetry(
                seq=2,
                door_open=False,
                mq_raw=[100] * 6,
                mq_filtered=[100.0] * 6,
                mq_baseline=[100.0] * 6,
                warmed_up=True,
            ),
            trigger_capture=False,
        )
    finally:
        await controller.stop()

    assert controller.status()["door_changed_at"] == changed_at
