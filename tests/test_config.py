from __future__ import annotations

from pathlib import Path

import pytest

from mr_fridge.config import Settings


def test_blank_capture_led_gpio_in_env_file_is_none(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MR_FRIDGE_CAPTURE_LED_GPIO", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("MR_FRIDGE_CAPTURE_LED_GPIO=\n", encoding="utf-8")

    settings = Settings(_env_file=env_file)

    assert settings.capture_led_gpio is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("capture_delay_seconds", -0.1),
        ("air_alert_threshold", 1.01),
        ("air_alert_persistence", 0),
        ("inventory_missing_confirmations", 1),
        ("order_min_confidence", -0.01),
        ("vision_labels", " ,  "),
    ],
)
def test_safety_settings_reject_nonsensical_values(field: str, value: object) -> None:
    with pytest.raises(ValueError):
        Settings(**{field: value})
