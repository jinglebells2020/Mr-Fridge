#pragma once

// Local credentials and installation-specific overrides live in an ignored
// private_config.h. The firmware still builds without it, but networking stays
// disabled and no secret is compiled into repository builds.
#if __has_include("private_config.h")
#include "private_config.h"
#endif

#ifndef MRF_WIFI_SSID
#define MRF_WIFI_SSID ""
#endif

#ifndef MRF_WIFI_PASSWORD
#define MRF_WIFI_PASSWORD ""
#endif

#ifndef MRF_HUB_BASE_URL
#define MRF_HUB_BASE_URL ""
#endif

#ifndef MRF_ACCESS_TOKEN
#define MRF_ACCESS_TOKEN ""
#endif

#ifndef MRF_CAMERA_TOKEN
#define MRF_CAMERA_TOKEN ""
#endif

// A PEM root/server CA is mandatory for an https:// hub. Deliberately no
// setInsecure() fallback is provided.
#ifndef MRF_HUB_CA_CERT
#define MRF_HUB_CA_CERT ""
#endif

#ifndef MRF_DEVICE_ID
#define MRF_DEVICE_ID "esp32s3-fridge-1"
#endif

#ifndef MRF_WIFI_CONNECT_TIMEOUT_MS
#define MRF_WIFI_CONNECT_TIMEOUT_MS 15000UL
#endif

#ifndef MRF_WIFI_CONNECT_ATTEMPTS
#define MRF_WIFI_CONNECT_ATTEMPTS 3U
#endif

#ifndef MRF_WIFI_RETRY_BACKOFF_MS
#define MRF_WIFI_RETRY_BACKOFF_MS 750UL
#endif

// A failed camera session must not immediately enter another blocking Wi-Fi
// association cycle. This cooldown bounds offline battery and camera time.
#ifndef MRF_WIFI_RECOVERY_INTERVAL_MS
#define MRF_WIFI_RECOVERY_INTERVAL_MS 10000UL
#endif

// Targeted scanning costs both time and energy, so it is opt-in for bench
// diagnostics. The scan never prints the configured SSID.
#ifndef MRF_WIFI_DIAGNOSTIC_SCAN
#define MRF_WIFI_DIAGNOSTIC_SCAN 0
#endif

#ifndef MRF_WIFI_SCAN_MAX_MS_PER_CHANNEL
#define MRF_WIFI_SCAN_MAX_MS_PER_CHANNEL 120U
#endif

#ifndef MRF_HTTP_TIMEOUT_MS
#define MRF_HTTP_TIMEOUT_MS 5000UL
#endif

#ifndef MRF_HEARTBEAT_INTERVAL_SECONDS
#define MRF_HEARTBEAT_INTERVAL_SECONDS 1800ULL
#endif

#ifndef MRF_CAMERA_TARGET_FPS
#define MRF_CAMERA_TARGET_FPS 15U
#endif

#ifndef MRF_CAMERA_MAX_SESSION_SECONDS
#define MRF_CAMERA_MAX_SESSION_SECONDS 900UL
#endif

// Explicit commissioning mode for an unwired board. It treats the fridge as
// continuously open so the camera and uploader remain active. Never enable it
// in a battery deployment.
#ifndef MRF_ALWAYS_ON_TEST_MODE
#define MRF_ALWAYS_ON_TEST_MODE 0
#endif

#ifndef MRF_STALE_DOOR_WAKE_TIMEOUT_MS
#define MRF_STALE_DOOR_WAKE_TIMEOUT_MS 8000UL
#endif

#ifndef MRF_DOOR_OPEN_DEBOUNCE_MS
#define MRF_DOOR_OPEN_DEBOUNCE_MS 100UL
#endif

#ifndef MRF_DOOR_CLOSE_DEBOUNCE_MS
#define MRF_DOOR_CLOSE_DEBOUNCE_MS 500UL
#endif

#ifndef MRF_CAMERA_JPEG_QUALITY
#define MRF_CAMERA_JPEG_QUALITY 14
#endif

#ifndef MRF_CAMERA_VFLIP
#define MRF_CAMERA_VFLIP 1
#endif

#ifndef MRF_CAMERA_HMIRROR
#define MRF_CAMERA_HMIRROR 0
#endif

#ifndef MRF_CAMERA_POWER_SETTLE_MS
#define MRF_CAMERA_POWER_SETTLE_MS 50UL
#endif

// The door contact now wakes at the moment of opening, so keep a few early
// frames in PSRAM while Wi-Fi association finishes. This reduces the chance of
// missing the first item movement without keeping the radio awake in sleep.
#ifndef MRF_STARTUP_BUFFER_FRAMES
#define MRF_STARTUP_BUFFER_FRAMES 3U
#endif

#ifndef MRF_STARTUP_BUFFER_INTERVAL_MS
#define MRF_STARTUP_BUFFER_INTERVAL_MS 150UL
#endif

#ifndef MRF_STARTUP_BUFFER_MAX_FRAME_BYTES
#define MRF_STARTUP_BUFFER_MAX_FRAME_BYTES (512U * 1024U)
#endif

// Keep this at zero in the deployed battery build. Set it to one only for
// serial bench testing where repeated deep-sleep resets are inconvenient.
#ifndef MRF_DISABLE_DEEP_SLEEP
#define MRF_DISABLE_DEEP_SLEEP 0
#endif

#if MRF_ALWAYS_ON_TEST_MODE
static_assert(MRF_DISABLE_DEEP_SLEEP,
              "always-on test mode requires deep sleep to be disabled");
static_assert(MRF_CAMERA_MAX_SESSION_SECONDS == 0,
              "always-on test mode requires a zero session timeout");
#endif

// Internal RTC pulls are convenient for a bench prototype but consume more
// than correctly sized external bias resistors. Set to zero after fitting the
// external door pull-up described in HARDWARE.md.
#ifndef MRF_USE_INTERNAL_SLEEP_BIASES
#define MRF_USE_INTERNAL_SLEEP_BIASES 1
#endif
