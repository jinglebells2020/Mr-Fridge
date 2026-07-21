#include <Arduino.h>
#include <ArduinoJson.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <driver/gpio.h>
#include <driver/rtc_io.h>
#include <esp_camera.h>
#include <esp_heap_caps.h>
#include <esp_sleep.h>
#include <esp_timer.h>

#include "app_config.h"
#include "board_pins.h"

namespace {

constexpr uint32_t kSerialBaud = 115200;
constexpr uint32_t kFrameIntervalMs =
    (MRF_CAMERA_TARGET_FPS > 0) ? (1000U / MRF_CAMERA_TARGET_FPS) : 67U;
constexpr size_t kMaximumFrameBytes = 2U * 1024U * 1024U;
constexpr uint32_t kRtcSequenceMagic = 0x4D524653;  // "MRFS"
static_assert(MRF_STARTUP_BUFFER_FRAMES > 0,
              "at least one startup buffer slot is required");
static_assert(MRF_STARTUP_BUFFER_MAX_FRAME_BYTES <= kMaximumFrameBytes,
              "startup frame cap must not exceed the upload frame cap");

struct BufferedFrame {
  uint8_t *data = nullptr;
  size_t length = 0;
  size_t width = 0;
  size_t height = 0;

  void release() {
    if (data != nullptr) {
      heap_caps_free(data);
    }
    data = nullptr;
    length = 0;
    width = 0;
    height = 0;
  }

  ~BufferedFrame() { release(); }
};

struct RetainedState {
  uint32_t magic;
  uint32_t sequence;
  uint32_t bootCount;
};

RTC_DATA_ATTR RetainedState retainedState;

String cameraSensorName;
bool cameraReady = false;
bool wifiStarted = false;
volatile uint8_t lastWifiDisconnectReason = 0;
uint32_t nextWifiRecoveryAt = 0;
uint32_t lastBenchHeartbeatAt = 0;

struct HttpResult {
  int status = -1;
  String body;
};

const char *wakeReasonName(esp_sleep_wakeup_cause_t cause) {
  switch (cause) {
    case ESP_SLEEP_WAKEUP_EXT1:
      return "gpio";
    case ESP_SLEEP_WAKEUP_TIMER:
      return "timer";
    case ESP_SLEEP_WAKEUP_UNDEFINED:
      return "cold_boot";
    default:
      return "reset";
  }
}

bool doorIsOpen() {
#if MRF_ALWAYS_ON_TEST_MODE
  return true;
#else
  // The fail-safe reed closes to GND when the door is closed. An open or
  // broken wire therefore reads HIGH/open.
  return digitalRead(MRF_DOOR_REED_PIN) == HIGH;
#endif
}

void initialiseRetainedState() {
  if (retainedState.magic != kRtcSequenceMagic) {
    retainedState = {};
    retainedState.magic = kRtcSequenceMagic;
  }
  retainedState.bootCount += 1;
}

String endpoint(const char *path) {
  String base(MRF_HUB_BASE_URL);
  while (base.endsWith("/")) {
    base.remove(base.length() - 1);
  }
  return base + path;
}

bool networkConfigured() {
  return strlen(MRF_WIFI_SSID) > 0 && strlen(MRF_HUB_BASE_URL) > 0;
}

void wifiEvent(WiFiEvent_t event, WiFiEventInfo_t info) {
  (void)event;
  lastWifiDisconnectReason = info.wifi_sta_disconnected.reason;
}

void addCommonHeaders(HTTPClient &http) {
  if (strlen(MRF_ACCESS_TOKEN) > 0) {
    http.addHeader("X-Mr-Fridge-Token", MRF_ACCESS_TOKEN);
  }
}

template <typename Client>
HttpResult postJsonWithClient(Client &client, const String &url,
                              const String &payload) {
  HTTPClient http;
  HttpResult result;
  http.setConnectTimeout(MRF_HTTP_TIMEOUT_MS);
  http.setTimeout(MRF_HTTP_TIMEOUT_MS);
  http.setReuse(true);
  if (!http.begin(client, url)) {
    result.status = -2;
    return result;
  }
  addCommonHeaders(http);
  http.addHeader("Content-Type", "application/json");
  result.status = http.POST(payload);
  if (result.status > 0) {
    result.body = http.getString();
  }
  http.end();
  return result;
}

template <typename Client>
HttpResult getWithClient(Client &client, const String &url) {
  HTTPClient http;
  HttpResult result;
  http.setConnectTimeout(MRF_HTTP_TIMEOUT_MS);
  http.setTimeout(MRF_HTTP_TIMEOUT_MS);
  http.setReuse(true);
  if (!http.begin(client, url)) {
    result.status = -2;
    return result;
  }
  addCommonHeaders(http);
  result.status = http.GET();
  if (result.status > 0) {
    result.body = http.getString();
  }
  http.end();
  return result;
}

HttpResult postJson(const String &path, const String &payload) {
  const String url = endpoint(path.c_str());
  if (url.startsWith("https://")) {
    if (strlen(MRF_HUB_CA_CERT) == 0) {
      Serial.println("http_error=https_requires_ca");
      HttpResult result;
      result.status = -3;
      return result;
    }
    WiFiClientSecure client;
    client.setCACert(MRF_HUB_CA_CERT);
    return postJsonWithClient(client, url, payload);
  }
  WiFiClient client;
  return postJsonWithClient(client, url, payload);
}

HttpResult getJson(const String &path) {
  const String url = endpoint(path.c_str());
  if (url.startsWith("https://")) {
    if (strlen(MRF_HUB_CA_CERT) == 0) {
      Serial.println("http_error=https_requires_ca");
      HttpResult result;
      result.status = -3;
      return result;
    }
    WiFiClientSecure client;
    client.setCACert(MRF_HUB_CA_CERT);
    return getWithClient(client, url);
  }
  WiFiClient client;
  return getWithClient(client, url);
}

class FrameUploader {
 public:
  bool begin(const String &sessionId) {
    end();
    const String url = endpoint("/api/camera/esp32/frame");
    http_.setConnectTimeout(MRF_HTTP_TIMEOUT_MS);
    http_.setTimeout(MRF_HTTP_TIMEOUT_MS);
    http_.setReuse(true);
    if (url.startsWith("https://")) {
      if (strlen(MRF_HUB_CA_CERT) == 0) {
        return false;
      }
      secureClient_.setCACert(MRF_HUB_CA_CERT);
      ready_ = http_.begin(secureClient_, url);
    } else {
      ready_ = http_.begin(plainClient_, url);
    }
    if (!ready_) {
      return false;
    }
    addCommonHeaders(http_);
    if (strlen(MRF_CAMERA_TOKEN) > 0) {
      http_.addHeader("X-Camera-Token", MRF_CAMERA_TOKEN);
    }
    http_.addHeader("Content-Type", "image/jpeg");
    setSession(sessionId);
    return true;
  }

  void setSession(const String &sessionId) {
    sessionId_ = sessionId;
    if (ready_) {
      http_.addHeader("X-Session-Id", sessionId_, false, true);
    }
  }

  bool readyFor(const String &sessionId) const {
    return ready_ && sessionId_ == sessionId;
  }

  int post(uint32_t sequence, camera_fb_t *frame) {
    if (!ready_ || sessionId_.isEmpty()) {
      return -2;
    }
    http_.addHeader("X-Sequence", String(sequence), false, true);
    http_.addHeader("X-Frame-Width", String(frame->width), false, true);
    http_.addHeader("X-Frame-Height", String(frame->height), false, true);
    const int status = http_.POST(frame->buf, frame->len);
    if (status > 0) {
      (void)http_.getString();
    }
    return status;
  }

  void end() {
    if (ready_) {
      http_.end();
    }
    ready_ = false;
    sessionId_ = "";
  }

  ~FrameUploader() { end(); }

 private:
  WiFiClient plainClient_;
  WiFiClientSecure secureClient_;
  HTTPClient http_;
  String sessionId_;
  bool ready_ = false;
};

void beginWifi(bool streaming) {
  if (!networkConfigured()) {
    return;
  }
  if (WiFi.status() == WL_CONNECTED) {
    WiFi.setSleep(!streaming);
    return;
  }
  if (wifiStarted && WiFi.getMode() != WIFI_OFF) {
    WiFi.setSleep(!streaming);
    return;
  }
  WiFi.persistent(false);
  WiFi.setAutoReconnect(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(!streaming);
  lastWifiDisconnectReason = 0;
  WiFi.begin(MRF_WIFI_SSID, MRF_WIFI_PASSWORD);
  wifiStarted = true;
}

void scanConfiguredNetwork() {
#if MRF_WIFI_DIAGNOSTIC_SCAN
  WiFi.disconnect(false, false);
  delay(50);
  const int16_t count =
      WiFi.scanNetworks(false, true, false,
                        MRF_WIFI_SCAN_MAX_MS_PER_CHANNEL, 0, MRF_WIFI_SSID);
  int16_t best = -1;
  for (int16_t index = 0; index < count; ++index) {
    if (WiFi.SSID(index) == MRF_WIFI_SSID &&
        (best < 0 || WiFi.RSSI(index) > WiFi.RSSI(best))) {
      best = index;
    }
  }
  if (best >= 0) {
    Serial.printf("wifi_scan=target_seen=1 rssi=%ld channel=%ld auth=%d\n",
                  static_cast<long>(WiFi.RSSI(best)),
                  static_cast<long>(WiFi.channel(best)),
                  static_cast<int>(WiFi.encryptionType(best)));
  } else {
    Serial.println("wifi_scan=target_seen=0 rssi=0 channel=0 auth=-1");
  }
  WiFi.scanDelete();
#endif
}

bool connectWifiWithRecovery(bool streaming) {
  if (!networkConfigured()) {
    Serial.println("wifi=not_configured");
    return false;
  }

  beginWifi(streaming);
  const uint32_t startedAt = millis();
  const uint32_t attempts = max(1U, static_cast<uint32_t>(MRF_WIFI_CONNECT_ATTEMPTS));
  for (uint32_t attempt = 1; attempt <= attempts; ++attempt) {
    const uint32_t attemptDeadline =
        startedAt + (MRF_WIFI_CONNECT_TIMEOUT_MS * attempt) / attempts;
    while (WiFi.status() != WL_CONNECTED &&
           static_cast<int32_t>(millis() - attemptDeadline) < 0) {
      delay(25);
    }
    if (WiFi.status() == WL_CONNECTED) {
      Serial.printf("wifi=connected ip=%s rssi=%d attempt=%lu\n",
                    WiFi.localIP().toString().c_str(), WiFi.RSSI(),
                    static_cast<unsigned long>(attempt));
      nextWifiRecoveryAt = 0;
      return true;
    }

    const int status = static_cast<int>(WiFi.status());
    const unsigned int reason = lastWifiDisconnectReason;
    Serial.printf("wifi=failed attempt=%lu status=%d reason=%u\n",
                  static_cast<unsigned long>(attempt), status, reason);
    if (attempt == 1) {
      scanConfiguredNetwork();
    }
    if (attempt == attempts ||
        millis() - startedAt >= MRF_WIFI_CONNECT_TIMEOUT_MS) {
      break;
    }

    WiFi.disconnect(true, false);
    WiFi.mode(WIFI_OFF);
    wifiStarted = false;
    const uint32_t backoff = MRF_WIFI_RETRY_BACKOFF_MS * attempt;
    const uint32_t elapsed = millis() - startedAt;
    const uint32_t remaining = elapsed < MRF_WIFI_CONNECT_TIMEOUT_MS
                                   ? MRF_WIFI_CONNECT_TIMEOUT_MS - elapsed
                                   : 0;
    delay(min(backoff, remaining));
    beginWifi(streaming);
  }

  WiFi.disconnect(true, false);
  WiFi.mode(WIFI_OFF);
  wifiStarted = false;
  nextWifiRecoveryAt = millis() + MRF_WIFI_RECOVERY_INTERVAL_MS;
  return false;
}

void stopWifi() {
  if (wifiStarted || WiFi.getMode() != WIFI_OFF) {
    WiFi.disconnect(true, false);
    WiFi.mode(WIFI_OFF);
    wifiStarted = false;
  }
}

String parseSessionId(const String &payload) {
  JsonDocument document;
  if (deserializeJson(document, payload)) {
    return "";
  }
  const char *sessionId = document["camera"]["session_id"] | "";
  const bool active = document["camera"]["active"] | false;
  return active ? String(sessionId) : String();
}

String fetchActiveSession() {
  const HttpResult response = getJson("/api/camera/state");
  if (response.status != HTTP_CODE_OK) {
    return "";
  }
  JsonDocument document;
  if (deserializeJson(document, response.body)) {
    return "";
  }
  const bool active = document["active"] | false;
  const char *sessionId = document["session_id"] | "";
  return active ? String(sessionId) : String();
}

bool postEvent(const char *eventName, const char *wakeReason, String *sessionId) {
  JsonDocument document;
  document["v"] = 1;
  document["type"] = "event";
  document["device_id"] = MRF_DEVICE_ID;
  document["seq"] = ++retainedState.sequence;
  document["uptime_ms"] = static_cast<uint64_t>(esp_timer_get_time() / 1000ULL);
  document["event"] = eventName;
  document["door_open"] = doorIsOpen();
  document["wake_reason"] = wakeReason;
  if (!cameraSensorName.isEmpty()) {
    document["camera_sensor"] = cameraSensorName;
  }
  String payload;
  serializeJson(document, payload);
  const HttpResult response = postJson("/api/events", payload);
  Serial.printf("event=%s http=%d\n", eventName, response.status);
  if (sessionId != nullptr && response.status == HTTP_CODE_OK) {
    *sessionId = parseSessionId(response.body);
  }
  return response.status >= 200 && response.status < 300;
}

const char *sensorName(sensor_t *sensor) {
  if (sensor == nullptr) {
    return "unknown";
  }
  switch (sensor->id.PID) {
    case OV2640_PID:
      return "OV2640";
    case OV3660_PID:
      return "OV3660";
    case OV5640_PID:
      return "OV5640";
    default:
      return "supported-other";
  }
}

void cameraPower(bool enabled) {
  if (MRF_CAMERA_RAIL_ENABLE_PIN < 0) {
    return;
  }
  gpio_deep_sleep_hold_dis();
  gpio_hold_dis(static_cast<gpio_num_t>(MRF_CAMERA_RAIL_ENABLE_PIN));
  pinMode(MRF_CAMERA_RAIL_ENABLE_PIN, OUTPUT);
  digitalWrite(MRF_CAMERA_RAIL_ENABLE_PIN, enabled ? HIGH : LOW);
  if (!enabled) {
    gpio_hold_en(static_cast<gpio_num_t>(MRF_CAMERA_RAIL_ENABLE_PIN));
    gpio_deep_sleep_hold_en();
  }
}

bool initialiseCamera() {
  if (!psramFound()) {
    Serial.println("camera_error=psram_required");
    return false;
  }
  cameraPower(true);
  delay(MRF_CAMERA_POWER_SETTLE_MS);

  camera_config_t config = {};
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = MRF_CAM_PIN_D0;
  config.pin_d1 = MRF_CAM_PIN_D1;
  config.pin_d2 = MRF_CAM_PIN_D2;
  config.pin_d3 = MRF_CAM_PIN_D3;
  config.pin_d4 = MRF_CAM_PIN_D4;
  config.pin_d5 = MRF_CAM_PIN_D5;
  config.pin_d6 = MRF_CAM_PIN_D6;
  config.pin_d7 = MRF_CAM_PIN_D7;
  config.pin_xclk = MRF_CAM_PIN_XCLK;
  config.pin_pclk = MRF_CAM_PIN_PCLK;
  config.pin_vsync = MRF_CAM_PIN_VSYNC;
  config.pin_href = MRF_CAM_PIN_HREF;
  config.pin_sccb_sda = MRF_CAM_PIN_SIOD;
  config.pin_sccb_scl = MRF_CAM_PIN_SIOC;
  config.pin_pwdn = MRF_CAM_PIN_PWDN;
  config.pin_reset = MRF_CAM_PIN_RESET;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;
  // UXGA is supported by both OV2640 and OV3660. Detect at this safe size,
  // then reinitialize with FHD buffers only for a 3/5 MP sensor.
  config.frame_size = FRAMESIZE_UXGA;
  config.jpeg_quality = MRF_CAMERA_JPEG_QUALITY;
  config.fb_count = 2;
  config.grab_mode = CAMERA_GRAB_LATEST;
  config.fb_location = CAMERA_FB_IN_PSRAM;

  esp_err_t error = esp_camera_init(&config);
  if (error != ESP_OK) {
    Serial.printf("camera_error=init code=0x%x\n", error);
    cameraPower(false);
    return false;
  }

  sensor_t *sensor = esp_camera_sensor_get();
  cameraSensorName = sensorName(sensor);
  bool fullHd = sensor != nullptr &&
                (sensor->id.PID == OV3660_PID || sensor->id.PID == OV5640_PID);
  if (fullHd) {
    esp_camera_deinit();
    config.frame_size = FRAMESIZE_FHD;
    error = esp_camera_init(&config);
    if (error != ESP_OK) {
      Serial.printf("camera_warning=fhd_init_failed code=0x%x fallback=uxga\n",
                    error);
      config.frame_size = FRAMESIZE_UXGA;
      error = esp_camera_init(&config);
      fullHd = false;
    }
    if (error != ESP_OK) {
      Serial.printf("camera_error=fallback_init code=0x%x\n", error);
      cameraPower(false);
      return false;
    }
    sensor = esp_camera_sensor_get();
  }
  if (sensor != nullptr) {
    sensor->set_framesize(sensor, fullHd ? FRAMESIZE_FHD : FRAMESIZE_UXGA);
    sensor->set_vflip(sensor, MRF_CAMERA_VFLIP);
    sensor->set_hmirror(sensor, MRF_CAMERA_HMIRROR);
    sensor->set_quality(sensor, MRF_CAMERA_JPEG_QUALITY);
    sensor->set_gain_ctrl(sensor, 1);
    sensor->set_exposure_ctrl(sensor, 1);
    sensor->set_whitebal(sensor, 1);
    if (sensor->id.PID == OV3660_PID) {
      // Espressif's OV3660 reference tuning avoids the module's default color
      // saturation and orientation quirks. Installation overrides still win.
      sensor->set_brightness(sensor, 1);
      sensor->set_saturation(sensor, -1);
    }
  }

  // Discard startup frames while automatic exposure/white balance settles.
  for (uint8_t index = 0; index < 3; ++index) {
    camera_fb_t *frame = esp_camera_fb_get();
    if (frame != nullptr) {
      esp_camera_fb_return(frame);
    }
  }
  cameraReady = true;
  Serial.printf("camera=ready sensor=%s target=%s fps=%u top_down=1\n",
                cameraSensorName.c_str(),
                fullHd ? "1920x1080" : "1600x1200", MRF_CAMERA_TARGET_FPS);
  return true;
}

void stopCamera() {
  if (cameraReady) {
    const esp_err_t error = esp_camera_deinit();
    if (error != ESP_OK) {
      Serial.printf("camera_error=deinit code=0x%x\n", error);
    }
  }
  cameraReady = false;
  cameraPower(false);
}

size_t captureStartupFrames(BufferedFrame *frames, size_t capacity) {
  if (!cameraReady || frames == nullptr || capacity == 0) {
    return 0;
  }

  size_t captured = 0;
  for (size_t index = 0; index < capacity && doorIsOpen(); ++index) {
    camera_fb_t *frame = esp_camera_fb_get();
    if (frame == nullptr) {
      Serial.println("camera_error=startup_frame_capture");
    } else if (frame->format != PIXFORMAT_JPEG ||
               frame->len > MRF_STARTUP_BUFFER_MAX_FRAME_BYTES) {
      Serial.printf("camera_warning=startup_frame_skipped bytes=%u\n",
                    static_cast<unsigned>(frame->len));
    } else {
      uint8_t *copy = static_cast<uint8_t *>(heap_caps_malloc(
          frame->len, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
      if (copy == nullptr) {
        Serial.println("camera_warning=startup_buffer_full");
      } else {
        memcpy(copy, frame->buf, frame->len);
        frames[captured].data = copy;
        frames[captured].length = frame->len;
        frames[captured].width = frame->width;
        frames[captured].height = frame->height;
        captured += 1;
      }
    }
    if (frame != nullptr) {
      esp_camera_fb_return(frame);
    }
    if (index + 1 < capacity && doorIsOpen()) {
      delay(MRF_STARTUP_BUFFER_INTERVAL_MS);
    }
  }
  Serial.printf("startup_buffer=captured frames=%u\n",
                static_cast<unsigned>(captured));
  return captured;
}

class DoorDebouncer {
 public:
  DoorDebouncer() : stable_(doorIsOpen()), candidate_(stable_), since_(millis()) {}

  bool update(uint32_t now) {
    const bool reading = doorIsOpen();
    if (reading != candidate_) {
      candidate_ = reading;
      since_ = now;
    }
    const uint32_t delayMs =
        candidate_ ? MRF_DOOR_OPEN_DEBOUNCE_MS : MRF_DOOR_CLOSE_DEBOUNCE_MS;
    if (candidate_ != stable_ && now - since_ >= delayMs) {
      stable_ = candidate_;
      return true;
    }
    return false;
  }

  bool open() const { return stable_; }

 private:
  bool stable_;
  bool candidate_;
  uint32_t since_;
};

void waitForClosedAfterSafetyTimeout(const char *wakeReason) {
  stopCamera();
  stopWifi();
  Serial.println("camera=safety_timeout waiting_for_close=1");
  while (doorIsOpen()) {
    delay(100);
  }
  delay(MRF_DOOR_CLOSE_DEBOUNCE_MS);
  if (!doorIsOpen()) {
    beginWifi(false);
    if (connectWifiWithRecovery(false)) {
      postEvent("door_closed", wakeReason, nullptr);
    }
    stopWifi();
  }
}

void runCameraSession(const char *wakeReason) {
  setCpuFrequencyMhz(240);
  beginWifi(true);  // Association overlaps camera initialization.
  const bool cameraAvailable = initialiseCamera();
  BufferedFrame startupFrames[MRF_STARTUP_BUFFER_FRAMES];
  const size_t startupFrameCount =
      cameraAvailable
          ? captureStartupFrames(startupFrames, MRF_STARTUP_BUFFER_FRAMES)
          : 0;
  const bool networkAvailable = connectWifiWithRecovery(true);

  DoorDebouncer door;
  bool doorEverOpened = door.open();
  bool doorOpenedEventSent = false;
  String sessionId;
  if (networkAvailable) {
    doorOpenedEventSent = postEvent("door_opened", wakeReason, &sessionId);
    if (sessionId.isEmpty()) {
      sessionId = fetchActiveSession();
    }
  }

  const uint32_t sessionStartedAt = millis();
  uint32_t lastSessionRetryAt = 0;
  uint32_t nextFrameAt = millis();
  uint32_t sequence = 0;
  uint32_t acceptedFrames = 0;
  uint32_t rateWindowStartedAt = millis();
  bool timedOut = false;
  FrameUploader uploader;
  if (!sessionId.isEmpty()) {
    (void)uploader.begin(sessionId);
  }
  uint32_t acceptedStartupFrames = 0;
  for (size_t index = 0;
       index < startupFrameCount && uploader.readyFor(sessionId); ++index) {
    camera_fb_t frame = {};
    frame.buf = startupFrames[index].data;
    frame.len = startupFrames[index].length;
    frame.width = startupFrames[index].width;
    frame.height = startupFrames[index].height;
    frame.format = PIXFORMAT_JPEG;
    const int status = uploader.post(sequence++, &frame);
    if (status >= 200 && status < 300) {
      acceptedFrames += 1;
      acceptedStartupFrames += 1;
    } else if (status == HTTP_CODE_CONFLICT) {
      sessionId = "";
      uploader.end();
    } else if (status == HTTP_CODE_UNAUTHORIZED) {
      Serial.println("camera_error=authentication_failed");
      uploader.end();
      stopCamera();
    } else {
      Serial.printf("frame_http=%d phase=startup\n", status);
    }
    startupFrames[index].release();
  }
  Serial.printf("startup_buffer=uploaded accepted=%u captured=%u\n",
                static_cast<unsigned>(acceptedStartupFrames),
                static_cast<unsigned>(startupFrameCount));

  while (true) {
    const uint32_t now = millis();
    if (door.update(now)) {
      if (door.open()) {
        doorEverOpened = true;
        if (!doorOpenedEventSent && WiFi.status() == WL_CONNECTED) {
          postEvent("door_opened", wakeReason, &sessionId);
          doorOpenedEventSent = true;
        }
      } else if (doorEverOpened) {
        break;
      }
    }

    if (!doorEverOpened &&
        now - sessionStartedAt >= MRF_STALE_DOOR_WAKE_TIMEOUT_MS) {
      // A very short open/close pulse can finish before boot and debouncing.
      // Bound that stale wake instead of burning the battery for 15 minutes.
      break;
    }
    if (MRF_CAMERA_MAX_SESSION_SECONDS > 0 &&
        now - sessionStartedAt >= MRF_CAMERA_MAX_SESSION_SECONDS * 1000UL) {
      timedOut = true;
      break;
    }

    if (WiFi.status() != WL_CONNECTED && nextWifiRecoveryAt != 0 &&
        static_cast<int32_t>(now - nextWifiRecoveryAt) >= 0) {
      lastSessionRetryAt = now;
      (void)connectWifiWithRecovery(true);
    }
    if (sessionId.isEmpty() && WiFi.status() == WL_CONNECTED &&
        now - lastSessionRetryAt >= 1000UL) {
      lastSessionRetryAt = now;
      doorOpenedEventSent =
          postEvent("door_opened", wakeReason, &sessionId) ||
          doorOpenedEventSent;
      if (sessionId.isEmpty()) {
        sessionId = fetchActiveSession();
      }
      if (!sessionId.isEmpty()) {
        (void)uploader.begin(sessionId);
      }
    }

    if (cameraAvailable && cameraReady && !sessionId.isEmpty() &&
        WiFi.status() == WL_CONNECTED &&
        static_cast<int32_t>(now - nextFrameAt) >= 0) {
      camera_fb_t *frame = esp_camera_fb_get();
      if (frame == nullptr) {
        Serial.println("camera_error=frame_capture");
      } else if (frame->format != PIXFORMAT_JPEG ||
                 frame->len > kMaximumFrameBytes) {
        Serial.printf("camera_error=frame_rejected bytes=%u\n",
                      static_cast<unsigned>(frame->len));
        sensor_t *sensor = esp_camera_sensor_get();
        if (sensor != nullptr) {
          sensor->set_quality(sensor, min(40, sensor->status.quality + 2));
        }
      } else {
        if (!uploader.readyFor(sessionId)) {
          (void)uploader.begin(sessionId);
        }
        const int status = uploader.post(sequence++, frame);
        if (status >= 200 && status < 300) {
          acceptedFrames += 1;
        } else if (status == HTTP_CODE_CONFLICT) {
          sessionId = "";
          uploader.end();
        } else if (status == HTTP_CODE_UNAUTHORIZED) {
          Serial.println("camera_error=authentication_failed");
          uploader.end();
          stopCamera();
        } else {
          Serial.printf("frame_http=%d\n", status);
        }
      }
      if (frame != nullptr) {
        esp_camera_fb_return(frame);
      }
      nextFrameAt += kFrameIntervalMs;
      if (static_cast<int32_t>(now - nextFrameAt) >
          static_cast<int32_t>(kFrameIntervalMs * 2U)) {
        nextFrameAt = now + kFrameIntervalMs;
      }
    } else {
      delay(1);
    }

    if (now - rateWindowStartedAt >= 5000UL) {
      const float fps = acceptedFrames * 1000.0f / (now - rateWindowStartedAt);
      Serial.printf("stream=active accepted_fps=%.2f session=%s\n", fps,
                    sessionId.isEmpty() ? "pending" : "active");
      acceptedFrames = 0;
      rateWindowStartedAt = now;
    }
  }

  uploader.end();
  if (timedOut && door.open()) {
    waitForClosedAfterSafetyTimeout(wakeReason);
    setCpuFrequencyMhz(80);
    return;
  }
  if (WiFi.status() == WL_CONNECTED) {
    postEvent("door_closed", wakeReason, nullptr);
  }
  stopCamera();
  stopWifi();
  setCpuFrequencyMhz(80);
}

#if !MRF_DISABLE_DEEP_SLEEP
void configureWakePins() {
  uint64_t wakeMask = 0;
  if (!doorIsOpen()) {
    wakeMask |= 1ULL << MRF_DOOR_REED_PIN;
  }

#if MRF_USE_INTERNAL_SLEEP_BIASES
  esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH, ESP_PD_OPTION_ON);
  rtc_gpio_pullup_en(static_cast<gpio_num_t>(MRF_DOOR_REED_PIN));
  rtc_gpio_pulldown_dis(static_cast<gpio_num_t>(MRF_DOOR_REED_PIN));
#endif

  if (wakeMask != 0) {
    const esp_err_t error =
        esp_sleep_enable_ext1_wakeup(wakeMask, ESP_EXT1_WAKEUP_ANY_HIGH);
    if (error != ESP_OK) {
      Serial.printf("sleep_error=ext1 code=0x%x\n", error);
    }
  }
  if (MRF_HEARTBEAT_INTERVAL_SECONDS > 0) {
    const esp_err_t error = esp_sleep_enable_timer_wakeup(
        MRF_HEARTBEAT_INTERVAL_SECONDS * 1000000ULL);
    if (error != ESP_OK) {
      Serial.printf("sleep_error=timer code=0x%x\n", error);
    }
  }
}

void enterDeepSleep() {
  stopCamera();
  stopWifi();
  configureWakePins();
  Serial.printf("power=deep_sleep heartbeat_seconds=%llu\n",
                static_cast<unsigned long long>(MRF_HEARTBEAT_INTERVAL_SECONDS));
  Serial.flush();
  esp_deep_sleep_start();
}
#endif

void sendIdleEvent(const char *eventName, const char *wakeReason) {
  if (connectWifiWithRecovery(false)) {
    postEvent(eventName, wakeReason, nullptr);
  }
  stopWifi();
}

void handleWake() {
  const esp_sleep_wakeup_cause_t cause = esp_sleep_get_wakeup_cause();
  const uint64_t wakePins =
      cause == ESP_SLEEP_WAKEUP_EXT1 ? esp_sleep_get_ext1_wakeup_status() : 0;
  const char *wakeReason = wakeReasonName(cause);
  const bool open = doorIsOpen();
  const bool wokeByDoor = (wakePins & (1ULL << MRF_DOOR_REED_PIN)) != 0;
  Serial.printf("boot=%lu wake=%s door=%s wake_mask=0x%llx\n",
                static_cast<unsigned long>(retainedState.bootCount), wakeReason,
                open ? "open" : "closed",
                static_cast<unsigned long long>(wakePins));

  if (open || wokeByDoor) {
    // The door opened and closed before boot completed. A short bounded session
    // still records/logs the wake without pretending the reed is currently open.
    runCameraSession(wakeReason);
  } else if (cause == ESP_SLEEP_WAKEUP_TIMER) {
    sendIdleEvent("heartbeat", wakeReason);
  } else {
    sendIdleEvent("boot", wakeReason);
  }
}

}  // namespace

void setup() {
  Serial.begin(kSerialBaud);
  delay(250);
  WiFi.onEvent(wifiEvent, ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  initialiseRetainedState();
  setCpuFrequencyMhz(80);
  pinMode(MRF_DOOR_REED_PIN, INPUT_PULLUP);
#if MRF_ALWAYS_ON_TEST_MODE
  Serial.println("test_mode=always_on camera_session_timeout=disabled");
#endif
  if (MRF_CAMERA_RAIL_ENABLE_PIN >= 0) {
    cameraPower(false);
  }

  handleWake();

#if !MRF_DISABLE_DEEP_SLEEP
  if (!doorIsOpen()) {
    enterDeepSleep();
  }
#endif
  lastBenchHeartbeatAt = millis();
}

void loop() {
  // This path is used only during bench mode or while waiting for an open door
  // to close after an unusual reset. Deployed closed-door operation deep-sleeps.
  if (doorIsOpen()) {
    runCameraSession("bench");
    lastBenchHeartbeatAt = millis();
  }
#if !MRF_DISABLE_DEEP_SLEEP
  if (!doorIsOpen()) {
    enterDeepSleep();
  }
#else
  if (MRF_HEARTBEAT_INTERVAL_SECONDS > 0 &&
      millis() - lastBenchHeartbeatAt >=
          MRF_HEARTBEAT_INTERVAL_SECONDS * 1000ULL) {
    sendIdleEvent("heartbeat", "bench");
    lastBenchHeartbeatAt = millis();
  }
  delay(10);
#endif
}
