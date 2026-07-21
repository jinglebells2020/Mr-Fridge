from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from PIL import Image, ImageDraw

from .config import Settings


class Camera(Protocol):
    async def capture(self) -> Path: ...


class MockCamera:
    def __init__(self, directory: Path):
        self.directory = directory

    async def capture(self) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"mock-{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}.jpg"
        image = Image.new("RGB", (1280, 720), "#102c2a")
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((90, 75, 1190, 645), radius=32, fill="#edf4e8")
        draw.text((140, 125), "Mr. Fridge simulated camera frame", fill="#102c2a")
        draw.rectangle((180, 260, 420, 570), fill="#ffffff", outline="#aac1b5", width=5)
        draw.text((225, 385), "MILK", fill="#245a52")
        for x in (560, 650, 740, 830, 920, 1010):
            draw.ellipse((x, 360, x + 58, 438), fill="#f5e7c9", outline="#b89662", width=3)
        await asyncio.to_thread(image.save, path, "JPEG", quality=88)
        return path


class Picamera2Camera:
    """Open the CSI camera only for a still, then release it."""

    def __init__(self, directory: Path, led_gpio: int | None = None):
        self.directory = directory
        self.led_gpio = led_gpio

    def _capture_sync(self, path: Path) -> None:
        try:
            from picamera2 import Picamera2  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Picamera2 is unavailable; install python3-picamera2 or use CAMERA_BACKEND=mock"
            ) from exc

        led_class = None
        if self.led_gpio is not None:
            try:
                from gpiozero import LED as led_class  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("gpiozero is required when CAPTURE_LED_GPIO is set") from exc

        led = None
        camera = None
        started = False
        primary_error: BaseException | None = None
        try:
            if led_class is not None:
                led = led_class(self.led_gpio)
                led.on()
            camera = Picamera2()
            configuration = camera.create_still_configuration(main={"size": (1640, 1232)})
            camera.configure(configuration)
            camera.start()
            started = True
            # Give auto-exposure/white-balance a moment under the capture light.
            import time

            time.sleep(1.0)
            camera.capture_file(str(path))
        except BaseException as exc:
            primary_error = exc
            raise
        finally:
            cleanup_errors: list[tuple[str, BaseException]] = []
            if camera is not None:
                if started:
                    try:
                        camera.stop()
                    except BaseException as exc:
                        cleanup_errors.append(("camera.stop", exc))
                try:
                    camera.close()
                except BaseException as exc:
                    cleanup_errors.append(("camera.close", exc))
            if led is not None:
                try:
                    led.off()
                except BaseException as exc:
                    cleanup_errors.append(("capture LED off", exc))
                try:
                    led.close()
                except BaseException as exc:
                    cleanup_errors.append(("capture LED close", exc))

            if primary_error is not None:
                for action, error in cleanup_errors:
                    primary_error.add_note(f"Cleanup failed during {action}: {error}")
            elif cleanup_errors:
                action, error = cleanup_errors[0]
                for later_action, later_error in cleanup_errors[1:]:
                    error.add_note(f"Additional cleanup failure during {later_action}: {later_error}")
                error.add_note(f"Cleanup failed during {action}")
                raise error

    async def capture(self) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"capture-{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}.jpg"
        await asyncio.to_thread(self._capture_sync, path)
        return path


def build_camera(settings: Settings) -> Camera:
    if settings.camera_backend == "mock":
        return MockCamera(settings.capture_directory)
    if settings.camera_backend == "picamera2":
        return Picamera2Camera(settings.capture_directory, settings.capture_led_gpio)
    try:
        import picamera2  # type: ignore[import-not-found]  # noqa: F401

        return Picamera2Camera(settings.capture_directory, settings.capture_led_gpio)
    except ImportError:
        return MockCamera(settings.capture_directory)
