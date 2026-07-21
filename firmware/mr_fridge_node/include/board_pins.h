#pragma once

// Camera pin maps are carrier-board-specific. Never flash a profile based only
// on the ESP32-S3 chip name. This profile matches the one-USB-C board marked
// "ESP32S3 CAM V1.0" (8 MB flash, 8 MB OPI PSRAM), whose published DVP map is
// also compatible with Espressif's ESP32S3_EYE camera mapping.
#if defined(MRF_CAMERA_PROFILE_ESP32S3_CAM_V1)

#ifndef MRF_CAM_PIN_PWDN
#define MRF_CAM_PIN_PWDN -1
#endif
#ifndef MRF_CAM_PIN_RESET
#define MRF_CAM_PIN_RESET -1
#endif
#ifndef MRF_CAM_PIN_XCLK
#define MRF_CAM_PIN_XCLK 15
#endif
#ifndef MRF_CAM_PIN_SIOD
#define MRF_CAM_PIN_SIOD 4
#endif
#ifndef MRF_CAM_PIN_SIOC
#define MRF_CAM_PIN_SIOC 5
#endif
#ifndef MRF_CAM_PIN_D0
#define MRF_CAM_PIN_D0 11
#endif
#ifndef MRF_CAM_PIN_D1
#define MRF_CAM_PIN_D1 9
#endif
#ifndef MRF_CAM_PIN_D2
#define MRF_CAM_PIN_D2 8
#endif
#ifndef MRF_CAM_PIN_D3
#define MRF_CAM_PIN_D3 10
#endif
#ifndef MRF_CAM_PIN_D4
#define MRF_CAM_PIN_D4 12
#endif
#ifndef MRF_CAM_PIN_D5
#define MRF_CAM_PIN_D5 18
#endif
#ifndef MRF_CAM_PIN_D6
#define MRF_CAM_PIN_D6 17
#endif
#ifndef MRF_CAM_PIN_D7
#define MRF_CAM_PIN_D7 16
#endif
#ifndef MRF_CAM_PIN_VSYNC
#define MRF_CAM_PIN_VSYNC 6
#endif
#ifndef MRF_CAM_PIN_HREF
#define MRF_CAM_PIN_HREF 7
#endif
#ifndef MRF_CAM_PIN_PCLK
#define MRF_CAM_PIN_PCLK 13
#endif

// RTC-capable and does not collide with this board's camera, native USB,
// PSRAM, SD, strapping, or onboard flash-light pins. Confirm header exposure
// against the exact PCB revision before final assembly.
#ifndef MRF_DOOR_REED_PIN
#define MRF_DOOR_REED_PIN 14
#endif

// Optional external load switch that removes power from the whole camera
// module. Leave -1 unless that hardware is actually fitted.
#ifndef MRF_CAMERA_RAIL_ENABLE_PIN
#define MRF_CAMERA_RAIL_ENABLE_PIN -1
#endif

#else
#error "Select and verify a camera carrier profile before building"
#endif

static_assert(MRF_DOOR_REED_PIN >= 0 && MRF_DOOR_REED_PIN <= 21,
              "reed must use an ESP32-S3 RTC IO (0..21) for deep-sleep wake");
