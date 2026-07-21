# Judge viewer and phone-camera fallback

The normal capture node is the one-USB-C **ESP32S3 CAM V1.0** mounted on the fridge ceiling. A judge's phone can open the same responsive web app as a **Viewer** without granting camera permission. For a hardware-free demonstration, a second phone can explicitly become an alternative **Phone Camera**; this is a fallback mode, not an extra camera that stays active beside the ESP32.

## Shared capture lifecycle

The hub sleeps by default. A GPIO14 magnetic door contact starts a session when the fridge opens. Recording ends after stable closure, a bounded rapid-open/close wake, or the 15-minute safety limit. A viewer's **Watch live** action observes the latest accepted event frame; it does not turn on either camera.

The requested profile is 1920×1080 at 15 fps, but that is a target:

- an ESP32 node with a detected OV3660/OV5640 requests FHD, while OV2640 honestly falls back to 1600×1200;
- the ESP32 stores an ordered JPEG sequence, and accepted throughput depends on JPEG size, Wi-Fi, and hub latency;
- a phone browser may negotiate the nearest resolution/frame rate supported by its camera.

When no session is active, `GET /api/camera/preview.jpg` returns `409 camera is sleeping`. On a confirmed close, the hub stops the session and uses the latest accepted frame for the closing inventory scan. A capture, network, permission, or model failure must create an error/review state; it must never silently create or submit an order.

## ESP32-S3 hardware path

Use this hub configuration for the installed node:

```dotenv
MR_FRIDGE_HOST=0.0.0.0
MR_FRIDGE_PORT=8080
MR_FRIDGE_VIDEO_BACKEND=esp32
MR_FRIDGE_CAMERA_BACKEND=mock
MR_FRIDGE_CAPTURE_ON=door_closed
MR_FRIDGE_ACCESS_TOKEN=<strong-random-hub-secret>
MR_FRIDGE_PHONE_CAMERA_TOKEN=<different-strong-random-camera-secret>
MR_FRIDGE_SERIAL_PORT=
```

The `MR_FRIDGE_PHONE_CAMERA_TOKEN` name is retained for configuration compatibility; it protects both phone and ESP32 camera uploads through `X-Camera-Token`. It does not replace the main `X-Mr-Fridge-Token` hub credential.

Copy those two values, the Wi-Fi credentials, and the hub base URL into the firmware's ignored `private_config.h`. After a wake, the node:

1. sends its event to `POST /api/events` and reads the active session ID from the response;
2. sends each JPEG to `POST /api/camera/esp32/frame` with `X-Session-Id`, `X-Sequence`, `X-Mr-Fridge-Token`, and `X-Camera-Token`;
3. stops uploads after stable reed closure, posts `door_closed`, deinitializes the camera, switches Wi-Fi off, and returns to deep sleep.

For the first bench test, connect GPIO14 to GND to represent a closed door. An unconnected door input correctly reads open and would keep starting camera sessions. Use the documented reed or correctly polarized push-pull Hall circuit; never apply more than 3.3 V to the GPIO.

Plain HTTP to a laptop on an isolated personal hotspot is acceptable for commissioning. For deployment, give the hub a trusted certificate, set an `https://` base URL, and compile the issuing CA into the firmware; the node intentionally has no insecure HTTPS fallback.

## Viewer access from a judge's phone

The viewer needs only the dashboard URL and hub access token. It never calls `getUserMedia()` and should show no browser camera indicator. Use an authenticated HTTPS tunnel/reverse proxy or a trusted direct TLS deployment if the viewer is outside the isolated LAN. Do not forward port 8080 directly from a router or expose an unauthenticated tunnel.

Before handing over the viewer phone, verify:

- the URL is reachable from that phone and does not use `localhost`;
- the page has a valid certificate and the API accepts the configured hub token;
- sleep shows no frames and no camera permission prompt;
- **Watch live** shows ESP32 frames only during an event session;
- closing the reed returns the viewer to asleep and the last frame enters the inventory scan;
- secrets do not appear in the URL, QR code, screenshots, logs, or source control.

For an always-on camera trial, both the ESP32 and an armed phone feed the same
recognition buffer. The hub samples a short recent window and **Recognize now**
submits up to three clear frames to the configured vision backend without
closing the session. It keeps labels supported by a majority of those frames
and uses their median count, reducing transient hand and package detections.
The action returns `409` unless a fresh active-session frame exists, so it
cannot silently substitute the hub's mock camera image.

## Optional phone-camera fallback

Phone capture uses [`getUserMedia()`](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia), which requires a secure context and explicit user permission. An ordinary LAN URL such as `http://192.168.1.20:8080` is therefore unsuitable for this fallback even though it can be sufficient for ESP32 bench traffic. Microphone permission is not requested.

### Automatic fridge-light trigger

When the phone node is armed, the browser keeps a low-resolution (requested
320×240 at 1–2 fps) rear-camera stream on the device and samples a 32-pixel-wide
frame every 800 ms. This local sample is used only to calculate mean luminance;
dark standby frames are not uploaded and do not call the recognition provider.

The user first closes the fridge for four dark samples. After that calibration,
three consecutive bright samples open a capture session. The phone switches to
the full 1080p/15 fps request, uploads preview frames, and starts one recognition
pass after the configured recognition-frame target is present. Three consecutive
dark samples close the light-created session. The normal closing scan still
reconciles the final shelf state from retained bright frames, so groceries added
after the live-overlay pass are not lost. A door cycle therefore performs at most
one live overlay pass plus one final reconciliation pass, while dark standby does
no provider work. A six-second transition cooldown prevents light flicker from
creating repeated sessions.

The page must remain visible. The browser requests a screen wake lock where the
platform supports it; if iOS suspends the tab, the UI changes to **Paused** and
the user must explicitly resume the camera node. Brightness is a practical test
trigger, not proof of physical door state: a failed fridge bulb or ambient light
leak can cause a missed or false transition. The manual controls remain the
recovery path.

Live boxes are the normalized detections from the completed multi-frame model
call, projected over the current fixed-camera preview. They are not continuous
on-device object tracking and update once per recognition pass.

Create two different random secrets, for example with `openssl rand -hex 32`, and use a certificate trusted by every judge phone. Its hostname/SAN must match the URL the phones open; an untrusted self-signed certificate is not reliable for `getUserMedia()`.

```dotenv
MR_FRIDGE_HOST=0.0.0.0
MR_FRIDGE_PORT=8080
MR_FRIDGE_VIDEO_BACKEND=phone
MR_FRIDGE_VISION_BACKEND=mock
MR_FRIDGE_REQUIRE_HTTPS=true
MR_FRIDGE_SSL_CERTFILE=/absolute/path/to/fullchain.pem
MR_FRIDGE_SSL_KEYFILE=/absolute/path/to/private-key.pem
MR_FRIDGE_ACCESS_TOKEN=<strong-random-hub-secret>
MR_FRIDGE_PHONE_CAMERA_TOKEN=<different-strong-random-camera-secret>
```

Alternatively, terminate TLS at an authenticated HTTPS tunnel or reverse proxy. Leave the two SSL file settings empty at the app, forward `X-Forwarded-Proto: https`, keep `MR_FRIDGE_REQUIRE_HTTPS=true`, and retain both application tokens. The outer access policy protects the static dashboard; the hub token protects API data.

The phone that becomes the camera should be explicitly armed by the user, use its rear camera, and keep every `MediaStreamTrack` stopped between events. Denied permission, no camera, unsupported constraints, tab suspension, network failure, or recorder failure must leave it stopped/error. Closing the fridge, choosing **Stop camera node**, hiding/leaving the page, or an upload failure must stop the recorder and all tracks; confirm that the browser camera indicator turns off before leaving the phone unattended.

## ESP32 judge walkthrough

1. Start the hub with `MR_FRIDGE_VIDEO_BACKEND=esp32`, mock vision if the GPU is unavailable, and the two configured tokens.
2. Start with the reed held closed. Power/reset the flashed node and confirm the serial log detects PSRAM, names the camera sensor, joins Wi-Fi for its initial event, and then enters deep sleep.
3. Open the dashboard on the judge's phone, enter the hub token, and choose **Watch live**. It should say asleep without requesting camera permission.
4. Open the GPIO14 door contact. Confirm that one session ID appears and ordered preview frames begin.
5. Move a labelled item across the ceiling camera's top-down view. Observe the reported `accepted_fps`; do not describe the stream as 15 fps unless it measures close to that value.
6. Close the reed and keep it stable. Uploads should stop, the dashboard should return to asleep, and the newest accepted frame should feed the closing scan.
7. Inspect `GET /api/camera/recordings` for the session's file count/bytes and verify inventory history. The endpoint exposes metadata, not the private media itself.

## Hardware-free phone walkthrough

Simulation routes are available only with `MR_FRIDGE_VISION_BACKEND=mock`.

1. Start the hub with the HTTPS, token, mock-vision, and phone-video settings above.
2. Open the same HTTPS dashboard on the viewer and on the phone that will act as the camera. Enter the hub access token on both.
3. On the camera phone, choose **Use this phone as camera**, enter the separate camera token, select **Allow camera & arm**, and point the rear camera down into a fridge or test box. Arming must not start capture while the hub sleeps.
4. On the viewer, choose **Watch live**. It should still report asleep.
5. In **DEMO — Walk through the hardware states**, select **Open door**. The session ID should appear and preview frames should become available.
6. Move an item into or out of view, then select **Close door**. This represents the reed-confirmed close: recording stops, all phone camera tracks are released, the viewer returns to asleep, and the latest frame feeds the scan.
7. **Run full scan** is the shorter mock door-cycle path. Inspect session metadata at `GET /api/camera/recordings`.

If a camera indicator remains active after closure, stop the phone camera node manually and do not continue an unattended demo.

## Failure checks before judging

- Wrong or missing hub/camera tokens return authentication errors without revealing which secret was expected.
- Frames for a stale or closed session return `409` and are not attached to a later session.
- A rapid open-close pulse that ends before boot cannot leave an unbounded recording; the stale wake ends after the bounded timeout.
- A door that never reports closed cannot burn the camera indefinitely; the maximum session stops capture and waits for a real closure before normal sleep behavior resumes.
- Wi-Fi/hub loss, low accepted FPS, camera detection failure, or invalid JPEGs remain visible diagnostics and never count as a successful inventory observation.
- A denied phone permission or hidden/closed browser tab releases all phone media tracks.
- No camera or vision failure can bypass the deterministic budget, allergen, price, and approval gates.
