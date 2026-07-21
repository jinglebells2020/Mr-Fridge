from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from mr_fridge.config import Settings
from mr_fridge.models import Detection
from mr_fridge.vision import OpenRouterVisionClient


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _ground_truth_counts(path: Path) -> Counter[str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    counts: Counter[str] = Counter()
    for item in payload["items"]:
        counts[item["canonical_name"]] += item["quantity"]
    if sum(counts.values()) != payload["total_instances"]:
        raise RuntimeError("ground-truth quantities do not match total_instances")
    return counts


def _detection_counts(detections: list[Detection]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for detection in detections:
        counts[detection.label] += detection.quantity
    return counts


def _score(detections: list[Detection], truth: Counter[str]) -> dict[str, Any]:
    observed = _detection_counts(detections)
    true_positive = sum(
        min(quantity, observed[label]) for label, quantity in truth.items()
    )
    predicted = sum(observed.values())
    actual = sum(truth.values())
    false_positive = predicted - true_positive
    false_negative = actual - true_positive
    return {
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "precision": true_positive / predicted if predicted else 0.0,
        "recall": true_positive / actual if actual else 0.0,
        "observed_counts": dict(sorted(observed.items())),
        "misses": {
            label: quantity - observed[label]
            for label, quantity in truth.items()
            if quantity > observed[label]
        },
        "excess_or_unmatched": {
            label: quantity - truth[label]
            for label, quantity in observed.items()
            if quantity > truth[label]
        },
    }


def _annotate(image_path: Path, detections: list[Detection], output_path: Path) -> None:
    with Image.open(image_path) as source:
        image = source.convert("RGB")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=22)
    width, height = image.size
    palette = ["#16a34a", "#2563eb", "#dc2626", "#9333ea", "#ea580c"]
    for index, detection in enumerate(detections):
        if detection.box is None:
            continue
        color = palette[index % len(palette)]
        box = (
            round(detection.box.x1 * width),
            round(detection.box.y1 * height),
            round(detection.box.x2 * width),
            round(detection.box.y2 * height),
        )
        draw.rectangle(box, outline=color, width=max(3, width // 300))
        label = f"{detection.label} x{detection.quantity} {detection.confidence:.2f}"
        text_box = draw.textbbox((box[0], box[1]), label, font=font, stroke_width=1)
        text_height = text_box[3] - text_box[1] + 8
        text_width = text_box[2] - text_box[0] + 10
        label_top = max(0, box[1] - text_height)
        draw.rectangle(
            (
                box[0],
                label_top,
                min(width, box[0] + text_width),
                label_top + text_height,
            ),
            fill=color,
        )
        draw.text(
            (box[0] + 5, label_top + 3),
            label,
            fill="white",
            font=font,
            stroke_width=1,
            stroke_fill=color,
        )
    image.save(output_path, quality=92, optimize=True)


def _pairwise_jaccard(label_sets: list[set[str]]) -> list[float]:
    scores: list[float] = []
    for first_index, first in enumerate(label_sets):
        for second in label_sets[first_index + 1 :]:
            union = first | second
            scores.append(len(first & second) / len(union) if union else 1.0)
    return scores


async def run_gate(args: argparse.Namespace) -> int:
    settings = Settings(vision_backend="openrouter")
    if not settings.openrouter_api_key:
        raise RuntimeError(
            "OPENROUTER_API_KEY is required; no mock fallback is available"
        )

    image_path = args.image.resolve()
    output_dir = args.output_dir.resolve()
    ground_truth_path = args.ground_truth.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    truth = _ground_truth_counts(ground_truth_path)
    client = OpenRouterVisionClient(
        settings.openrouter_api_key,
        settings.openrouter_vision_model,
        settings.shelf_life_path,
    )

    run_summaries: list[dict[str, Any]] = []
    label_sets: list[set[str]] = []
    for run_number in range(1, args.runs + 1):
        stem = f"run-{run_number:02d}"
        try:
            result = await client.detect_with_evidence(image_path, settings.labels)
            raw_path = output_dir / f"{stem}-raw.json"
            parsed_path = output_dir / f"{stem}-parsed.json"
            annotated_path = output_dir / f"{stem}-annotated.jpg"
            _write_json(raw_path, result.raw_document)
            _write_json(
                parsed_path,
                [item.model_dump(mode="json") for item in result.detections],
            )
            _annotate(image_path, result.detections, annotated_path)
            score = _score(result.detections, truth)
            labels = set(score["observed_counts"])
            label_sets.append(labels)
            summary = {
                "run": run_number,
                "status": "ok",
                "provider_boxes_before_nms": result.before_deduplication_count,
                "provider_boxes_after_nms": result.after_deduplication_count,
                "predicted_instances_after_quantity": sum(
                    score["observed_counts"].values()
                ),
                **score,
            }
            run_summaries.append(summary)
            print(json.dumps(summary, sort_keys=True))
        except Exception as exc:  # evidence runner must record all three attempts
            error = {
                "run": run_number,
                "status": "error",
                "error_type": type(exc).__name__,
                "error": str(exc),
            }
            _write_json(output_dir / f"{stem}-error.json", error)
            run_summaries.append(error)
            print(json.dumps(error, sort_keys=True))

    successful = [run for run in run_summaries if run["status"] == "ok"]
    before_counts = [run["provider_boxes_before_nms"] for run in successful]
    after_counts = [run["provider_boxes_after_nms"] for run in successful]
    precisions = [run["precision"] for run in successful]
    recalls = [run["recall"] for run in successful]
    jaccard = _pairwise_jaccard(label_sets)
    summary = {
        "image": image_path.name,
        "image_sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
        "model": settings.openrouter_vision_model,
        "runs_requested": args.runs,
        "runs_successful": len(successful),
        "ground_truth_counts": dict(sorted(truth.items())),
        "runs": run_summaries,
        "variance": {
            "provider_boxes_before_nms": before_counts,
            "provider_boxes_after_nms": after_counts,
            "provider_boxes_after_nms_mean": (
                statistics.mean(after_counts) if after_counts else None
            ),
            "provider_boxes_after_nms_population_stdev": (
                statistics.pstdev(after_counts) if after_counts else None
            ),
            "pairwise_label_jaccard": jaccard,
            "mean_pairwise_label_jaccard": statistics.mean(jaccard)
            if jaccard
            else None,
            "precision_range": (
                [min(precisions), max(precisions)] if precisions else None
            ),
            "recall_range": [min(recalls), max(recalls)] if recalls else None,
        },
    }
    _write_json(output_dir / "gate-summary.json", summary)
    return 0 if len(successful) == args.runs else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the same real fridge image repeatedly"
    )
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    return asyncio.run(run_gate(args))


if __name__ == "__main__":
    raise SystemExit(main())
