from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import median_low

from .models import Detection


def _normalise_label(label: str) -> str:
    return " ".join(label.casefold().strip().split())


@dataclass(frozen=True, slots=True)
class RecognitionFrame:
    path: Path
    source: str
    captured_at: datetime
    quality: float


@dataclass(frozen=True, slots=True)
class FrameDetections:
    frame: RecognitionFrame
    detections: list[Detection]


def fuse_frame_detections(
    frames: list[FrameDetections],
    *,
    consensus_ratio: float = 0.6,
) -> list[Detection]:
    """Merge repeated views of one fridge state into one robust observation.

    Counts include zeroes for frames where a label was not seen. Every boxed
    detection is exactly one physical instance; grouped model quantities never
    participate. A label must appear in the configured share of frames, and
    its fused count is the median localized-instance count. Geometry comes from
    the clearest frame matching that count.
    """

    if not frames:
        return []
    if not 0.5 <= consensus_ratio <= 1:
        raise ValueError("consensus_ratio must be between 0.5 and 1")

    grouped: list[dict[str, list[Detection]]] = []
    display_labels: dict[str, str] = {}
    labels: set[str] = set()
    for result in frames:
        by_label: dict[str, list[Detection]] = defaultdict(list)
        for detection in result.detections:
            key = _normalise_label(detection.label)
            if not key:
                continue
            display_labels.setdefault(key, " ".join(detection.label.strip().split()))
            labels.add(key)
            by_label[key].append(detection)
        grouped.append(dict(by_label))

    required_support = max(1, math.ceil(len(frames) * consensus_ratio))
    fused: list[Detection] = []
    for label in sorted(labels):
        counts = [
            sum(item.box is not None for item in frame.get(label, []))
            for frame in grouped
        ]
        support = sum(count > 0 for count in counts)
        if support < required_support:
            continue
        quantity = int(median_low(counts))
        if quantity <= 0:
            continue

        eligible = [
            (result.frame.quality, index, grouped[index][label])
            for index, result in enumerate(frames)
            if sum(item.box is not None for item in grouped[index].get(label, []))
            == quantity
        ]
        if not eligible:
            eligible = [
                (result.frame.quality, index, grouped[index][label])
                for index, result in enumerate(frames)
                if sum(item.box is not None for item in grouped[index].get(label, []))
                >= quantity
            ]
        _, _, representatives = max(eligible, key=lambda item: (item[0], item[1]))

        confidence_samples = [
            detection.confidence
            for frame in grouped
            for detection in frame.get(label, [])
            if detection.box is not None
        ]
        consensus_confidence = (sum(confidence_samples) / len(confidence_samples)) * (
            support / len(frames)
        )
        remaining = quantity
        for detection in sorted(
            (item for item in representatives if item.box is not None),
            key=lambda item: item.confidence,
            reverse=True,
        ):
            if remaining <= 0:
                break
            remaining -= 1
            fused.append(
                detection.model_copy(
                    update={
                        "label": display_labels[label],
                        "quantity": 1,
                        "confidence": min(detection.confidence, consensus_confidence),
                    }
                )
            )
    return fused


def detection_counts(detections: list[Detection]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for item in detections:
        if item.box is not None:
            counts[_normalise_label(item.label)] += 1
    return dict(sorted(counts.items()))
