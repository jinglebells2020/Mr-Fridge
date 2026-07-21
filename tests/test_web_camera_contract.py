from pathlib import Path


APP = Path("web/app.js")
INDEX = Path("web/index.html")


def test_active_session_auto_starts_preview_and_scrolls_on_mobile() -> None:
    script = APP.read_text(encoding="utf-8")

    assert "function syncLiveViewToHub({ scroll = true } = {})" in script
    assert "startLiveView({ automatic: true, scroll: scroll && newSession })" in script
    assert "if (newSession) {\n      // A frame from the previous door cycle" in script
    assert "clearLivePreviewFrame();" in script
    assert 'window.matchMedia("(max-width: 780px)").matches' in script
    assert "syncLiveViewToHub();" in script


def test_camera_messages_are_actionable_and_frozen_frames_are_not_live() -> None:
    script = APP.read_text(encoding="utf-8")

    assert "The active camera is waking up." not in script
    assert "Waiting for the first ESP32 frame." in script
    assert "ESP32 is not connected to this hub." in script
    assert "Arm this phone as the camera" in script
    assert "frameAgeSeconds <= 10" in script
    assert "Last frame ${frameAgeSeconds}s ago" in script


def test_demo_scan_is_explicitly_mock_and_separate_from_live_session() -> None:
    markup = INDEX.read_text(encoding="utf-8")
    script = APP.read_text(encoding="utf-8")

    assert "Run demo scan (mock)" in markup
    assert "Instant mock scan" not in markup
    assert "It does not provide a live stream" in script


def test_dashboard_footer_surfaces_storage_usage() -> None:
    markup = INDEX.read_text(encoding="utf-8")
    script = APP.read_text(encoding="utf-8")

    assert 'id="storage-usage"' in markup
    assert 'storage: "/api/ops/storage"' in script
    assert "raw frames retained" in script


def test_dashboard_and_phone_camera_have_no_token_wall() -> None:
    markup = INDEX.read_text(encoding="utf-8")
    script = APP.read_text(encoding="utf-8")

    assert "Unlock this dashboard" not in markup
    assert "Hub access token" not in markup
    assert "Pairing token" not in markup
    assert "Share a read-only live view" not in markup
    assert 'id="camera-token"' not in markup
    assert "promptForAccessToken" not in script
    assert 'headers["X-Camera-Token"]' not in script
    assert '"X-Mr-Fridge-Token"' not in script
    assert '"X-Mr-Fridge-Demo-Token"' not in script
    assert "authenticated controls" not in script


def test_phone_light_trigger_is_local_and_live_results_have_boxes() -> None:
    markup = INDEX.read_text(encoding="utf-8")
    script = APP.read_text(encoding="utf-8")

    assert 'id="phone-light-monitor"' in markup
    assert 'id="live-detection-overlay"' in markup
    assert "const LIGHT_TRIGGER = Object.freeze" in script
    assert "measurePhoneBrightness" in script
    assert "calibrationSamples: 4" in script
    assert "transitionSamples: 3" in script
    assert "getPhoneCameraStream({ lowPower: true })" in script
    assert "openAutomaticLightSession" in script
    assert 'request(API.simulateDoorClose, { method: "POST", body: "{}" })' in script
    assert "maybeStartAutomaticRecognition" in script
    assert "renderDetectionOverlay" in script
