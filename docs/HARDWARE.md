# ESP32-S3 fridge camera hardware

The current hardware is a one-USB-C board marked **ESP32S3 CAM V1.0** with an
ESP32-S3, 8 MB flash, 8 MB OPI PSRAM, and a likely OV3660 camera. There are no
MQ/gas sensors or Arduino in this node. A Mac, Linux host, or optional Raspberry
Pi runs the separate API/vision hub; the ESP32-S3 is an event-driven camera node.

“OV3060” does not appear in Espressif's supported-camera list. The likely part
is **OV3660**, which supports 1920×1080. Firmware detects the sensor at runtime:
OV3660/OV5640 use FHD; OV2640 falls back honestly to 1600×1200. Do not select a
pin map from the sensor name alone. The carrier-board schematic decides the
GPIO mapping.

Official references:

- [Espressif camera driver and supported sensors](https://github.com/espressif/esp32-camera)
- [ESP32-S3 sleep modes](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/system/sleep_modes.html)
- [ESP32S3 CAM V1.0-compatible camera mapping](https://github.com/nulllaborg/esp32s3-cam)

## Verified camera map

The `esp32s3_cam_v1` PlatformIO profile uses the published DVP map:

| Signal | GPIO | Signal | GPIO |
|---|---:|---|---:|
| SCCB SDA | 4 | SCCB SCL | 5 |
| VSYNC | 6 | HREF | 7 |
| XCLK | 15 | PCLK | 13 |
| D0 / Y2 | 11 | D1 / Y3 | 9 |
| D2 / Y4 | 8 | D3 / Y5 | 10 |
| D4 / Y6 | 12 | D5 / Y7 | 18 |
| D6 / Y8 | 17 | D7 / Y9 | 16 |
| PWDN | not connected | RESET | not connected |

GPIO19/20 are native USB, GPIO38/39/40 are the SD interface, and GPIO3 drives
the board's flash light. The firmware leaves all of those alone.

## Door trigger wiring

The V1.0 schematic exposes RTC-capable GPIO14 on header J4. GPIO21 exists on
the ESP32-S3 package but is not exposed on the published extension headers, so
the firmware uses GPIO14 for the door input:

| Function | GPIO | Required electrical behavior |
|---|---:|---|
| Door reed or push-pull Hall switch | 14 | Closed door = LOW; open or broken wire = HIGH |

Confirm the board marking and header continuity before soldering. Put the
magnet on the door and the sensor on the fixed cabinet so the signal changes as
soon as the seal separates.

For the reed, fit an external pull-up rather than relying on the internal RTC
pull in the final battery build. A 470 kΩ pull-up is a low-leakage prototype
starting point; validate it against cable length, condensation, and electrical
interference before considering a larger value. The firmware requires 100 ms
stable to open and 500 ms stable to close. A push-pull micropower Hall switch
can avoid the pull-up current, but its polarity must still be closed=LOW and
open=HIGH.

There is no knock input. Do not leave GPIO14 floating: an unconnected input is
fail-safe open and will keep the camera session active.

### Camera-only fallback

The board has no onboard light, motion, or door sensor, and the camera cannot
wake the ESP32-S3 from deep sleep. A no-extra-parts fallback would have to wake
on a timer every one or two seconds, initialize the OV3660 at low resolution,
estimate a fridge-light/scene change, and return to sleep. That repeatedly pays
the boot and camera-start cost, can miss a short opening between probes, and
fails when the fridge lamp is broken, always on, fading, or overwhelmed by room
light. It is suitable only as an explicitly selected demo mode, not the
battery-optimized default.

## Power behavior

Closed-door deployment does the following:

1. Stops and deinitializes the camera.
2. Disconnects Wi-Fi and switches the radio off.
3. Drops CPU frequency to 80 MHz.
4. Enters deep sleep with GPIO14 and a 30-minute heartbeat timer as wake
   sources.

During an open-door session it raises the CPU to 240 MHz, initializes the camera,
buffers up to three early JPEGs in PSRAM while Wi-Fi associates, and targets 15
JPEG uploads per second until the reed has
confirmed closure. The serial log reports **accepted FPS**; that measured value,
not the configured target, is the real result. The recording is an ordered JPEG
sequence on the hub, not hardware-encoded H.264.

`esp_camera_deinit()` stops clocks and releases buffers, but a board without a
camera load switch does not physically remove sensor power. For the lowest
sleep current, add a suitable low-leakage load switch to the full camera module
rail and connect its enable to `MRF_CAMERA_RAIL_ENABLE_PIN`. Also use an external
door-input bias and set `MRF_USE_INTERNAL_SLEEP_BIASES=0`.

Development-board power LEDs, the USB interface, regulator quiescent current,
the camera module, and the door sensor circuit can dominate deep-sleep current.
The SoC's data-sheet sleep number is not a board battery-life promise. Measure
the assembled node at the battery with a power profiler in these states:

- closed-door deep sleep;
- 30-minute heartbeat association;
- camera initialized but not uploading;
- FHD active upload at the measured accepted FPS;
- failed Wi-Fi association;
- rapid open-close stale-wake timeout.

Do not leave `MRF_DISABLE_DEEP_SLEEP=1` or short bench timeouts in the deployed
`private_config.h`.

### Always-on refrigerator test

Before the GPIO14 door contact is fitted, a USB-powered test build can keep one
camera session open continuously:

```cpp
#define MRF_ALWAYS_ON_TEST_MODE 1
#define MRF_DISABLE_DEEP_SLEEP 1
#define MRF_CAMERA_MAX_SESSION_SECONDS 0UL
```

This mode deliberately ignores door state, never enters deep sleep, and disables
the normal session cutoff. It is useful for checking the top-down field of view
and moving groceries through the frame. In the web app, choose **Watch live** to
inspect framing and **Recognize now** to process the latest real ESP32 JPEG.
Power it from a stable USB source, supervise it, and remove all three overrides
before any battery or unattended deployment test.

## Top-down mounting

Mount the lens on the fridge ceiling with a rigid, condensation-resistant,
non-food-contact bracket. The firmware applies configurable vertical/horizontal
orientation before upload. Verify orientation using printed arrows and a grid,
then set `MRF_CAMERA_VFLIP` and `MRF_CAMERA_HMIRROR` in the ignored private
configuration.

A ceiling camera can observe the user's **transaction**—an item moving in or
out—even when it cannot see the final resting position. It cannot see through
opaque shelves or packages. For useful coverage:

- use a 120–160° lens only after checking edge distortion against the model;
- place the lens near the front/top so hands do not cover the entire frame;
- prefer wire/transparent shelves, or add a second view for lower shelves;
- keep a physical privacy hood so the view does not include faces or the room;
- use the door-open light first; leave the onboard flash off unless testing
  proves it necessary;
- keep the electronics dry and out of condensate paths.

Do not drill refrigerator walls; refrigerant lines and mains wiring locations
are unknown. Route low-voltage wiring through an approved opening or protected
gasket path.

## Build and commissioning

1. Copy `include/private_config.h.example` to `include/private_config.h`.
2. Configure Wi-Fi, hub URL, hub token, and camera-node token locally. The file
   is ignored by Git and should be mode `0600`.
3. Keep the reed closed to GND for the first bench boot; an unconnected fail-safe
   reed correctly reads as an open door.
4. Build with `pio run -d firmware/mr_fridge_node -e esp32s3_cam_v1`.
5. Back up the existing 8 MB flash before the first write.
6. Flash only the verified serial device, observe the detected sensor and
   resolution, and test hotspot/API connectivity.
7. Exercise GPIO14 door wake, stable close, rapid open-close timeout,
   network failure, server restart, and deep-sleep wake.
8. Remove bench overrides and measure current before calling the build
   battery-optimized.

The local HTTP hotspot configuration is acceptable only for an isolated bench
test. Production must use a validated TLS certificate; the firmware deliberately
has no insecure HTTPS fallback.
