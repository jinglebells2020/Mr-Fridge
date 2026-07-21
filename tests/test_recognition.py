from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from mr_fridge.models import BoundingBox, Detection
from mr_fridge.recognition import (
    FrameDetections,
    RecognitionFrame,
    detection_counts,
    fuse_frame_detections,
)


def detections(label: str, count: int, confidence: float = 0.9) -> list[Detection]:
    return [
        Detection(
            label=label,
            confidence=confidence,
            box=BoundingBox(
                x1=0.05 + index * 0.1,
                y1=0.1,
                x2=0.1 + index * 0.1,
                y2=0.2,
            ),
        )
        for index in range(count)
    ]


def frame(index: int, quality: float, items: list[Detection]) -> FrameDetections:
    return FrameDetections(
        frame=RecognitionFrame(
            path=Path(f"frame-{index}.jpg"),
            source="phone" if index % 2 else "esp32",
            captured_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=index),
            quality=quality,
        ),
        detections=items,
    )


def test_multi_frame_consensus_rejects_one_frame_false_positive() -> None:
    results = [
        frame(0, 0.6, detections("apple", 2) + detections("banana", 1)),
        frame(1, 0.7, detections("apple", 2)),
        frame(2, 0.8, detections("apple", 2)),
    ]

    fused = fuse_frame_detections(results, consensus_ratio=0.6)

    assert detection_counts(fused) == {"apple": 2}


def test_multi_frame_consensus_accepts_item_visible_in_two_of_three_views() -> None:
    results = [
        frame(0, 0.6, []),
        frame(1, 0.9, detections("yogurt", 1, 0.92)),
        frame(2, 0.7, detections("yogurt", 1, 0.94)),
    ]

    fused = fuse_frame_detections(results, consensus_ratio=0.6)

    assert detection_counts(fused) == {"yogurt": 1}
    assert 0 < fused[0].confidence <= 0.94


def test_multi_frame_quantity_uses_median_count() -> None:
    results = [
        frame(0, 0.6, detections("egg", 2)),
        frame(1, 0.9, detections("egg", 3)),
        frame(2, 0.7, detections("egg", 3)),
    ]

    fused = fuse_frame_detections(results)

    assert detection_counts(fused) == {"egg": 3}


def test_grouped_quantities_cannot_bypass_localized_instance_counting() -> None:
    grouped = detections("egg", 1)[0].model_copy(update={"quantity": 6, "unit": "egg"})
    results = [
        frame(0, 0.6, [grouped]),
        frame(1, 0.9, [grouped]),
        frame(2, 0.7, [grouped]),
    ]

    fused = fuse_frame_detections(results)

    assert detection_counts(fused) == {"egg": 1}
    assert fused[0].quantity == 1
