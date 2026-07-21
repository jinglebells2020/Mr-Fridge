# Deployment notes

## Railway mobile demo

The root `Dockerfile` and `railway.toml` deploy the FastAPI hub and responsive web dashboard as one Railway service. The image has conservative public-demo defaults: mock camera capture, phone video input, mock vision, mock LLM planning, the mock merchant, no serial hardware, and no air-quality backend. No OpenRouter, grocery-provider, or Stripe credential is built into the image. `MockMerchant` can record a fake submitted order in the demo database, but it never contacts a retailer or payment provider.

Railway terminates TLS at its public edge. The app checks `X-Forwarded-Proto` for API requests, and `MR_FRIDGE_REQUIRE_HTTPS=true` is built into the image. Generate a Railway domain after deployment; the resulting `https://…up.railway.app` origin is a secure context, which mobile browsers require before they expose `getUserMedia()` for the phone-camera mode. Users must still grant camera permission in the browser. Do not embed the camera page in a third-party iframe unless that iframe is explicitly granted camera permission.

The Railway CLI must be authenticated and the account owner must approve creating a project before running these commands:

```bash
railway login
railway init --name mr-fridge-demo
railway add --service mr-fridge
railway service link mr-fridge
railway volume add --mount-path /app/storage
```

Set the public-demo configuration as Railway service variables. Keep all provider keys absent:

```bash
railway variable set --skip-deploys \
  MR_FRIDGE_CAMERA_BACKEND=mock \
  MR_FRIDGE_VIDEO_BACKEND=phone \
  MR_FRIDGE_VISION_BACKEND=mock \
  MR_FRIDGE_LLM_BACKEND=mock \
  MR_FRIDGE_MERCHANT_BACKEND=mock \
  MR_FRIDGE_AIR_QUALITY_ENABLED=false \
  MR_FRIDGE_REQUIRE_HTTPS=true \
  MR_FRIDGE_DATABASE_PATH=/app/storage/mr_fridge.db \
  MR_FRIDGE_CAPTURE_DIRECTORY=/app/storage/captures \
  MR_FRIDGE_RECORDING_DIRECTORY=/app/storage/recordings
```

Create separate random hub and camera secrets, keep the local copies private,
and send them to Railway without placing their values in shell history or
command output. The two credentials must never be equal.

```bash
umask 077
openssl rand -hex 32 > .railway-hub.token
openssl rand -hex 32 > .railway-camera.token
railway variable set --skip-deploys --stdin MR_FRIDGE_ACCESS_TOKEN < .railway-hub.token
railway variable set --skip-deploys --stdin MR_FRIDGE_PHONE_CAMERA_TOKEN < .railway-camera.token
```

The hub token is entered in the dashboard access dialog. The separate camera
token protects phone and ESP32 uploads through `X-Camera-Token`; compile that
camera token into the installed node without exposing it to viewer phones.
Store both credentials in a password manager and delete temporary local token
files when they are no longer needed. Never reuse an API-provider key as either
hub credential.

Deploy, create the HTTPS domain, and verify both the public health endpoint and an authenticated API endpoint:

```bash
railway up --service mr-fridge
railway domain --service mr-fridge
railway logs --service mr-fridge
```

Open the generated HTTPS URL on the phone, paste the hub token, finish onboarding, then grant camera access when starting phone-camera mode. Do not paste either token into a public issue, screenshot, log, or source file.

The volume mounted at `/app/storage` persists SQLite, captures, and recordings across restarts. Without that volume, all three are ephemeral. Run exactly one Railway replica: SQLite and a single attached Railway volume are not a horizontally scalable database design. Volume-backed deployments can also have a brief redeploy interruption. Back up the volume and define retention limits before collecting real household images or financial aggregates. For multi-replica or production use, migrate structured data to PostgreSQL and image/video data to private object storage.

Railway's `/healthz` deployment healthcheck only verifies startup; configure an external uptime monitor if continuous availability checks are required. Keep the service behind Railway HTTPS and keep `MR_FRIDGE_ACCESS_TOKEN` set—the current shared-token gate is appropriate for a supervised demo, not a complete multi-household authentication system.

## Hub host

The current hub receives events and JPEG sequences from the ESP32S3 CAM V1.0 over Wi-Fi. It does not need an attached Arduino, USB serial device, or Pi camera. Run it on a Mac/Linux laptop for a demo or on an optional always-on Linux/Raspberry Pi host for deployment.

Use Python 3.11+, create a dedicated environment, and configure the ESP32 video backend:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
cp .env.example .env
```

```dotenv
MR_FRIDGE_VIDEO_BACKEND=esp32
MR_FRIDGE_CAMERA_BACKEND=mock
MR_FRIDGE_SERIAL_PORT=
MR_FRIDGE_AIR_QUALITY_ENABLED=false
MR_FRIDGE_ACCESS_TOKEN=<strong-random-hub-secret>
MR_FRIDGE_PHONE_CAMERA_TOKEN=<different-strong-random-camera-secret>
```

Set the GPU URL/secret when LocateAnything is remote, then run `mr-fridge`. The hub and the firmware must use matching hub/camera tokens. The current ESP32-S3 node has no MQ sensors, so keep the legacy air-quality backend disabled.

For an optional Raspberry Pi OS hub, update the OS, install `python3-venv`, create the dedicated `mrfridge` service account, and run `sudo MR_FRIDGE_SERVICE_USER=mrfridge ./scripts/bootstrap_pi.sh`. Picamera2 is not required for this architecture.

The example [systemd unit](../deploy/mr-fridge.service) assumes the repository is `/opt/mr-fridge` and the virtual environment is `/opt/mr-fridge/.venv`. Ensure the service account owns `data/`, `captures/`, and `recordings/`, and add all three to the unit's writable paths before enabling ESP32 frame storage. The unit applies `UMask=0077`, so new database/capture files remain private. Hardware groups such as `dialout`, `video`, and `gpio` are legacy conveniences in the bootstrap and are not required for the Wi-Fi camera node.

## GPU service

Install NVIDIA's Eagle/Embodied package exactly as its current LocateAnything README specifies, then install this project and `gpu_service/requirements.txt`. Use a CUDA GPU host; neither the ESP32-S3 nor a small optional hub is the inference host. Keep one worker process per loaded model unless you have measured that multiple copies fit GPU memory.

Put the GPU service behind TLS and authentication. The included bearer secret is a minimum prototype control, not a complete production identity scheme. Restrict inbound connections to your edge devices or VPN and set image retention.

Use `/health/live` for process liveness and `/health/ready` (or `/health`) for readiness. The readiness check initializes the cached model and returns 503 if the LocateAnything worker cannot load. Model loading and inference run in a thread and are serialized per service process, so do not configure readiness probes with an aggressively short timeout.

## Network and privacy

- Configure `MR_FRIDGE_ACCESS_TOKEN`; it protects the API but is not a complete household identity system.
- Never forward port 8080 directly from a router.
- Use TLS for ESP32-to-hub and hub-to-GPU images outside an isolated bench hotspot. Rotate hub, camera, and GPU secrets.
- Decide how long captures are retained. The MVP keeps them on disk until manually removed.
- Verify the ceiling camera orientation and privacy hood so it cannot include faces or the room beyond the fridge interior.
- Back up profile/order audit data, but avoid backing up raw images indefinitely.

## Real grocery checkout

`MockMerchant` intentionally returns fake quotes and IDs. A real adapter must provide catalog search/quote, availability, tax/fees, delivery window, idempotent checkout, order-status webhooks, and cancellation behavior. Keep payment details at the retailer/payment provider.

Before enabling an autonomous real adapter:

1. show the exact retailer, delivery address/window, total including fees, substitutions, and cancellation terms in the UI;
2. require explicit opt-in and confirmation by default;
3. restrict auto-buy to user-created staple/SKU allowlists and hard per-item/order/day limits;
4. re-quote and re-run policy immediately before checkout;
5. require step-up approval after price, quantity, substitution, address, or retailer changes;
6. keep idempotency keys and an immutable audit trail;
7. never auto-buy solely from an image-age estimate, food warning, or optional legacy telemetry alert.
