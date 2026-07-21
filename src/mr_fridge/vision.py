from __future__ import annotations

import base64
import json
import mimetypes
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

from .config import Settings
from .models import BoundingBox, Detection, PrintedDateEvidence, VisibleCondition
from .shelf_life import ShelfLifeRegistry, load_shelf_life_registry, normalize_food_name


_TOKEN_PATTERN = re.compile(
    r"<ref>(?P<label>.*?)</ref>|"
    r"<box><(?P<x1>\d+)><(?P<y1>\d+)><(?P<x2>\d+)><(?P<y2>\d+)></box>|"
    r"(?P<none><box>\s*(?i:none)\s*</box>)",
    re.DOTALL,
)
_TERMINAL_MODEL_TOKEN = "<|im_end|>"


class LocateAnythingParseError(ValueError):
    """Raised when LocateAnything does not return a recognized detection answer."""


def _normalise_locateanything_label(label: str) -> str:
    return re.sub(r"\s+", " ", label).strip()


def parse_locateanything_answer(
    answer: str,
    default_confidence: float = 0.82,
    expected_labels: list[str] | None = None,
) -> list[Detection]:
    """Parse NVIDIA's 0..1000 box tokens or its explicit no-object token.

    Each label must have one or more valid boxes or an explicit
    ``<box>none</box>``. An empty list is returned only when the complete,
    structurally valid answer contains no numeric boxes. Invalid or unexpected
    output raises instead of being mistaken for a confirmed empty fridge.
    """
    if not isinstance(answer, str):
        raise LocateAnythingParseError("LocateAnything answer must be text")

    expected_by_key: dict[str, str] | None = None
    if expected_labels is not None:
        expected_by_key = {}
        for expected_label in expected_labels:
            normalized = _normalise_locateanything_label(expected_label)
            key = normalized.casefold()
            if not normalized or "<" in normalized or ">" in normalized:
                raise LocateAnythingParseError(
                    "LocateAnything vocabulary contains an invalid label"
                )
            if key in expected_by_key:
                raise LocateAnythingParseError(
                    "LocateAnything vocabulary contains duplicate labels"
                )
            expected_by_key[key] = normalized

    normalized_answer = answer.strip()
    if normalized_answer.endswith(_TERMINAL_MODEL_TOKEN):
        normalized_answer = normalized_answer[: -len(_TERMINAL_MODEL_TOKEN)].rstrip()
    tokens = list(_TOKEN_PATTERN.finditer(normalized_answer))
    if not tokens:
        raise LocateAnythingParseError(
            "LocateAnything answer contains no recognized tokens"
        )

    cursor = 0
    for token in tokens:
        if normalized_answer[cursor : token.start()].strip():
            raise LocateAnythingParseError(
                "LocateAnything answer contains unexpected text"
            )
        cursor = token.end()
    if normalized_answer[cursor:].strip():
        raise LocateAnythingParseError("LocateAnything answer contains unexpected text")

    if len(tokens) == 1 and tokens[0].group("none") is not None:
        if expected_by_key:
            raise LocateAnythingParseError(
                "LocateAnything answer does not identify every requested label"
            )
        return []

    detections: list[Detection] = []
    current_label: str | None = None
    current_label_has_output = False
    seen_label_keys: set[str] = set()
    for match in tokens:
        label = match.group("label")
        if label is not None:
            if current_label is not None and not current_label_has_output:
                raise LocateAnythingParseError(
                    f"LocateAnything label {current_label!r} has no box result"
                )
            normalized_label = _normalise_locateanything_label(label)
            if (
                not normalized_label
                or "<" in normalized_label
                or ">" in normalized_label
            ):
                raise LocateAnythingParseError(
                    "LocateAnything answer contains an invalid label"
                )
            label_key = normalized_label.casefold()
            if label_key in seen_label_keys:
                raise LocateAnythingParseError(
                    f"LocateAnything answer repeats label {normalized_label!r}"
                )
            if expected_by_key is not None and label_key not in expected_by_key:
                raise LocateAnythingParseError(
                    f"LocateAnything answer contains unrequested label {normalized_label!r}"
                )
            seen_label_keys.add(label_key)
            current_label = (
                expected_by_key[label_key]
                if expected_by_key is not None
                else normalized_label
            )
            current_label_has_output = False
            continue

        if match.group("none") is not None:
            if current_label is None:
                raise LocateAnythingParseError(
                    "LocateAnything answer contains an orphan none box"
                )
            if current_label_has_output:
                raise LocateAnythingParseError(
                    f"LocateAnything label {current_label!r} mixes boxes with none"
                )
            current_label = None
            current_label_has_output = False
            continue

        if not current_label:
            raise LocateAnythingParseError(
                "LocateAnything answer contains an orphan box"
            )
        coordinates = [int(match.group(name)) for name in ("x1", "y1", "x2", "y2")]
        if any(value < 0 or value > 1000 for value in coordinates):
            raise LocateAnythingParseError(
                "LocateAnything box coordinates are out of range"
            )
        x1, y1, x2, y2 = (value / 1000.0 for value in coordinates)
        if x2 <= x1 or y2 <= y1:
            raise LocateAnythingParseError("LocateAnything box has invalid geometry")
        detections.append(
            Detection(
                label=current_label,
                confidence=default_confidence,
                box=BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2),
            )
        )
        current_label_has_output = True

    if current_label is not None and not current_label_has_output:
        raise LocateAnythingParseError(
            f"LocateAnything label {current_label!r} has no box result"
        )
    if expected_by_key is not None:
        missing = set(expected_by_key) - seen_label_keys
        if missing:
            missing_labels = ", ".join(expected_by_key[key] for key in sorted(missing))
            raise LocateAnythingParseError(
                f"LocateAnything answer omitted requested labels: {missing_labels}"
            )
    return detections


class VisionClient(Protocol):
    async def detect(self, image_path: Path, labels: list[str]) -> list[Detection]: ...


@dataclass(frozen=True, slots=True)
class OpenRouterVisionResult:
    """Provider-authored document plus the server's final post-processed items."""

    raw_document: dict[str, object]
    detections: list[Detection]

    @property
    def before_deduplication_count(self) -> int:
        raw_detections = self.raw_document.get("detections")
        return len(raw_detections) if isinstance(raw_detections, list) else 0

    @property
    def after_deduplication_count(self) -> int:
        return len(self.detections)


def vision_runtime_status(settings: Settings) -> dict[str, object]:
    """Describe recognition configuration without exposing credentials."""

    if settings.vision_backend == "mock":
        return {
            "backend": "mock",
            "ready": True,
            "real_image": False,
            "model": "deterministic-demo-sequence",
            "reason": "Mock vision ignores uploaded image pixels.",
        }
    if settings.vision_backend == "openrouter":
        ready = bool(
            settings.openrouter_api_key and settings.openrouter_vision_model.strip()
        )
        return {
            "backend": "openrouter",
            "ready": ready,
            "real_image": True,
            "model": settings.openrouter_vision_model,
            "reason": (
                None if ready else "OPENROUTER_API_KEY is not configured on the server."
            ),
        }
    ready = bool(settings.vision_url.strip())
    return {
        "backend": "http",
        "ready": ready,
        "real_image": True,
        "model": "nvidia/LocateAnything",
        "reason": None if ready else "MR_FRIDGE_VISION_URL is not configured.",
    }


class UnavailableVisionClient:
    """Keep the hub online while reporting an incomplete real-vision setup."""

    def __init__(self, reason: str):
        self.reason = reason

    async def detect(self, image_path: Path, labels: list[str]) -> list[Detection]:
        del image_path, labels
        raise RuntimeError(self.reason)


def parse_detection_response(
    payload: object, expected_labels: list[str]
) -> list[Detection]:
    """Validate the GPU service's proof of complete vocabulary processing."""
    if (
        not isinstance(payload, dict)
        or payload.get("complete") is not True
        or payload.get("labels") != expected_labels
        or not isinstance(payload.get("detections"), list)
    ):
        raise RuntimeError("vision service returned an incomplete response")
    return [Detection.model_validate(item) for item in payload["detections"]]


class HttpLocateAnythingClient:
    def __init__(self, base_url: str, api_key: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    async def detect(self, image_path: Path, labels: list[str]) -> list[Detection]:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        async with httpx.AsyncClient(timeout=120) as client:
            with image_path.open("rb") as image_file:
                response = await client.post(
                    f"{self.base_url}/detect",
                    headers=headers,
                    data={"labels": json.dumps(labels)},
                    files={"image": (image_path.name, image_file, "image/jpeg")},
                )
        response.raise_for_status()
        payload = response.json()
        return parse_detection_response(payload, labels)


def intersection_over_union(first: BoundingBox, second: BoundingBox) -> float:
    intersection_width = max(0.0, min(first.x2, second.x2) - max(first.x1, second.x1))
    intersection_height = max(0.0, min(first.y2, second.y2) - max(first.y1, second.y1))
    intersection = intersection_width * intersection_height
    first_area = (first.x2 - first.x1) * (first.y2 - first.y1)
    second_area = (second.x2 - second.x1) * (second.y2 - second.y1)
    union = first_area + second_area - intersection
    return intersection / union if union > 0 else 0.0


def _same_label_near_duplicate(first: BoundingBox, second: BoundingBox) -> bool:
    """Catch one object split into aligned, partially overlapping continuations."""

    iou = intersection_over_union(first, second)
    # Fragmented tall packages have appeared as three aligned slices with only
    # 8-10% pairwise IoU. The strict alignment checks below distinguish that
    # case from ordinary neighboring instances.
    if iou < 0.05:
        return False
    first_width, second_width = first.x2 - first.x1, second.x2 - second.x1
    first_height, second_height = first.y2 - first.y1, second.y2 - second.y1
    horizontal_overlap = max(0.0, min(first.x2, second.x2) - max(first.x1, second.x1))
    vertical_overlap = max(0.0, min(first.y2, second.y2) - max(first.y1, second.y1))
    x_coverage = horizontal_overlap / min(first_width, second_width)
    y_coverage = vertical_overlap / min(first_height, second_height)
    x_center_delta = abs((first.x1 + first.x2) / 2 - (second.x1 + second.x2) / 2)
    y_center_delta = abs((first.y1 + first.y2) / 2 - (second.y1 + second.y2) / 2)
    vertically_continuous = (
        x_coverage >= 0.9
        and x_center_delta <= 0.15 * min(first_width, second_width)
        and y_center_delta <= 0.9 * max(first_height, second_height)
    )
    horizontally_continuous = (
        y_coverage >= 0.9
        and y_center_delta <= 0.15 * min(first_height, second_height)
        and x_center_delta <= 0.9 * max(first_width, second_width)
    )
    return vertically_continuous or horizontally_continuous


def deduplicate_detections(
    detections: list[Detection],
    *,
    nms_iou_threshold: float = 0.75,
    same_label_iou_threshold: float = 0.45,
) -> list[Detection]:
    """Apply confidence-ranked NMS without deleting adjacent different foods."""

    ordered = sorted(
        enumerate(detections),
        key=lambda item: (item[1].confidence, item[1].quantity, -item[0]),
        reverse=True,
    )
    kept: list[tuple[int, Detection]] = []
    # Same-label fragments can form an overlap chain: A overlaps B, B overlaps C,
    # while A and C do not overlap. Keep suppressed fragments as comparison
    # anchors so C cannot survive merely because B was already suppressed.
    same_label_anchors: list[Detection] = []
    for original_index, candidate in ordered:
        suppress = False
        if candidate.box is not None:
            for _, existing in kept:
                if existing.box is None:
                    continue
                overlap = intersection_over_union(candidate.box, existing.box)
                same_label = normalize_food_name(
                    candidate.label
                ) == normalize_food_name(existing.label)
                if overlap >= nms_iou_threshold or (
                    same_label
                    and (
                        overlap >= same_label_iou_threshold
                        or _same_label_near_duplicate(candidate.box, existing.box)
                    )
                ):
                    suppress = True
                    break
            if not suppress:
                for existing in same_label_anchors:
                    if existing.box is None or normalize_food_name(
                        candidate.label
                    ) != normalize_food_name(existing.label):
                        continue
                    overlap = intersection_over_union(candidate.box, existing.box)
                    if overlap >= same_label_iou_threshold or _same_label_near_duplicate(
                        candidate.box, existing.box
                    ):
                        suppress = True
                        break
            same_label_anchors.append(candidate)
        if not suppress:
            kept.append((original_index, candidate))
    return [detection for _, detection in sorted(kept, key=lambda item: item[0])]


def _normalize_unit(value: str) -> str:
    normalized = normalize_food_name(value)
    aliases = {
        "items": "item",
        "pieces": "item",
        "packages": "package",
        "packs": "package",
        "cartons": "carton",
        "bottles": "bottle",
        "containers": "container",
        "bags": "bag",
        "cups": "cup",
    }
    return aliases.get(normalized, normalized or "item")


def extract_openrouter_detection_document(payload: object) -> dict[str, object]:
    """Extract the provider-authored JSON document without retaining response metadata."""
    try:
        assert isinstance(payload, dict)
        choices = payload["choices"]
        assert isinstance(choices, list) and choices
        message = choices[0]["message"]
        content = message["content"]
        assert isinstance(content, str)
        document = json.loads(content)
        assert isinstance(document, dict) and set(document) == {"detections"}
        raw_detections = document["detections"]
        assert isinstance(raw_detections, list)
    except (
        AssertionError,
        KeyError,
        IndexError,
        TypeError,
        json.JSONDecodeError,
    ) as exc:
        raise RuntimeError(
            "OpenRouter vision returned malformed structured output"
        ) from exc
    return document


def parse_openrouter_detection_response(
    payload: object,
    canonical_targets: list[str],
    *,
    shelf_life: ShelfLifeRegistry | None = None,
) -> list[Detection]:
    """Validate localized visible facts, normalize names, and de-duplicate boxes."""

    document = extract_openrouter_detection_document(payload)
    raw_detections = document["detections"]
    assert isinstance(raw_detections, list)

    registry = shelf_life or load_shelf_life_registry("data/shelf_life.json")
    canonical_target_keys = {normalize_food_name(label) for label in canonical_targets}
    if not canonical_target_keys:
        raise RuntimeError("OpenRouter vision requires at least one canonical target")

    detections: list[Detection] = []
    required_fields = {
        "name",
        "quantity",
        "unit",
        "confidence",
        "bbox",
        "visible_condition",
        "printed_date",
    }
    for raw_detection in raw_detections:
        if not isinstance(raw_detection, dict) or set(raw_detection) != required_fields:
            raise RuntimeError("OpenRouter vision returned an invalid detection")
        raw_name = raw_detection.get("name")
        raw_box = raw_detection.get("bbox")
        raw_condition = raw_detection.get("visible_condition")
        raw_printed_date = raw_detection.get("printed_date")
        if not isinstance(raw_name, str) or not normalize_food_name(raw_name):
            raise RuntimeError("OpenRouter vision returned an invalid detection name")
        if not isinstance(raw_box, dict) or set(raw_box) != {"x1", "y1", "x2", "y2"}:
            raise RuntimeError("OpenRouter vision returned an invalid detection box")
        if not isinstance(raw_condition, dict) or set(raw_condition) != {
            "ripeness",
            "browning",
            "wilting",
            "visible_spoilage",
            "notes",
        }:
            raise RuntimeError(
                "OpenRouter vision returned an invalid visible condition"
            )
        if not isinstance(raw_condition["notes"], str):
            raise RuntimeError(
                "OpenRouter vision returned an invalid visible condition note"
            )
        if not isinstance(raw_printed_date, dict) or set(raw_printed_date) != {
            "legible",
            "text",
            "date",
            "kind",
            "confidence",
        }:
            raise RuntimeError(
                "OpenRouter vision returned invalid printed-date evidence"
            )
        if not isinstance(raw_printed_date["legible"], bool) or (
            raw_printed_date["legible"] is False
            and raw_printed_date
            != {
                "legible": False,
                "text": "",
                "date": "",
                "kind": "other",
                "confidence": 0,
            }
        ):
            raise RuntimeError(
                "OpenRouter vision returned invalid printed-date evidence"
            )
        try:
            if raw_detection["quantity"] != 1:
                raise ValueError("one box must represent exactly one physical item")
            detection = Detection(
                label=raw_name,
                observed_name=raw_name,
                quantity=1,
                unit=_normalize_unit(raw_detection["unit"]),
                confidence=raw_detection["confidence"],
                box=BoundingBox.model_validate(raw_box),
                visible_condition=VisibleCondition.model_validate(
                    {
                        **raw_condition,
                        "notes": raw_condition["notes"] or None,
                    }
                ),
                printed_date=(
                    PrintedDateEvidence.model_validate(
                        {
                            key: value
                            for key, value in raw_printed_date.items()
                            if key != "legible"
                        }
                    )
                    if raw_printed_date["legible"] is True
                    else None
                ),
            )
        except Exception as exc:
            raise RuntimeError(
                "OpenRouter vision returned an invalid detection"
            ) from exc
        if detection.box is not None and (
            detection.box.x2 <= detection.box.x1 or detection.box.y2 <= detection.box.y1
        ):
            raise RuntimeError("OpenRouter vision returned invalid box geometry")
        detections.append(registry.enrich(detection))
    return deduplicate_detections(detections)


class OpenRouterVisionClient:
    """Real OpenRouter image inference with no mock fallback."""

    def __init__(
        self,
        api_key: str,
        model: str,
        shelf_life_path: Path = Path("data/shelf_life.json"),
    ):
        if not api_key:
            raise ValueError("OPENROUTER_API_KEY is required for OpenRouter vision")
        self.api_key = api_key
        self.model = model
        self.shelf_life = load_shelf_life_registry(str(shelf_life_path))

    async def detect_with_evidence(
        self,
        image_path: Path,
        labels: list[str],
    ) -> OpenRouterVisionResult:
        mime_type = mimetypes.guess_type(image_path.name)[0] or "image/jpeg"
        if mime_type not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
            mime_type = "image/jpeg"
        encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
        box_schema = {
            "type": "object",
            "properties": {
                "x1": {"type": "number", "minimum": 0, "maximum": 1},
                "y1": {"type": "number", "minimum": 0, "maximum": 1},
                "x2": {"type": "number", "minimum": 0, "maximum": 1},
                "y2": {"type": "number", "minimum": 0, "maximum": 1},
            },
            "required": ["x1", "y1", "x2", "y2"],
            "additionalProperties": False,
        }
        visible_condition_schema = {
            "type": "object",
            "properties": {
                "ripeness": {
                    "type": "string",
                    "enum": ["unknown", "unripe", "ripe", "overripe"],
                },
                "browning": {
                    "type": "string",
                    "enum": ["unknown", "none", "mild", "moderate", "severe"],
                },
                "wilting": {
                    "type": "string",
                    "enum": ["unknown", "none", "mild", "moderate", "severe"],
                },
                "visible_spoilage": {
                    "type": "string",
                    "enum": ["unknown", "none", "possible", "clear"],
                },
                "notes": {"type": "string"},
            },
            "required": [
                "ripeness",
                "browning",
                "wilting",
                "visible_spoilage",
                "notes",
            ],
            "additionalProperties": False,
        }
        printed_date_schema = {
            "type": "object",
            "properties": {
                "legible": {"type": "boolean"},
                "text": {"type": "string"},
                "date": {"type": "string"},
                "kind": {
                    "type": "string",
                    "enum": ["use_by", "best_before", "sell_by", "packed_on", "other"],
                },
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
            "required": ["legible", "text", "date", "kind", "confidence"],
            "additionalProperties": False,
        }
        schema = {
            "type": "object",
            "properties": {
                "detections": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {
                                "type": "string",
                            },
                            "quantity": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 1,
                            },
                            "unit": {
                                "type": "string",
                            },
                            "confidence": {
                                "type": "number",
                                "minimum": 0,
                                "maximum": 1,
                            },
                            "bbox": box_schema,
                            "visible_condition": visible_condition_schema,
                            "printed_date": printed_date_schema,
                        },
                        "required": [
                            "name",
                            "quantity",
                            "unit",
                            "confidence",
                            "bbox",
                            "visible_condition",
                            "printed_date",
                        ],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["detections"],
            "additionalProperties": False,
        }
        prompt = (
            "Act as a conservative grocery object detector for a top-down refrigerator "
            "camera. Name every clearly visible food or food package using the most "
            "specific ordinary name supported by the pixels; this is open vocabulary. "
            "The following names are normalization targets, not a whitelist or a preference: "
            f"{json.dumps(labels)}. Never replace a more specific visible identity with a "
            "generic target such as leftover container. Name visible produce by type. Return "
            "one detection per visually distinct physical item or package. Quantity must "
            "always be 1. Never group several items into one detection; only separately "
            "localized boxes can affect inventory. "
            "Do not infer hidden items, do not count printed package pictures, and omit "
            "ambiguous objects. Bounding boxes are normalized x1,y1,x2,y2 coordinates "
            "from 0 to 1. Confidence must reflect visual certainty. Report only observable "
            "visible_condition facts: ripeness, browning, wilting, visible spoilage, and a "
            "short note grounded in pixels (use an empty note when there is nothing to add). "
            "Use unknown when a condition does not apply or cannot be seen. Never estimate "
            "when the item entered the fridge. Set printed_date.legible true only when the "
            "exact date text is genuinely legible in this frame. Otherwise set legible false, "
            "text and date to empty strings, kind to other, and confidence to 0."
        )
        request_payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime_type};base64,{encoded}",
                            },
                        },
                    ],
                }
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "fridge_detections",
                    "strict": True,
                    "schema": schema,
                },
            },
            "provider": {
                "require_parameters": True,
                "data_collection": "deny",
                "zdr": True,
            },
            "temperature": 0,
            "max_tokens": 2048,
        }
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://mr-fridge-production.up.railway.app",
                    "X-Title": "Mr. Fridge",
                },
                json=request_payload,
            )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = response.text.strip()[:2000]
            raise RuntimeError(
                f"OpenRouter vision failed with HTTP {response.status_code}: "
                f"{detail or 'provider returned an empty error response'}"
            ) from exc
        provider_payload = response.json()
        detections = parse_openrouter_detection_response(
            provider_payload,
            labels,
            shelf_life=self.shelf_life,
        )
        return OpenRouterVisionResult(
            raw_document=extract_openrouter_detection_document(provider_payload),
            detections=detections,
        )

    async def detect(self, image_path: Path, labels: list[str]) -> list[Detection]:
        result = await self.detect_with_evidence(image_path, labels)
        return result.detections


class MockVisionClient:
    """Deterministic inventory sequence for development and end-to-end tests."""

    def __init__(self):
        self.capture_number = 0

    @staticmethod
    def _boxes(
        label: str, count: int, row: int, confidence: float = 0.94
    ) -> list[Detection]:
        result: list[Detection] = []
        for index in range(count):
            x1 = 0.08 + (index % 8) * 0.105
            y1 = 0.1 + row * 0.22
            result.append(
                Detection(
                    label=label,
                    confidence=confidence,
                    box=BoundingBox(
                        x1=x1,
                        y1=y1,
                        x2=min(0.98, x1 + 0.075),
                        y2=min(0.98, y1 + 0.16),
                    ),
                )
            )
        return result

    async def detect(self, image_path: Path, labels: list[str]) -> list[Detection]:
        del image_path, labels
        self.capture_number += 1
        # The first two frames establish a stable inventory. Subsequent frames
        # demonstrate consumption and two-frame missing-item confirmation.
        if self.capture_number <= 2:
            counts = {"milk carton": 1, "egg": 6, "apple": 4, "yogurt": 2}
        elif self.capture_number == 3:
            counts = {"egg": 4, "apple": 3, "yogurt": 2}
        else:
            counts = {"egg": 4, "apple": 3, "yogurt": 1}
        detections: list[Detection] = []
        for row, (label, count) in enumerate(counts.items()):
            detections.extend(self._boxes(label, count, row))
        return detections


def build_vision_client(settings: Settings) -> VisionClient:
    runtime = vision_runtime_status(settings)
    if not runtime["ready"]:
        return UnavailableVisionClient(str(runtime["reason"]))
    if settings.vision_backend == "http":
        return HttpLocateAnythingClient(settings.vision_url, settings.vision_api_key)
    if settings.vision_backend == "openrouter":
        return OpenRouterVisionClient(
            settings.openrouter_api_key or "",
            settings.openrouter_vision_model,
            settings.shelf_life_path,
        )
    return MockVisionClient()
