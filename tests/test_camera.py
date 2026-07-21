from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType

import pytest

from mr_fridge.camera import Picamera2Camera


class FakeLED:
    instances: list[FakeLED] = []

    def __init__(self, pin: int):
        self.pin = pin
        self.off_called = False
        self.close_called = False
        self.instances.append(self)

    def on(self) -> None:
        pass

    def off(self) -> None:
        self.off_called = True

    def close(self) -> None:
        self.close_called = True


def install_fake_hardware(
    monkeypatch: pytest.MonkeyPatch,
    *,
    capture_error: BaseException | None = None,
    stop_error: BaseException | None = None,
    close_error: BaseException | None = None,
) -> type:
    class FakePicamera2:
        instances: list[FakePicamera2] = []

        def __init__(self):
            self.close_called = False
            self.instances.append(self)

        def create_still_configuration(self, **_kwargs: object) -> object:
            return object()

        def configure(self, _configuration: object) -> None:
            pass

        def start(self) -> None:
            pass

        def capture_file(self, _path: str) -> None:
            if capture_error is not None:
                raise capture_error

        def stop(self) -> None:
            if stop_error is not None:
                raise stop_error

        def close(self) -> None:
            self.close_called = True
            if close_error is not None:
                raise close_error

    picamera_module = ModuleType("picamera2")
    picamera_module.Picamera2 = FakePicamera2  # type: ignore[attr-defined]
    gpiozero_module = ModuleType("gpiozero")
    gpiozero_module.LED = FakeLED  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "picamera2", picamera_module)
    monkeypatch.setitem(sys.modules, "gpiozero", gpiozero_module)
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    FakeLED.instances.clear()
    return FakePicamera2


def test_led_cleanup_runs_when_camera_cleanup_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    camera_class = install_fake_hardware(
        monkeypatch,
        stop_error=RuntimeError("stop failed"),
        close_error=RuntimeError("close failed"),
    )

    with pytest.raises(RuntimeError, match="stop failed"):
        Picamera2Camera(tmp_path, led_gpio=17)._capture_sync(tmp_path / "frame.jpg")

    assert camera_class.instances[0].close_called is True
    assert FakeLED.instances[0].off_called is True
    assert FakeLED.instances[0].close_called is True


def test_capture_error_remains_primary_when_cleanup_also_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture_error = RuntimeError("capture failed")
    camera_class = install_fake_hardware(
        monkeypatch,
        capture_error=capture_error,
        stop_error=RuntimeError("stop failed"),
    )

    with pytest.raises(RuntimeError, match="capture failed") as raised:
        Picamera2Camera(tmp_path, led_gpio=17)._capture_sync(tmp_path / "frame.jpg")

    assert raised.value is capture_error
    assert camera_class.instances[0].close_called is True
    assert FakeLED.instances[0].off_called is True
    assert FakeLED.instances[0].close_called is True
