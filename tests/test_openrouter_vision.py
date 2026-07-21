from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from mr_fridge.models import BoundingBox, Detection
from mr_fridge.vision import (
    OpenRouterVisionClient,
    deduplicate_detections,
    intersection_over_union,
    parse_openrouter_detection_response,
)


def raw_detection(
    name: str,
    *,
    confidence: float = 0.9,
    bbox: dict | None = None,
    quantity: int = 1,
    unit: str = "item",
    printed_date: dict | None = None,
) -> dict:
    return {
        "name": name,
        "quantity": quantity,
        "unit": unit,
        "confidence": confidence,
        "bbox": bbox or {"x1": 0.1, "y1": 0.2, "x2": 0.4, "y2": 0.7},
        "visible_condition": {
            "ripeness": "unknown",
            "browning": "none",
            "wilting": "unknown",
            "visible_spoilage": "none",
            "notes": "",
        },
        "printed_date": printed_date
        or {
            "legible": False,
            "text": "",
            "date": "",
            "kind": "other",
            "confidence": 0,
        },
    }


def response_for(detections: list[dict]) -> dict:
    return {
        "choices": [
            {
                "message": {
                    "content": json.dumps({"detections": detections}),
                }
            }
        ]
    }


def test_openrouter_normalizes_synonyms_without_inventing_entry_date() -> None:
    detections = parse_openrouter_detection_response(
        response_for([raw_detection("Cream cheese")]),
        ["apple", "cheese"],
    )

    assert len(detections) == 1
    assert detections[0].label == "cheese"
    assert detections[0].observed_name == "cream cheese"
    assert detections[0].visible_condition.browning == "none"
    assert detections[0].printed_date is None
    assert detections[0].shelf_life_source["record_id"] == 10


def test_openrouter_accepts_open_vocabulary_name_without_forcing_target() -> None:
    detections = parse_openrouter_detection_response(
        response_for([raw_detection("Dragon fruit")]),
        ["apple"],
    )

    assert detections[0].label == "dragon fruit"
    assert detections[0].visible_condition.visible_spoilage == "none"


@pytest.mark.parametrize(
    "raw",
    [
        raw_detection(
            "apple",
            bbox={"x1": 0.6, "y1": 0.2, "x2": 0.4, "y2": 0.7},
        ),
        raw_detection("apple", quantity=3),
        {**raw_detection("apple"), "visible_condition": {"ripeness": "ripe"}},
    ],
)
def test_openrouter_rejects_invalid_geometry_grouping_and_visible_evidence(
    raw: dict,
) -> None:
    with pytest.raises(RuntimeError):
        parse_openrouter_detection_response(response_for([raw]), ["apple"])


def test_nms_removes_aligned_same_label_continuation_but_keeps_adjacent_foods() -> None:
    detections = [
        Detection(
            label="milk carton",
            confidence=0.85,
            box=BoundingBox(x1=0.606, y1=0.299, x2=0.74, y2=0.46),
        ),
        Detection(
            label="milk carton",
            confidence=0.85,
            box=BoundingBox(x1=0.606, y1=0.406, x2=0.74, y2=0.567),
        ),
        Detection(
            label="banana",
            confidence=0.9,
            box=BoundingBox(x1=0.002, y1=0.69, x2=0.406, y2=0.949),
        ),
        Detection(
            label="leftover container",
            confidence=0.7,
            box=BoundingBox(x1=0.002, y1=0.85, x2=0.306, y2=1.0),
        ),
    ]

    assert intersection_over_union(
        detections[0].box, detections[1].box
    ) == pytest.approx(0.2012, abs=0.001)
    assert intersection_over_union(
        detections[2].box, detections[3].box
    ) == pytest.approx(0.251, abs=0.002)
    deduplicated = deduplicate_detections(detections)

    assert len(detections) == 4
    assert [item.label for item in deduplicated] == [
        "milk carton",
        "banana",
        "leftover container",
    ]


def test_nms_collapses_transitive_same_label_fragment_chain() -> None:
    detections = [
        Detection(
            label="milk carton",
            confidence=0.8,
            box=BoundingBox(x1=0.62, y1=0.0, x2=0.8, y2=0.22),
        ),
        Detection(
            label="milk carton",
            confidence=0.8,
            box=BoundingBox(x1=0.62, y1=0.18, x2=0.8, y2=0.38),
        ),
        Detection(
            label="milk carton",
            confidence=0.8,
            box=BoundingBox(x1=0.62, y1=0.35, x2=0.8, y2=0.55),
        ),
    ]

    assert len(deduplicate_detections(detections)) == 1


@pytest.mark.asyncio
async def test_openrouter_client_sends_open_vocabulary_visible_condition_contract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return response_for([raw_detection("Apple")])

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            captured["client_kwargs"] = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def post(self, url: str, **kwargs):
            captured["url"] = url
            captured["request"] = kwargs
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    image = tmp_path / "fridge.jpg"
    image.write_bytes(b"jpeg-test-payload")

    result = await OpenRouterVisionClient(
        "test-secret",
        "google/gemini-2.5-flash",
    ).detect(image, ["apple"])

    request = captured["request"]
    payload = request["json"]
    item_schema = payload["response_format"]["json_schema"]["schema"]["properties"][
        "detections"
    ]["items"]
    assert captured["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert request["headers"]["Authorization"] == "Bearer test-secret"
    assert payload["provider"] == {
        "require_parameters": True,
        "data_collection": "deny",
        "zdr": True,
    }
    assert payload["response_format"]["json_schema"]["strict"] is True
    assert "enum" not in item_schema["properties"]["name"]
    assert {"visible_condition", "printed_date"}.issubset(item_schema["required"])
    assert item_schema["properties"]["quantity"] == {
        "type": "integer",
        "minimum": 1,
        "maximum": 1,
    }
    assert item_schema["properties"]["bbox"]["type"] == "object"
    assert "open vocabulary" in payload["messages"][0]["content"][0]["text"]
    prompt = payload["messages"][0]["content"][0]["text"]
    assert "Never estimate when the item entered the fridge" in prompt
    assert "estimated_purchase_date" not in prompt
    assert payload["messages"][0]["content"][1]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )
    assert result[0].label == "apple"


@pytest.mark.asyncio
async def test_openrouter_client_surfaces_provider_error_without_mock_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeResponse:
        status_code = 400
        text = '{"error":{"message":"unsupported schema keyword"}}'

        def raise_for_status(self) -> None:
            request = httpx.Request(
                "POST", "https://openrouter.ai/api/v1/chat/completions"
            )
            response = httpx.Response(400, request=request)
            raise httpx.HTTPStatusError(
                "bad request", request=request, response=response
            )

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def post(self, url: str, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    image = tmp_path / "fridge.jpg"
    image.write_bytes(b"jpeg-test-payload")

    with pytest.raises(RuntimeError, match="HTTP 400.*unsupported schema keyword"):
        await OpenRouterVisionClient("test-secret", "google/gemini-2.5-flash").detect(
            image, ["apple"]
        )
