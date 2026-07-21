from __future__ import annotations

import io
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

# The GPU adapter is a top-level wheel package; add the checkout root when
# pytest is launched through its console script (which otherwise adds only src/).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gpu_service.app as gpu_app


class StubWorker:
    def __init__(self, answer: object, expected_vocabulary: list[str] | None = None):
        self.answer = answer
        self.expected_vocabulary = expected_vocabulary or ["milk carton"]

    def detect(self, frame: Image.Image, vocabulary: list[str]) -> dict[str, object]:
        assert frame.mode == "RGB"
        assert vocabulary == self.expected_vocabulary
        return {"answer": self.answer}


def jpeg_bytes() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(output, format="JPEG")
    return output.getvalue()


def post_detection(client: TestClient, labels: str = '["milk carton"]'):
    return client.post(
        "/detect",
        data={"labels": labels},
        files={"image": ("fridge.jpg", jpeg_bytes(), "image/jpeg")},
    )


def test_gpu_endpoint_accepts_explicit_no_object_answer(monkeypatch) -> None:
    answer = "<ref>milk carton</ref><box>None</box>"
    monkeypatch.setattr(gpu_app, "get_worker", lambda: StubWorker(answer))

    response = post_detection(TestClient(gpu_app.app))

    assert response.status_code == 200
    assert response.json() == {
        "detections": [],
        "raw_answer": answer,
        "complete": True,
        "labels": ["milk carton"],
    }


def test_gpu_endpoint_rejects_malformed_model_answer(monkeypatch) -> None:
    monkeypatch.setattr(gpu_app, "get_worker", lambda: StubWorker("No objects in this image"))

    response = post_detection(TestClient(gpu_app.app))

    assert response.status_code == 502
    assert response.json() == {"detail": "LocateAnything returned malformed output"}


def test_gpu_endpoint_rejects_response_without_text_answer(monkeypatch) -> None:
    monkeypatch.setattr(gpu_app, "get_worker", lambda: StubWorker(None))

    response = post_detection(TestClient(gpu_app.app))

    assert response.status_code == 502
    assert response.json() == {"detail": "LocateAnything returned an invalid response"}


def test_gpu_endpoint_rejects_omitted_requested_label(monkeypatch) -> None:
    worker = StubWorker(
        "<ref>milk carton</ref><box>none</box>",
        expected_vocabulary=["milk carton", "egg"],
    )
    monkeypatch.setattr(gpu_app, "get_worker", lambda: worker)

    response = post_detection(TestClient(gpu_app.app), '["milk carton", "egg"]')

    assert response.status_code == 502
    assert response.json() == {"detail": "LocateAnything returned malformed output"}


def test_gpu_readiness_checks_that_model_can_load(monkeypatch) -> None:
    def unavailable_worker():
        raise RuntimeError("CUDA model failed to load")

    monkeypatch.setattr(gpu_app, "get_worker", unavailable_worker)

    response = TestClient(gpu_app.app).get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"detail": "LocateAnything model is unavailable"}


def test_gpu_liveness_does_not_load_model(monkeypatch) -> None:
    def unavailable_worker():
        raise AssertionError("liveness must not initialize the model")

    monkeypatch.setattr(gpu_app, "get_worker", unavailable_worker)

    response = TestClient(gpu_app.app).get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
