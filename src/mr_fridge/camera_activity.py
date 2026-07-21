from __future__ import annotations

import asyncio
import importlib.util
import logging
import time
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from PIL import Image, ImageFilter, ImageStat

from .config import Settings
from .models import utc_now
from .recognition import RecognitionFrame
from .storage import StorageRetention

logger = logging.getLogger(__name__)


def _write_keyframe_once(path: Path, payload: bytes) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as output:
            output.write(payload)
    except FileExistsError:
        return False
    return True


def _jpeg_quality(payload: bytes) -> float:
    """Return a small 0..1 exposure/sharpness score for frame selection."""

    with Image.open(BytesIO(payload)) as image:
        grayscale = image.convert("L")
        grayscale.thumbnail((192, 108))
        brightness = ImageStat.Stat(grayscale).mean[0] / 255.0
        edge_spread = ImageStat.Stat(grayscale.filter(ImageFilter.FIND_EDGES)).stddev[0]
    exposure = max(0.0, 1.0 - abs(brightness - 0.5) / 0.5)
    sharpness = min(1.0, edge_spread / 32.0)
    return round(0.4 * exposure + 0.6 * sharpness, 4)


class VideoRecorder(Protocol):
    async def start(self, output_path: Path) -> None: ...

    async def stop(self) -> None: ...

    async def preview_jpeg(self) -> bytes | None: ...


class MockVideoRecorder:
    """Test recorder that proves lifecycle behavior without opening hardware."""

    def __init__(self) -> None:
        self.active = False
        self.output_path: Path | None = None

    async def start(self, output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"MR-FRIDGE-MOCK-VIDEO\n")
        self.output_path = output_path
        self.active = True

    async def stop(self) -> None:
        self.active = False

    async def preview_jpeg(self) -> bytes | None:
        if not self.active:
            return None
        output = BytesIO()
        Image.new("RGB", (640, 360), (26, 45, 36)).save(
            output, format="JPEG", quality=75
        )
        return output.getvalue()


class Picamera2VideoRecorder:
    """One Picamera2 recording session; the camera is closed between sessions."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._camera = None
        self._led = None

    async def start(self, output_path: Path) -> None:
        await asyncio.to_thread(self._start_sync, output_path)

    def _start_sync(self, output_path: Path) -> None:
        try:
            from picamera2 import Picamera2
            from picamera2.encoders import H264Encoder
        except ImportError as exc:
            raise RuntimeError(
                "Picamera2 is required for MR_FRIDGE_VIDEO_BACKEND=picamera2"
            ) from exc

        led_class = None
        if self.settings.capture_led_gpio is not None:
            try:
                from gpiozero import LED as led_class
            except ImportError as exc:
                raise RuntimeError("gpiozero is required for the capture LED") from exc

        output_path.parent.mkdir(parents=True, exist_ok=True)
        camera = Picamera2()
        led = None
        try:
            configuration = camera.create_video_configuration(
                main={
                    "size": (
                        self.settings.video_width,
                        self.settings.video_height,
                    ),
                },
                lores={"size": (640, 360), "format": "RGB888"},
                controls={"FrameRate": self.settings.video_fps},
            )
            camera.configure(configuration)
            if led_class is not None:
                led = led_class(self.settings.capture_led_gpio)
                led.on()
            encoder = H264Encoder(bitrate=self.settings.video_bitrate)
            camera.start_recording(encoder, str(output_path), name="main")
        except Exception:
            try:
                camera.close()
            finally:
                if led is not None:
                    try:
                        led.off()
                    finally:
                        led.close()
            raise
        self._camera = camera
        self._led = led

    async def stop(self) -> None:
        await asyncio.to_thread(self._stop_sync)

    def _stop_sync(self) -> None:
        camera, led = self._camera, self._led
        self._camera = None
        self._led = None
        try:
            if camera is not None:
                try:
                    camera.stop_recording()
                except Exception:
                    logger.exception("Could not stop Picamera2 recording cleanly")
                try:
                    camera.close()
                except Exception:
                    logger.exception("Could not close Picamera2 after recording")
        finally:
            if led is not None:
                try:
                    led.off()
                except Exception:
                    logger.exception("Could not turn the recording LED off")
                try:
                    led.close()
                except Exception:
                    logger.exception("Could not close the recording LED")

    async def preview_jpeg(self) -> bytes | None:
        return await asyncio.to_thread(self._preview_jpeg_sync)

    def _preview_jpeg_sync(self) -> bytes | None:
        if self._camera is None:
            return None
        frame = self._camera.capture_array("lores")
        output = BytesIO()
        Image.fromarray(frame).save(output, format="JPEG", quality=70)
        return output.getvalue()


def build_video_recorder(settings: Settings) -> VideoRecorder | None:
    if settings.video_backend == "mock":
        return MockVideoRecorder()
    if settings.video_backend in {"phone", "esp32"}:
        return None
    if settings.video_backend == "picamera2":
        return Picamera2VideoRecorder(settings)
    if importlib.util.find_spec("picamera2") is not None:
        return Picamera2VideoRecorder(settings)
    return None


class CameraActivityManager:
    """Coordinates event-triggered Pi or phone recording and live previews."""

    def __init__(
        self,
        settings: Settings,
        recorder: VideoRecorder | None = None,
        storage: StorageRetention | None = None,
    ) -> None:
        self.settings = settings
        self.recorder = (
            recorder if recorder is not None else build_video_recorder(settings)
        )
        self.storage = storage or StorageRetention.from_settings(settings)
        self._lock = asyncio.Lock()
        self._active = False
        self._reason: str | None = None
        self._session_id: str | None = None
        self._started_at: datetime | None = None
        self._stopped_at: datetime | None = None
        self._stop_reason: str | None = None
        self._recording_path: Path | None = None
        self._last_error: str | None = None
        self._latest_preview: bytes | None = None
        self._latest_preview_at: datetime | None = None
        self._latest_preview_session: str | None = None
        self._latest_preview_source: str | None = None
        self._phone_seen_monotonic: float | None = None
        self._esp32_seen_monotonic: float | None = None
        self._recognition_candidates: list[RecognitionFrame] = []
        self._recognition_last_sample_monotonic: dict[str, float] = {}
        self._recognition_sample_sequence = 0
        self._received_frames: dict[str, int] = {}
        self._timeout_task: asyncio.Task | None = None
        self._preview_task: asyncio.Task | None = None

    @property
    def active(self) -> bool:
        return self._active

    async def start(self, reason: str) -> dict:
        async with self._lock:
            if self._active:
                return self.state()
            self._active = True
            self._reason = reason
            self._session_id = str(uuid4())
            self._started_at = utc_now()
            self._stopped_at = None
            self._stop_reason = None
            self._last_error = None
            self._latest_preview = None
            self._latest_preview_at = None
            self._latest_preview_session = None
            self._latest_preview_source = None
            self._recognition_candidates = []
            self._recognition_last_sample_monotonic = {}
            self._recognition_sample_sequence = 0
            self._received_frames = {}
            session_id = self._session_id
            output_path = (
                self.settings.recording_directory / session_id / "picamera-main.h264"
            )
            self._recording_path = output_path if self.recorder is not None else None
            if self.recorder is not None:
                try:
                    await self.recorder.start(output_path)
                except Exception as exc:
                    # Keep the session open for a paired phone camera fallback.
                    self._last_error = str(exc)
                    self._recording_path = None
                    logger.exception("Pi recording failed; waiting for phone camera")
            self._timeout_task = (
                asyncio.create_task(
                    self._timeout_after(session_id), name="camera-session-timeout"
                )
                if self.settings.max_recording_seconds > 0
                else None
            )
            if self.recorder is not None and self._recording_path is not None:
                self._preview_task = asyncio.create_task(
                    self._preview_loop(session_id), name="camera-preview"
                )
            return self.state()

    async def stop(self, reason: str) -> dict:
        async with self._lock:
            if not self._active:
                return self.state()
            self._active = False
            self._stopped_at = utc_now()
            self._stop_reason = reason
            timeout_task = self._timeout_task
            preview_task = self._preview_task
            self._timeout_task = None
            self._preview_task = None
            recorder_was_started = (
                self.recorder is not None and self._recording_path is not None
            )

        current = asyncio.current_task()
        tasks = [
            task
            for task in (timeout_task, preview_task)
            if task is not None and task is not current
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if recorder_was_started and self.recorder is not None:
            try:
                await self.recorder.stop()
            except Exception as exc:
                self._last_error = str(exc)
                logger.exception("Could not stop the video recorder")
        return self.state()

    async def shutdown(self) -> None:
        if self._active:
            await self.stop("service_shutdown")

    async def _timeout_after(self, session_id: str) -> None:
        await asyncio.sleep(self.settings.max_recording_seconds)
        if self._active and self._session_id == session_id:
            await self.stop("safety_timeout")

    async def _preview_loop(self, session_id: str) -> None:
        assert self.recorder is not None
        while self._active and self._session_id == session_id:
            try:
                preview = await self.recorder.preview_jpeg()
                if preview:
                    source = (
                        "picamera2"
                        if isinstance(self.recorder, Picamera2VideoRecorder)
                        else "mock"
                    )
                    await self._accept_preview(session_id, preview, source)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Could not create a live Pi camera preview")
            await asyncio.sleep(self.settings.preview_interval_seconds)

    def phone_heartbeat(self) -> dict:
        self._phone_seen_monotonic = time.monotonic()
        return self.state()

    def phone_connected(self) -> bool:
        return (
            self._phone_seen_monotonic is not None
            and time.monotonic() - self._phone_seen_monotonic < 5
        )

    def esp32_connected(self) -> bool:
        return (
            self._esp32_seen_monotonic is not None
            and time.monotonic() - self._esp32_seen_monotonic < 10
        )

    async def accept_phone_preview(self, session_id: str, payload: bytes) -> bool:
        return await self._accept_preview(session_id, payload, "phone")

    async def accept_demo_preview(self, session_id: str, payload: bytes) -> bool:
        """Publish a generated frame for an explicitly simulated camera session."""

        return await self._accept_preview(session_id, payload, "demo")

    async def _accept_preview(
        self,
        session_id: str,
        payload: bytes,
        source: str,
    ) -> bool:
        captured_at = utc_now()
        seen_monotonic = time.monotonic()
        candidate_path: Path | None = None
        keyframe_path: Path | None = None
        async with self._lock:
            if not self._active or session_id != self._session_id:
                return False
            self._latest_preview = payload
            self._latest_preview_at = captured_at
            self._latest_preview_session = session_id
            self._latest_preview_source = source
            self._received_frames[source] = self._received_frames.get(source, 0) + 1
            keyframe_path = (
                self.settings.recording_directory / session_id / "keyframe.jpg"
            )
            if source == "phone":
                self._phone_seen_monotonic = seen_monotonic
            elif source == "esp32":
                self._esp32_seen_monotonic = seen_monotonic
            last_sample = self._recognition_last_sample_monotonic.get(source)
            if (
                last_sample is None
                or seen_monotonic - last_sample
                >= self.settings.recognition_sample_interval_seconds
            ):
                sequence = self._recognition_sample_sequence
                self._recognition_sample_sequence += 1
                self._recognition_last_sample_monotonic[source] = seen_monotonic
                candidate_path = (
                    self.settings.recording_directory
                    / session_id
                    / "recognition"
                    / f"sample-{sequence:04d}-{source}.jpg"
                )
        if candidate_path is not None:
            try:
                await asyncio.to_thread(
                    candidate_path.parent.mkdir, parents=True, exist_ok=True
                )
                await asyncio.to_thread(candidate_path.write_bytes, payload)
                quality = await asyncio.to_thread(_jpeg_quality, payload)
                candidate = RecognitionFrame(
                    path=candidate_path,
                    source=source,
                    captured_at=captured_at,
                    quality=quality,
                )
                async with self._lock:
                    if session_id == self._session_id:
                        self._recognition_candidates.append(candidate)
                        self._recognition_candidates = self._recognition_candidates[
                            -self.settings.recognition_max_candidate_frames :
                        ]
                self.storage.maybe_enforce(written_bytes=len(payload))
            except Exception:
                logger.exception("Could not retain a recognition candidate frame")
        if keyframe_path is not None and not keyframe_path.exists():
            try:
                written = await asyncio.to_thread(
                    _write_keyframe_once, keyframe_path, payload
                )
                if written:
                    self.storage.maybe_enforce(written_bytes=len(payload))
            except Exception:
                logger.exception("Could not retain the session keyframe")
        return True

    async def store_esp32_frame(
        self,
        session_id: str,
        sequence: int,
        payload: bytes,
    ) -> Path | None:
        """Persist one ESP32 JPEG and publish that same upload as live preview."""

        if not await self._accept_preview(session_id, payload, "esp32"):
            return None
        directory = self.settings.recording_directory / session_id / "esp32"
        path = directory / f"frame-{sequence:07d}.jpg"
        await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, payload)
        self.storage.maybe_enforce(written_bytes=len(payload))
        return path

    async def store_phone_chunk(
        self,
        session_id: str,
        sequence: int,
        payload: bytes,
        suffix: str,
    ) -> Path | None:
        async with self._lock:
            current_session = session_id == self._session_id
            just_stopped = (
                not self._active
                and self._stopped_at is not None
                and (utc_now() - self._stopped_at).total_seconds() <= 5
            )
            if not current_session or (not self._active and not just_stopped):
                return None
            directory = self.settings.recording_directory / session_id / "phone"
            path = directory / f"chunk-{sequence:06d}{suffix}"
        await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, payload)
        self.storage.maybe_enforce(written_bytes=len(payload))
        return path

    async def scan_image(self) -> Path | None:
        async with self._lock:
            if (
                self._latest_preview is None
                or self._latest_preview_at is None
                or self._latest_preview_session != self._session_id
                or (utc_now() - self._latest_preview_at).total_seconds() > 30
            ):
                return None
            payload = self._latest_preview
            path = self.settings.capture_directory / f"event-{uuid4()}.jpg"
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, payload)
        return path

    async def recognition_frames(self) -> list[RecognitionFrame]:
        """Choose the newest physical frames from the current/just-stopped session."""

        async with self._lock:
            candidates = self._usable_recognition_candidates()
        target = self.settings.recognition_frame_count
        # Sampling already spaces frames apart. Selecting the newest complete
        # window prevents sharp pre-placement frames from outvoting the final
        # shelf state after the user moves their hand away.
        return candidates[-target:]

    async def retain_scan_frames(
        self, frames: list[RecognitionFrame]
    ) -> list[RecognitionFrame]:
        if not frames or self._session_id is None:
            return frames
        return await asyncio.to_thread(
            self.storage.retain_scan_frames,
            self._session_id,
            frames,
        )

    def _usable_recognition_candidates(self) -> list[RecognitionFrame]:
        now = utc_now()
        fresh = [
            frame
            for frame in self._recognition_candidates
            if frame.path.exists()
            if (now - frame.captured_at).total_seconds()
            <= self.settings.recognition_frame_max_age_seconds
        ]
        physical = [frame for frame in fresh if frame.source not in {"demo", "mock"}]
        return sorted(physical or fresh, key=lambda frame: frame.captured_at)

    def latest_preview(self) -> tuple[bytes, datetime] | None:
        if self._latest_preview is None or self._latest_preview_at is None:
            return None
        return self._latest_preview, self._latest_preview_at

    def state(self) -> dict:
        usable_candidates = self._usable_recognition_candidates()
        if self._recording_path is not None and isinstance(
            self.recorder, Picamera2VideoRecorder
        ):
            source = "picamera2"
        elif self._recording_path is not None:
            source = "mock"
        elif self._latest_preview_source is not None:
            source = self._latest_preview_source
        elif self.settings.video_backend == "esp32":
            source = "esp32"
        else:
            source = "phone"
        return {
            "mode": "recording" if self._active else "sleep",
            "active": self._active,
            "reason": self._reason,
            "session_id": self._session_id,
            "started_at": self._started_at.isoformat() if self._started_at else None,
            "stopped_at": self._stopped_at.isoformat() if self._stopped_at else None,
            "stop_reason": self._stop_reason,
            "source": source,
            "phone_connected": self.phone_connected(),
            "esp32_connected": self.esp32_connected(),
            "latest_preview_source": self._latest_preview_source,
            "latest_preview_at": (
                self._latest_preview_at.isoformat()
                if self._latest_preview_at is not None
                else None
            ),
            "preview_available": self._latest_preview is not None,
            "recognition": {
                "candidate_frames": len(usable_candidates),
                "retained_frames": len(self._recognition_candidates),
                "target_frames": self.settings.recognition_frame_count,
                "sources": sorted({frame.source for frame in usable_candidates}),
                "received_frames": dict(sorted(self._received_frames.items())),
            },
            "last_error": self._last_error,
            "recording_profile": {
                "width": self.settings.video_width,
                "height": self.settings.video_height,
                "fps": self.settings.video_fps,
            },
            "session_timeout_seconds": self.settings.max_recording_seconds or None,
        }
