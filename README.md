# Mr. Fridge

Mr. Fridge is an event-driven fridge inventory prototype that turns a camera view of a fridge into a reviewable inventory. It is designed to make a real demo easy: use an ESP32-S3 camera node for an installed fridge, or place a phone in the fridge for a judge-friendly camera fallback.

It currently supports:

- A one-USB-C **ESP32S3 CAM V1.0** node sleeps with its camera and Wi-Fi off while the door is closed.
- A magnetic reed or low-power Hall switch on exposed GPIO14 is the sole door sensor and deep-sleep wake source.
- On a confirmed opening, the ceiling-mounted camera records the item transaction from above and uploads an ordered JPEG sequence to the hub. The target profile is 1920×1080 at 15 fps when the detected camera supports it.
- A hub running on macOS, Linux, or an optional Raspberry Pi stores the event frames, serves the responsive dashboard, and sends a closing frame to a separate NVIDIA LocateAnything GPU service.
- Inventory history estimates additions, removals, and item age only after visual observations; users can correct uncertain results.
- An optional OpenRouter or OpenAI planner turns verified inventory, goals, preferences, and budgets into a structured restock proposal.
- Deterministic application code—not the LLM—enforces allergens, dislikes, category/SKU allowlists, price anomalies, duplicates, spending limits, and approval rules.

The current hardware node has **no MQ or other gas sensors**. It cannot smell food, measure air quality, or determine that food is safe. The complete software demo also runs without hardware using generated frames, simulated detections, SQLite, a local planner, and a mock merchant that never spends money.

## Judge quick start

The hosted dashboard is available at [mr-fridge-production.up.railway.app](https://mr-fridge-production.up.railway.app). No dashboard token is required for the demo.

For the phone-camera flow:

1. Open the dashboard on a phone and select the phone camera source.
2. Allow camera access. The app asks for the rear ultra-wide (`0.5×`) camera when the browser exposes it.
3. Place the phone securely with its rear camera facing the fridge interior. Start with the door closed/dark.
4. Open the door. The app calibrates locally against the dark baseline, detects the sustained brightness change, upgrades capture to a requested 1080p/15 fps, and sends only the bright event frames for recognition.
5. Add or remove an item. During the open event, the live preview can draw boxes over localized detections. Closing the event triggers the final authoritative scan and inventory reconciliation.

The current production backend is a separate authenticated GPU service running NVIDIA LocateAnything-3B. If the live GPU is unavailable, do **not** claim the OpenRouter fallback is LocateAnything; the dashboard status identifies the active backend and model.

For a completely offline judge walkthrough, run the local demo below and use **Simulate door cycle**. The mock path is intentionally labelled as a simulation.

## Architecture

```mermaid
flowchart LR
    R["Reed switch<br/>door state"] --> E["ESP32S3 CAM V1.0<br/>camera node"]
    C["Likely OV3660<br/>top-down camera"] --- E
    E -->|"events + ordered JPEG frames"| H["Local hub<br/>Mac / Linux / optional Pi"]
    T["Optional phone camera<br/>judge fallback"] -->|"HTTPS event frames"| H
    H -->|"closing JPEG over HTTPS"| G["NVIDIA GPU<br/>LocateAnything-3B"]
    G -->|"labels + boxes"| I["Inventory + age history"]
    I --> L["Structured restock planner"]
    L --> D["Deterministic policy gate"]
    D --> M["Catalog / handoff / test checkout"]
    H --> U["Responsive viewer dashboard"]
```

Important boundaries:

- The ESP32S3 CAM V1.0 has no onboard door, light, motion, or Hall sensor. A camera-only node cannot notice a door event while it is in deep sleep, so the production build requires the external door contact.
- GPIO14 is exposed on this V1.0 carrier and is RTC-capable. The published headers do not expose the previously proposed GPIO21 input.
- The firmware requests FHD only after runtime sensor detection. The likely OV3660 supports 1920×1080; an OV2640 fallback is limited to 1600×1200. Network and JPEG throughput determine the measured accepted frame rate, so 15 fps is a target rather than a guarantee.
- LocateAnything detects visible categories and boxes. It does not see behind packages, prove spoilage or food safety, or independently authorize an order.
- Automatic checkout remains opt-in and policy-limited. Retail catalog discovery, an Instacart user handoff, and Stripe test checkout do not give the LLM unrestricted purchasing authority.

## Run the complete local demo

Python 3.11+ is required.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[dev]'
cp .env.example .env
mr-fridge
```

Open <http://127.0.0.1:8080>. Press **Simulate door cycle** four times: the first two establish inventory; the next two confirm lower counts before a restock cart is created. You can also use:

```bash
mr-fridge-simulate --cycles 4
```

Run the tests:

```bash
pytest
```

## Production deployment

The application is split into a lightweight web/API hub and a GPU-only recognition service:

```mermaid
flowchart LR
    P["Phone or ESP32-S3 camera"] --> H["Railway hub + dashboard"]
    H -->|"authenticated HTTPS /detect"| G["RunPod GPU: LocateAnything-3B"]
    G --> H
    H --> I["SQLite inventory + event evidence"]
```

### Railway hub

Deploy the repository with the root `Dockerfile`, then configure the following server-side variables:

```dotenv
MR_FRIDGE_VISION_BACKEND=http
MR_FRIDGE_VISION_URL=https://your-runpod-pod-8090.proxy.runpod.net
MR_FRIDGE_VISION_API_KEY=long-random-shared-service-secret
```

The hub should report `vision_backend: http` and `model: nvidia/LocateAnything` at `/api/status`. Keep the key in Railway and the GPU host only; it never belongs in the browser, firmware source, screenshots, or Git.

### RunPod GPU service

Use a CUDA-capable GPU with **at least 48 GB VRAM** for a reliable full-resolution LocateAnything request. The 24 GB RTX 4090 can load the model but does not leave enough memory for the refrigerator-photo attention pass. An RTX A6000, L40/L40S, or comparable 48 GB GPU is appropriate.

Build `gpu_service/Dockerfile` in a CUDA registry or install the service manually using the next section. Expose port `8090` as HTTP, set `LOCATEANYTHING_API_KEY`, and verify:

```bash
curl https://your-gpu-host/health/live
curl https://your-gpu-host/health/ready
```

`/health/ready` loads the model; it must return `{"status":"ready"...}` before pointing Railway at the service.

## Connect the ESP32-S3 camera node

1. Confirm that the carrier is marked **ESP32S3 CAM V1.0** and has the documented single USB-C connector. Read [the hardware guide](docs/HARDWARE.md) before applying power or soldering.
2. Wire the fail-safe reed or push-pull Hall switch to GPIO14 so a closed door reads LOW and an open door reads HIGH. The node has no knock or MQ wiring.
3. Copy `firmware/mr_fridge_node/include/private_config.h.example` to the ignored `private_config.h`, then set the Wi-Fi SSID/password, hub URL, hub access token, and camera token. Never commit that file.
4. Configure the hub with `MR_FRIDGE_VIDEO_BACKEND=esp32`, leave `MR_FRIDGE_SERIAL_PORT` blank, and give `MR_FRIDGE_ACCESS_TOKEN` and `MR_FRIDGE_PHONE_CAMERA_TOKEN` the same values compiled into the node.
5. Build and flash only the serial port you have positively identified:

   ```bash
   pio run -d firmware/mr_fridge_node -e esp32s3_cam_v1
   pio run -d firmware/mr_fridge_node -e esp32s3_cam_v1 \
     -t upload --upload-port <verified-serial-port>
   ```

6. Check the serial log for the detected camera model, PSRAM, resolution, hotspot association, hub response, and measured `accepted_fps`. Then test door-open wake, stable close, rapid open-close, timeouts, and deep-sleep wake before mounting.
7. Mount the lens rigidly on the fridge ceiling, looking down and slightly toward the door. Verify `MRF_CAMERA_VFLIP`/`MRF_CAMERA_HMIRROR` with a labelled grid and keep the view inside the fridge.

In deployed sleep, the firmware deinitializes the camera, turns Wi-Fi off, lowers CPU frequency, and wakes from the GPIO14 door contact or a periodic heartbeat. Camera deinitialization does not physically cut the sensor rail on a board without a load switch, and the development-board regulator/LED/USB circuitry can dominate sleep current. Measure the assembled node at the battery; add a low-leakage camera-rail switch if the measured budget requires it.

For the current no-sensor refrigerator trial, the ignored private configuration explicitly enables `MRF_ALWAYS_ON_TEST_MODE=1`, disables deep sleep, and sets the firmware session timeout to zero. Start the hub with `MR_FRIDGE_MAX_RECORDING_SECONDS=0` as well and power the board from USB. ESP32 and phone frames now enter the same bounded recognition buffer; **Recognize now** compares up to three recent clear views and applies one consensus observation. Remove every zero-timeout/always-on override before evaluating battery life.

Plain HTTP is acceptable only for an isolated bench hotspot. Use a trusted TLS certificate/CA for production because fridge images are private household data. See the [hardware guide](docs/HARDWARE.md) and [phone/judge demo guide](docs/PHONE_DEMO.md).

## Run LocateAnything on a GPU host

The ESP32-S3 only captures and uploads JPEGs; it cannot run LocateAnything. Follow NVIDIA's [official LocateAnything setup](https://github.com/NVlabs/Eagle/tree/main/Embodied), then expose the included adapter from a CUDA GPU host:

```bash
git clone https://github.com/NVlabs/Eagle.git
python -m pip install -e Eagle/Embodied
python -m pip install /path/to/Mr.Fridge
python -m pip install -r /path/to/Mr.Fridge/gpu_service/requirements.txt
export LOCATEANYTHING_API_KEY='replace-with-a-long-random-secret'
uvicorn gpu_service.app:app --host 0.0.0.0 --port 8090
```

On the hub:

```dotenv
MR_FRIDGE_VISION_BACKEND=http
MR_FRIDGE_VISION_URL=https://your-gpu-host.example:8090
MR_FRIDGE_VISION_API_KEY=replace-with-the-same-secret
```

Use TLS for this link. The adapter uses NVIDIA's documented `LocateAnythingWorker.detect()` and parses its 0–1000 box-token format.

For a supervised real-fridge trial when a CUDA host is unavailable, set
`MR_FRIDGE_VISION_BACKEND=openrouter`, `OPENROUTER_API_KEY`, and optionally
`MR_FRIDGE_OPENROUTER_VISION_MODEL`. This fallback uses image input plus strict
structured detections and requests Zero Data Retention routing. It sends the
selected fridge frames to OpenRouter and the selected model provider, so it
must be an explicit user choice; it is not LocateAnything and should not be
used as evidence of LocateAnything accuracy.

### Model license warning

As of July 20, 2026, the published `nvidia/LocateAnything-3B` model license restricts it to **non-commercial research or evaluation**. This prototype is suitable for that scope. Before selling or operating a commercial grocery service, obtain appropriate permission or replace the model with commercially licensed weights. Review the [model license](https://huggingface.co/nvidia/LocateAnything-3B/blob/main/LICENSE) yourself.

## Enable an optional LLM planner

The deterministic local planner is the default. OpenRouter can be enabled with a server-side key:

```dotenv
MR_FRIDGE_LLM_BACKEND=openrouter
OPENROUTER_API_KEY=replace-with-a-rotated-server-side-key
MR_FRIDGE_OPENROUTER_MODEL=openai/gpt-5.6-luna
```

OpenAI is also supported through `MR_FRIDGE_LLM_BACKEND=openai`, `OPENAI_API_KEY`, and `MR_FRIDGE_OPENAI_MODEL`. Do not put either provider key in firmware, browser storage, source control, screenshots, or logs.

The LLM returns a validated, typed restock plan. It has no direct retailer or payment tool; normal application code quotes allowed products and decides whether a cart is blocked, awaits approval, or qualifies for the user's narrow opt-in automation policy. See [architecture and policy details](docs/ARCHITECTURE.md), [commerce boundaries](docs/COMMERCE.md), and [deployment notes](docs/DEPLOYMENT.md).

## How Codex and GPT-5.6 were used

This project was built iteratively in Codex with GPT-5.6. The collaboration covered the ESP32-S3 capture firmware, the phone-camera light-trigger workflow, inventory reconciliation rules, mobile and desktop dashboard flows, vision-service integration, automated tests, and deployment troubleshooting.

Codex was used as an implementation partner: it inspected the existing repository, made scoped code changes, ran local checks, and verified the live Railway and RunPod services. The final system still keeps safety-critical behavior in ordinary application code: the model proposes visible objects and boxes, while schema validation, inventory reconciliation, allergen warnings, pricing limits, and ordering approval remain deterministic and reviewable.

For the Build Week demo, we recommend showing the phone-in-fridge workflow, the live boxes, the final inventory update, and the `/api/status` model indicator. Explain that GPT-5.6/Codex accelerated the build and testing process; do not present generated text or vision output as certainty about food safety.

## Repository map

```text
firmware/mr_fridge_node/  ESP32S3 CAM V1.0 PlatformIO firmware
src/mr_fridge/            hub API, event capture, inventory, planning, and policy
gpu_service/              GPU-hosted LocateAnything HTTP adapter
web/                      dependency-free responsive dashboard and phone fallback
tests/                    unit and vertical-slice tests
deploy/                   optional Linux systemd example
docs/                     hardware, architecture, demo, and deployment notes
```

## Prototype limitations

- A single ceiling camera cannot see behind opaque packages or through shelves. Counts and approximate item ages need user correction before production use.
- There is no gas, odor, temperature, or humidity sensor in the current node. Add validated temperature/history sensing before making cold-chain claims, and never present visual age estimates as food-safety advice.
- Access-token and TLS controls must be configured before the hub is reachable by another device; they are not a complete multi-household identity system.
- The ESP32 upload is an ordered JPEG sequence, not hardware-encoded H.264. FHD/15 fps depends on the actual sensor, Wi-Fi, hub latency, and JPEG size.
- Retail integrations are discovery, user handoff, mock submission, or Stripe test-mode flows. No production adapter in this repository may perform an unattended real grocery purchase.
