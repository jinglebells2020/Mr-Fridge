(() => {
  "use strict";

  const SENSOR_DEFINITIONS = [
    { key: "mq137", label: "MQ137", purpose: "Ammonia & organic amines", aliases: ["mq_137", "MQ137", "MQ-137"] },
    { key: "mq136", label: "MQ136", purpose: "Hydrogen sulfide & sulfur", aliases: ["mq_136", "MQ136", "MQ-136"] },
    { key: "mq3b", label: "MQ-3B", purpose: "Alcohol & fermentation", aliases: ["mq_3b", "MQ3B", "MQ-3B", "mq3", "MQ-3"] },
    { key: "mq138", label: "MQ138", purpose: "Broad VOCs & acetone", aliases: ["mq_138", "MQ138", "MQ-138"] },
    { key: "mq135", label: "MQ135", purpose: "Ammonia, sulfides & VOCs", aliases: ["mq_135", "MQ135", "MQ-135"] },
    { key: "mq4b", label: "MQ-4B", purpose: "Methane & flammable vapor", aliases: ["mq_4b", "MQ4B", "MQ-4B", "mq4", "MQ-4"] },
  ];

  const API = {
    status: "/api/status",
    telemetry: "/api/telemetry/latest",
    inventory: "/api/inventory",
    alerts: "/api/alerts",
    orders: "/api/orders",
    profile: "/api/profile",
    simulateDoor: "/api/simulate/door-cycle",
    cameraState: "/api/camera/state",
    cameraHeartbeat: "/api/camera/phone/heartbeat",
    cameraPreviewUpload: "/api/camera/phone/preview",
    cameraChunkUpload: "/api/camera/phone/chunk",
    cameraPreview: "/api/camera/preview.jpg",
    recognitionState: "/api/recognition/state",
    liveScan: "/api/scan/live",
    simulateDoorOpen: "/api/simulate/door/open",
    simulateDoorClose: "/api/simulate/door/close",
    storage: "/api/ops/storage",
  };

  const GOAL_OPTIONS = [
    { value: "Reduce food waste", label: "Reduce waste", icon: "♻️" },
    { value: "Keep staples stocked", label: "Keep stocked", icon: "🛒" },
    { value: "Stay on budget", label: "Stay on budget", icon: "💰" },
    { value: "Eat toward my goals", label: "Eat toward goals", icon: "🎯" },
  ];

  const DIET_OPTIONS = [
    { value: "Vegetarian", label: "Vegetarian", icon: "🥕" },
    { value: "Vegan", label: "Vegan", icon: "🌱" },
    { value: "Mediterranean", label: "Mediterranean", icon: "🫒" },
    { value: "High-protein", label: "High protein", icon: "💪" },
    { value: "Halal", label: "Halal", icon: "✓" },
    { value: "Kosher", label: "Kosher", icon: "✡" },
  ];

  const ALLERGEN_OPTIONS = [
    { value: "milk", label: "Milk", icon: "🥛" },
    { value: "egg", label: "Eggs", icon: "🥚" },
    { value: "peanut", label: "Peanuts", icon: "🥜" },
    { value: "tree nuts", label: "Tree nuts", icon: "🌰" },
    { value: "wheat", label: "Wheat", icon: "🌾" },
    { value: "soy", label: "Soy", icon: "🫘" },
    { value: "fish", label: "Fish", icon: "🐟" },
    { value: "shellfish", label: "Shellfish", icon: "🦐" },
    { value: "sesame", label: "Sesame", icon: "◌" },
    { value: "strawberry", label: "Strawberry", icon: "🍓" },
    { value: "kiwi", label: "Kiwi", icon: "🥝" },
  ];

  const CATEGORY_OPTIONS = [
    { value: "dairy", label: "Dairy", icon: "🥛" },
    { value: "protein", label: "Protein", icon: "🥚" },
    { value: "produce", label: "Produce", icon: "🥦" },
    { value: "pantry", label: "Pantry", icon: "🫙" },
    { value: "bakery", label: "Bakery", icon: "🍞" },
    { value: "frozen", label: "Frozen", icon: "❄️" },
    { value: "beverage", label: "Drinks", icon: "🧃" },
    { value: "other", label: "Other", icon: "📦" },
  ];

  const STAPLE_PRESETS = [
    { name: "milk carton", label: "Milk", icon: "🥛", target_quantity: 1, unit: "carton", category: "dairy" },
    { name: "egg", label: "Eggs", icon: "🥚", target_quantity: 6, unit: "egg", category: "protein" },
    { name: "apple", label: "Apples", icon: "🍎", target_quantity: 4, unit: "apple", category: "produce" },
    { name: "bread", label: "Bread", icon: "🍞", target_quantity: 1, unit: "loaf", category: "bakery" },
    { name: "yogurt", label: "Yogurt", icon: "🥣", target_quantity: 2, unit: "cup", category: "dairy" },
    { name: "leafy greens", label: "Greens", icon: "🥬", target_quantity: 1, unit: "bag", category: "produce" },
  ];

  const STAPLE_UNITS = ["item", "carton", "egg", "apple", "bottle", "pack", "loaf", "cup", "bag", "tub"];
  const CURRENCY_SYMBOLS = { USD: "$", EUR: "€", GBP: "£", KZT: "₸" };
  const LIGHT_TRIGGER = Object.freeze({
    sampleIntervalMs: 800,
    sampleWidth: 32,
    openThreshold: 0.18,
    closeThreshold: 0.09,
    calibrationSamples: 4,
    transitionSamples: 3,
    transitionCooldownMs: 6000,
  });

  const state = {
    status: null,
    telemetry: null,
    inventory: [],
    alerts: [],
    orders: [],
    profile: null,
    profileLoaded: false,
    profileDirty: false,
    recognition: null,
    storage: null,
    lastUpdated: null,
    refreshing: false,
    cameraHub: null,
    camera: {
      liveViewActive: false,
      liveViewManuallyPaused: false,
      viewedSessionId: null,
      livePreviewUrl: null,
      lastPreviewCapturedAt: null,
      phoneArmed: false,
      phonePaused: false,
      setupOpen: false,
      phase: "viewer",
      error: null,
      stream: null,
      recorder: null,
      recorderMime: null,
      sessionId: null,
      sequence: 0,
      generation: 0,
      captureStarting: false,
      scanRunning: false,
      scanFeedback: null,
      lensLabel: null,
      ultraWideActive: false,
      stopPromise: null,
      previewUploading: false,
      uploadQueue: Promise.resolve(),
      heartbeatTimer: null,
      cameraPollTimer: null,
      previewTimer: null,
      liveViewTimer: null,
      lightMonitorTimer: null,
      lightMonitorStarting: false,
      lightLevel: null,
      lightState: "off",
      lightCalibrated: false,
      darkSamples: 0,
      brightSamples: 0,
      lightTransitionPending: false,
      lastLightTransitionAt: 0,
      autoDoorSessionId: null,
      autoScanSessionId: null,
      overlayDetections: [],
      wakeLock: null,
    },
    onboardingStep: 0,
    onboardingOpen: false,
  };

  const dom = {};

  function byId(id) {
    return document.getElementById(id);
  }

  function cacheDom() {
    [
      "refresh-button",
      "retry-button",
      "last-updated",
      "page-eyebrow",
      "page-title",
      "page-description",
      "demo-badge",
      "connection-banner",
      "overview",
      "air-summary-card",
      "air-quality",
      "sidebar-hub-status",
      "door-heading",
      "door-description",
      "door-status",
      "door-dot",
      "door-visual",
      "camera-status",
      "camera-dot",
      "system-status",
      "system-dot",
      "door-cycle-button",
      "door-action-copy",
      "live-view-state",
      "live-view-card",
      "live-preview-stage",
      "live-preview-image",
      "live-detection-overlay",
      "live-preview-empty",
      "live-camera-indicator",
      "live-camera-indicator-label",
      "live-preview-status",
      "scan-live-frame",
      "toggle-live-view",
      "recognition-result",
      "recognition-result-dot",
      "recognition-result-title",
      "recognition-result-copy",
      "recognition-result-changes",
      "view-recognized-inventory",
      "phone-node-pill",
      "phone-node-heading",
      "phone-node-copy",
      "phone-setup-panel",
      "camera-setup-message",
      "phone-camera-preview",
      "phone-light-monitor",
      "phone-light-state",
      "phone-light-meter-fill",
      "phone-light-copy",
      "enable-phone-camera",
      "cancel-phone-setup",
      "use-phone-camera",
      "stop-phone-camera",
      "phone-node-status",
      "demo-controls",
      "test-controls-kicker",
      "demo-controls-title",
      "test-controls-copy",
      "simulate-door-open",
      "simulate-door-close",
      "simulate-full-scan",
      "risk-gauge",
      "risk-value",
      "risk-message",
      "air-label",
      "temperature-value",
      "humidity-value",
      "sample-age",
      "sensor-grid",
      "inventory-search",
      "inventory-count",
      "inventory-list",
      "alert-count",
      "alert-list",
      "ordering-mode",
      "order-list",
      "profile-form",
      "profile-name",
      "profile-currency",
      "food-goals",
      "profile-goal-options",
      "profile-goals-other",
      "food-preferences",
      "profile-diet-options",
      "profile-diets-other",
      "allergens",
      "allergen-status",
      "profile-allergens-field",
      "profile-allergen-options",
      "profile-allergens-other",
      "dislikes",
      "max-item-price",
      "monthly-budget",
      "postal-code",
      "staples",
      "profile-staple-presets",
      "profile-staple-editor",
      "profile-staple-name",
      "profile-staple-quantity",
      "profile-staple-unit",
      "profile-staple-category",
      "profile-add-staple",
      "allowed-categories",
      "profile-category-options",
      "autonomous-ordering",
      "autonomy-description",
      "autonomy-limit-field",
      "max-order-amount",
      "profile-status",
      "save-profile-button",
      "onboarding-overlay",
      "dismiss-onboarding",
      "onboarding-step-label",
      "onboarding-progress-bar",
      "onboarding-form",
      "onboarding-name",
      "onboarding-diets",
      "onboarding-diet-options",
      "onboarding-diets-other",
      "onboarding-allergens-field",
      "onboarding-allergens",
      "onboarding-allergen-options",
      "onboarding-allergens-other",
      "onboarding-dislikes",
      "onboarding-allergen-error",
      "onboarding-staples",
      "onboarding-staple-presets",
      "onboarding-staple-editor",
      "onboarding-staple-name",
      "onboarding-staple-quantity",
      "onboarding-staple-unit",
      "onboarding-staple-category",
      "onboarding-add-staple",
      "onboarding-currency",
      "onboarding-postal",
      "onboarding-item-limit",
      "onboarding-order-limit",
      "onboarding-monthly-budget",
      "onboarding-summary",
      "onboarding-back",
      "onboarding-next",
      "onboarding-form-status",
      "toast-region",
      "storage-usage",
    ].forEach((id) => {
      dom[id] = byId(id);
    });
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function firstDefined(...values) {
    return values.find((value) => value !== undefined && value !== null && value !== "");
  }

  function asNumber(value) {
    if (value === null || value === undefined || value === "") return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function asBoolean(value, fallback = null) {
    if (typeof value === "boolean") return value;
    if (typeof value === "number") return value !== 0;
    if (typeof value === "string") {
      const normalized = value.trim().toLowerCase();
      if (["true", "yes", "on", "open", "active", "online", "connected", "running", "awake"].includes(normalized)) return true;
      if (["false", "no", "off", "closed", "inactive", "offline", "disconnected", "stopped", "sleeping", "asleep"].includes(normalized)) return false;
    }
    return fallback;
  }

  function asArray(payload, keys = []) {
    if (Array.isArray(payload)) return payload;
    if (!payload || typeof payload !== "object") return [];
    for (const key of keys) {
      if (Array.isArray(payload[key])) return payload[key];
    }
    if (payload.data) return asArray(payload.data, keys);
    return [];
  }

  function unwrapObject(payload, key) {
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) return {};
    if (key && payload[key] && typeof payload[key] === "object") return payload[key];
    if (payload.data && typeof payload.data === "object" && !Array.isArray(payload.data)) {
      if (key && payload.data[key] && typeof payload.data[key] === "object") return payload.data[key];
      return payload.data;
    }
    return payload;
  }

  function clamp(value, min = 0, max = 100) {
    return Math.min(max, Math.max(min, value));
  }

  function normalizePercent(value) {
    const number = asNumber(value);
    if (number === null) return null;
    return clamp(number >= 0 && number <= 1 ? number * 100 : number);
  }

  function normalizeToken(value) {
    return String(value ?? "").toLowerCase().replace(/[^a-z0-9]/g, "");
  }

  function splitList(value) {
    if (Array.isArray(value)) return value.map((item) => String(item).trim()).filter(Boolean);
    return String(value ?? "")
      .split(/[\n,;]/)
      .map((item) => item.trim())
      .filter(Boolean);
  }

  function sessionGet(key) {
    try {
      return window.sessionStorage.getItem(key);
    } catch (_error) {
      return null;
    }
  }

  function sessionSet(key, value) {
    try {
      window.sessionStorage.setItem(key, value);
      return true;
    } catch (_error) {
      return false;
    }
  }

  function sessionRemove(key) {
    try {
      window.sessionStorage.removeItem(key);
    } catch (_error) {
      // Session storage is optional; the in-memory access mode still works.
    }
  }

  function clearLegacyAccessState() {
    const fragment = String(window.location.hash || "").replace(/^#/, "");
    if (fragment.startsWith("demo=")) {
      history.replaceState(
        { view: "overview" },
        "",
        `${window.location.pathname}${window.location.search}#overview`
      );
    }
    sessionRemove("mrfridge_demo_token");
    sessionRemove("mrfridge_access_token");
    document.body.classList.remove("is-read-only-demo");
  }

  function cameraHeaders(contentType) {
    const headers = {};
    if (contentType) headers["Content-Type"] = contentType;
    return headers;
  }

  async function authorizedFetch(path, options = {}) {
    const makeRequest = (requestOptions = options) =>
      fetch(path, {
        ...requestOptions,
        headers: { ...(requestOptions.headers || {}) },
      });
    return makeRequest();
  }

  async function request(path, options = {}) {
    const { timeoutMs = 8000, ...requestOptions } = options;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await authorizedFetch(path, {
        ...requestOptions,
        headers: {
          Accept: "application/json",
          ...(requestOptions.body ? { "Content-Type": "application/json" } : {}),
          ...(requestOptions.headers || {}),
        },
        signal: controller.signal,
      });

      if (!response.ok) {
        let message = `Request failed (${response.status})`;
        try {
          const body = await response.json();
          message = firstDefined(body.detail, body.message, body.error, message);
        } catch (_error) {
          // Keep the status-based message when the response is not JSON.
        }
        throw new Error(String(message));
      }

      if (response.status === 204) return null;
      const text = await response.text();
      return text ? JSON.parse(text) : null;
    } catch (error) {
      if (error.name === "AbortError") throw new Error("The fridge hub took too long to respond.");
      throw error;
    } finally {
      window.clearTimeout(timeout);
    }
  }

  function setDot(element, tone) {
    if (!element) return;
    element.className = `status-dot ${tone ? `is-${tone}` : "is-neutral"}`;
  }

  function formatTemperature(value) {
    const number = asNumber(value);
    if (number === null) return "—";
    return `${number.toFixed(number % 1 === 0 ? 0 : 1)}°C`;
  }

  function formatHumidity(value) {
    const number = asNumber(value);
    if (number === null) return "—";
    return `${Math.round(number)}%`;
  }

  function parseDate(value) {
    if (value === null || value === undefined || value === "") return null;
    if (typeof value === "number") {
      const numericDate = new Date(value < 10_000_000_000 ? value * 1000 : value);
      return Number.isNaN(numericDate.getTime()) ? null : numericDate;
    }
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function relativeTime(value) {
    const date = parseDate(value);
    if (!date) return "Unknown time";
    const seconds = Math.round((date.getTime() - Date.now()) / 1000);
    const absolute = Math.abs(seconds);
    const formatter = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
    if (absolute < 60) return formatter.format(seconds, "second");
    const minutes = Math.round(seconds / 60);
    if (Math.abs(minutes) < 60) return formatter.format(minutes, "minute");
    const hours = Math.round(minutes / 60);
    if (Math.abs(hours) < 24) return formatter.format(hours, "hour");
    const days = Math.round(hours / 24);
    if (Math.abs(days) < 30) return formatter.format(days, "day");
    return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }

  function money(value, currency = "USD") {
    const number = asNumber(value);
    if (number === null) return "—";
    try {
      return new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 2 }).format(number);
    } catch (_error) {
      return `$${number.toFixed(2)}`;
    }
  }

  function severityTone(value) {
    const severity = String(value ?? "").toLowerCase();
    if (["critical", "danger", "high", "severe"].some((item) => severity.includes(item))) return "danger";
    if (["warning", "warn", "watch", "medium", "elevated", "stale", "warming"].some((item) => severity.includes(item))) return "warning";
    if (["info", "low", "notice"].some((item) => severity.includes(item))) return "info";
    if (["normal", "ok", "good", "valid", "ready"].some((item) => severity.includes(item))) return "good";
    return "neutral";
  }

  function sensorLevel(entry, value) {
    if (entry && typeof entry === "object") {
      const direct = normalizePercent(firstDefined(entry.level, entry.percent, entry.risk_score, entry.risk, entry.normalized));
      if (direct !== null) return direct;
      const baseline = asNumber(firstDefined(entry.baseline, entry.baseline_value));
      const ceiling = asNumber(firstDefined(entry.threshold, entry.danger_threshold, entry.max));
      if (value !== null && baseline !== null && ceiling !== null && ceiling > baseline) {
        return clamp(((value - baseline) / (ceiling - baseline)) * 100);
      }
    }
    return null;
  }

  function sensorEntry(source, definition) {
    const containers = [source.sensors, source.gas_sensors, source.mq_sensors, source.readings, source.channels, source];
    const aliases = [definition.key, definition.label, ...definition.aliases].map(normalizeToken);

    for (const container of containers) {
      if (!container) continue;
      if (Array.isArray(container)) {
        const match = container.find((item) => {
          if (!item || typeof item !== "object") return false;
          const identity = normalizeToken(firstDefined(item.key, item.id, item.name, item.model, item.sensor));
          return aliases.includes(identity);
        });
        if (match !== undefined) return match;
      } else if (typeof container === "object") {
        const key = Object.keys(container).find((candidate) => aliases.includes(normalizeToken(candidate)));
        if (key !== undefined) return container[key];
      }
    }
    return null;
  }

  function normalizedSensors() {
    const source = unwrapObject(state.telemetry, "telemetry");
    const statusSource = unwrapObject(state.status, "status");
    const air = statusSource.air && typeof statusSource.air === "object" ? statusSource.air : {};
    const rawValues = Array.isArray(source.mq_raw) ? source.mq_raw : [];
    const filteredValues = Array.isArray(source.mq_filtered) ? source.mq_filtered : [];
    const baselineValues = Array.isArray(source.mq_baseline) ? source.mq_baseline : [];
    const perSensor = Array.isArray(air.per_sensor) ? air.per_sensor : [];
    const warmedUp = asBoolean(source.warmed_up);

    return SENSOR_DEFINITIONS.map((definition, index) => {
      const entry = sensorEntry(source, definition);
      const entryObject = entry && typeof entry === "object" ? entry : {};
      const exactValue = firstDefined(filteredValues[index], rawValues[index]);
      const value = asNumber(
        firstDefined(
          exactValue,
          typeof entry === "number" || typeof entry === "string"
            ? entry
            : firstDefined(entryObject.ppm, entryObject.value, entryObject.reading, entryObject.raw, entryObject.adc)
        )
      );
      const perSensorEntry = perSensor[index];
      const calculatedLevel =
        perSensorEntry && typeof perSensorEntry === "object"
          ? sensorLevel(perSensorEntry, value)
          : firstDefined(normalizePercent(perSensorEntry), sensorLevel(entryObject, value));
      const level = calculatedLevel === undefined ? null : calculatedLevel;
      const explicitStatus = firstDefined(
        perSensorEntry && typeof perSensorEntry === "object" ? firstDefined(perSensorEntry.state, perSensorEntry.status, perSensorEntry.severity) : null,
        entryObject.status,
        entryObject.state,
        entryObject.severity,
        entryObject.quality
      );
      let tone = severityTone(explicitStatus);
      if (tone === "neutral" && level !== null) tone = level >= 75 ? "danger" : level >= 45 ? "warning" : "good";
      if (warmedUp === false) tone = "warning";
      if (value === null) tone = "neutral";
      const unit = firstDefined(
        entryObject.unit,
        exactValue !== undefined ? "ADC" : null,
        entryObject.ppm !== undefined ? "ppm" : null,
        entryObject.adc !== undefined || entryObject.raw !== undefined ? "ADC" : null,
        "ADC"
      );
      const baseline = asNumber(baselineValues[index]);

      return {
        ...definition,
        value,
        level,
        unit,
        tone,
        baseline,
        state:
          value === null
            ? "Waiting"
            : warmedUp === false
            ? "Warming"
            : explicitStatus
              ? String(explicitStatus)
              : tone === "good"
                ? "Normal"
                : tone === "warning"
                  ? "Elevated"
                  : tone === "danger"
                    ? "High"
                    : "Waiting",
      };
    });
  }

  function hasLegacyAirReadings() {
    const source = unwrapObject(state.telemetry, "telemetry");
    const arrays = [source.mq_raw, source.mq_filtered];
    if (arrays.some((values) => Array.isArray(values) && values.some((value) => asNumber(value) !== null))) return true;
    const aliases = new Set(SENSOR_DEFINITIONS.flatMap((definition) => [definition.key, definition.label, ...definition.aliases].map(normalizeToken)));
    return [source.sensors, source.gas_sensors, source.mq_sensors, source.readings].some((container) => {
      if (!container || typeof container !== "object") return false;
      if (Array.isArray(container)) {
        return container.some((entry) => entry && typeof entry === "object" && aliases.has(normalizeToken(firstDefined(entry.key, entry.id, entry.name, entry.model, entry.sensor))));
      }
      return Object.keys(container).some((key) => aliases.has(normalizeToken(key)));
    });
  }

  function airTelemetryAvailability() {
    const source = unwrapObject(state.status, "status");
    const air = source.air && typeof source.air === "object" ? source.air : {};
    const sensing = source.air_sensing && typeof source.air_sensing === "object" ? source.air_sensing : {};
    const hardware = source.hardware && typeof source.hardware === "object" ? source.hardware : {};
    const hardwareAir = hardware.air_sensing && typeof hardware.air_sensing === "object" ? hardware.air_sensing : {};
    const capabilities = source.capabilities && typeof source.capabilities === "object" ? source.capabilities : {};
    const enabled = asBoolean(
      firstDefined(
        source.air_sensing_enabled,
        source.air_sensors_enabled,
        source.air_quality_enabled,
        source.mq_sensors_enabled,
        typeof source.air_sensing === "boolean" ? source.air_sensing : null,
        sensing.enabled,
        air.enabled,
        air.sensing_enabled,
        hardwareAir.enabled,
        capabilities.air_sensing
      )
    );
    const installed = asBoolean(
      firstDefined(
        source.air_sensing_installed,
        source.air_sensors_installed,
        source.air_quality_installed,
        source.mq_sensors_installed,
        source.air_sensing_available,
        source.has_air_sensors,
        sensing.installed,
        air.installed,
        hardwareAir.installed
      )
    );
    const disabled = asBoolean(firstDefined(source.air_sensing_disabled, source.air_quality_disabled, sensing.disabled, air.disabled, hardwareAir.disabled));
    const statusToken = normalizeToken(
      firstDefined(source.air_sensing_status, source.air_quality_status, typeof source.air_sensing === "string" ? source.air_sensing : null, sensing.status, air.installation_status, hardwareAir.status)
    );
    const explicitlyUnavailable =
      disabled === true ||
      enabled === false ||
      installed === false ||
      ["disabled", "notinstalled", "absent", "unsupported", "removed"].includes(statusToken);
    const explicitlyAvailable = enabled === true || installed === true || ["enabled", "installed", "available", "legacy"].includes(statusToken);
    return {
      visible: !explicitlyUnavailable && (explicitlyAvailable || hasLegacyAirReadings()),
      explicitlyUnavailable,
    };
  }

  function renderAirAvailability() {
    const availability = airTelemetryAvailability();
    dom["air-summary-card"].hidden = !availability.visible;
    dom["air-quality"].hidden = !availability.visible;
    dom.overview.classList.toggle("has-no-air", !availability.visible);
    document.querySelectorAll("[data-air-nav]").forEach((link) => {
      link.hidden = !availability.visible;
    });
    document.querySelector(".mobile-nav")?.classList.toggle("has-legacy-air", availability.visible);
    if (!availability.visible) dom["sensor-grid"].innerHTML = "";
    return availability.visible;
  }

  function telemetrySummary() {
    const source = unwrapObject(state.telemetry, "telemetry");
    const statusSource = unwrapObject(state.status, "status");
    const statusAir = statusSource.air && typeof statusSource.air === "object" ? statusSource.air : {};
    const air = Object.keys(statusAir).length ? statusAir : firstDefined(source.air_quality, source.air, source.environment, {}) || {};
    const sensors = normalizedSensors();
    let risk = normalizePercent(
      firstDefined(air.score, source.air_risk, source.spoilage_risk, source.risk_score, source.risk, air.risk_score, air.risk, air.spoilage_risk)
    );
    if (risk === null) {
      const levels = sensors.map((sensor) => sensor.level).filter((level) => level !== null);
      if (levels.length) risk = Math.round(Math.max(...levels) * 0.7 + (levels.reduce((a, b) => a + b, 0) / levels.length) * 0.3);
    }
    return {
      sensors,
      risk,
      riskStatus: firstDefined(air.state, source.air_status, source.risk_level, air.status, air.risk_level),
      riskPersistent: asBoolean(air.persistent, false),
      explanation: firstDefined(air.explanation, source.air_explanation),
      temperature: firstDefined(source.temperature_c, source.temperature, air.temperature_c, air.temperature),
      humidity: firstDefined(source.humidity_pct, source.humidity, air.humidity_pct, air.humidity),
      timestamp: firstDefined(source.recorded_at, source.timestamp, source.created_at, source.sampled_at),
    };
  }

  function normalizedStatus() {
    const source = unwrapObject(state.status, "status");
    const telemetry = unwrapObject(state.telemetry, "telemetry");
    const doorObject = source.door && typeof source.door === "object" ? source.door : {};
    const statusCamera = source.camera && typeof source.camera === "object" ? source.camera : {};
    const cameraObject = state.cameraHub && typeof state.cameraHub === "object" ? state.cameraHub : statusCamera;
    const systemObject = source.system && typeof source.system === "object" ? source.system : {};

    const doorValue = firstDefined(source.door_open, typeof source.door === "string" ? source.door : undefined, doorObject.open, doorObject.state, telemetry.door_open, source.door_state);
    const cameraValue = firstDefined(cameraObject.active, source.camera_active, cameraObject.on, source.camera_state, cameraObject.state, typeof source.camera === "string" ? source.camera : undefined);
    const onlineValue = firstDefined(source.online, source.connected, systemObject.online, source.system_state, systemObject.state, source.status);

    return {
      doorOpen: asBoolean(doorValue),
      cameraActive: asBoolean(cameraValue),
      cameraEnabled:
        source.camera_mode !== undefined || source.capture_on !== undefined
          ? Boolean(firstDefined(source.camera_mode, source.capture_on))
          : null,
      online: asBoolean(onlineValue, state.status ? true : null),
      doorChangedAt: firstDefined(source.door_changed_at, doorObject.changed_at, doorObject.last_event_at, source.last_door_event),
      cameraReason: firstDefined(cameraObject.reason, source.camera_reason, source.camera_mode),
      cameraMode: firstDefined(cameraObject.mode, source.camera_mode, source.camera_state),
      cameraSource: firstDefined(cameraObject.source, "unknown"),
      phoneConnected: asBoolean(cameraObject.phone_connected, false),
      nodeConnected: asBoolean(
        firstDefined(
          cameraObject.esp32_connected,
          statusCamera.esp32_connected,
          source.esp32_connected,
          source.esp32_s3_connected,
          source.camera_node_connected
        )
      ),
      mode: firstDefined(source.mode, systemObject.mode, source.status),
      isDemo: source.vision_backend === "mock" && source.merchant_backend === "mock",
      manualTestSessions: asBoolean(source.manual_test_sessions_enabled, false),
    };
  }

  function renderStatus() {
    const status = normalizedStatus();
    const doorKnown = status.doorOpen !== null;
    const cameraKnown = status.cameraActive !== null || status.cameraEnabled !== null;

    dom["door-heading"].textContent = !doorKnown ? "Checking the door" : status.doorOpen ? "The fridge is open." : "Everything is tucked in.";
    dom["door-description"].textContent = !doorKnown
      ? "Waiting for the reed switch and hub."
      : status.doorOpen
        ? "The door sensor noticed movement. The camera is ready for the closing scan."
        : status.doorChangedAt
          ? `Door closed ${relativeTime(status.doorChangedAt)}. The camera can rest between scans.`
          : "Door closed. The camera can rest between scans.";
    dom["door-status"].textContent = !doorKnown ? "Unknown" : status.doorOpen ? "Open" : "Closed";
    setDot(dom["door-dot"], !doorKnown ? "neutral" : status.doorOpen ? "warning" : "good");
    dom["door-visual"].className = `door-visual ${!doorKnown ? "is-unknown" : status.doorOpen ? "is-open" : "is-closed"}`;

    const cameraModeRaw = status.cameraMode ? String(status.cameraMode).replaceAll("_", " ") : "";
    const cameraMode = cameraModeRaw ? cameraModeRaw.charAt(0).toUpperCase() + cameraModeRaw.slice(1) : null;
    dom["camera-status"].textContent = !cameraKnown
      ? "Unknown"
      : status.cameraActive
        ? "Scanning"
        : status.cameraEnabled === false
          ? "Disabled"
          : cameraMode || "Asleep";
    setDot(dom["camera-dot"], !cameraKnown ? "neutral" : status.cameraActive ? "info" : status.cameraEnabled === false ? "warning" : "good");
    const systemModeRaw = status.mode ? String(status.mode).replaceAll("_", " ") : "Monitoring";
    const systemMode = normalizeToken(status.mode) === "ok" ? "Healthy" : systemModeRaw.charAt(0).toUpperCase() + systemModeRaw.slice(1);
    dom["system-status"].textContent =
      status.online === null ? "Connecting" : !status.online ? "Offline" : status.isDemo ? "Demo online" : status.nodeConnected === false ? "ESP32 node reconnecting" : systemMode;
    setDot(dom["system-dot"], status.online === null ? "neutral" : !status.online ? "danger" : status.isDemo ? "info" : status.nodeConnected === false ? "warning" : "good");

    const hub = dom["sidebar-hub-status"];
    setDot(hub.querySelector(".status-dot"), status.online === null ? "neutral" : !status.online ? "danger" : status.isDemo ? "info" : status.nodeConnected === false ? "warning" : "good");
    const hubStrong = hub.querySelector("strong");
    hubStrong.textContent = status.online === null ? "Checking fridge hub" : !status.online ? "Fridge hub offline" : status.isDemo ? "Demo hub online" : status.nodeConnected === false ? "ESP32 node reconnecting" : "Fridge hub online";
    dom["demo-badge"].textContent = "Demo mode · no real purchases";
    dom["demo-badge"].hidden = !status.isDemo;
  }

  function cameraHubSource() {
    return unwrapObject(state.cameraHub, "camera");
  }

  function cameraIsActive() {
    return asBoolean(cameraHubSource().active, false);
  }

  function cameraCapabilityError() {
    if (!window.isSecureContext) return "Camera access requires HTTPS or localhost.";
    if (!navigator.mediaDevices?.getUserMedia) return "This browser does not support camera capture.";
    if (!window.MediaRecorder) return "This browser cannot record the event clips required by the fridge hub.";
    return null;
  }

  function setCameraSetupMessage(title, copy, isError = false) {
    dom["camera-setup-message"].classList.toggle("is-error", isError);
    dom["camera-setup-message"].innerHTML = `<strong>${escapeHtml(title)}</strong><p>${escapeHtml(copy)}</p>`;
  }

  function clearLivePreviewFrame() {
    if (state.camera.livePreviewUrl) URL.revokeObjectURL(state.camera.livePreviewUrl);
    state.camera.livePreviewUrl = null;
    state.camera.lastPreviewCapturedAt = null;
    dom["live-preview-image"].removeAttribute("src");
    dom["live-preview-image"].hidden = true;
    dom["live-detection-overlay"].hidden = true;
    dom["live-detection-overlay"].replaceChildren();
  }

  function localizedDetections(value) {
    if (!Array.isArray(value)) return [];
    return value.filter((item) => {
      const box = item?.box;
      return (
        box &&
        [box.x1, box.y1, box.x2, box.y2].every((coordinate) => Number.isFinite(Number(coordinate))) &&
        Number(box.x2) > Number(box.x1) &&
        Number(box.y2) > Number(box.y1)
      );
    });
  }

  function renderDetectionOverlay() {
    const overlay = dom["live-detection-overlay"];
    const image = dom["live-preview-image"];
    const detections = localizedDetections(state.camera.overlayDetections);
    if (!overlay || image.hidden || !image.naturalWidth || !image.naturalHeight || !detections.length) {
      if (overlay) {
        overlay.hidden = true;
        overlay.replaceChildren();
      }
      return;
    }
    const width = image.clientWidth;
    const height = image.clientHeight;
    if (!width || !height) return;
    const scale = Math.max(width / image.naturalWidth, height / image.naturalHeight);
    const renderedWidth = image.naturalWidth * scale;
    const renderedHeight = image.naturalHeight * scale;
    const offsetX = (width - renderedWidth) / 2;
    const offsetY = (height - renderedHeight) / 2;
    overlay.replaceChildren(
      ...detections.map((detection) => {
        const box = detection.box;
        const marker = document.createElement("div");
        marker.className = "detection-box";
        marker.style.left = `${offsetX + Number(box.x1) * renderedWidth}px`;
        marker.style.top = `${offsetY + Number(box.y1) * renderedHeight}px`;
        marker.style.width = `${(Number(box.x2) - Number(box.x1)) * renderedWidth}px`;
        marker.style.height = `${(Number(box.y2) - Number(box.y1)) * renderedHeight}px`;
        const confidence = asNumber(detection.confidence);
        const label = document.createElement("span");
        label.textContent = `${String(detection.label || detection.observed_name || "Item")}${confidence === null ? "" : ` ${Math.round(confidence * 100)}%`}`;
        marker.append(label);
        return marker;
      })
    );
    overlay.hidden = false;
  }

  function renderCamera() {
    const hub = cameraHubSource();
    const hasHubState = Object.keys(hub).length > 0;
    const active = asBoolean(hub.active, false);
    const phoneConnected = asBoolean(hub.phone_connected, false);
    const previewAvailable = asBoolean(hub.preview_available, false);
    const recognition = hub.recognition && typeof hub.recognition === "object" ? hub.recognition : {};
    const recognitionFrames = asNumber(recognition.candidate_frames) ?? 0;
    const recognitionTarget = asNumber(recognition.target_frames) ?? 3;
    const mode = String(firstDefined(hub.mode, active ? "recording" : "sleep"));
    const previewSource = String(firstDefined(hub.latest_preview_source, hub.source, "")).toLowerCase();
    const isDemoPreview = ["demo", "mock"].includes(previewSource);
    const isEsp32Source = previewSource === "esp32" || String(hub.source).toLowerCase() === "esp32";
    const isPhoneSource = previewSource === "phone" || String(hub.source).toLowerCase() === "phone";
    const feedback = state.camera.scanFeedback;

    dom["live-view-state"].textContent = !hasHubState ? "Connecting" : active ? "Recording" : mode === "sleep" ? "Sleeping" : mode.replaceAll("_", " ");
    dom["live-view-state"].className = `pill ${active ? "pill-info" : "pill-neutral"}`;
    dom["toggle-live-view"].textContent = state.camera.liveViewActive ? "Pause preview" : "Watch live";
    dom["scan-live-frame"].disabled = !active || !previewAvailable || state.camera.scanRunning;
    dom["scan-live-frame"].textContent = state.camera.scanRunning ? "Recognizing…" : "Recognize now";
    dom["recognition-result"].hidden = !feedback;
    if (feedback) {
      setDot(dom["recognition-result-dot"], feedback.tone);
      dom["recognition-result"].className = `recognition-result is-${feedback.tone}`;
      dom["recognition-result-title"].textContent = feedback.title;
      dom["recognition-result-copy"].textContent = feedback.copy;
      dom["recognition-result-changes"].innerHTML = feedback.changes
        .map(
          (change) =>
            `<li><strong>${escapeHtml(String(change.label || "Item"))}</strong><span>${escapeHtml(String(change.before ?? "—"))} → ${escapeHtml(String(change.after ?? "—"))}</span></li>`
        )
        .join("");
      dom["recognition-result-changes"].hidden = feedback.changes.length === 0;
      dom["view-recognized-inventory"].hidden = feedback.running;
    }
    const frameTimestamp = firstDefined(state.camera.lastPreviewCapturedAt, hub.latest_preview_at);
    const frameAgeSeconds = frameTimestamp
      ? Math.max(0, Math.floor((Date.now() - new Date(frameTimestamp).getTime()) / 1000))
      : null;
    const frameIsFresh = frameAgeSeconds !== null && frameAgeSeconds <= 10;
    dom["live-camera-indicator"].hidden = !(state.camera.liveViewActive && active && !dom["live-preview-image"].hidden);
    dom["live-camera-indicator-label"].textContent = isDemoPreview
      ? "Demo frame"
      : frameIsFresh
        ? "Live"
        : frameAgeSeconds === null
          ? "Waiting for frame"
          : `Last frame ${frameAgeSeconds}s ago`;
    const systemStatus = normalizedStatus();
    if (systemStatus.isDemo || systemStatus.manualTestSessions) {
      dom["door-cycle-button"].textContent = active ? "Close test fridge" : "Open test fridge";
      dom["door-action-copy"].textContent = active
        ? "Close the session when you finish moving groceries."
        : "Opens a supervised test session and starts the camera preview.";
    }

    const emptyStrong = dom["live-preview-empty"].querySelector("strong");
    const emptyCopy = dom["live-preview-empty"].querySelector("p");
    if (!state.camera.liveViewActive) {
      clearLivePreviewFrame();
      emptyStrong.textContent = active ? "A camera session is active" : "Camera asleep";
      emptyCopy.textContent = active ? "Choose Watch live to request temporary preview frames." : "Live frames appear only during an active open-door session.";
      dom["live-preview-status"].textContent = "No frames are being requested.";
    } else if (!active) {
      clearLivePreviewFrame();
      emptyStrong.textContent = "Waiting for a fridge event";
      emptyCopy.textContent = "The viewer will request frames when an open-door session begins.";
      dom["live-preview-status"].textContent = "Watching is on; the event camera is asleep.";
    } else if (dom["live-preview-image"].hidden) {
      if (previewAvailable) {
        emptyStrong.textContent = "Loading the latest frame";
        emptyCopy.textContent = "A frame is available and should appear in a moment.";
      } else if (isEsp32Source && !asBoolean(hub.esp32_connected, false)) {
        emptyStrong.textContent = "ESP32 is not connected to this hub";
        emptyCopy.textContent = "Open the local hotspot dashboard, or connect the ESP32 to this server.";
      } else if (isPhoneSource && !asBoolean(hub.phone_connected, false)) {
        emptyStrong.textContent = "Choose a camera for this session";
        emptyCopy.textContent = "Arm this phone below, or connect the ESP32 camera to this hub.";
      } else {
        emptyStrong.textContent = "Waiting for the first camera frame";
        emptyCopy.textContent = "The session is open. The preview will appear as soon as the camera sends a frame.";
      }
      dom["live-preview-status"].textContent = previewAvailable ? "Loading the available preview…" : "Session open; no camera frame received yet.";
    } else {
      const frameStatus = frameTimestamp
        ? frameIsFresh
          ? `Live frame received ${relativeTime(frameTimestamp)}.`
          : `Last frame received ${relativeTime(frameTimestamp)}; the camera may be disconnected.`
        : "Live preview connected.";
      dom["live-preview-status"].textContent = `${frameStatus} ${Math.min(recognitionFrames, recognitionTarget)}/${recognitionTarget} recognition samples ready.`;
    }
    dom["live-preview-empty"].hidden = !dom["live-preview-image"].hidden;

    const phase = state.camera.phase;
    const isRecording = phase === "recording";
    const isRequesting = phase === "requesting";
    const capabilityError = cameraCapabilityError();
    dom["phone-setup-panel"].hidden = !state.camera.setupOpen;
    dom["enable-phone-camera"].disabled = isRequesting || Boolean(capabilityError);
    dom["enable-phone-camera"].textContent = isRequesting ? "Requesting access…" : "Allow camera & arm";
    dom["cancel-phone-setup"].disabled = isRequesting;
    dom["phone-camera-preview"].hidden = !(state.camera.setupOpen && state.camera.stream);
    dom["use-phone-camera"].hidden = state.camera.setupOpen || (state.camera.phoneArmed && !state.camera.phonePaused);
    dom["use-phone-camera"].textContent = state.camera.phonePaused ? "Resume camera node" : "Use this phone as camera";
    dom["stop-phone-camera"].hidden = !state.camera.phoneArmed;

    if (capabilityError && state.camera.setupOpen) setCameraSetupMessage("Camera unavailable in this browser", capabilityError, true);
    else if (state.camera.error && state.camera.setupOpen) setCameraSetupMessage("Camera node needs attention", state.camera.error, true);
    else if (state.camera.setupOpen) setCameraSetupMessage("Use this phone as the fridge camera", "It will prefer the rear 0.5× lens and check brightness locally at low resolution. Images upload only after the fridge light turns on. Keep this page visible; microphone access is never requested.");

    const lightPercent = state.camera.lightLevel === null ? 0 : Math.round(clamp(state.camera.lightLevel * 100, 0, 100));
    dom["phone-light-monitor"].hidden = !state.camera.phoneArmed;
    dom["phone-light-meter-fill"].style.width = `${lightPercent}%`;
    const lightStateLabels = {
      off: "Off",
      calibrating: "Calibrating",
      dark: "Fridge closed",
      bright: "Fridge open",
      opening: "Starting capture",
      closing: "Finishing capture",
      error: "Needs attention",
    };
    dom["phone-light-state"].textContent = lightStateLabels[state.camera.lightState] || "Watching";
    dom["phone-light-copy"].textContent = !state.camera.lightCalibrated
      ? `${lightPercent}% brightness · put the phone in the fridge and close the door to set the dark baseline.`
      : state.camera.lightState === "bright" || isRecording
        ? `${lightPercent}% brightness · light detected; bright frames are being collected for one recognition pass.`
        : `${lightPercent}% brightness · only the local low-resolution light check is running; no images are uploading.`;

    if (state.camera.phonePaused) {
      dom["phone-node-pill"].textContent = "Paused";
      dom["phone-node-pill"].className = "pill pill-warning";
      dom["phone-node-heading"].textContent = "Phone camera paused";
      dom["phone-node-copy"].textContent = "Capture stopped when this page was hidden. Resume explicitly when you return.";
      dom["phone-node-status"].textContent = "All local camera tracks are stopped.";
    } else if (isRecording) {
      dom["phone-node-pill"].textContent = "Sending";
      dom["phone-node-pill"].className = "pill pill-info";
      dom["phone-node-heading"].textContent = "Phone camera is recording this event";
      dom["phone-node-copy"].textContent = `Session ${String(state.camera.sessionId || "").slice(0, 12)} · ${state.camera.lensLabel || "rear camera"} · audio off`;
      dom["phone-node-status"].textContent = "Sending JPEG previews and sequential one-second video chunks.";
    } else if (state.camera.phoneArmed) {
      dom["phone-node-pill"].textContent = state.camera.lightCalibrated ? "Light watch" : "Calibrate";
      dom["phone-node-pill"].className = "pill pill-good";
      dom["phone-node-heading"].textContent = state.camera.lightCalibrated ? "Watching for the fridge light" : "Close the fridge to calibrate";
      dom["phone-node-copy"].textContent = "A low-resolution camera check stays on this phone. Dark frames are not uploaded or sent to the recognition model.";
      dom["phone-node-status"].textContent = phoneConnected ? "Heartbeat connected. Keep this page open and the phone pointed at the shelves." : "Connecting the phone-node heartbeat…";
    } else if (state.camera.error) {
      dom["phone-node-pill"].textContent = "Needs attention";
      dom["phone-node-pill"].className = "pill pill-danger";
      dom["phone-node-heading"].textContent = "Phone camera is not running";
      dom["phone-node-copy"].textContent = state.camera.error;
      dom["phone-node-status"].textContent = "Viewer mode remains available without camera permission.";
    } else {
      dom["phone-node-pill"].textContent = "Viewer";
      dom["phone-node-pill"].className = "pill pill-neutral";
      dom["phone-node-heading"].textContent = "This phone is a viewer";
      dom["phone-node-copy"].textContent = phoneConnected
        ? "The hub reports another phone camera node. This device has not requested camera access."
        : "Mr. Fridge has not requested access to this phone’s camera.";
      dom["phone-node-status"].textContent = "Viewer mode never asks for camera permission.";
    }

    const privacyLabel = document.querySelector(".camera-privacy-label");
    if (privacyLabel) {
      privacyLabel.innerHTML = `<span class="status-dot is-${isRecording ? "info" : state.camera.phoneArmed ? "good" : "good"}" aria-hidden="true"></span> ${
        isRecording ? "Phone camera active · audio off" : state.camera.phoneArmed ? "Local light watch · no dark-frame uploads" : "Viewer mode · camera permission off"
      }`;
    }
    dom["demo-controls"].hidden = !(systemStatus.isDemo || systemStatus.manualTestSessions);
    if (!dom["demo-controls"].hidden) {
      dom["test-controls-kicker"].textContent = systemStatus.isDemo ? "DEMO" : "IRL TEST";
      dom["demo-controls-title"].textContent = systemStatus.isDemo ? "Walk through the hardware states" : "Supervised fridge test";
      dom["test-controls-copy"].textContent = systemStatus.isDemo
        ? "These controls simulate the magnetic door contact used by the ESP32-S3."
        : "Use these supervised controls while you are physically testing the fridge camera.";
      dom["simulate-full-scan"].hidden = !systemStatus.isDemo;
    }
  }

  async function responseMessage(response, fallback) {
    try {
      const body = await response.json();
      return String(firstDefined(body.detail, body.message, body.error, fallback));
    } catch (_error) {
      return fallback;
    }
  }

  async function fetchLivePreview() {
    if (!state.camera.liveViewActive || document.hidden || !cameraIsActive()) return;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 5000);
    try {
      const response = await authorizedFetch(API.cameraPreview, {
        cache: "no-store",
        headers: { Accept: "image/jpeg" },
        signal: controller.signal,
      });
      if (response.status === 404) {
        const hub = cameraHubSource();
        const source = String(firstDefined(hub.latest_preview_source, hub.source, "")).toLowerCase();
        dom["live-preview-status"].textContent = source === "esp32"
          ? asBoolean(hub.esp32_connected, false)
            ? "Waiting for the first ESP32 frame."
            : "ESP32 is not connected to this hub."
          : asBoolean(hub.phone_connected, false)
            ? "Waiting for the first phone frame."
            : "Arm this phone as the camera to send a live frame.";
        return;
      }
      if (response.status === 409) {
        dom["live-preview-status"].textContent = "The camera session ended.";
        return;
      }
      if (!response.ok) throw new Error(await responseMessage(response, `Preview request failed (${response.status}).`));
      const capturedAt = response.headers.get("X-Captured-At");
      if (capturedAt && capturedAt === state.camera.lastPreviewCapturedAt) return;
      const blob = await response.blob();
      if (!state.camera.liveViewActive || document.hidden || !cameraIsActive()) return;
      const nextUrl = URL.createObjectURL(blob);
      const previousUrl = state.camera.livePreviewUrl;
      dom["live-preview-image"].src = nextUrl;
      dom["live-preview-image"].hidden = false;
      dom["live-preview-empty"].hidden = true;
      state.camera.livePreviewUrl = nextUrl;
      state.camera.lastPreviewCapturedAt = capturedAt || new Date().toISOString();
      dom["live-camera-indicator"].hidden = false;
      if (previousUrl) window.setTimeout(() => URL.revokeObjectURL(previousUrl), 0);
    } catch (error) {
      dom["live-preview-status"].textContent = error.name === "AbortError" ? "Preview timed out; retrying…" : error.message || "Preview temporarily unavailable.";
    } finally {
      window.clearTimeout(timeout);
    }
  }

  function scheduleLivePreview(delay = 0) {
    window.clearTimeout(state.camera.liveViewTimer);
    if (!state.camera.liveViewActive || document.hidden) return;
    state.camera.liveViewTimer = window.setTimeout(async () => {
      if (cameraIsActive()) await fetchLivePreview();
      renderCamera();
      scheduleLivePreview(cameraIsActive() ? 700 : 1400);
    }, delay);
  }

  function startLiveView({ automatic = false, scroll = false } = {}) {
    if (!automatic) state.camera.liveViewManuallyPaused = false;
    state.camera.liveViewActive = true;
    renderCamera();
    scheduleLivePreview(0);
    if (scroll && window.matchMedia("(max-width: 780px)").matches) {
      window.setTimeout(() => dom["live-view-card"].scrollIntoView({ behavior: "smooth", block: "start" }), 80);
    }
  }

  function stopLiveView({ manual = true } = {}) {
    if (manual) state.camera.liveViewManuallyPaused = true;
    state.camera.liveViewActive = false;
    window.clearTimeout(state.camera.liveViewTimer);
    state.camera.liveViewTimer = null;
    clearLivePreviewFrame();
    renderCamera();
  }

  function syncLiveViewToHub({ scroll = true } = {}) {
    const hub = cameraHubSource();
    const active = asBoolean(hub.active, false);
    const sessionId = active ? String(firstDefined(hub.session_id, "")) : "";
    if (!active) {
      state.camera.viewedSessionId = null;
      state.camera.liveViewManuallyPaused = false;
      if (state.camera.liveViewActive) stopLiveView({ manual: false });
      return;
    }
    const newSession = Boolean(sessionId) && sessionId !== state.camera.viewedSessionId;
    if (newSession) {
      // A frame from the previous door cycle is never evidence for the new
      // session. Clearing it also exposes the source-aware recovery action
      // while the new producer has not sent its first frame.
      clearLivePreviewFrame();
      state.camera.overlayDetections = [];
      state.camera.viewedSessionId = sessionId;
      state.camera.liveViewManuallyPaused = false;
    }
    if (!state.camera.liveViewActive && !state.camera.liveViewManuallyPaused) {
      startLiveView({ automatic: true, scroll: scroll && newSession });
    }
  }

  function mapCameraError(error) {
    const name = String(error?.name || "");
    if (name === "NotAllowedError" || name === "SecurityError") return "Camera permission was denied. Allow camera access in this site’s browser settings, then try again.";
    if (name === "NotFoundError" || name === "DevicesNotFoundError") return "No usable camera was found on this device.";
    if (name === "NotReadableError" || name === "TrackStartError") return "The camera is busy in another app or could not be started.";
    if (name === "OverconstrainedError") return "This camera could not satisfy even the compatible capture settings.";
    if (name === "AbortError") return "Camera startup was interrupted.";
    return error?.message || "The phone camera could not be started.";
  }

  function stopMediaTracks(stream = state.camera.stream) {
    if (!stream) return;
    stream.getTracks().forEach((track) => track.stop());
  }

  function ultraWideLabel(label) {
    return /(?:ultra[\s-]*wide|0[.,]5\s*[x×]?)/i.test(String(label || ""));
  }

  function cameraRequest(video) {
    return navigator.mediaDevices.getUserMedia({ audio: false, video });
  }

  async function applyUltraWideZoom(stream) {
    const track = stream.getVideoTracks()[0];
    if (!track || typeof track.getCapabilities !== "function" || typeof track.applyConstraints !== "function") return false;
    const capabilities = track.getCapabilities();
    const minimumZoom = asNumber(capabilities?.zoom?.min);
    const maximumZoom = asNumber(capabilities?.zoom?.max);
    if (minimumZoom === null || maximumZoom === null || minimumZoom > 0.5 || maximumZoom < 0.5) return false;
    try {
      await track.applyConstraints({ advanced: [{ zoom: 0.5 }] });
      return true;
    } catch (_error) {
      return false;
    }
  }

  function recordPhoneLens(stream, ultraWideRequested = false) {
    const track = stream.getVideoTracks()[0];
    const label = String(track?.label || "Rear camera");
    const settings = typeof track?.getSettings === "function" ? track.getSettings() : {};
    const zoom = asNumber(settings?.zoom);
    const ultraWide = ultraWideRequested || ultraWideLabel(label) || (zoom !== null && zoom <= 0.55);
    state.camera.ultraWideActive = ultraWide;
    state.camera.lensLabel = ultraWide ? "0.5× ultra-wide rear camera" : `${label} · 0.5× unavailable`;
  }

  async function getPhoneCameraStream({ lowPower = false } = {}) {
    const captureShape = lowPower
      ? {
          width: { ideal: 320, max: 640 },
          height: { ideal: 240, max: 480 },
          frameRate: { ideal: 1, max: 2 },
        }
      : {
          width: { ideal: 1920 },
          height: { ideal: 1080 },
          frameRate: { ideal: 15, max: 15 },
        };
    const constraints = {
      audio: false,
      video: {
        facingMode: { ideal: "environment" },
        ...captureShape,
      },
    };
    let stream;
    try {
      stream = await cameraRequest(constraints.video);
    } catch (error) {
      if (error.name !== "OverconstrainedError") throw error;
      stream = await cameraRequest({ facingMode: { ideal: "environment" } });
    }

    let selectedUltraWide = ultraWideLabel(stream.getVideoTracks()[0]?.label);
    if (typeof navigator.mediaDevices.enumerateDevices === "function") {
      try {
        const devices = await navigator.mediaDevices.enumerateDevices();
        const ultraWide = devices.find(
          (device) => device.kind === "videoinput" && device.deviceId && ultraWideLabel(device.label)
        );
        const activeDeviceId = stream.getVideoTracks()[0]?.getSettings?.().deviceId;
        if (ultraWide && ultraWide.deviceId !== activeDeviceId) {
          let replacement;
          try {
            replacement = await cameraRequest({
              deviceId: { exact: ultraWide.deviceId },
              ...captureShape,
            });
          } catch (_error) {
            replacement = await cameraRequest({ deviceId: { exact: ultraWide.deviceId } });
          }
          stopMediaTracks(stream);
          stream = replacement;
          selectedUltraWide = true;
        }
      } catch (_error) {
        // Keep the compatible rear stream when Safari does not expose lens labels.
      }
    }
    selectedUltraWide = (await applyUltraWideZoom(stream)) || selectedUltraWide;
    recordPhoneLens(stream, selectedUltraWide);
    return stream;
  }

  async function requestCameraWakeLock() {
    if (!state.camera.phoneArmed || document.hidden || !navigator.wakeLock?.request || state.camera.wakeLock) return;
    try {
      state.camera.wakeLock = await navigator.wakeLock.request("screen");
      state.camera.wakeLock.addEventListener(
        "release",
        () => {
          state.camera.wakeLock = null;
        },
        { once: true }
      );
    } catch (_error) {
      // Light detection still works while the browser remains awake. Some
      // iOS versions do not expose the Screen Wake Lock API.
    }
  }

  async function releaseCameraWakeLock() {
    const wakeLock = state.camera.wakeLock;
    state.camera.wakeLock = null;
    if (!wakeLock) return;
    try {
      await wakeLock.release();
    } catch (_error) {
      // The browser can release it automatically when the page is hidden.
    }
  }

  async function ensureLightMonitorStream() {
    if (
      !state.camera.phoneArmed ||
      state.camera.phonePaused ||
      document.hidden ||
      cameraIsActive() ||
      state.camera.recorder ||
      state.camera.captureStarting ||
      state.camera.lightMonitorStarting
    ) return;
    const existingTrack = state.camera.stream?.getVideoTracks().find((track) => track.readyState === "live");
    if (existingTrack) {
      const video = dom["phone-camera-preview"];
      if (video.srcObject !== state.camera.stream) video.srcObject = state.camera.stream;
      await video.play().catch(() => undefined);
      state.camera.phase = "monitoring";
      return;
    }
    state.camera.lightMonitorStarting = true;
    try {
      const stream = await getPhoneCameraStream({ lowPower: true });
      if (!state.camera.phoneArmed || state.camera.phonePaused || document.hidden || cameraIsActive()) {
        stopMediaTracks(stream);
        return;
      }
      state.camera.stream = stream;
      const video = dom["phone-camera-preview"];
      video.srcObject = stream;
      await video.play().catch(() => undefined);
      state.camera.phase = "monitoring";
      state.camera.lightState = state.camera.lightCalibrated ? "dark" : "calibrating";
      state.camera.error = null;
    } finally {
      state.camera.lightMonitorStarting = false;
    }
  }

  function measurePhoneBrightness() {
    const video = dom["phone-camera-preview"];
    if (!video.srcObject || video.readyState < 2 || !video.videoWidth || !video.videoHeight) return null;
    const canvas = document.createElement("canvas");
    canvas.width = LIGHT_TRIGGER.sampleWidth;
    canvas.height = Math.max(1, Math.round(canvas.width * (video.videoHeight / video.videoWidth)));
    const context = canvas.getContext("2d", { alpha: false, willReadFrequently: true });
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
    let luminance = 0;
    for (let offset = 0; offset < pixels.length; offset += 4) {
      luminance += 0.2126 * pixels[offset] + 0.7152 * pixels[offset + 1] + 0.0722 * pixels[offset + 2];
    }
    return luminance / (pixels.length / 4) / 255;
  }

  async function openAutomaticLightSession() {
    if (
      state.camera.lightTransitionPending ||
      cameraIsActive() ||
      Date.now() - state.camera.lastLightTransitionAt < LIGHT_TRIGGER.transitionCooldownMs
    ) return;
    state.camera.lightTransitionPending = true;
    state.camera.lightState = "opening";
    renderCamera();
    try {
      const result = await request(API.simulateDoorOpen, { method: "POST", body: "{}" });
      state.cameraHub = result;
      const sessionId = String(firstDefined(result?.session_id, ""));
      if (!asBoolean(result?.active, false) || !sessionId) throw new Error("The hub did not start a camera session.");
      state.camera.autoDoorSessionId = sessionId;
      state.camera.autoScanSessionId = null;
      state.camera.overlayDetections = [];
      state.camera.lastLightTransitionAt = Date.now();
      state.camera.lightState = "bright";
      syncLiveViewToHub({ scroll: false });
      await syncPhoneCaptureToHub();
      showToast("Fridge light detected. Collecting bright frames for recognition.");
    } catch (error) {
      state.camera.lightState = "error";
      state.camera.error = error.message || "The fridge-light session could not start.";
      showToast(state.camera.error, "error");
    } finally {
      state.camera.lightTransitionPending = false;
      renderCamera();
    }
  }

  async function closeAutomaticLightSession() {
    const sessionId = String(firstDefined(cameraHubSource().session_id, ""));
    if (
      state.camera.lightTransitionPending ||
      !cameraIsActive() ||
      !sessionId ||
      state.camera.autoDoorSessionId !== sessionId
    ) return;
    state.camera.lightTransitionPending = true;
    state.camera.lightState = "closing";
    renderCamera();
    try {
      const result = await request(API.simulateDoorClose, { method: "POST", body: "{}" });
      state.cameraHub = result;
      state.camera.lastLightTransitionAt = Date.now();
      state.camera.autoDoorSessionId = null;
      state.camera.lightState = "dark";
      syncLiveViewToHub({ scroll: false });
      await syncPhoneCaptureToHub();
      showToast("Fridge closed. Running the final inventory check on the latest retained bright frames.");
      window.setTimeout(() => refreshAll({ silent: true }), 1200);
    } catch (error) {
      state.camera.lightState = "error";
      state.camera.error = error.message || "The fridge-light session could not close.";
      showToast(state.camera.error, "error");
    } finally {
      state.camera.lightTransitionPending = false;
      renderCamera();
    }
  }

  function observeLightLevel(level) {
    state.camera.lightLevel = level;
    const dark = level <= LIGHT_TRIGGER.closeThreshold;
    const bright = level >= LIGHT_TRIGGER.openThreshold;
    state.camera.darkSamples = dark ? state.camera.darkSamples + 1 : 0;
    state.camera.brightSamples = bright ? state.camera.brightSamples + 1 : 0;

    if (!state.camera.lightCalibrated) {
      state.camera.lightState = "calibrating";
      if (state.camera.darkSamples >= LIGHT_TRIGGER.calibrationSamples) {
        state.camera.lightCalibrated = true;
        state.camera.lightState = "dark";
        state.camera.brightSamples = 0;
        showToast("Dark fridge calibrated. The phone will start capture when the light turns on.");
      }
      return;
    }
    const activeSession = cameraIsActive();
    if (!activeSession && state.camera.brightSamples >= LIGHT_TRIGGER.transitionSamples) {
      state.camera.brightSamples = 0;
      void openAutomaticLightSession();
    } else if (
      activeSession &&
      state.camera.autoDoorSessionId === String(firstDefined(cameraHubSource().session_id, "")) &&
      state.camera.darkSamples >= LIGHT_TRIGGER.transitionSamples
    ) {
      state.camera.darkSamples = 0;
      void closeAutomaticLightSession();
    } else if (activeSession && bright) {
      state.camera.lightState = "bright";
    } else if (!activeSession && dark) {
      state.camera.lightState = "dark";
    }
  }

  async function runLightMonitorSample() {
    if (!state.camera.phoneArmed || state.camera.phonePaused || document.hidden) return;
    try {
      if (!cameraIsActive()) await ensureLightMonitorStream();
      const level = measurePhoneBrightness();
      if (level !== null) observeLightLevel(level);
      renderCamera();
    } catch (error) {
      await failPhoneNode(error);
    }
  }

  function scheduleLightMonitor(delay = 0) {
    window.clearTimeout(state.camera.lightMonitorTimer);
    if (!state.camera.phoneArmed || state.camera.phonePaused || document.hidden) return;
    state.camera.lightMonitorTimer = window.setTimeout(async () => {
      await runLightMonitorSample();
      scheduleLightMonitor(LIGHT_TRIGGER.sampleIntervalMs);
    }, delay);
  }

  function maybeStartAutomaticRecognition() {
    const hub = cameraHubSource();
    const sessionId = String(firstDefined(hub.session_id, ""));
    const recognition = hub.recognition && typeof hub.recognition === "object" ? hub.recognition : {};
    const candidates = asNumber(recognition.candidate_frames) ?? 0;
    const target = asNumber(recognition.target_frames) ?? 3;
    if (
      !sessionId ||
      sessionId !== state.camera.autoDoorSessionId ||
      state.camera.autoScanSessionId === sessionId ||
      state.camera.scanRunning ||
      candidates < target
    ) return;
    state.camera.autoScanSessionId = sessionId;
    void recognizeLiveFrame();
  }

  function chooseRecorderMime() {
    if (typeof MediaRecorder.isTypeSupported !== "function") return "";
    return ["video/webm;codecs=vp8", "video/webm", "video/mp4"].find((type) => MediaRecorder.isTypeSupported(type)) || "";
  }

  async function uploadVideoChunk(blob, sessionId, sequence, mimeType) {
    const path = `${API.cameraChunkUpload}?session_id=${encodeURIComponent(sessionId)}&sequence=${sequence}`;
    let lastError = null;
    for (let attempt = 0; attempt < 2; attempt += 1) {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 2500);
      try {
        const response = await authorizedFetch(path, {
          method: "POST",
          headers: cameraHeaders(mimeType || "application/octet-stream"),
          body: blob,
          signal: controller.signal,
        });
        if (response.ok || response.status === 409) return;
        const message = await responseMessage(response, `Video upload failed (${response.status}).`);
        if (response.status < 500 || attempt === 1) throw new Error(message);
        lastError = new Error(message);
      } catch (error) {
        lastError = error;
        if (attempt === 1) throw error;
      } finally {
        window.clearTimeout(timeout);
      }
    }
    if (lastError) throw lastError;
  }

  function enqueueVideoChunk(blob, sessionId, sequence, mimeType, generation) {
    const queued = state.camera.uploadQueue
      .catch(() => undefined)
      .then(() => uploadVideoChunk(blob, sessionId, sequence, mimeType));
    state.camera.uploadQueue = queued.catch((error) => {
      if (state.camera.phoneArmed && state.camera.generation === generation && cameraIsActive() && !document.hidden) void failPhoneNode(error);
    });
  }

  function canvasBlob(canvas, type, quality) {
    return new Promise((resolve) => canvas.toBlob(resolve, type, quality));
  }

  async function uploadPhonePreview(sessionId, generation) {
    if (state.camera.previewUploading || state.camera.generation !== generation || !cameraIsActive()) return;
    const video = dom["phone-camera-preview"];
    if (!video.srcObject || video.readyState < 2 || !video.videoWidth || !video.videoHeight) return;
    state.camera.previewUploading = true;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 5000);
    try {
      const canvas = document.createElement("canvas");
      canvas.width = Math.min(1280, video.videoWidth);
      canvas.height = Math.max(1, Math.round(canvas.width * (video.videoHeight / video.videoWidth)));
      canvas.getContext("2d", { alpha: false }).drawImage(video, 0, 0, canvas.width, canvas.height);
      const blob = await canvasBlob(canvas, "image/jpeg", 0.78);
      if (!blob || state.camera.generation !== generation || !cameraIsActive()) return;
      const path = `${API.cameraPreviewUpload}?session_id=${encodeURIComponent(sessionId)}`;
      const response = await authorizedFetch(path, {
        method: "POST",
        headers: cameraHeaders("image/jpeg"),
        body: blob,
        signal: controller.signal,
      });
      if (response.status === 409) {
        void pollCameraState();
        return;
      }
      if (!response.ok) throw new Error(await responseMessage(response, `Preview upload failed (${response.status}).`));
    } finally {
      window.clearTimeout(timeout);
      state.camera.previewUploading = false;
    }
  }

  function schedulePhonePreview(sessionId, generation, delay = 350) {
    window.clearTimeout(state.camera.previewTimer);
    if (!state.camera.phoneArmed || state.camera.phonePaused || document.hidden || state.camera.generation !== generation) return;
    state.camera.previewTimer = window.setTimeout(async () => {
      try {
        await uploadPhonePreview(sessionId, generation);
      } catch (error) {
        if (state.camera.phoneArmed && state.camera.generation === generation && cameraIsActive() && !document.hidden) await failPhoneNode(error);
        return;
      }
      schedulePhonePreview(sessionId, generation, 700);
    }, delay);
  }

  async function performStopPhoneCapture({ drain = true } = {}) {
    window.clearTimeout(state.camera.previewTimer);
    state.camera.previewTimer = null;
    const recorder = state.camera.recorder;
    state.camera.recorder = null;
    let stopped = Promise.resolve();
    if (recorder && recorder.state !== "inactive") {
      stopped = new Promise((resolve) => recorder.addEventListener("stop", resolve, { once: true }));
      try {
        recorder.requestData();
      } catch (_error) {
        // Some browsers flush automatically when stop() is called.
      }
      try {
        recorder.stop();
      } catch (_error) {
        // Tracks are stopped below even if the recorder already ended.
      }
    }
    stopMediaTracks();
    state.camera.stream = null;
    dom["phone-camera-preview"].pause();
    dom["phone-camera-preview"].srcObject = null;
    await Promise.race([stopped, new Promise((resolve) => window.setTimeout(resolve, 450))]);
    if (drain) await Promise.race([state.camera.uploadQueue, new Promise((resolve) => window.setTimeout(resolve, 3500))]);
    state.camera.sessionId = null;
    state.camera.recorderMime = null;
    state.camera.generation += 1;
    state.camera.phase = state.camera.phonePaused ? "paused" : state.camera.phoneArmed ? "armed" : "viewer";
    renderCamera();
  }

  async function stopPhoneCapture(options = {}) {
    if (state.camera.stopPromise) return state.camera.stopPromise;
    const operation = performStopPhoneCapture(options);
    state.camera.stopPromise = operation;
    try {
      return await operation;
    } finally {
      if (state.camera.stopPromise === operation) state.camera.stopPromise = null;
    }
  }

  async function startPhoneCapture(sessionId) {
    if (!state.camera.phoneArmed || state.camera.phonePaused || document.hidden || !sessionId || state.camera.captureStarting) return;
    if (state.camera.sessionId === sessionId && state.camera.recorder?.state === "recording") return;
    if (state.camera.sessionId && state.camera.sessionId !== sessionId) await stopPhoneCapture({ drain: true });
    if (
      state.camera.captureStarting ||
      !state.camera.phoneArmed ||
      state.camera.phonePaused ||
      document.hidden ||
      !cameraIsActive() ||
      String(firstDefined(cameraHubSource().session_id, "")) !== String(sessionId)
    ) return;
    state.camera.captureStarting = true;
    const generation = state.camera.generation + 1;
    state.camera.generation = generation;
    try {
      let stream = state.camera.stream;
      if (stream && !state.camera.recorder) {
        stopMediaTracks(stream);
        state.camera.stream = null;
        dom["phone-camera-preview"].srcObject = null;
        stream = null;
      }
      if (!stream || !stream.getVideoTracks().some((track) => track.readyState === "live")) stream = await getPhoneCameraStream();
      if (
        !state.camera.phoneArmed ||
        state.camera.phonePaused ||
        document.hidden ||
        state.camera.generation !== generation ||
        !cameraIsActive() ||
        String(firstDefined(cameraHubSource().session_id, "")) !== String(sessionId)
      ) {
        stopMediaTracks(stream);
        return;
      }
      state.camera.stream = stream;
      state.camera.sessionId = String(sessionId);
      state.camera.sequence = 0;
      const video = dom["phone-camera-preview"];
      video.srcObject = stream;
      await video.play().catch(() => undefined);

      const mimeType = chooseRecorderMime();
      const recorder = new MediaRecorder(stream, {
        ...(mimeType ? { mimeType } : {}),
        videoBitsPerSecond: 1_500_000,
      });
      state.camera.recorder = recorder;
      state.camera.recorderMime = mimeType || recorder.mimeType || "application/octet-stream";
      recorder.addEventListener("dataavailable", (event) => {
        if (!event.data?.size || state.camera.generation !== generation) return;
        const sequence = state.camera.sequence;
        state.camera.sequence += 1;
        enqueueVideoChunk(event.data, String(sessionId), sequence, event.data.type || state.camera.recorderMime, generation);
      });
      recorder.addEventListener("error", (event) => void failPhoneNode(event.error || new Error("Video recording stopped unexpectedly.")));
      recorder.start(1000);
      state.camera.phase = "recording";
      state.camera.error = null;
      schedulePhonePreview(String(sessionId), generation);
      renderCamera();
    } catch (error) {
      await failPhoneNode(error);
    } finally {
      state.camera.captureStarting = false;
    }
  }

  async function failPhoneNode(error) {
    const message = mapCameraError(error);
    state.camera.phoneArmed = false;
    state.camera.phonePaused = false;
    state.camera.setupOpen = true;
    state.camera.error = message;
    state.camera.phase = "error";
    window.clearTimeout(state.camera.heartbeatTimer);
    state.camera.heartbeatTimer = null;
    window.clearTimeout(state.camera.lightMonitorTimer);
    state.camera.lightMonitorTimer = null;
    state.camera.lightState = "error";
    void releaseCameraWakeLock();
    await stopPhoneCapture({ drain: false });
    state.camera.phase = "error";
    renderCamera();
  }

  async function syncPhoneCaptureToHub() {
    const hub = cameraHubSource();
    const sessionId = firstDefined(hub.session_id, null);
    if (!state.camera.phoneArmed || state.camera.phonePaused || document.hidden) {
      if (state.camera.stream || state.camera.recorder) await stopPhoneCapture({ drain: false });
      return;
    }
    if (asBoolean(hub.active, false) && sessionId) {
      await startPhoneCapture(String(sessionId));
    } else if (state.camera.recorder || state.camera.sessionId) {
      await stopPhoneCapture({ drain: true });
      await ensureLightMonitorStream();
    } else {
      await ensureLightMonitorStream();
    }
  }

  async function phoneHeartbeat() {
    window.clearTimeout(state.camera.heartbeatTimer);
    state.camera.heartbeatTimer = null;
    if (!state.camera.phoneArmed || state.camera.phonePaused || document.hidden) return;
    try {
      const hub = await request(API.cameraHeartbeat, {
        method: "POST",
        headers: cameraHeaders(),
        body: "{}",
      });
      state.cameraHub = hub;
      renderStatus();
      renderCamera();
      await syncPhoneCaptureToHub();
      maybeStartAutomaticRecognition();
    } catch (error) {
      await failPhoneNode(error);
      return;
    }
    if (state.camera.phoneArmed && !state.camera.phonePaused && !document.hidden) {
      state.camera.heartbeatTimer = window.setTimeout(phoneHeartbeat, 2000);
    }
  }

  function startPhoneHeartbeat() {
    window.clearTimeout(state.camera.heartbeatTimer);
    state.camera.heartbeatTimer = window.setTimeout(phoneHeartbeat, 0);
  }

  async function pollCameraState() {
    if (document.hidden) return;
    try {
      state.cameraHub = await request(API.cameraState);
      syncLiveViewToHub();
      renderStatus();
      renderCamera();
      await syncPhoneCaptureToHub();
      maybeStartAutomaticRecognition();
    } catch (_error) {
      if (!state.cameraHub) {
        dom["live-view-state"].textContent = "Unavailable";
        dom["live-preview-status"].textContent = "The camera controller is not responding.";
      }
    }
  }

  function scheduleCameraPoll(delay = 0) {
    window.clearTimeout(state.camera.cameraPollTimer);
    if (document.hidden) return;
    state.camera.cameraPollTimer = window.setTimeout(async () => {
      await pollCameraState();
      scheduleCameraPoll(cameraIsActive() ? 1000 : 3000);
    }, delay);
  }

  async function recognizeLiveFrame() {
    if (state.camera.scanRunning) return;
    state.camera.scanRunning = true;
    state.camera.scanFeedback = {
      tone: "neutral",
      title: "Comparing recent camera frames…",
      copy: "Recognition can take up to two minutes. This card will show the result when it finishes.",
      changes: [],
      running: true,
    };
    renderCamera();
    try {
      const result = await request(API.liveScan, { method: "POST", timeoutMs: 120000 });
      const count = asNumber(result?.detection_count) ?? 0;
      const frameCount = asNumber(result?.frames_analyzed) ?? 1;
      const sources = Array.isArray(result?.camera_sources)
        ? result.camera_sources.map((source) => String(source).toUpperCase()).join(" + ")
        : "camera";
      const changes = Array.isArray(result?.changes) ? result.changes : [];
      state.camera.overlayDetections = localizedDetections(result?.detections);
      const visionBackend = String(result?.vision_backend || unwrapObject(state.status, "status").vision_backend || "unknown");
      state.camera.scanFeedback = {
        tone: visionBackend === "mock" ? "warning" : "good",
        title: visionBackend === "mock" ? "Demo result received — not real image recognition" : "Inventory recognition complete",
        copy:
          visionBackend === "mock"
            ? `${frameCount} ${sources} ${frameCount === 1 ? "frame was" : "frames were"} received, but the server is still using predetermined mock detections.`
            : changes.length
              ? `Recognized ${count} visible ${count === 1 ? "item" : "items"} and updated ${changes.length} inventory ${changes.length === 1 ? "entry" : "entries"}.`
              : `Recognized ${count} visible ${count === 1 ? "item" : "items"}; no quantity changes were confirmed.`,
        changes,
        running: false,
      };
      try {
        state.inventory = await request(API.inventory);
        renderInventory();
      } catch (_error) {
        // The persistent result still reports the completed scan if refresh fails.
      }
      showToast(
        visionBackend === "mock"
          ? "Frames arrived, but real vision is not enabled yet. Showing demo detections."
          : `Recognized ${count} visible ${count === 1 ? "item" : "items"} from ${frameCount} ${sources} ${frameCount === 1 ? "frame" : "frames"}.`,
        visionBackend === "mock" ? "warning" : "good"
      );
      renderDetectionOverlay();
      await refreshAll({ silent: true });
    } catch (error) {
      state.camera.scanFeedback = {
        tone: "danger",
        title: "Recognition failed",
        copy: error.message || "The latest camera frames could not be recognized.",
        changes: [],
        running: false,
      };
      showToast(error.message || "The latest camera frame could not be recognized.", "error");
    } finally {
      state.camera.scanRunning = false;
      renderCamera();
    }
  }

  function openPhoneSetup() {
    if (state.camera.phoneArmed && state.camera.phonePaused) {
      state.camera.phonePaused = false;
      state.camera.phase = "armed";
      state.camera.error = null;
      renderCamera();
      startPhoneHeartbeat();
      scheduleLightMonitor(0);
      void requestCameraWakeLock();
      void pollCameraState();
      return;
    }
    state.camera.setupOpen = true;
    state.camera.error = cameraCapabilityError();
    renderCamera();
  }

  function cancelPhoneSetup() {
    state.camera.setupOpen = false;
    state.camera.error = null;
    state.camera.phase = "viewer";
    stopMediaTracks();
    state.camera.stream = null;
    dom["phone-camera-preview"].srcObject = null;
    renderCamera();
  }

  async function enablePhoneNode() {
    const capabilityError = cameraCapabilityError();
    if (capabilityError) {
      state.camera.error = capabilityError;
      renderCamera();
      return;
    }
    state.camera.phase = "requesting";
    state.camera.error = null;
    renderCamera();
    try {
      const hub = await request(API.cameraHeartbeat, {
        method: "POST",
        headers: cameraHeaders(),
        body: "{}",
      });
      state.cameraHub = hub;
      state.camera.stream = await getPhoneCameraStream({ lowPower: true });
      if (document.hidden) {
        stopMediaTracks();
        state.camera.stream = null;
        const hiddenError = new Error("Camera setup paused because this page is no longer visible.");
        hiddenError.name = "AbortError";
        throw hiddenError;
      }
      state.camera.phoneArmed = true;
      state.camera.phonePaused = false;
      state.camera.setupOpen = false;
      state.camera.phase = "armed";
      renderStatus();
      renderCamera();
      startPhoneHeartbeat();
      await syncPhoneCaptureToHub();
      scheduleLightMonitor(0);
      void requestCameraWakeLock();
      showToast("Phone light watch armed. Close the fridge for a short dark calibration.");
    } catch (error) {
      stopMediaTracks();
      state.camera.stream = null;
      state.camera.phoneArmed = false;
      state.camera.setupOpen = true;
      state.camera.phase = "error";
      state.camera.error = mapCameraError(error);
      renderCamera();
    }
  }

  async function stopPhoneNode() {
    state.camera.phoneArmed = false;
    state.camera.phonePaused = false;
    state.camera.setupOpen = false;
    state.camera.error = null;
    window.clearTimeout(state.camera.heartbeatTimer);
    state.camera.heartbeatTimer = null;
    window.clearTimeout(state.camera.lightMonitorTimer);
    state.camera.lightMonitorTimer = null;
    state.camera.lightState = "off";
    state.camera.lightCalibrated = false;
    state.camera.lightLevel = null;
    state.camera.darkSamples = 0;
    state.camera.brightSamples = 0;
    state.camera.autoDoorSessionId = null;
    state.camera.autoScanSessionId = null;
    state.camera.overlayDetections = [];
    await releaseCameraWakeLock();
    await stopPhoneCapture({ drain: true });
    state.camera.phase = "viewer";
    renderCamera();
    showToast("Phone camera node stopped. Light watch and all camera tracks are off.");
  }

  async function runDemoEvent(path, button, workingLabel, successMessage, { scrollToCamera = false } = {}) {
    const original = button.textContent;
    button.disabled = true;
    button.textContent = workingLabel;
    try {
      const result = await request(path, { method: "POST", body: "{}" });
      if (result && typeof result === "object" && ("active" in result || "session_id" in result)) state.cameraHub = result;
      syncLiveViewToHub({ scroll: scrollToCamera });
      await pollCameraState();
      showToast(successMessage);
      window.setTimeout(() => refreshAll({ silent: true }), 700);
    } catch (error) {
      showToast(error.message || "The demo event could not be sent.", "error");
    } finally {
      button.disabled = false;
      button.textContent = original;
    }
  }

  function renderTelemetry() {
    if (!renderAirAvailability()) return;
    const summary = telemetrySummary();
    const risk = summary.risk;
    const explicitTone = severityTone(summary.riskStatus);
    const riskState = normalizeToken(summary.riskStatus);
    const riskUnavailable = risk === null || riskState === "unknown";
    const tone = riskUnavailable ? "neutral" : explicitTone !== "neutral" ? explicitTone : risk >= 70 ? "danger" : risk >= 40 ? "warning" : "good";
    const label =
      riskUnavailable
        ? "Waiting"
        : riskState === "warmingup"
          ? "Warming up"
          : tone === "danger"
            ? "High risk"
            : tone === "warning"
              ? "Watch"
              : "At baseline";

    dom["risk-gauge"].style.setProperty("--risk", riskUnavailable ? 0 : Math.round(risk));
    dom["risk-gauge"].className = `risk-gauge ${riskUnavailable ? "is-unknown" : tone === "danger" ? "is-danger" : tone === "warning" ? "is-warning" : "is-good"}`;
    dom["risk-gauge"].setAttribute("aria-label", riskUnavailable ? "Air anomaly risk is unavailable" : `Air anomaly risk score ${Math.round(risk)} out of 100, ${label}`);
    dom["risk-value"].textContent = riskUnavailable ? "—" : String(Math.round(risk));
    dom["air-label"].textContent = label;
    dom["air-label"].className = `pill pill-${tone}`;
    dom["risk-message"].textContent = summary.explanation
      ? String(summary.explanation)
      : riskUnavailable
        ? "Optional air telemetry will appear when a compatible legacy accessory reports data."
        : tone === "danger"
          ? summary.riskPersistent
            ? "The unusual gas pattern has persisted. Check alerts and inspect food before eating."
            : "The gas pattern is unusual. Mr. Fridge is confirming that the change persists."
          : tone === "warning"
            ? "Air signals are elevated. Mr. Fridge is watching for a sustained change."
            : "The six-sensor pattern is close to the learned fridge baseline.";
    dom["temperature-value"].textContent = formatTemperature(summary.temperature);
    dom["humidity-value"].textContent = formatHumidity(summary.humidity);
    dom["sample-age"].textContent = summary.timestamp ? relativeTime(summary.timestamp) : "—";

    dom["sensor-grid"].innerHTML = summary.sensors
      .map((sensor) => {
        const value = sensor.value === null ? "—" : sensor.value.toLocaleString(undefined, { maximumFractionDigits: 1 });
        const level = sensor.level === null ? 0 : sensor.level;
        return `
          <article class="sensor-card is-${escapeHtml(sensor.tone)}" aria-label="${escapeHtml(sensor.label)} ${escapeHtml(sensor.state)}">
            <div class="sensor-top">
              <span class="sensor-name">${escapeHtml(sensor.label)}</span>
              <span class="sensor-state">${escapeHtml(sensor.state)}</span>
            </div>
            <strong class="sensor-value">${escapeHtml(value)}</strong>
            <span class="sensor-unit">${escapeHtml(sensor.unit)}</span>
            <div class="sensor-bar" aria-hidden="true"><span style="--level: ${Math.round(level)}%"></span></div>
            <p class="sensor-purpose" title="${escapeHtml(sensor.purpose)}">${escapeHtml(sensor.purpose)}</p>
          </article>`;
      })
      .join("");
  }

  function normalizedInventory() {
    return asArray(state.inventory, ["items", "inventory", "detections"]).map((item, index) => {
      const source = item && typeof item === "object" ? item : { name: String(item) };
      const name = String(firstDefined(source.name, source.label, source.item_name, source.class_name, "Unknown item"));
      const count = firstDefined(source.quantity, source.count, source.qty);
      const unit = firstDefined(source.unit, source.quantity_unit, "");
      const confidenceValue = asNumber(firstDefined(source.confidence, source.score, source.detection_confidence));
      const confidence = confidenceValue === null ? null : confidenceValue <= 1 ? confidenceValue * 100 : confidenceValue;
      const statusText = firstDefined(source.status, source.condition);
      let inventoryState = null;
      if (statusText) {
        const inventoryStatus = normalizeToken(statusText);
        const knownStates = {
          present: { text: "In stock", tone: "good" },
          low: { text: "Running low", tone: "warning" },
          missing: { text: "Missing", tone: "danger" },
          check: { text: "Check item", tone: "warning" },
        };
        inventoryState = knownStates[inventoryStatus] || { text: "Detected", tone: "good" };
      }
      if (!inventoryState) inventoryState = { text: "Detected", tone: "good" };
      const rawAge = source.age && typeof source.age === "object" ? source.age : {};
      const condition = rawAge.visible_condition && typeof rawAge.visible_condition === "object" ? rawAge.visible_condition : {};
      const typicalWindow = rawAge.typical_refrigerated_window_days && typeof rawAge.typical_refrigerated_window_days === "object"
        ? rawAge.typical_refrigerated_window_days
        : null;
      return {
        id: firstDefined(source.id, source.item_id, index),
        name,
        count,
        unit,
        location: firstDefined(source.location, source.zone, source.shelf, source.category, "Uncategorized"),
        confidence,
        lastSeen: firstDefined(source.last_seen_at, source.last_seen, source.detected_at, source.updated_at, source.timestamp),
        inventoryState,
        age: {
          message: firstDefined(rawAge.message, "Observed time in this fridge is not available yet."),
          confidence: firstDefined(rawAge.confidence, "low"),
          actualAgeKnown: asBoolean(rawAge.actual_age_known, false),
          freshnessKnown: asBoolean(rawAge.freshness_known, false),
          basis: firstDefined(rawAge.age_basis, "unknown"),
          daysRemaining: asNumber(rawAge.estimated_days_remaining),
          spoilageRisk: firstDefined(rawAge.spoilage_risk, "unknown"),
          visibleCondition: condition,
          temperatureState: firstDefined(rawAge.temperature_state, "unknown"),
          assumptionMaxC: asNumber(rawAge.temperature_assumption_max_c),
          typicalMin: typicalWindow ? asNumber(typicalWindow.min) : null,
          typicalMax: typicalWindow ? asNumber(typicalWindow.max) : null,
        },
      };
    });
  }

  function typicalWindowLabel(age) {
    if (age.typicalMin === null && age.typicalMax === null) return "No typical refrigerated window is available for this item.";
    if (age.typicalMin === null) return `Typical refrigerated window: up to ${age.typicalMax} days.`;
    if (age.typicalMax === null) return `Typical refrigerated window: from ${age.typicalMin} days.`;
    if (age.typicalMin === age.typicalMax) return `Typical refrigerated window: ${age.typicalMin} days.`;
    return `Typical refrigerated window: ${age.typicalMin}\u2013${age.typicalMax} days.`;
  }

  function avatarStyle(index) {
    const palettes = [
      ["#e4f2e9", "#18583d"],
      ["#fff0dc", "#895318"],
      ["#e9f0f5", "#355e73"],
      ["#f0e9f4", "#694a75"],
      ["#f3efda", "#6f6326"],
    ];
    return palettes[index % palettes.length];
  }

  function renderInventory() {
    const query = dom["inventory-search"].value.trim().toLowerCase();
    const allItems = normalizedInventory();
    const items = query ? allItems.filter((item) => item.name.toLowerCase().includes(query) || String(item.location).toLowerCase().includes(query)) : allItems;
    dom["inventory-count"].textContent = `${allItems.length} ${allItems.length === 1 ? "item" : "items"}`;

    if (!items.length) {
      const message = query ? `No items match “${escapeHtml(query)}”.` : "Waiting for the first fridge scan.";
      dom["inventory-list"].innerHTML = `<div class="empty-state compact"><span class="empty-icon" aria-hidden="true"></span><p>${message}</p></div>`;
      return;
    }

    dom["inventory-list"].innerHTML = items
      .map((item, index) => {
        const [background, color] = avatarStyle(index);
        const initials = item.name
          .split(/\s+/)
          .slice(0, 2)
          .map((part) => part[0])
          .join("")
          .toUpperCase();
        const quantity = item.count === undefined || item.count === null ? "Quantity unknown" : `${item.count}${item.unit ? ` ${item.unit}` : ""}`;
        const confidence = item.confidence === null ? (item.lastSeen ? `Seen ${relativeTime(item.lastSeen)}` : "Camera detection") : `${Math.round(item.confidence)}% confidence`;
        const toneClass = item.inventoryState.tone === "danger" ? " is-danger" : item.inventoryState.tone === "warning" ? " is-warning" : "";
        const ageConfidence = !item.age.freshnessKnown
          ? "Freshness unknown"
          : normalizeToken(item.age.basis) === "legibleprinteddate"
            ? "Legible package date"
            : "First seen + FoodKeeper";
        const visibleFacts = Object.entries(item.age.visibleCondition)
          .filter(([key, value]) => key !== "notes" && value && value !== "unknown" && value !== "none")
          .map(([key, value]) => `${key.replaceAll("_", " ")}: ${value}`)
          .join(" · ");
        const temperatureNote = normalizeToken(item.age.temperatureState).includes("above")
          ? `Temperature is above the ${item.age.assumptionMaxC === null ? "guidance" : `${item.age.assumptionMaxC}\u00b0C guidance`} assumption.`
          : visibleFacts || "No concerning visible condition was reported; always inspect food before eating.";
        return `
          <article class="inventory-item">
            <div class="food-identity">
              <span class="food-avatar" style="--avatar-bg:${background};--avatar-color:${color}" aria-hidden="true">${escapeHtml(initials)}</span>
              <span><strong>${escapeHtml(item.name)}</strong><small>${escapeHtml(confidence)}</small></span>
            </div>
            <div class="item-meta location-meta"><span>Category / zone</span><strong>${escapeHtml(item.location)}</strong></div>
            <div class="item-meta quantity-meta"><span>Amount</span><strong>${escapeHtml(quantity)}</strong></div>
            <span class="inventory-state${toneClass}">${escapeHtml(item.inventoryState.text)}</span>
            <div class="item-age-note">
              <span class="age-confidence">${escapeHtml(ageConfidence)}</span>
              <p>${escapeHtml(item.age.message)}</p>
              <small>${escapeHtml(typicalWindowLabel(item.age))} ${escapeHtml(temperatureNote)}</small>
            </div>
          </article>`;
      })
      .join("");
  }

  function normalizedAlerts() {
    return asArray(state.alerts, ["alerts", "items", "events"])
      .map((item, index) => {
        const source = item && typeof item === "object" ? item : { message: String(item) };
        return {
          id: firstDefined(source.id, source.alert_id, index),
          title: String(firstDefined(source.title, source.name, source.type, "Fridge notice")),
          message: String(firstDefined(source.message, source.description, source.detail, "The fridge needs your attention.")),
          severity: firstDefined(source.severity, source.level, source.priority, "warning"),
          acknowledged: asBoolean(firstDefined(source.acknowledged, source.acked, source.resolved), false),
          timestamp: firstDefined(source.created_at, source.timestamp, source.detected_at, source.updated_at),
        };
      })
      .filter((alert) => !alert.acknowledged);
  }

  function renderAlerts() {
    const alerts = normalizedAlerts();
    dom["alert-count"].textContent = `${alerts.length} open`;
    if (!alerts.length) {
      dom["alert-list"].innerHTML = '<div class="empty-state compact"><span class="check-icon" aria-hidden="true"></span><p>No open alerts.</p></div>';
      return;
    }

    dom["alert-list"].innerHTML = alerts
      .map((alert) => {
        const tone = severityTone(alert.severity);
        const marker = tone === "danger" ? "!" : tone === "info" ? "i" : "↑";
        return `
          <article class="alert-item is-${escapeHtml(tone)}">
            <span class="alert-marker" aria-hidden="true">${marker}</span>
            <div class="alert-copy">
              <strong>${escapeHtml(alert.title)}</strong>
              <p>${escapeHtml(alert.message)}</p>
              <div class="alert-foot">
                <span class="alert-time">${escapeHtml(alert.timestamp ? relativeTime(alert.timestamp) : String(alert.severity))}</span>
                <button class="alert-ack" type="button" data-action="ack-alert" data-id="${escapeHtml(alert.id)}">Mark as seen</button>
              </div>
            </div>
          </article>`;
      })
      .join("");
  }

  function normalizedOrders() {
    return asArray(state.orders, ["orders", "items", "queue"]).map((item, index) => {
      const source = item && typeof item === "object" ? item : {};
      const rawItems = asArray(firstDefined(source.items, source.lines, source.products), ["items"]);
      const itemLabels = rawItems.map((entry) => {
        if (typeof entry === "string") return entry;
        const count = firstDefined(entry.quantity, entry.count, entry.qty);
        const label = firstDefined(entry.name, entry.label, entry.item_name, "Grocery item");
        return count ? `${count}× ${label}` : String(label);
      });
      return {
        id: firstDefined(source.id, source.order_id, index),
        vendor: String(firstDefined(source.vendor, source.store, source.provider, "Grocery basket")),
        items: itemLabels,
        itemCount: firstDefined(source.item_count, itemLabels.length),
        total: firstDefined(source.total, source.total_amount, source.estimated_total, source.amount),
        currency: String(firstDefined(source.currency, "USD")),
        status: String(firstDefined(source.status, source.state, "pending_approval")),
        reason: String(firstDefined(source.reason, source.rationale, source.summary, source.note, "Suggested from your inventory and food profile.")),
        policyFlags: asArray(firstDefined(source.policy_flags, source.policyFlags, source.policy_violations), ["flags", "items"]),
        approvalReasons: asArray(firstDefined(source.approval_reasons, source.approvalReasons), ["reasons", "items"]),
      };
    });
  }

  function policyFlagLabel(flag) {
    const raw = typeof flag === "string" ? flag.trim() : String(firstDefined(flag && flag.message, flag && flag.reason, flag && flag.code, "Policy check failed")).trim();
    const token = normalizeToken(raw);
    const known = {
      categorynotallowed: "An item belongs to a category that is not allowed.",
      itempriceabovelimit: "An item costs more than the configured item-price limit.",
      itempricelimit: "An item costs more than the configured item-price limit.",
      ordertotalabovelimit: "The basket total exceeds the configured order limit.",
      orderlimit: "The basket total exceeds the configured order limit.",
      duplicateorder: "A matching grocery order already exists.",
      merchantunavailable: "The selected grocery provider is unavailable.",
    };
    if (known[token]) return known[token];
    if (!raw) return "A purchase policy check failed.";
    const readable = /[_-]/.test(raw) && !/\s/.test(raw) ? raw.replaceAll("_", " ").replaceAll("-", " ") : raw;
    const sentence = readable.charAt(0).toUpperCase() + readable.slice(1);
    return /[.!?]$/.test(sentence) ? sentence : `${sentence}.`;
  }

  function orderStatus(status) {
    const token = normalizeToken(status);
    if (["pending", "pendingapproval", "suggested", "awaitingapproval", "draft"].includes(token)) return { label: "Needs approval", tone: "warning", actionable: true };
    if (["approved", "placed", "ordered", "processing", "confirmed", "submitted"].includes(token)) return { label: token === "approved" ? "Approved" : "In progress", tone: "good", actionable: false };
    if (["cancelled", "canceled", "failed", "rejected", "blocked"].includes(token)) return { label: token === "failed" ? "Failed" : token === "blocked" ? "Blocked" : "Cancelled", tone: "danger", actionable: false };
    if (["delivered", "complete", "completed"].includes(token)) return { label: "Delivered", tone: "good", actionable: false };
    return { label: status.replaceAll("_", " "), tone: "neutral", actionable: false };
  }

  function profileSource() {
    return unwrapObject(state.profile, "profile");
  }

  function autonomousEnabled() {
    const profile = profileSource();
    const enabled = asBoolean(firstDefined(profile.auto_order_enabled, profile.autonomous_ordering, profile.autonomous_ordering_enabled, profile.allow_autonomous_orders), false);
    const confirmationRequired = asBoolean(profile.require_confirmation, false);
    return enabled && !confirmationRequired;
  }

  function renderOrderingMode() {
    const enabled = autonomousEnabled();
    const container = dom["ordering-mode"];
    container.classList.toggle("is-autonomous", enabled);
    setDot(container.querySelector(".status-dot"), enabled ? "good" : "neutral");
    container.querySelector("strong").textContent = enabled ? "Autonomous within limit" : "Approval required";
    container.querySelector("small").textContent = enabled ? "Routine baskets may be placed" : "Autonomous ordering is off";
  }

  function renderOrders() {
    renderOrderingMode();
    const orders = normalizedOrders();
    if (!orders.length) {
      dom["order-list"].innerHTML = '<div class="empty-state"><span class="bag-empty-icon" aria-hidden="true"></span><strong>Your grocery queue is clear</strong><p>Suggested restocks and placed orders will show up here.</p></div>';
      return;
    }

    dom["order-list"].innerHTML = orders
      .map((order) => {
        const status = orderStatus(order.status);
        const blocked = normalizeToken(order.status) === "blocked";
        const itemCount = asNumber(order.itemCount) ?? 0;
        const itemSummary = order.items.length
          ? order.items.slice(0, 4).join(" · ") + (order.items.length > 4 ? ` · +${order.items.length - 4} more` : "")
          : itemCount > 0
            ? `${itemCount} grocery ${itemCount === 1 ? "item" : "items"}`
            : blocked
              ? "No items passed the purchase-policy checks"
              : "No grocery items in this basket";
        return `
          <article class="order-card">
            <div class="order-top">
              <strong>${escapeHtml(order.vendor)}</strong>
              <span class="pill pill-${escapeHtml(status.tone)}">${escapeHtml(status.label)}</span>
            </div>
            <span class="order-id">ORDER ${escapeHtml(String(order.id).slice(0, 12))}</span>
            <p class="order-items">${escapeHtml(itemSummary)}</p>
            <p class="order-reason">${escapeHtml(order.reason)}</p>
            ${
              order.approvalReasons.length
                ? `<div class="order-review" role="note">
                    <strong>Needs your review</strong>
                    <ul>${order.approvalReasons.map((reason) => `<li>${escapeHtml(policyFlagLabel(reason))}</li>`).join("")}</ul>
                  </div>`
                : ""
            }
            ${
              order.policyFlags.length
                ? `<div class="order-policy${blocked ? " is-blocked" : ""}" role="note">
                    <strong>${blocked ? "Why it was blocked" : "Policy checks"}</strong>
                    <ul>${order.policyFlags.map((flag) => `<li>${escapeHtml(policyFlagLabel(flag))}</li>`).join("")}</ul>
                  </div>`
                : ""
            }
            <div class="order-total-row"><span>Estimated total</span><strong>${escapeHtml(money(order.total, order.currency))}</strong></div>
            ${
              status.actionable
                ? `<div class="order-actions">
                    <button class="button button-primary button-small" type="button" data-action="approve-order" data-id="${escapeHtml(order.id)}">Approve</button>
                    <button class="button button-danger button-small" type="button" data-action="cancel-order" data-id="${escapeHtml(order.id)}">Cancel</button>
                  </div>`
                : ""
            }
          </article>`;
      })
      .join("");
  }

  function listForInput(value) {
    if (Array.isArray(value)) return value.join(", ");
    return value === null || value === undefined ? "" : String(value);
  }

  function goalsForInput(goals) {
    if (!Array.isArray(goals)) return listForInput(goals);
    return goals
      .map((goal) => {
        if (typeof goal === "string") return goal;
        if (!goal || typeof goal !== "object") return "";
        const name = firstDefined(goal.name, goal.goal, "");
        const target = firstDefined(goal.target, "");
        return target ? `${name} | ${target}` : String(name);
      })
      .filter(Boolean)
      .join("\n");
  }

  function staplesForInput(staples) {
    if (!Array.isArray(staples)) return "";
    return staples
      .map((staple) => {
        if (typeof staple === "string") return staple;
        if (!staple || typeof staple !== "object") return "";
        return [staple.name, staple.target_quantity, staple.unit, staple.category].map((part) => firstDefined(part, "")).join(" | ");
      })
      .filter(Boolean)
      .join("\n");
  }

  function parseGoals(value) {
    return String(value ?? "")
      .split(/\n|;/)
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const [name, ...targetParts] = line.split("|");
        return { name: name.trim(), target: targetParts.join("|").trim() };
      })
      .filter((goal) => goal.name);
  }

  function parseStaples(value) {
    return String(value ?? "")
      .split(/\n|;/)
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const [name = "", quantity = "1", unit = "item", category = "other"] = line.split("|").map((part) => part.trim());
        return {
          name,
          target_quantity: clamp(Math.round(asNumber(quantity) ?? 1), 0, 24),
          unit: unit || "item",
          category: category || "other",
        };
      })
      .filter((staple) => staple.name);
  }

  function choiceGroupConfigs() {
    return [
      { containerId: "profile-goal-options", targetId: "food-goals", otherId: "profile-goals-other", options: GOAL_OPTIONS, separator: "\n", profile: true },
      { containerId: "profile-diet-options", targetId: "food-preferences", otherId: "profile-diets-other", options: DIET_OPTIONS, profile: true },
      { containerId: "profile-allergen-options", targetId: "allergens", otherId: "profile-allergens-other", options: ALLERGEN_OPTIONS, style: "food", profile: true },
      { containerId: "profile-category-options", targetId: "allowed-categories", options: CATEGORY_OPTIONS, profile: true },
      { containerId: "onboarding-diet-options", targetId: "onboarding-diets", otherId: "onboarding-diets-other", options: DIET_OPTIONS },
      { containerId: "onboarding-allergen-options", targetId: "onboarding-allergens", otherId: "onboarding-allergens-other", options: ALLERGEN_OPTIONS, style: "food" },
    ];
  }

  function renderChoiceGroup(config) {
    const container = dom[config.containerId];
    if (!container) return;
    const buttonClass = config.style === "food" ? "food-icon-choice" : "tap-choice";
    container.innerHTML = config.options
      .map(
        (option) => `<button class="${buttonClass}" type="button" data-choice-value="${escapeHtml(option.value)}" aria-pressed="false">
          <span class="choice-emoji" aria-hidden="true">${escapeHtml(option.icon)}</span><span>${escapeHtml(option.label)}</span>
        </button>`
      )
      .join("");
  }

  function selectedChoiceValues(config) {
    const selected = [...dom[config.containerId].querySelectorAll('[aria-pressed="true"]')].map((button) => button.dataset.choiceValue);
    const custom = config.otherId ? splitList(dom[config.otherId].value) : [];
    return [...new Set([...selected, ...custom].map((value) => String(value).trim()).filter(Boolean))];
  }

  function commitChoiceGroup(config, markDirty = true) {
    const values = selectedChoiceValues(config);
    dom[config.targetId].value = values.join(config.separator || ", ");
    if (config.profile && markDirty) state.profileDirty = true;
  }

  function syncChoiceGroup(config, values) {
    const normalizedValues = new Set(values.map(normalizeToken));
    const known = new Set(config.options.map((option) => normalizeToken(option.value)));
    dom[config.containerId].querySelectorAll("[data-choice-value]").forEach((button) => {
      const selected = normalizedValues.has(normalizeToken(button.dataset.choiceValue));
      button.setAttribute("aria-pressed", String(selected));
    });
    if (config.otherId) {
      dom[config.otherId].value = values.filter((value) => !known.has(normalizeToken(value))).join(", ");
    }
    commitChoiceGroup(config, false);
  }

  function setupChoiceGroups() {
    choiceGroupConfigs().forEach((config) => {
      renderChoiceGroup(config);
      dom[config.containerId].addEventListener("click", (event) => {
        const button = event.target.closest("button[data-choice-value]");
        if (!button) return;
        button.setAttribute("aria-pressed", String(button.getAttribute("aria-pressed") !== "true"));
        commitChoiceGroup(config);
      });
      if (config.otherId) dom[config.otherId].addEventListener("input", () => commitChoiceGroup(config));
    });
  }

  function stapleLabel(staple) {
    const preset = STAPLE_PRESETS.find((item) => normalizeToken(item.name) === normalizeToken(staple.name));
    return { label: preset?.label || staple.name, icon: preset?.icon || "🛒" };
  }

  function quantityLabel(staple) {
    const quantity = asNumber(staple.target_quantity) ?? 1;
    const unit = String(staple.unit || "item");
    const plural = quantity === 1 || unit.endsWith("s") ? unit : `${unit}s`;
    return `${quantity} ${plural}`;
  }

  function setStaples(targetId, prefix, items, markDirty = true) {
    const unique = [];
    const names = new Set();
    items.forEach((item) => {
      const normalized = normalizeToken(item.name);
      if (!normalized || names.has(normalized)) return;
      names.add(normalized);
      unique.push({
        name: String(item.name).trim(),
        target_quantity: clamp(Math.round(asNumber(item.target_quantity) ?? 1), 1, 24),
        unit: String(item.unit || "item").trim() || "item",
        category: String(item.category || "other").trim() || "other",
      });
    });
    dom[targetId].value = staplesForInput(unique);
    if (prefix === "profile" && markDirty) state.profileDirty = true;
    renderStapleEditor(targetId, prefix);
  }

  function renderStapleEditor(targetId, prefix) {
    const items = parseStaples(dom[targetId].value);
    const names = new Set(items.map((item) => normalizeToken(item.name)));
    dom[`${prefix}-staple-presets`].innerHTML = STAPLE_PRESETS.map(
      (preset, index) => `<button type="button" class="staple-preset" data-staple-action="preset" data-staple-index="${index}" aria-pressed="${names.has(normalizeToken(preset.name))}">
        <span aria-hidden="true">${escapeHtml(preset.icon)}</span><strong>${escapeHtml(preset.label)}</strong><small>${escapeHtml(quantityLabel(preset))}</small>
      </button>`
    ).join("");
    dom[`${prefix}-staple-editor`].innerHTML = items.length
      ? items
          .map((staple, index) => {
            const presentation = stapleLabel(staple);
            return `<article class="staple-row">
              <span class="staple-row-icon" aria-hidden="true">${escapeHtml(presentation.icon)}</span>
              <span class="staple-row-name"><strong>${escapeHtml(presentation.label)}</strong><small>${escapeHtml(staple.category)}</small></span>
              <span class="quantity-stepper" aria-label="Target quantity for ${escapeHtml(presentation.label)}">
                <button type="button" data-staple-action="decrease" data-staple-index="${index}" aria-label="Keep fewer ${escapeHtml(presentation.label)}">−</button>
                <strong>${escapeHtml(quantityLabel(staple))}</strong>
                <button type="button" data-staple-action="increase" data-staple-index="${index}" aria-label="Keep more ${escapeHtml(presentation.label)}">+</button>
              </span>
              <button class="staple-remove" type="button" data-staple-action="remove" data-staple-index="${index}" aria-label="Remove ${escapeHtml(presentation.label)}">×</button>
            </article>`;
          })
          .join("")
      : `<div class="staple-empty"><span aria-hidden="true">🛒</span><p>No staples selected yet. Tap a suggestion above to add it.</p></div>`;
  }

  function handleStapleAction(event, targetId, prefix) {
    const button = event.target.closest("button[data-staple-action]");
    if (!button) return;
    const items = parseStaples(dom[targetId].value);
    const index = Number(button.dataset.stapleIndex);
    const action = button.dataset.stapleAction;
    if (action === "preset") {
      const preset = STAPLE_PRESETS[index];
      const existing = items.findIndex((item) => normalizeToken(item.name) === normalizeToken(preset.name));
      if (existing >= 0) items.splice(existing, 1);
      else items.push({ ...preset });
    } else if (Number.isInteger(index) && items[index]) {
      if (action === "increase") items[index].target_quantity = clamp(items[index].target_quantity + 1, 1, 24);
      if (action === "decrease") items[index].target_quantity = clamp(items[index].target_quantity - 1, 1, 24);
      if (action === "remove") items.splice(index, 1);
    }
    setStaples(targetId, prefix, items);
  }

  function addCustomStaple(prefix, targetId) {
    const name = dom[`${prefix}-staple-name`].value.trim();
    if (!name) {
      dom[`${prefix}-staple-name`].focus();
      showToast("Add a name for this staple.", "warning");
      return;
    }
    const items = parseStaples(dom[targetId].value);
    if (items.some((item) => normalizeToken(item.name) === normalizeToken(name))) {
      showToast(`${name} is already in your staples.`, "warning");
      return;
    }
    items.push({
      name,
      target_quantity: clamp(Math.round(asNumber(dom[`${prefix}-staple-quantity`].value) ?? 1), 1, 24),
      unit: dom[`${prefix}-staple-unit`].value || "item",
      category: dom[`${prefix}-staple-category`].value || "other",
    });
    setStaples(targetId, prefix, items);
    dom[`${prefix}-staple-name`].value = "";
    dom[`${prefix}-staple-quantity`].value = "1";
    showToast(`${name} added to your staples.`);
  }

  function setupStapleEditors() {
    ["profile", "onboarding"].forEach((prefix) => {
      const targetId = prefix === "profile" ? "staples" : "onboarding-staples";
      dom[`${prefix}-staple-unit`].innerHTML = STAPLE_UNITS.map((unit) => `<option value="${escapeHtml(unit)}">${escapeHtml(unit)}</option>`).join("");
      dom[`${prefix}-staple-category`].innerHTML = CATEGORY_OPTIONS.map((category) => `<option value="${escapeHtml(category.value)}">${escapeHtml(category.label)}</option>`).join("");
      dom[`${prefix}-staple-presets`].addEventListener("click", (event) => handleStapleAction(event, targetId, prefix));
      dom[`${prefix}-staple-editor`].addEventListener("click", (event) => handleStapleAction(event, targetId, prefix));
      dom[`${prefix}-add-staple`].addEventListener("click", () => addCustomStaple(prefix, targetId));
      renderStapleEditor(targetId, prefix);
    });
  }

  function updateCurrencySymbols() {
    const currency = String(firstDefined(dom["profile-currency"].value, dom["onboarding-currency"].value, "USD")).toUpperCase();
    const symbol = CURRENCY_SYMBOLS[currency] || currency;
    document.querySelectorAll(".currency-symbol").forEach((element) => {
      element.textContent = symbol;
    });
  }

  function completeProfilePayload(updates = {}) {
    const previous = profileSource();
    const previousAllergens = asArray(previous.allergens, ["items"]);
    const previousStatus = firstDefined(previous.allergen_status, previousAllergens.length ? "provided" : "unknown");
    const pick = (key, fallback) => (Object.prototype.hasOwnProperty.call(updates, key) ? updates[key] : fallback);
    return {
      display_name: pick("display_name", firstDefined(previous.display_name, "Fridge owner")),
      diets: pick("diets", asArray(previous.diets, ["items"])),
      allergens: pick("allergens", previousAllergens),
      allergen_status: pick("allergen_status", firstDefined(previousStatus, "unknown")),
      dislikes: pick("dislikes", asArray(previous.dislikes, ["items"])),
      goals: pick("goals", asArray(previous.goals, ["items"])),
      staples: pick("staples", asArray(previous.staples, ["items"])),
      allowed_categories: pick("allowed_categories", asArray(previous.allowed_categories, ["items"])),
      currency: pick("currency", firstDefined(previous.currency, "USD")),
      max_order_total: pick("max_order_total", firstDefined(previous.max_order_total, 40)),
      max_item_price: pick("max_item_price", firstDefined(previous.max_item_price, 15)),
      monthly_grocery_budget: pick("monthly_grocery_budget", firstDefined(previous.monthly_grocery_budget, 600)),
      price_outlier_ratio: pick("price_outlier_ratio", firstDefined(previous.price_outlier_ratio, 1.25)),
      location_postal_code: pick("location_postal_code", firstDefined(previous.location_postal_code, "94103")),
      preferred_stores: pick("preferred_stores", asArray(previous.preferred_stores, ["items"])),
      substitution_policy: pick("substitution_policy", firstDefined(previous.substitution_policy, "ask_every_time")),
      onboarding_completed: asBoolean(pick("onboarding_completed", previous.onboarding_completed), false),
      auto_order_enabled: asBoolean(pick("auto_order_enabled", previous.auto_order_enabled), false),
      require_confirmation: asBoolean(pick("require_confirmation", previous.require_confirmation), true),
    };
  }

  function profileValidation(payload) {
    if (!String(payload.location_postal_code || "").trim()) return { field: dom["postal-code"], message: "Add a postal code for local grocery availability." };
    if (asNumber(payload.monthly_grocery_budget) === null || asNumber(payload.monthly_grocery_budget) <= 0) return { field: dom["monthly-budget"], message: "Set a monthly grocery budget." };
    if (payload.allergen_status === "provided" && !payload.allergens.length) return { field: dom["profile-allergens-other"], message: "Choose at least one allergy, or select no known food allergies." };
    if (payload.auto_order_enabled && payload.allergen_status === "unknown") return { field: dom["allergen-status"], message: "Answer the allergen question before enabling automatic orders." };
    return null;
  }

  function renderProfile() {
    if (!state.profileLoaded || state.profileDirty) return;
    const profile = profileSource();
    dom["profile-name"].value = firstDefined(profile.display_name, profile.name, profile.user_name, "");
    const currency = String(firstDefined(profile.currency, "USD")).toUpperCase();
    dom["profile-currency"].value = CURRENCY_SYMBOLS[currency] ? currency : "USD";
    const goals = asArray(firstDefined(profile.goals, profile.food_goals, profile.health_goals, []), ["items"]).map((goal) =>
      typeof goal === "string" ? goal : firstDefined(goal.name, goal.goal, "")
    ).filter(Boolean);
    const diets = asArray(firstDefined(profile.diets, profile.preferences, profile.dietary_preferences, []), ["items"]);
    const allergens = asArray(firstDefined(profile.allergens, profile.restrictions, []), ["items"]);
    syncChoiceGroup(choiceGroupConfigs().find((config) => config.containerId === "profile-goal-options"), goals);
    syncChoiceGroup(choiceGroupConfigs().find((config) => config.containerId === "profile-diet-options"), diets);
    syncChoiceGroup(choiceGroupConfigs().find((config) => config.containerId === "profile-allergen-options"), allergens);
    dom["allergen-status"].value = firstDefined(profile.allergen_status, splitList(dom["allergens"].value).length ? "provided" : "unknown");
    dom["dislikes"].value = listForInput(firstDefined(profile.dislikes, profile.avoid_items, []));
    dom["max-item-price"].value = firstDefined(profile.max_item_price, 15);
    dom["monthly-budget"].value = firstDefined(profile.monthly_grocery_budget, 600);
    dom["postal-code"].value = firstDefined(profile.location_postal_code, "94103");
    setStaples("staples", "profile", asArray(profile.staples, ["items"]), false);
    syncChoiceGroup(
      choiceGroupConfigs().find((config) => config.containerId === "profile-category-options"),
      asArray(profile.allowed_categories, ["items"])
    );
    dom["autonomous-ordering"].checked = autonomousEnabled();
    dom["max-order-amount"].value = firstDefined(profile.max_order_total, profile.max_order_amount, profile.max_autonomous_order, profile.order_limit, 40);
    updateAutonomyForm();
    updateAllergenForm();
    updateCurrencySymbols();
  }

  function updateAutonomyForm() {
    const enabled = dom["autonomous-ordering"].checked;
    dom["autonomy-description"].textContent = enabled ? "On — routine baskets may be placed within your limit" : "Off — every basket needs your approval";
  }

  function updateAllergenForm() {
    const status = dom["allergen-status"].value;
    dom["profile-allergens-field"].hidden = status !== "provided";
  }

  function selectedRadio(name) {
    return document.querySelector(`input[name="${name}"]:checked`)?.value || "";
  }

  function onboardingGoals() {
    return [...document.querySelectorAll('input[name="onboarding_goal"]:checked')].map((input) => input.value);
  }

  function setOnboardingStatus(message = "", isError = false) {
    dom["onboarding-form-status"].textContent = message;
    dom["onboarding-form-status"].className = isError ? "is-error" : "";
  }

  function syncOnboardingChoices() {
    const allergenStatus = selectedRadio("onboarding_allergen_status");
    dom["onboarding-allergens-field"].hidden = allergenStatus !== "provided";
    document.querySelectorAll(".permission-option").forEach((option) => {
      option.classList.toggle("is-selected", option.querySelector("input").checked);
    });
  }

  function updateOnboardingSummary() {
    const ordering = selectedRadio("onboarding_ordering");
    const status = selectedRadio("onboarding_allergen_status");
    const goals = onboardingGoals();
    const budget = asNumber(dom["onboarding-monthly-budget"].value);
    const maxOrder = asNumber(dom["onboarding-order-limit"].value);
    const currency = dom["onboarding-currency"].value.trim().toUpperCase() || "USD";
    const permission = ordering === "autonomous" ? "Automatic only within deterministic rules" : "Every basket waits for approval";
    const allergenCopy = status === "provided" ? `${splitList(dom["onboarding-allergens"].value).length} allergen rule(s)` : "No known allergens reported";
    dom["onboarding-summary"].innerHTML = `
      <div><span>Primary goals</span><strong>${escapeHtml(goals.length ? goals.join(" · ") : "Not selected")}</strong></div>
      <div><span>Allergen boundary</span><strong>${escapeHtml(allergenCopy)}</strong></div>
      <div><span>Order guardrail</span><strong>${escapeHtml(`${money(maxOrder, currency)} per order · ${money(budget, currency)} monthly`)}</strong></div>
      <div><span>Purchase permission</span><strong>${escapeHtml(permission)}</strong></div>`;
  }

  function renderOnboardingStep() {
    const step = clamp(state.onboardingStep, 0, 4);
    state.onboardingStep = step;
    let activePanel = null;
    document.querySelectorAll("[data-onboarding-step]").forEach((panel) => {
      const isActive = Number(panel.dataset.onboardingStep) === step;
      panel.hidden = !isActive;
      if (isActive) activePanel = panel;
    });
    dom["onboarding-step-label"].textContent = `Step ${step + 1} of 5`;
    dom["onboarding-progress-bar"].style.width = `${(step + 1) * 20}%`;
    dom["onboarding-back"].hidden = step === 0;
    dom["onboarding-next"].textContent = step === 4 ? "Finish setup" : "Continue";
    setOnboardingStatus();
    syncOnboardingChoices();
    if (step === 4) updateOnboardingSummary();
    if (step > 0 && activePanel) {
      const heading = activePanel.querySelector("h2");
      if (heading) {
        heading.tabIndex = -1;
        window.setTimeout(() => heading.focus({ preventScroll: true }), 0);
      }
    }
  }

  function populateOnboarding() {
    const profile = profileSource();
    dom["onboarding-name"].value = firstDefined(profile.display_name, "Fridge owner");
    syncChoiceGroup(
      choiceGroupConfigs().find((config) => config.containerId === "onboarding-diet-options"),
      asArray(profile.diets, ["items"])
    );
    syncChoiceGroup(
      choiceGroupConfigs().find((config) => config.containerId === "onboarding-allergen-options"),
      asArray(profile.allergens, ["items"])
    );
    dom["onboarding-dislikes"].value = listForInput(profile.dislikes);
    const completed = asBoolean(profile.onboarding_completed, false);
    setStaples("onboarding-staples", "onboarding", completed ? asArray(profile.staples, ["items"]) : [], false);
    dom["onboarding-currency"].value = firstDefined(profile.currency, "USD");
    const storedPostal = String(firstDefined(profile.location_postal_code, ""));
    dom["onboarding-postal"].value = !asBoolean(profile.onboarding_completed, false) && storedPostal === "94103" ? "" : storedPostal;
    dom["onboarding-item-limit"].value = firstDefined(profile.max_item_price, 15);
    dom["onboarding-order-limit"].value = firstDefined(profile.max_order_total, 40);
    dom["onboarding-monthly-budget"].value = firstDefined(profile.monthly_grocery_budget, 600);
    updateCurrencySymbols();

    const goalNames = asArray(profile.goals, ["items"]).map((goal) => normalizeToken(typeof goal === "string" ? goal : firstDefined(goal.name, goal.goal, "")));
    document.querySelectorAll('input[name="onboarding_goal"]').forEach((input) => {
      input.checked = goalNames.includes(normalizeToken(input.value));
    });
    const allergenStatus = firstDefined(profile.allergen_status, "unknown");
    document.querySelectorAll('input[name="onboarding_allergen_status"]').forEach((input) => {
      input.checked = input.value === allergenStatus;
    });
    const ordering = autonomousEnabled() ? "autonomous" : "review";
    document.querySelectorAll('input[name="onboarding_ordering"]').forEach((input) => {
      input.checked = input.value === ordering;
    });
    syncOnboardingChoices();
  }

  function openOnboarding() {
    if (!state.profileLoaded || state.onboardingOpen) return;
    populateOnboarding();
    state.onboardingStep = 0;
    state.onboardingOpen = true;
    dom["onboarding-overlay"].hidden = false;
    document.body.classList.add("has-modal");
    renderOnboardingStep();
    window.setTimeout(() => dom["onboarding-name"].focus(), 0);
  }

  function closeOnboarding() {
    state.onboardingOpen = false;
    dom["onboarding-overlay"].hidden = true;
    document.body.classList.remove("has-modal");
  }

  function maybeOpenOnboarding() {
    if (!state.profileLoaded || state.onboardingOpen || sessionGet("mrfridge_onboarding_dismissed") === "1") return;
    if (!asBoolean(profileSource().onboarding_completed, false)) openOnboarding();
  }

  function dismissOnboarding() {
    sessionSet("mrfridge_onboarding_dismissed", "1");
    closeOnboarding();
    showToast("Setup paused for this visit. Automatic ordering stays off until safety details are complete.", "warning");
  }

  function validateOnboardingStep() {
    const step = state.onboardingStep;
    if (step === 0 && !onboardingGoals().length) {
      setOnboardingStatus("Choose at least one goal to continue.", true);
      document.querySelector('input[name="onboarding_goal"]')?.focus();
      return false;
    }
    if (step === 1) {
      const status = selectedRadio("onboarding_allergen_status");
      if (!status) {
        dom["onboarding-allergen-error"].textContent = "Choose an explicit allergen answer.";
        document.querySelector('input[name="onboarding_allergen_status"]')?.focus();
        return false;
      }
      if (status === "provided" && !splitList(dom["onboarding-allergens"].value).length) {
        dom["onboarding-allergen-error"].textContent = "Choose at least one allergy or add another food.";
        dom["onboarding-allergens-other"].focus();
        return false;
      }
      dom["onboarding-allergen-error"].textContent = "";
    }
    if (step === 3) {
      const requiredNumbers = [
        [dom["onboarding-item-limit"], "Set a maximum item price."],
        [dom["onboarding-order-limit"], "Set a maximum order total."],
        [dom["onboarding-monthly-budget"], "Set a monthly grocery budget."],
      ];
      const invalid = requiredNumbers.find(([field]) => asNumber(field.value) === null || asNumber(field.value) <= 0);
      if (invalid) {
        invalid[0].focus();
        setOnboardingStatus(invalid[1], true);
        return false;
      }
      if (!dom["onboarding-postal"].value.trim()) {
        dom["onboarding-postal"].focus();
        setOnboardingStatus("Add a postal code for local availability.", true);
        return false;
      }
    }
    return true;
  }

  async function finishOnboarding() {
    const allergenStatus = selectedRadio("onboarding_allergen_status");
    const autonomous = selectedRadio("onboarding_ordering") === "autonomous";
    const payload = completeProfilePayload({
      display_name: dom["onboarding-name"].value.trim() || "Fridge owner",
      diets: splitList(dom["onboarding-diets"].value),
      allergens: allergenStatus === "provided" ? splitList(dom["onboarding-allergens"].value) : [],
      allergen_status: allergenStatus,
      dislikes: splitList(dom["onboarding-dislikes"].value),
      goals: onboardingGoals().map((name) => ({ name, target: "" })),
      staples: parseStaples(dom["onboarding-staples"].value),
      currency: dom["onboarding-currency"].value.trim().toUpperCase() || "USD",
      max_item_price: asNumber(dom["onboarding-item-limit"].value),
      max_order_total: asNumber(dom["onboarding-order-limit"].value),
      monthly_grocery_budget: asNumber(dom["onboarding-monthly-budget"].value),
      location_postal_code: dom["onboarding-postal"].value.trim(),
      onboarding_completed: true,
      auto_order_enabled: autonomous,
      require_confirmation: !autonomous,
    });
    const validation = profileValidation(payload);
    if (validation) {
      setOnboardingStatus(validation.message, true);
      return;
    }

    dom["onboarding-next"].disabled = true;
    dom["onboarding-back"].disabled = true;
    dom["onboarding-next"].textContent = "Saving setup…";
    setOnboardingStatus("Saving your food and purchase boundaries…");
    try {
      const saved = await request(API.profile, { method: "PUT", body: JSON.stringify(payload) });
      state.profile = saved || payload;
      state.profileLoaded = true;
      state.profileDirty = false;
      closeOnboarding();
      renderAll();
      showToast(autonomous ? "Setup complete. Automatic ordering is limited to your confirmed rules." : "Setup complete. Every grocery basket will wait for your approval.");
    } catch (error) {
      setOnboardingStatus(error.message || "Setup could not be saved.", true);
    } finally {
      dom["onboarding-next"].disabled = false;
      dom["onboarding-back"].disabled = false;
      dom["onboarding-next"].textContent = "Finish setup";
    }
  }

  function advanceOnboarding() {
    if (!validateOnboardingStep()) return;
    if (state.onboardingStep === 4) {
      void finishOnboarding();
      return;
    }
    state.onboardingStep += 1;
    renderOnboardingStep();
  }

  function backOnboarding() {
    state.onboardingStep = Math.max(0, state.onboardingStep - 1);
    renderOnboardingStep();
  }

  function syncRecognitionFeedback() {
    if (state.camera.scanRunning) return;
    const source = unwrapObject(state.recognition, "recognition");
    const run = source.run && typeof source.run === "object" ? source.run : {};
    const result = run.result && typeof run.result === "object" ? run.result : null;
    if (run.status === "completed" && result) {
      const count = asNumber(result.detection_count) ?? 0;
      const changes = Array.isArray(result.changes) ? result.changes : [];
      state.camera.scanFeedback = {
        tone: String(result.vision_backend || source.configuration?.backend) === "mock" ? "warning" : "good",
        title: "Latest recognition result",
        copy: changes.length
          ? `Recognized ${count} visible ${count === 1 ? "item" : "items"} and confirmed ${changes.length} inventory ${changes.length === 1 ? "change" : "changes"}.`
          : `Recognized ${count} visible ${count === 1 ? "item" : "items"}; no quantity changes were confirmed.`,
        changes,
        running: false,
      };
    } else if (run.status === "failed") {
      state.camera.scanFeedback = {
        tone: "danger",
        title: "Latest recognition failed",
        copy: String(run.error || "The latest frames could not be recognized."),
        changes: [],
        running: false,
      };
    }
  }

  function renderAll() {
    syncRecognitionFeedback();
    renderStatus();
    syncLiveViewToHub();
    renderCamera();
    renderTelemetry();
    renderInventory();
    renderAlerts();
    renderOrders();
    renderProfile();
    renderStorage();
    maybeOpenOnboarding();
  }

  function formatBytes(value) {
    const bytes = asNumber(value);
    if (bytes === null) return "—";
    if (bytes < 1024) return `${bytes} B`;
    const units = ["KiB", "MiB", "GiB", "TiB"];
    let amount = bytes / 1024;
    let unit = units[0];
    for (let index = 1; index < units.length && amount >= 1024; index += 1) {
      amount /= 1024;
      unit = units[index];
    }
    return `${amount.toFixed(amount >= 10 ? 1 : 2)} ${unit}`;
  }

  function renderStorage() {
    const storage = unwrapObject(state.storage);
    if (!Object.keys(storage).length) {
      dom["storage-usage"].textContent = "Media storage usage is unavailable.";
      return;
    }
    dom["storage-usage"].textContent = `Media storage: ${formatBytes(storage.managed_bytes)} of ${formatBytes(storage.hard_cap_bytes)} · raw frames retained ${storage.raw_retention_minutes} min · ${storage.under_cap ? "under cap" : "cap exceeded"}.`;
  }

  function showConnectionState(failures) {
    const banner = dom["connection-banner"];
    if (!failures.length) {
      banner.hidden = true;
      return;
    }
    const strong = banner.querySelector("strong");
    const textNode = strong.nextSibling;
    if (failures.length >= 5) {
      strong.textContent = "Fridge hub is unavailable.";
      textNode.textContent = " Showing the last information we received.";
    } else {
      strong.textContent = "Some fridge data could not be refreshed.";
      textNode.textContent = ` ${failures.length} ${failures.length === 1 ? "section is" : "sections are"} temporarily unavailable.`;
    }
    banner.hidden = false;
  }

  async function refreshAll({ silent = false } = {}) {
    if (state.refreshing) return;
    state.refreshing = true;
    dom["refresh-button"].classList.add("is-loading");
    dom["refresh-button"].disabled = true;

    const endpoints = [
      ["status", API.status],
      ["telemetry", API.telemetry],
      ["inventory", API.inventory],
      ["alerts", API.alerts],
      ["orders", API.orders],
      ["profile", API.profile],
      ["cameraHub", API.cameraState],
      ["recognition", API.recognitionState],
      ["storage", API.storage],
    ];

    const results = await Promise.allSettled(endpoints.map(([, path]) => request(path)));
    const failures = [];
    let successes = 0;
    results.forEach((result, index) => {
      const [key] = endpoints[index];
      if (result.status === "fulfilled") {
        state[key] = result.value;
        if (key === "profile") state.profileLoaded = true;
        successes += 1;
      } else {
        failures.push({ key, error: result.reason });
      }
    });

    if (successes) {
      state.lastUpdated = new Date();
      dom["last-updated"].textContent = `Updated ${relativeTime(state.lastUpdated)}`;
    } else {
      dom["last-updated"].textContent = "Unable to reach fridge hub";
    }
    const reportableFailures = failures.filter((failure) => failure.key !== "telemetry" || airTelemetryAvailability().visible);
    showConnectionState(reportableFailures);
    renderAll();
    void syncPhoneCaptureToHub();

    if (!silent && reportableFailures.length && successes) showToast("Most data refreshed; a few sections are still reconnecting.", "warning");
    if (!silent && !successes) showToast("Could not reach the fridge hub. We’ll keep trying.", "error");

    state.refreshing = false;
    dom["refresh-button"].classList.remove("is-loading");
    dom["refresh-button"].disabled = false;
  }

  function showToast(message, tone = "good") {
    const toast = document.createElement("div");
    toast.className = `toast${tone === "error" ? " is-error" : tone === "warning" ? " is-warning" : ""}`;
    const dotTone = tone === "error" ? "danger" : tone === "warning" ? "warning" : "good";
    toast.innerHTML = `<span class="status-dot is-${dotTone}" aria-hidden="true"></span><span>${escapeHtml(message)}</span>`;
    dom["toast-region"].appendChild(toast);
    window.setTimeout(() => toast.remove(), 4400);
  }

  async function simulateDoorToggle() {
    const button = dom["door-cycle-button"];
    const closing = cameraIsActive();
    const demo = normalizedStatus().isDemo;
    button.disabled = true;
    button.textContent = closing ? "Closing…" : "Opening…";
    try {
      await runDemoEvent(
        closing ? API.simulateDoorClose : API.simulateDoorOpen,
        button,
        closing ? "Closing…" : "Opening…",
        closing
          ? `${demo ? "Demo" : "Test"} fridge closed. The latest frames will be recognized.`
          : `${demo ? "Demo" : "Test"} fridge opened. Live preview started.`,
        { scrollToCamera: !closing }
      );
      window.setTimeout(() => refreshAll({ silent: true }), closing ? 1200 : 400);
    } catch (error) {
      showToast(error.message || "Could not change the demo door state.", "error");
    } finally {
      button.disabled = false;
      renderCamera();
    }
  }

  async function acknowledgeAlert(id, button) {
    button.disabled = true;
    button.textContent = "Saving…";
    try {
      await request(`/api/alerts/${encodeURIComponent(id)}/ack`, { method: "POST", body: "{}" });
      const alerts = asArray(state.alerts, ["alerts", "items", "events"]);
      const match = alerts.find((item, index) => String(firstDefined(item.id, item.alert_id, index)) === String(id));
      if (match && typeof match === "object") match.acknowledged = true;
      renderAlerts();
      showToast("Alert marked as seen.");
    } catch (error) {
      button.disabled = false;
      button.textContent = "Mark as seen";
      showToast(error.message || "Could not update the alert.", "error");
    }
  }

  async function updateOrder(id, action, button) {
    const verb = action === "approve" ? "Approve" : "Cancel";
    if (action === "approve" && !window.confirm("Approve this grocery basket for purchase?")) return;
    button.disabled = true;
    button.textContent = action === "approve" ? "Approving…" : "Cancelling…";
    try {
      await request(`/api/orders/${encodeURIComponent(id)}/${action}`, { method: "POST", body: "{}" });
      showToast(action === "approve" ? "Grocery basket approved." : "Grocery basket cancelled.");
      const refreshed = await request(API.orders);
      state.orders = refreshed;
      renderOrders();
    } catch (error) {
      button.disabled = false;
      button.textContent = verb;
      showToast(error.message || `Could not ${action} this order.`, "error");
    }
  }

  async function saveProfile(event) {
    event.preventDefault();
    const autonomous = dom["autonomous-ordering"].checked;
    const maxAmount = asNumber(dom["max-order-amount"].value);
    if (maxAmount === null || maxAmount <= 0) {
      dom["max-order-amount"].focus();
      dom["profile-status"].textContent = "Set a maximum total for grocery orders.";
      dom["profile-status"].className = "is-error";
      return;
    }

    const payload = completeProfilePayload({
      display_name: dom["profile-name"].value.trim() || "Fridge owner",
      diets: splitList(dom["food-preferences"].value),
      allergens: dom["allergen-status"].value === "provided" ? splitList(dom["allergens"].value) : [],
      allergen_status: dom["allergen-status"].value,
      dislikes: splitList(dom["dislikes"].value),
      goals: parseGoals(dom["food-goals"].value),
      staples: parseStaples(dom["staples"].value),
      allowed_categories: splitList(dom["allowed-categories"].value),
      currency: dom["profile-currency"].value.trim().toUpperCase() || "USD",
      max_order_total: maxAmount ?? 40,
      max_item_price: asNumber(dom["max-item-price"].value) ?? 15,
      monthly_grocery_budget: asNumber(dom["monthly-budget"].value),
      location_postal_code: dom["postal-code"].value.trim(),
      auto_order_enabled: autonomous,
      require_confirmation: !autonomous,
    });
    const validation = profileValidation(payload);
    if (validation) {
      validation.field?.focus();
      dom["profile-status"].textContent = validation.message;
      dom["profile-status"].className = "is-error";
      return;
    }

    const button = dom["save-profile-button"];
    button.disabled = true;
    button.textContent = "Saving…";
    dom["profile-status"].textContent = "";
    dom["profile-status"].className = "";
    try {
      const saved = await request(API.profile, { method: "PUT", body: JSON.stringify(payload) });
      state.profile = saved || payload;
      state.profileLoaded = true;
      state.profileDirty = false;
      renderAll();
      dom["profile-status"].textContent = "Food profile saved.";
      showToast(autonomous ? "Profile saved. Autonomous ordering is on within your limit." : "Food profile saved. Orders still require approval.");
    } catch (error) {
      dom["profile-status"].textContent = error.message || "Could not save your profile.";
      dom["profile-status"].className = "is-error";
      showToast("Your profile could not be saved.", "error");
    } finally {
      button.disabled = false;
      button.textContent = "Save changes";
    }
  }

  function handleListAction(event) {
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    const { action, id } = button.dataset;
    if (action === "ack-alert") acknowledgeAlert(id, button);
    if (action === "approve-order") updateOrder(id, "approve", button);
    if (action === "cancel-order") updateOrder(id, "cancel", button);
  }

  function setupNavigation() {
    const links = [
      ...document.querySelectorAll(
        '.side-nav a, .mobile-nav a, .brand[href^="#"], #view-recognized-inventory'
      ),
    ];
    const views = [...document.querySelectorAll("[data-app-view]")];
    const copy = {
      overview: {
        eyebrow: "Overview",
        title: "Your fridge",
        description: "See what changed, check the camera, and keep essentials stocked.",
      },
      inventory: {
        eyebrow: "Inventory",
        title: "Inventory",
        description: "Review recognized items, quantities, and how long they have been observed.",
      },
      "air-quality": {
        eyebrow: "Accessory",
        title: "Air telemetry",
        description: "Review readings from a compatible legacy sensor node.",
      },
      orders: {
        eyebrow: "Orders",
        title: "Orders",
        description: "Review suggested baskets and the policy checks behind each one.",
      },
      profile: {
        eyebrow: "Preferences",
        title: "Profile",
        description: "Manage goals, allergies, staples, budget, and ordering permissions.",
      },
    };

    const normalizedView = (hash) => {
      const requested = String(hash || "").replace(/^#/, "");
      if (requested === "camera") return "overview";
      if (requested === "alerts") return "inventory";
      return copy[requested] ? requested : "overview";
    };

    const activateView = (requested, { updateHistory = false, scroll = false } = {}) => {
      let name = normalizedView(requested);
      const target = views.find((view) => view.dataset.appView === name);
      if (!target || target.hidden) name = "overview";

      views.forEach((view) => {
        const active = view.dataset.appView === name;
        view.classList.toggle("is-active", active);
        view.setAttribute("aria-hidden", String(!active));
      });
      links.forEach((link) => {
        const linkView = normalizedView(link.getAttribute("href"));
        const active = linkView === name && !link.matches("#view-recognized-inventory");
        link.classList.toggle("is-active", active);
        if (active) link.setAttribute("aria-current", "page");
        else link.removeAttribute("aria-current");
      });

      const page = copy[name];
      dom["page-eyebrow"].textContent = page.eyebrow;
      dom["page-title"].textContent = page.title;
      dom["page-description"].textContent = page.description;
      document.title = `${page.title} — Mr. Fridge`;

      if (updateHistory) history.pushState({ view: name }, "", `#${name}`);
      if (scroll) {
        window.scrollTo({
          top: 0,
          behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
        });
      }
    };

    links.forEach((link) => {
      link.addEventListener("click", (event) => {
        const href = link.getAttribute("href");
        if (!href?.startsWith("#")) return;
        event.preventDefault();
        activateView(href, { updateHistory: true, scroll: true });
      });
    });
    window.addEventListener("popstate", () => activateView(window.location.hash));
    activateView(window.location.hash);
  }

  function setupEvents() {
    dom["refresh-button"].addEventListener("click", () => refreshAll());
    dom["retry-button"].addEventListener("click", () => refreshAll());
    dom["door-cycle-button"].addEventListener("click", simulateDoorToggle);
    dom["toggle-live-view"].addEventListener("click", () => {
      if (state.camera.liveViewActive) stopLiveView({ manual: true });
      else startLiveView();
    });
    dom["scan-live-frame"].addEventListener("click", () => void recognizeLiveFrame());
    dom["live-preview-image"].addEventListener("load", renderDetectionOverlay);
    window.addEventListener("resize", renderDetectionOverlay);
    dom["use-phone-camera"].addEventListener("click", openPhoneSetup);
    dom["enable-phone-camera"].addEventListener("click", () => void enablePhoneNode());
    dom["cancel-phone-setup"].addEventListener("click", cancelPhoneSetup);
    dom["stop-phone-camera"].addEventListener("click", () => void stopPhoneNode());
    dom["simulate-door-open"].addEventListener("click", () =>
      void runDemoEvent(API.simulateDoorOpen, dom["simulate-door-open"], "Opening…", "Door-open event sent. Live preview started.", { scrollToCamera: true })
    );
    dom["simulate-door-close"].addEventListener("click", () =>
      void runDemoEvent(API.simulateDoorClose, dom["simulate-door-close"], "Closing…", "Door-close event sent. The camera can return to sleep.")
    );
    dom["simulate-full-scan"].addEventListener("click", () =>
      void runDemoEvent(API.simulateDoor, dom["simulate-full-scan"], "Scanning…", "Mock demo scan complete. It does not provide a live stream; open a test session to watch live.")
    );
    dom["inventory-search"].addEventListener("input", renderInventory);
    dom["alert-list"].addEventListener("click", handleListAction);
    dom["order-list"].addEventListener("click", handleListAction);
    dom["autonomous-ordering"].addEventListener("change", updateAutonomyForm);
    dom["allergen-status"].addEventListener("change", updateAllergenForm);
    dom["profile-currency"].addEventListener("change", updateCurrencySymbols);
    dom["profile-form"].addEventListener("input", () => {
      state.profileDirty = true;
    });
    dom["profile-form"].addEventListener("submit", saveProfile);
    dom["dismiss-onboarding"].addEventListener("click", dismissOnboarding);
    dom["onboarding-back"].addEventListener("click", backOnboarding);
    dom["onboarding-next"].addEventListener("click", advanceOnboarding);
    dom["onboarding-form"].addEventListener("submit", (event) => event.preventDefault());
    document.querySelectorAll('input[name="onboarding_allergen_status"], input[name="onboarding_ordering"]').forEach((input) => {
      input.addEventListener("change", syncOnboardingChoices);
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        stopLiveView({ manual: false });
        window.clearTimeout(state.camera.cameraPollTimer);
        if (state.camera.phoneArmed) {
          state.camera.phonePaused = true;
          state.camera.phase = "paused";
          window.clearTimeout(state.camera.heartbeatTimer);
          state.camera.heartbeatTimer = null;
          window.clearTimeout(state.camera.lightMonitorTimer);
          state.camera.lightMonitorTimer = null;
          void releaseCameraWakeLock();
          void stopPhoneCapture({ drain: false });
        }
        return;
      }
      scheduleCameraPoll(0);
      renderCamera();
      if (state.lastUpdated && Date.now() - state.lastUpdated.getTime() > 25_000) refreshAll({ silent: true });
    });
    window.addEventListener("pagehide", () => {
      window.clearTimeout(state.camera.cameraPollTimer);
      window.clearTimeout(state.camera.heartbeatTimer);
      window.clearTimeout(state.camera.previewTimer);
      window.clearTimeout(state.camera.liveViewTimer);
      window.clearTimeout(state.camera.lightMonitorTimer);
      state.camera.liveViewActive = false;
      clearLivePreviewFrame();
      stopMediaTracks();
      void releaseCameraWakeLock();
      if (state.camera.recorder?.state !== "inactive") {
        try {
          state.camera.recorder.stop();
        } catch (_error) {
          // The browser may already have stopped it while unloading.
        }
      }
    });
  }

  function init() {
    cacheDom();
    setupChoiceGroups();
    setupStapleEditors();
    sessionRemove("mrfridge_access_token");
    clearLegacyAccessState();
    // Camera credentials must never survive the browser session. Remove the key
    // used by early prototypes before loading the session-scoped replacement.
    try {
      window.localStorage.removeItem("mrfridge_camera_token");
    } catch (_error) {
      // Storage can be disabled without preventing the dashboard from working.
    }
    sessionRemove("mrfridge_camera_token");
    renderTelemetry();
    renderCamera();
    setupEvents();
    setupNavigation();
    refreshAll({ silent: true });
    scheduleCameraPoll(900);
    window.setInterval(() => {
      if (!document.hidden) refreshAll({ silent: true });
    }, 15_000);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
