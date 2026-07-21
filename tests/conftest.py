from __future__ import annotations

from pathlib import Path

import pytest

from mr_fridge.database import Database
from mr_fridge.models import BoundingBox, Detection, Telemetry


@pytest.fixture
def database(tmp_path: Path) -> Database:
    db = Database(tmp_path / "mr-fridge-test.db")
    db.initialize()
    return db


def make_telemetry(
    *,
    readings: list[float] | None = None,
    baseline: list[float] | None = None,
    warmed_up: bool = True,
    door_open: bool = False,
    quality_flags: list[str] | None = None,
) -> Telemetry:
    baseline = baseline or [100.0] * 6
    readings = readings or baseline.copy()
    return Telemetry(
        door_open=door_open,
        mq_raw=[round(value) for value in readings],
        mq_filtered=readings,
        mq_baseline=baseline,
        warmed_up=warmed_up,
        quality_flags=quality_flags or [],
    )


def detections(label: str, count: int, confidence: float = 0.9) -> list[Detection]:
    return [
        Detection(
            label=label,
            confidence=confidence,
            box=BoundingBox(
                x1=0.05 + index * 0.02,
                y1=0.1,
                x2=0.06 + index * 0.02,
                y2=0.2,
            ),
        )
        for index in range(count)
    ]
