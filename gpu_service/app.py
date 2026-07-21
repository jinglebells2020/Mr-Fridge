from __future__ import annotations

import io
import json
import logging
import os
from functools import lru_cache
from threading import Lock

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from PIL import Image
from starlette.concurrency import run_in_threadpool

from mr_fridge.vision import LocateAnythingParseError, parse_locateanything_answer


app = FastAPI(title="Mr. Fridge LocateAnything GPU service", version="0.1.0")
_worker_lock = Lock()
logger = logging.getLogger(__name__)


def verify_api_key(authorization: str | None = Header(default=None)) -> None:
    expected = os.getenv("LOCATEANYTHING_API_KEY")
    if expected and authorization != f"Bearer {expected}":
        raise HTTPException(status_code=401, detail="invalid API key")


@lru_cache
def get_worker():
    try:
        from locateanything_worker import LocateAnythingWorker
    except ImportError as exc:
        raise RuntimeError(
            "Install NVlabs/Eagle/Embodied on this GPU host before starting the service"
        ) from exc
    model = os.getenv("LOCATEANYTHING_MODEL", "nvidia/LocateAnything-3B")
    use_batch_runtime = os.getenv("LOCATEANYTHING_BATCH_RUNTIME", "").lower() in {
        "1",
        "true",
        "yes",
    }
    return LocateAnythingWorker(model, use_batch_runtime=use_batch_runtime)


def _load_worker_serialized():
    with _worker_lock:
        return get_worker()


def _detect_serialized(frame: Image.Image, vocabulary: list[str]):
    # The cached worker owns one model instance. Keep both first load and
    # inference off the event loop and serialize access to that shared model.
    with _worker_lock:
        return get_worker().detect(frame, vocabulary)


@app.get("/health/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
@app.get("/health")
async def readiness() -> dict[str, str]:
    try:
        await run_in_threadpool(_load_worker_serialized)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="LocateAnything model is unavailable") from exc
    return {
        "status": "ready",
        "model": os.getenv("LOCATEANYTHING_MODEL", "nvidia/LocateAnything-3B"),
    }


@app.post("/detect", dependencies=[Depends(verify_api_key)])
async def detect(
    image: UploadFile = File(...),
    labels: str = Form(...),
) -> dict:
    try:
        vocabulary = json.loads(labels)
        if not isinstance(vocabulary, list) or not all(isinstance(item, str) for item in vocabulary):
            raise ValueError
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="labels must be a JSON string array") from exc

    raw = await image.read(12 * 1024 * 1024 + 1)
    if len(raw) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="image exceeds 12 MB")
    try:
        source = Image.open(io.BytesIO(raw))
        if source.width * source.height > 20_000_000:
            raise HTTPException(status_code=413, detail="image exceeds 20 megapixels")
        frame = source.convert("RGB")
        frame.load()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422, detail="invalid image") from exc

    try:
        result = await run_in_threadpool(_detect_serialized, frame, vocabulary)
    except Exception as exc:
        logger.exception("LocateAnything inference failed")
        raise HTTPException(status_code=502, detail="LocateAnything inference failed") from exc
    answer = result.get("answer") if isinstance(result, dict) else result
    if not isinstance(answer, str):
        raise HTTPException(status_code=502, detail="LocateAnything returned an invalid response")
    try:
        detections = parse_locateanything_answer(answer, expected_labels=vocabulary)
    except LocateAnythingParseError as exc:
        raise HTTPException(status_code=502, detail="LocateAnything returned malformed output") from exc
    return {
        "detections": [item.model_dump(mode="json") for item in detections],
        "raw_answer": answer,
        "complete": True,
        "labels": vocabulary,
    }
