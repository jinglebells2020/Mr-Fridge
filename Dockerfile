FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MR_FRIDGE_DATABASE_PATH=/app/storage/mr_fridge.db \
    MR_FRIDGE_CAPTURE_DIRECTORY=/app/storage/captures \
    MR_FRIDGE_RECORDING_DIRECTORY=/app/storage/recordings \
    MR_FRIDGE_WEB_DIRECTORY=/app/web \
    MR_FRIDGE_REQUIRE_HTTPS=true \
    MR_FRIDGE_CAMERA_BACKEND=mock \
    MR_FRIDGE_VIDEO_BACKEND=phone \
    MR_FRIDGE_VISION_BACKEND=mock \
    MR_FRIDGE_LLM_BACKEND=mock \
    MR_FRIDGE_MERCHANT_BACKEND=mock \
    MR_FRIDGE_AIR_QUALITY_ENABLED=false

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY gpu_service ./gpu_service
RUN pip install --no-cache-dir .

COPY web ./web
COPY data/shelf_life.json ./data/shelf_life.json
RUN mkdir -p /app/storage/captures /app/storage/recordings

EXPOSE 8080

CMD ["sh", "-c", "exec uvicorn mr_fridge.api:app --host 0.0.0.0 --port \"${PORT:-8080}\""]
