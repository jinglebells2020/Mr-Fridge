FROM nvidia/cuda:12.4.1-cudnn-devel-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/workspace/huggingface

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3.11 python3.11-dev python3-pip git libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /usr/bin/python3.11 /usr/local/bin/python \
    && ln -sf /usr/bin/pip3 /usr/local/bin/pip

WORKDIR /opt/app
COPY gpu_service/requirements.txt /opt/app/gpu_service/requirements.txt
RUN python -m pip install --upgrade pip \
    && python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124 \
    && python -m pip install -r gpu_service/requirements.txt \
    && git clone --depth 1 https://github.com/NVlabs/Eagle.git /opt/eagle \
    && python -m pip install -e /opt/eagle/Embodied

COPY src /opt/app/src
COPY gpu_service /opt/app/gpu_service

ENV PYTHONPATH=/opt/eagle/Embodied:/opt/app/src:/opt/app
EXPOSE 8090
CMD ["python", "-m", "uvicorn", "gpu_service.app:app", "--host", "0.0.0.0", "--port", "8090"]
