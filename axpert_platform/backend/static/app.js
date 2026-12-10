const state = {
  history: [],
  session: { username: "guest", role: "guest", authenticated: false },
  config: { scan_interval: 2, https_enabled: false, https_port: 8443 },
  nightTariffAutomation: null,
  nightAcChargingCurrentOptions: [],
  weatherLocations: [],
  nightTariffFormDirty: false,
  nightTariffFormHasFocus: false,
  chargingCurrentInFlight: false,
  systemStatus: { last_error: null },
  latestSnapshot: null,
  batteryProfile: null,
  recentEvents: [],
  runtimeEventState: { initialized: false, lastMode: null, lastChargeState: "idle", lowBatteryActive: false, fullBatteryActive: false, activeWarningBits: [], lastEventKey: null },
  trendWindow: 60,
  trendView: "all",
  alertEvents: [],
  liveSocket: null,
  liveSocketConnected: false,
  liveSocketReconnectTimer: null,
  currentPollTimer: null,
  maintenanceTimer: null,
  currentRefreshInFlight: false,
  lastLiveUpdateMs: 0,
  lastLiveSource: "idle",
  bootGeneration: 0,
  maintenanceInFlight: false,
  lastRenderedSnapshot: null,
  summaryCardHtml: [],
};

const summaryKeys = [
  ["pv_total_power", "PV Total", "W"],
  ["pv_input_voltage", "PV1 Voltage", "V"],
  ["pv_input_current", "PV1 Current", "A"],
  ["pv_power", "PV1 Power", "W"],
  ["pv2_input_voltage", "PV2 Voltage", "V"],
  ["pv2_input_current", "PV2 Current", "A"],
  ["pv2_power", "PV2 Power", "W"],
  ["ac_output_active_power", "Load", "W"],
  ["grid_power", "Grid", "W"],
  ["battery_voltage", "Battery", "V"],
  ["battery_capacity", "Capacity", "%"],
  ["heat_sink_temperature", "Temp", "C"],
];

const statHighlights = [
  ["pv_total_power", "PV Total"],
  ["pv_power", "PV1 Power"],
  ["pv2_power", "PV2 Power"],
  ["ac_output_active_power", "Load Power"],
  ["grid_power", "Grid Power"],
  ["battery_voltage", "Battery V"],
  ["battery_capacity", "Battery %"],
];

const totalLabels = {
  pv_produced: "PV Produced",
  load_consumed: "Load Consumed",
  grid_imported: "Grid Imported",
  battery_charge: "Battery Charged",
  battery_discharge: "Battery Discharged",
};

const THERMAL_WARNING_C = 65;
const THERMAL_CRITICAL_C = 75;

function titleCase(value) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function looksActiveAlert(value) {
  if (value === undefined || value === null) return false;
  if (typeof value === "boolean") return value;
  if (typeof value === "number") return value !== 0;
  const text = String(value).trim().toLowerCase();
  return !["", "0", "00", "none", "normal", "ok", "false"].includes(text);
}

async function api(path, options = {}) {
  // Only reads are bounded here. Never automatically retry or abort inverter writes.
  const controller = new AbortController();
  const isRead = (options.method || "GET").toUpperCase() === "GET";
  const timer = isRead ? setTimeout(() => controller.abort(), 15000) : null;
  const cancel = () => controller.abort();
  if (options.signal?.aborted) cancel();
  options.signal?.addEventListener("abort", cancel, { once: true });
  try {
  const response = await fetch(path, { credentials: "same-origin", ...options, signal: controller.signal });
  const contentType = response.headers.get("content-type") || "";
  if (!response.ok) {
    if (contentType.includes("application/json")) {
      const payload = await response.clone().json().catch(() => ({}));
      throw new Error(payload.detail || JSON.stringify(payload) || `${response.status}`);
    }
    const text = await response.text();
    throw new Error(text || `${response.status}`);
  }
  return await (contentType.includes("application/json") ? response.json() : response.text());
  } catch (error) {
    if (error.name === "AbortError") throw new Error("Read timed out. Check the server connection; monitoring will retry.");
    throw error;
  } finally {
    if (timer !== null) clearTimeout(timer);
    options.signal?.removeEventListener("abort", cancel);
  }
}

function formatMetric(value, unit = "") {
  if (value === undefined || value === null || value === "") return "n/a";
  return `${value}${unit ? ` ${unit}` : ""}`;
}

function formatPercent(value, decimals = 1) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "n/a";
  return `${numeric.toFixed(decimals)}%`;
}

function numValue(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function formatEnergy(value) {
  if (value === undefined || value === null) return "0.00 kWh";
  return `${Number(value).toFixed(2)} kWh`;
}

function formatWatts(value, { wattsOnly = false } = {}) {
  const numeric = Number(value || 0);
  if (!Number.isFinite(numeric)) return "--";
  if (wattsOnly) return `${Math.round(numeric)} W`;
  const abs = Math.abs(numeric);
  if (abs >= 10000) return `${(numeric / 1000).toFixed(1)} kW`;
  if (abs >= 1000) return `${(numeric / 1000).toFixed(abs >= 3000 ? 0 : 1)} kW`;
  return `${Math.round(numeric)} W`;
}

function formatDuration(hours) {
  if (!Number.isFinite(hours) || hours <= 0) return "n/a";
  if (hours > 96) return ">4 days";
  const wholeHours = Math.floor(hours);
  const minutes = Math.round((hours - wholeHours) * 60);
  if (wholeHours <= 0) return `~${Math.max(1, minutes)}m`;
  if (minutes >= 60) return `~${wholeHours + 1}h`;
  return minutes > 0 ? `~${wholeHours}h ${minutes}m` : `~${wholeHours}h`;
}

function normalizeNightAcCurrentOptions(values, savedValue) {
  const numbers = (Array.isArray(values) ? values : [])
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value) && (value === 2 || (value >= 10 && value <= 150 && value % 10 === 0)))
    .map((value) => Math.round(value));
  const options = numbers.length ? numbers : FALLBACK_NIGHT_AC_CURRENT_OPTIONS;
  const unique = [...new Set(options)];
  const saved = Number(savedValue);
  if (Number.isFinite(saved) && (saved === 2 || (saved >= 10 && saved <= 150 && saved % 10 === 0)) && !unique.includes(saved)) {
    unique.push(Math.round(saved));
  }
  return unique.sort((a, b) => a - b);
}

function renderNightAcCurrentOptions(savedValue) {
  const select = document.getElementById("night-tariff-night-ac-current");
  if (!select) return;
  const saved = Number(savedValue || select.value || 30);
  const supported = new Set((state.nightAcChargingCurrentOptions || []).map((value) => Number(value)));
  const options = normalizeNightAcCurrentOptions(state.nightAcChargingCurrentOptions, saved);
  select.innerHTML = options
    .map((value) => {
      const marker = supported.size > 0 && value === saved && !supported.has(value) ? " (saved)" : "";
      return `<option value="${value}">${value} A${marker}</option>`;
    })
    .join("");
  select.value = String(saved);
}

function selectedWeatherLocation() {
  const select = document.getElementById("night-tariff-weather-location");
  const custom = document.getElementById("night-tariff-weather-custom");
  if (!select) return "Sofia, Bulgaria";
  return select.value === "__custom__" ? String(custom?.value || "").trim() : String(select.value || "Sofia, Bulgaria");
}

function toggleWeatherCustomLocation() {
  const select = document.getElementById("night-tariff-weather-location");
  const wrap = document.getElementById("night-tariff-weather-custom-wrap");
  if (!select || !wrap) return;
  wrap.classList.toggle("hidden", select.value !== "__custom__");
}

function updateWeatherRequestPreview(url) {
  const target = document.getElementById("night-tariff-weather-url");
  if (!target) return;
  const location = selectedWeatherLocation() || "Sofia, Bulgaria";
  const provider = document.getElementById("night-tariff-weather-provider")?.value || "wttr";
  target.textContent = url || (provider === "open-meteo"
    ? `https://geocoding-api.open-meteo.com/v1/search?name=${encodeURIComponent(location.split(",")[0].trim())}&countryCode=BG`
    : `https://wttr.in/${encodeURIComponent(location)}?format=j1`);
}

function renderWeatherLocationOptions(savedLocation) {
  const select = document.getElementById("night-tariff-weather-location");
  const custom = document.getElementById("night-tariff-weather-custom");
  if (!select) return;
  const saved = String(savedLocation || "Sofia, Bulgaria");
  const grouped = new Map();
  (state.weatherLocations || []).forEach((location) => {
    const group = String(location.group || "Other");
    if (!grouped.has(group)) grouped.set(group, []);
    grouped.get(group).push(location);
  });
  const options = [...grouped.entries()].map(([group, locations]) => {
    const children = locations.map((location) => `<option value="${escapeHtml(location.value)}">${escapeHtml(location.label)}</option>`).join("");
    return `<optgroup label="${escapeHtml(group)}">${children}</optgroup>`;
  }).join("");
  select.innerHTML = options || '<option value="Sofia, Bulgaria">Sofia</option>';
  select.insertAdjacentHTML("beforeend", '<option value="__custom__">Custom city or village...</option>');
  const isPreset = (state.weatherLocations || []).some((location) => String(location.value) === saved)
    || (!state.weatherLocations.length && saved === "Sofia, Bulgaria");
  select.value = isPreset ? saved : "__custom__";
  if (custom) custom.value = isPreset ? "" : saved;
  toggleWeatherCustomLocation();
  updateWeatherRequestPreview();
}

function renderWeatherForecastStatus(forecast) {
  const container = document.getElementById("night-tariff-weather-status");
  if (!container) return;
  if (!forecast) {
    container.className = "weather-forecast-status";
    container.innerHTML = "<span>Forecast not checked yet.</span>";
    return;
  }
  if (!forecast.available) {
    container.className = "weather-forecast-status is-error";
    const provider = forecast.provider === "open-meteo" ? "Open-Meteo" : "wttr.in";
    const retry = forecast.next_retry_at_utc
      ? `${new Date(forecast.next_retry_at_utc).toLocaleString()} (or the next scheduled/pre-night check)`
      : "Use Check forecast to retry now; automatic checks remain enabled";
    container.innerHTML = `<div class="weather-forecast-metric"><span>Provider</span><strong>${provider} unavailable</strong></div><div class="weather-forecast-metric"><span>If still unavailable at night trigger</span><strong>${forecast.proceed ? "Charge anyway" : "Skip charging"} (configured policy)</strong></div><div class="weather-forecast-metric"><span>Last attempt</span><strong>${escapeHtml(forecast.checked_at_utc ? new Date(forecast.checked_at_utc).toLocaleString() : "n/a")}</strong></div><div class="weather-forecast-metric"><span>Next retry</span><strong>${escapeHtml(retry)}</strong></div><div class="weather-forecast-metric"><span>Automatic refresh</span><strong>Every ${Number(forecast.automatic_refresh_interval_hours ?? 1.5) * 60} min; ${Number(forecast.pre_night_refresh_minutes ?? 5)} min before charging</strong></div><p class="weather-forecast-reason">${escapeHtml(forecast.error || (forecast.reasons || []).join("; "))}</p>`;
    updateWeatherRequestPreview(forecast.request_url);
    return;
  }
  const charge = Boolean(forecast.should_charge);
  const metric = (label, value) => `<div class="weather-forecast-metric"><span>${label}</span><strong>${escapeHtml(value)}</strong></div>`;
  const cloud = forecast.average_daylight_cloud_percent === null || forecast.average_daylight_cloud_percent === undefined ? "n/a" : `${Number(forecast.average_daylight_cloud_percent).toFixed(1)}%`;
  const precipitation = forecast.max_daylight_precipitation_chance_percent === null || forecast.max_daylight_precipitation_chance_percent === undefined ? "n/a" : `${Number(forecast.max_daylight_precipitation_chance_percent).toFixed(1)}%`;
  const sunshine = forecast.sunshine_hours === null || forecast.sunshine_hours === undefined ? "n/a" : `${Number(forecast.sunshine_hours).toFixed(1)} h`;
  container.className = `weather-forecast-status ${charge ? "is-charge" : "is-skip"}`;
  container.innerHTML = [
    metric("Tomorrow", forecast.target_date || "n/a"),
    metric("Decision", charge ? "Charge on night tariff" : "Skip - solar forecast is good"),
    metric("Daylight cloud", cloud),
    metric("Rain / snow chance", precipitation),
    metric("Sunshine", sunshine),
    metric("Condition", forecast.description || "Forecast available"),
    metric("Location", forecast.resolved_location || forecast.location || "n/a"),
    metric("Source", `${forecast.provider === "open-meteo" ? "Open-Meteo" : "wttr.in"} / ${forecast.source === "cache" ? "Cached" : "Live"}`),
    metric("Last updated", forecast.checked_at_utc ? new Date(forecast.checked_at_utc).toLocaleString() : "n/a"),
    metric("Automatic refresh", `Every ${Number(forecast.automatic_refresh_interval_hours ?? 1.5) * 60} min; ${Number(forecast.pre_night_refresh_minutes ?? 5)} min before charging`),
    `<p class="weather-forecast-reason">${escapeHtml((forecast.reasons || []).join("; "))}</p>`,
  ].join("");
  updateWeatherRequestPreview(forecast.request_url);
}

function prioritizeMetricEntries(metrics, priorityKeys, limit = 10) {
  const entries = Object.entries(metrics || {});
  const ordered = [
    ...priorityKeys.filter((key) => Object.prototype.hasOwnProperty.call(metrics || {}, key)).map((key) => [key, metrics[key]]),
    ...entries.filter(([key]) => !priorityKeys.includes(key)),
  ];
  return ordered.slice(0, limit);
}

const LOW_BATTERY_THRESHOLD = 20;
const LOW_BATTERY_RESET_THRESHOLD = 24;
const FULL_BATTERY_THRESHOLD = 95;
const FULL_BATTERY_RESET_THRESHOLD = 90;
const ACTIVE_CHARGE_CURRENT_THRESHOLD = 2;
const ACTIVE_DISCHARGE_CURRENT_THRESHOLD = 2;
const ACTIVE_BATTERY_POWER_THRESHOLD = 35;
const MAX_RUNTIME_EVENTS = 8;
const OUTPUT_SOURCE_LABELS = { "0": "Utility Solar Battery", "1": "Solar Utility Battery", "2": "Solar Battery Utility" };
const CHARGER_SOURCE_LABELS = { "0": "Utility First", "1": "Solar First", "2": "Solar + Utility", "3": "Only Solar" };
const FALLBACK_NIGHT_AC_CURRENT_OPTIONS = [2, 10, ...Array.from({ length: 14 }, (_, index) => (index + 2) * 10)];
const AC_INPUT_RANGE_LABELS = { "0": "Appliance", "1": "UPS" };
const MACHINE_TYPE_LABELS = { "00": "Grid-Tie", "01": "Off-Grid", "10": "Hybrid" };
const OPERATING_MODE_LABELS = {
  P: "Power On Mode (P)",
  S: "Standby Mode (S)",
  L: "Utility / Line Mode (L)",
  B: "Battery Mode (B)",
  F: "Fault Mode (F)",
  H: "Power Saving Mode (H)",
};

/* QPIWS warning bit positions (MSB-first, bit 0 = leftmost character) */
const QPIWS_LABELS = [
  /* 0 */ "Reserved",
  /* 1 */ "Inverter fault",
  /* 2 */ "Bus over-voltage",
  /* 3 */ "Bus under-voltage",
  /* 4 */ "Bus soft-fail",
  /* 5 */ "Grid power lost (off-grid or brief outage)",
  /* 6 */ "OPV short",
  /* 7 */ "Inverter voltage too low",
  /* 8 */ "Inverter voltage too high",
  /* 9 */ "Over temperature",
  /* 10 */ "Fan locked",
  /* 11 */ "Battery voltage high",
  /* 12 */ "Battery low alarm",
  /* 13 */ "Reserved",
  /* 14 */ "Battery under shutdown",
  /* 15 */ "Reserved",
  /* 16 */ "Overload",
  /* 17 */ "EEPROM fault",
  /* 18 */ "Inverter over-current",
  /* 19 */ "Inverter soft-fail",
  /* 20 */ "Self-test fail",
  /* 21 */ "OP DC voltage over",
  /* 22 */ "Battery open",
  /* 23 */ "Current sensor fail",
  /* 24 */ "Battery voltage dip",
  /* 25 */ "Power limit",
  /* 26 */ "PV voltage high",
  /* 27 */ "MPPT overload fault",
  /* 28 */ "MPPT overload warning",
  /* 29 */ "Battery too low to charge",
  /* 30 */ "Reserved",
  /* 31 */ "Reserved",
];

/* QPIGS status_binary flags (bit 7 = leftmost character, bit 0 = rightmost) */
const STATUS_BINARY_LABELS = [
  /* bit 7 */ "SBU priority version",
  /* bit 6 */ "Configuration changed",
  /* bit 5 */ "SCC firmware updated",
  /* bit 4 */ "Load on",
  /* bit 3 */ "Battery voltage steady",
  /* bit 2 */ "Charging",
  /* bit 1 */ "Charging from SCC (solar)",
  /* bit 0 */ "Charging from AC (grid)",
];

function decodeWarnings(binary) {
  const active = [];
  for (let i = 0; i < binary.length && i < QPIWS_LABELS.length; i++) {
    if (binary[i] === "1" && !QPIWS_LABELS[i].startsWith("Reserved")) {
      active.push(QPIWS_LABELS[i]);
    }
  }
  return active;
}

function activeWarningIndexes(binary) {
  const warningText = String(binary || "");
  const active = [];
  for (let i = 0; i < warningText.length && i < QPIWS_LABELS.length; i++) {
    if (warningText[i] === "1" && !QPIWS_LABELS[i].startsWith("Reserved")) active.push(i);
  }
  return active;
}

function formatThermalContext(metrics = {}) {
  const temperature = numValue(metrics.heat_sink_temperature);
  const loadPercent = numValue(metrics.output_load_percent);
  const loadPower = numValue(metrics.ac_output_active_power);
  const parts = [];
  if (temperature !== null) parts.push(`heat sink ${temperature.toFixed(1)} C`);
  if (loadPercent !== null) parts.push(`load ${loadPercent.toFixed(0)}%`);
  if (loadPower !== null) parts.push(`output ${loadPower.toFixed(0)} W`);
  return parts.length ? parts.join(", ") : "live operating values unavailable";
}

function describeWarningBit(index, metrics = {}) {
  if (index === 9) return `Over temperature reported by inverter (${formatThermalContext(metrics)}). Reduce load now and verify fan operation and clear airflow.`;
  if (index === 10) return `Cooling fan locked (${formatThermalContext(metrics)}). Check the fan, wiring, dust, and blocked vents before high-load operation.`;
  if (index === 16) return `Output overload (${formatThermalContext(metrics)}). Reduce connected load immediately.`;
  return QPIWS_LABELS[index] || `Unknown inverter warning bit ${index}`;
}

function describeWarnings(binary, metrics = {}) {
  return activeWarningIndexes(binary).map((index) => describeWarningBit(index, metrics));
}

function warningNotificationTitle(binary) {
  const indexes = activeWarningIndexes(binary);
  if (indexes.length > 1) return `${indexes.length} inverter warnings active`;
  if (indexes[0] === 9) return "Inverter over-temperature";
  if (indexes[0] === 10) return "Cooling fan fault";
  if (indexes[0] === 16) return "Inverter output overload";
  return indexes.length ? QPIWS_LABELS[indexes[0]] : "Inverter warning";
}

function isActionableAlert(key, value) {
  const normalizedKey = String(key || "").toLowerCase();
  if (normalizedKey === "mode" || normalizedKey === "status_binary") return false;
  if (normalizedKey === "warnings") return decodeWarnings(String(value || "")).length > 0;
  return looksActiveAlert(value);
}

function decodeStatusBinary(binary) {
  const flags = [];
  for (let i = 0; i < binary.length && i < STATUS_BINARY_LABELS.length; i++) {
    if (binary[i] === "1") flags.push(STATUS_BINARY_LABELS[i]);
  }
  return flags;
}

function humanizeAlertValue(key, value, metrics = {}) {
  const k = key.toLowerCase();
  if (k === "warnings") {
    const decoded = describeWarnings(String(value), metrics);
    return decoded.length ? decoded.join(", ") : "No active warnings";
  }
  if (k === "mode") {
    return describeOperatingMode(value);
  }
  if (k === "status_binary") {
    const flags = decodeStatusBinary(String(value));
    return flags.length ? flags.join(", ") : "Idle";
  }
  return String(value);
}

function describeOperatingMode(mode) {
  const code = String(mode || "").trim().toUpperCase();
  return OPERATING_MODE_LABELS[code] || (code ? `Mode ${code}` : "Mode unknown");
}

function formatRuntimeEventTime(timestamp) {
  if (!timestamp) return "";
  const parsed = new Date(timestamp);
  return Number.isNaN(parsed.getTime()) ? "" : parsed.toLocaleString();
}

function emitRuntimeNotification(event) {
  const message = event.detail ? `${event.title}: ${event.detail}` : event.title;
  try {
    if (window.AndroidNotifier && typeof window.AndroidNotifier.notifyEvent === "function") {
      window.AndroidNotifier.notifyEvent(String(event.nativeKind || event.kind || "info"), message);
    }
  } catch (_) {}
  if ("Notification" in window && window.Notification.permission === "granted" && document.visibilityState !== "visible") {
    try {
      new Notification(event.title, { body: event.detail || "", tag: String(event.nativeKind || event.kind || event.title) });
    } catch (_) {}
  }
}

function pushRuntimeEvent(event) {
  const timestamp = event.timestamp || new Date().toISOString();
  const id = event.id || `${event.nativeKind || event.kind || "info"}|${event.title}|${event.detail || ""}`;
  if (state.runtimeEventState.lastEventKey === id) return;
  state.runtimeEventState.lastEventKey = id;
  state.recentEvents = [{ ...event, timestamp, id }, ...state.recentEvents].slice(0, MAX_RUNTIME_EVENTS);
  emitRuntimeNotification({ ...event, timestamp, id });
}

function evaluateRuntimeEvents(snapshot) {
  if (!snapshot || snapshot.stale) return;

  const metrics = snapshot.metrics || {};
  const alerts = snapshot.alerts || {};
  const soc = numValue(metrics.battery_capacity);
  const chargeCurrent = numValue(metrics.battery_charging_current) ?? 0;
  const dischargeCurrent = numValue(metrics.battery_discharge_current) ?? 0;
  const mode = String(alerts.mode || "").trim().toUpperCase();
  const charging = chargeCurrent >= ACTIVE_CHARGE_CURRENT_THRESHOLD && dischargeCurrent < ACTIVE_DISCHARGE_CURRENT_THRESHOLD;
  const discharging = dischargeCurrent >= ACTIVE_DISCHARGE_CURRENT_THRESHOLD && chargeCurrent < ACTIVE_CHARGE_CURRENT_THRESHOLD;
  const chargeState = charging ? "charging" : discharging ? "discharging" : "idle";
  const activeWarnings = activeWarningIndexes(alerts.warnings);
  const runtime = state.runtimeEventState;

  if (!runtime.initialized) {
    runtime.initialized = true;
    runtime.lastMode = mode || null;
    runtime.lastChargeState = chargeState;
    runtime.lowBatteryActive = soc !== null && soc <= LOW_BATTERY_THRESHOLD && discharging;
    runtime.fullBatteryActive = soc !== null && soc >= FULL_BATTERY_THRESHOLD && charging;
    runtime.activeWarningBits = activeWarnings;
    return;
  }

  const previousWarnings = new Set(runtime.activeWarningBits || []);
  activeWarnings.filter((bit) => !previousWarnings.has(bit)).forEach((bit) => {
    pushRuntimeEvent({
      kind: [1, 9, 14, 16, 18].includes(bit) ? "error" : "warn",
      nativeKind: `qpiws_bit_${bit}`,
      title: bit === 9 ? "Inverter over-temperature" : bit === 10 ? "Cooling fan fault" : QPIWS_LABELS[bit],
      detail: describeWarningBit(bit, metrics),
      timestamp: snapshot.collected_at,
    });
  });
  (runtime.activeWarningBits || []).filter((bit) => !activeWarnings.includes(bit) && [9, 10, 16].includes(bit)).forEach((bit) => {
    pushRuntimeEvent({
      kind: "success",
      nativeKind: `qpiws_bit_${bit}_cleared`,
      title: `${QPIWS_LABELS[bit]} cleared`,
      detail: `The inverter no longer reports this condition (${formatThermalContext(metrics)}). Continue monitoring for recurrence.`,
      timestamp: snapshot.collected_at,
    });
  });
  runtime.activeWarningBits = activeWarnings;

  if (mode && mode !== runtime.lastMode) {
    if (mode === "B") {
      const socText = soc === null ? "" : ` at ${formatPercent(soc)} SOC`;
      pushRuntimeEvent({
        kind: "warn",
        nativeKind: "mode_battery",
        title: "Running on battery",
        detail: `The inverter switched to battery mode${socText}.`,
        timestamp: snapshot.collected_at,
      });
    } else if (mode === "L" && runtime.lastMode === "B") {
      const socText = soc === null ? "" : ` at ${formatPercent(soc)} SOC`;
      pushRuntimeEvent({
        kind: "success",
        nativeKind: "mode_utility",
        title: "Returned to utility",
        detail: `The inverter returned to utility / line mode${socText}.`,
        timestamp: snapshot.collected_at,
      });
    } else if (mode === "F") {
      pushRuntimeEvent({
        kind: "warn",
        nativeKind: "mode_fault",
        title: "Fault mode detected",
        detail: "The inverter reported fault mode. Check the active warnings immediately.",
        timestamp: snapshot.collected_at,
      });
    }
    runtime.lastMode = mode;
  } else if (mode) {
    runtime.lastMode = mode;
  }

  if (chargeState === "charging" && runtime.lastChargeState !== "charging") {
    const socText = soc === null ? "" : ` at ${formatPercent(soc)} SOC`;
    pushRuntimeEvent({
      kind: "info",
      nativeKind: "battery_charging",
      title: "Battery charging",
      detail: `Charging started${socText}.`,
      timestamp: snapshot.collected_at,
    });
  }
  runtime.lastChargeState = chargeState;

  if (soc !== null) {
    if (runtime.lowBatteryActive && soc > LOW_BATTERY_RESET_THRESHOLD) {
      pushRuntimeEvent({
        kind: "success",
        nativeKind: "battery_recovered",
        title: "Battery recovered",
        detail: `Battery climbed back to ${formatPercent(soc)} SOC.`,
        timestamp: snapshot.collected_at,
      });
      runtime.lowBatteryActive = false;
    }
    if (soc <= LOW_BATTERY_THRESHOLD && discharging && !runtime.lowBatteryActive) {
      pushRuntimeEvent({
        kind: "warn",
        nativeKind: "battery_low",
        title: "Battery reserve reached",
        detail: `Battery dropped to ${formatPercent(soc)} while discharging.`,
        timestamp: snapshot.collected_at,
      });
      runtime.lowBatteryActive = true;
    }
    if (soc < FULL_BATTERY_RESET_THRESHOLD) {
      runtime.fullBatteryActive = false;
    }
    if (soc >= FULL_BATTERY_THRESHOLD && charging && !runtime.fullBatteryActive) {
      pushRuntimeEvent({
        kind: "success",
        nativeKind: "battery_full",
        title: "Battery charged",
        detail: `Battery reached ${formatPercent(soc)} and is still charging.`,
        timestamp: snapshot.collected_at,
      });
      runtime.fullBatteryActive = true;
    }
  }
}

function renderSummary(snapshot) {
  state.latestSnapshot = snapshot;
  const container = document.getElementById("summary-grid");
  const metrics = snapshot?.metrics || {};
  const summaryCards = summaryKeys.map(([key, label, unit]) => {
    const temperature = key === "heat_sink_temperature" ? numValue(metrics[key]) : null;
    const thermalClass = temperature !== null && temperature >= THERMAL_CRITICAL_C
      ? " thermal-critical"
      : temperature !== null && temperature >= THERMAL_WARNING_C ? " thermal-warning" : "";
    const detail = key === "heat_sink_temperature" && temperature !== null
      ? temperature >= THERMAL_CRITICAL_C ? "Critical - reduce load" : temperature >= THERMAL_WARNING_C ? "Warning - check cooling" : "Thermal state normal"
      : titleCase(key);
    return `
    <article class="metric-card${thermalClass}">
      <span>${label}</span>
      <strong>${formatMetric(metrics[key], unit)}</strong>
      <small>${detail}</small>
    </article>
  `;
  });
  summaryCards.splice(9, 0, renderVoltageSummaryCard(metrics));
  if (container.children.length !== summaryCards.length) {
    container.innerHTML = summaryCards.join("");
  } else {
    summaryCards.forEach((html, index) => {
      const card = container.children[index];
      if (state.summaryCardHtml[index] === html) return;
      const template = document.createElement("template");
      template.innerHTML = html.trim();
      const updated = template.content.firstElementChild;
      card.className = updated.className;
      Array.from(updated.children).forEach((child, childIndex) => {
        const current = card.children[childIndex];
        if (!current || current.outerHTML !== child.outerHTML) {
          if (current) current.replaceWith(child.cloneNode(true));
          else card.appendChild(child.cloneNode(true));
        }
      });
    });
  }
  state.summaryCardHtml = summaryCards;
  document.getElementById("sample-time").textContent = snapshot?.collected_at || "Waiting for data...";
  updateBatteryPanel(snapshot);
  renderSystemOverview(snapshot);
  evaluateRuntimeEvents(snapshot);
  renderNotifications();
}

function renderVoltageSummaryCard(metrics) {
  return `
    <article class="metric-card voltage-card">
      <span>AC Voltage</span>
      <div class="voltage-readouts">
        <div class="voltage-readout">
          <em>Grid</em>
          <strong>${formatMetric(metrics.grid_voltage, "V")}</strong>
        </div>
        <div class="voltage-readout">
          <em>Inverter</em>
          <strong>${formatMetric(metrics.ac_output_voltage, "V")}</strong>
        </div>
      </div>
      <small>Grid / output voltage</small>
    </article>
  `;
}

function updateBatteryPanel(snapshot) {
  const metrics = snapshot?.metrics || {};
  const rated = snapshot?.static_info?.rated_information || {};
  const alerts = snapshot?.alerts || {};
  const batteryProfile = state.batteryProfile || {};
  const profileComputed = batteryProfile.computed || {};
  const voltage = numValue(metrics.battery_voltage);
  const chargeCurrent = numValue(metrics.battery_charging_current);
  const dischargeCurrent = numValue(metrics.battery_discharge_current);
  const chargePower = numValue(metrics.battery_charge_power ?? metrics.battery_charging_power) ?? (voltage !== null && chargeCurrent !== null ? voltage * chargeCurrent : null);
  const dischargePower = numValue(metrics.battery_discharge_power) ?? (voltage !== null && dischargeCurrent !== null ? voltage * dischargeCurrent : null);
  const socValue = numValue(metrics.battery_capacity);
  const soc = socValue ?? 0;
  const circumference = 301.44;
  const offset = circumference - ((Math.max(0, Math.min(100, soc)) / 100) * circumference);
  document.getElementById("battery-ring").style.strokeDashoffset = String(offset);
  document.getElementById("battery-percent").textContent = socValue !== null ? formatPercent(soc) : "n/a";
  document.getElementById("battery-voltage").textContent = formatMetric(metrics.battery_voltage, "V");
  document.getElementById("battery-charge-current").textContent = formatMetric(metrics.battery_charging_current, "A");
  document.getElementById("battery-charge-power").textContent = chargePower === null ? "n/a" : formatWatts(chargePower, { wattsOnly: true });
  document.getElementById("battery-discharge-current").textContent = formatMetric(metrics.battery_discharge_current, "A");
  document.getElementById("battery-discharge-power").textContent = dischargePower === null ? "n/a" : formatWatts(dischargePower, { wattsOnly: true });
  const batteryTargetsLabel = document.getElementById("battery-targets-label");
  const cutoffCapacity = rated.battery_cutoff_capacity ?? metrics.battery_cutoff_capacity;
  const rechargeCapacity = rated.battery_recharge_capacity ?? metrics.battery_recharge_capacity;
  const redischargeCapacity = rated.battery_redischarge_capacity ?? metrics.battery_redischarge_capacity;
  const capacityTargets = [cutoffCapacity, rechargeCapacity, redischargeCapacity]
    .map((value) => numValue(value))
    .filter((value) => value !== null);
  if (capacityTargets.length) {
    if (batteryTargetsLabel) batteryTargetsLabel.textContent = "Cutoff / Grid / Discharge";
    document.getElementById("battery-targets").textContent =
      `${formatMetric(cutoffCapacity, "%")} / ${formatMetric(rechargeCapacity, "%")} / ${formatMetric(redischargeCapacity, "%")}`;
  } else {
    if (batteryTargetsLabel) batteryTargetsLabel.textContent = "Cutoff / Bulk / Float";
    document.getElementById("battery-targets").textContent =
      `${formatMetric(rated.battery_cutoff_voltage ?? metrics.battery_cutoff_voltage, "V")} / ${formatMetric(rated.battery_bulk_voltage ?? metrics.battery_bulk_voltage, "V")} / ${formatMetric(rated.battery_float_voltage ?? metrics.battery_float_voltage, "V")}`;
  }
  document.getElementById("battery-mode").textContent = describeOperatingMode(alerts.mode);

  const battTimeLabel = document.getElementById("battery-time-label");
  const battTimeValue = document.getElementById("battery-time-value");
  const profileEnergyKwh = numValue(profileComputed.estimated_pack_energy_kwh);
  const profileAh = numValue(batteryProfile.total_ah);
  const nominalVoltage = numValue(rated.battery_nominal_voltage) || numValue(metrics.battery_nominal_voltage) || numValue(profileComputed.nominal_pack_voltage) || voltage || 48;
  const packWhEstimate = profileEnergyKwh && profileEnergyKwh > 0
    ? profileEnergyKwh * 1000
    : (profileAh && nominalVoltage ? profileAh * nominalVoltage : null);
  const netBatteryPower = (chargePower || 0) - (dischargePower || 0);
  const cutoffSoc = numValue(cutoffCapacity) ?? numValue(batteryProfile.daily_reserve_soc_percent) ?? 10;
  const targetSoc = numValue(batteryProfile.daily_target_max_soc_percent) ?? 100;
  if (packWhEstimate && socValue !== null && netBatteryPower <= -ACTIVE_BATTERY_POWER_THRESHOLD && soc > cutoffSoc) {
    const usableWh = ((soc - cutoffSoc) / 100) * packWhEstimate;
    const hoursLeft = usableWh / Math.abs(netBatteryPower);
    battTimeLabel.textContent = "Time to Empty";
    battTimeValue.textContent = formatDuration(hoursLeft);
  } else if (packWhEstimate && socValue !== null && netBatteryPower >= ACTIVE_BATTERY_POWER_THRESHOLD && soc < targetSoc) {
    const remainingWh = ((targetSoc - soc) / 100) * packWhEstimate;
    const hoursLeft = remainingWh / netBatteryPower;
    battTimeLabel.textContent = targetSoc >= 100 ? "Time to Full" : `Time to ${targetSoc}%`;
    battTimeValue.textContent = formatDuration(hoursLeft);
  } else {
    battTimeLabel.textContent = packWhEstimate ? "Battery Flow" : "Battery Estimate";
    battTimeValue.textContent = Math.abs(netBatteryPower) >= ACTIVE_BATTERY_POWER_THRESHOLD ? formatWatts(netBatteryPower, { wattsOnly: true }) : "Idle";
  }
}

function renderSystemOverview(snapshot) {
  const metrics = snapshot?.metrics || {};
  const mt = String(metrics.machine_type ?? "");
  const osp = String(metrics.output_source_priority ?? "");
  const csp = String(metrics.charger_source_priority ?? "");
  const air = String(metrics.ac_input_range ?? "");
  document.getElementById("system-list").innerHTML = `
    <dt>Inverter Model</dt><dd>${snapshot?.static_info?.model_name || snapshot?.static_info?.model_id || "n/a"}</dd>
    <dt>Firmware</dt><dd>${snapshot?.static_info?.firmware_version || "n/a"}</dd>
    <dt>Machine Type</dt><dd>${MACHINE_TYPE_LABELS[mt] || mt || "n/a"}</dd>
    <dt>Output Source Priority</dt><dd>${OUTPUT_SOURCE_LABELS[osp] || osp || "n/a"}</dd>
    <dt>Charger Source Priority</dt><dd>${CHARGER_SOURCE_LABELS[csp] || csp || "n/a"}</dd>
    <dt>AC Input Range</dt><dd>${AC_INPUT_RANGE_LABELS[air] || air || "n/a"}</dd>
  `;
}

function renderAlerts(snapshot) {
  const alerts = snapshot?.alerts || {};
  const metrics = snapshot?.metrics || {};
  const activeAlerts = Object.entries(alerts).filter(([key, value]) => isActionableAlert(key, value));
  document.getElementById("alert-list").innerHTML = activeAlerts.length
    ? activeAlerts.map(([key, value]) => `<dt>${titleCase(key)}</dt><dd>${humanizeAlertValue(key, value, metrics)}</dd>`).join("")
    : "<dt>Status</dt><dd>No active warnings</dd>";
  const staleChip = document.getElementById("stale-chip");
  if (snapshot?.stale) {
    staleChip.textContent = "Stale data";
    staleChip.className = "chip chip-danger";
  } else {
    staleChip.textContent = "Live";
    staleChip.className = "chip chip-ok";
  }
  renderNotifications();
}

function renderGridImportTariffs(summary) {
  if (!Array.isArray(summary?.tariffs)) return '<small>Tariff breakdown unavailable</small>';
  const rows = summary.tariffs.map((tariff) => [tariff.label || tariff.id, tariff.kwh]);
  if (Number(summary.unpriced_grid_import_kwh) > 0) rows.push(["Unclassified", summary.unpriced_grid_import_kwh]);
  if (!rows.length) return '<small>No pricing tariffs configured</small>';
  return `<dl class="grid-import-tariffs" aria-label="Grid import by pricing tariff">${rows
    .map(([label, kwh]) => `<div><dt>${escapeHtml(label)}</dt><dd>${formatEnergy(kwh)}</dd></div>`)
    .join("")}</dl>`;
}

function renderTotals(totals, context = {}) {
  const entries = Object.entries(totals || {});
  const load = Number(totals?.load_consumed || 0);
  const pv = Number(totals?.pv_produced || 0);
  const solarCoverage = load > 0 ? Math.min((pv / load) * 100, 999) : 0;
  const batteryShift = Number(totals?.battery_discharge || 0) - Number(totals?.battery_charge || 0);
  const windowLabel = context?.period === "today" ? "Today since 00:00" : "Last 24 hours";

  document.getElementById("totals-grid").innerHTML = [
    ...entries.map(([key, value]) => `
      <article class="metric-card total-card">
        <span>${totalLabels[key] || titleCase(key)}</span>
        <strong>${formatEnergy(value)}</strong>
        <small>${windowLabel}</small>
        ${key === "grid_imported" ? renderGridImportTariffs(context.grid_import_cost) : ""}
      </article>
    `),
    `
      <article class="metric-card total-card accent-card">
        <span>Solar Coverage</span>
        <strong>${solarCoverage.toFixed(1)}%</strong>
        <small>PV produced vs load consumed</small>
      </article>
    `,
    `
      <article class="metric-card total-card accent-card-alt">
        <span>Battery Shift</span>
        <strong>${formatEnergy(batteryShift)}</strong>
        <small>Discharge minus charge</small>
      </article>
    `,
  ].join("");
}

function renderNightTariffAutomation(data) {
  state.nightTariffAutomation = data;
  const config = data?.config || {};
  const runtime = data?.runtime || {};
  const lastRuns = runtime.last_runs || {};
  const isAdmin = state.session?.role === "admin";

  const applyCurrentButton = document.getElementById("night-tariff-apply-current");
  if (applyCurrentButton) applyCurrentButton.disabled = !isAdmin || state.chargingCurrentInFlight;

  const enabledSelect = document.getElementById("night-tariff-enabled");
  const summerInput = document.getElementById("night-tariff-summer-time");
  const winterInput = document.getElementById("night-tariff-winter-time");
  const nightOutputPrioritySelect = document.getElementById("night-tariff-night-output-priority");
  const nightChargerPrioritySelect = document.getElementById("night-tariff-night-charger-priority");
  const nightAcCurrentSelect = document.getElementById("night-tariff-night-ac-current");
  const summerRevertInput = document.getElementById("night-tariff-summer-revert-time");
  const winterRevertInput = document.getElementById("night-tariff-winter-revert-time");
  const morningOutputPrioritySelect = document.getElementById("night-tariff-morning-output-priority");
  const morningChargerPrioritySelect = document.getElementById("night-tariff-morning-charger-priority");
  const weatherEnabledSelect = document.getElementById("night-tariff-weather-enabled");
  const weatherLocationSelect = document.getElementById("night-tariff-weather-location");
  const weatherCustomInput = document.getElementById("night-tariff-weather-custom");
  const weatherCloudInput = document.getElementById("night-tariff-weather-cloud");
  const weatherPrecipitationInput = document.getElementById("night-tariff-weather-precipitation");
  const weatherSunshineInput = document.getElementById("night-tariff-weather-sunshine");
  const weatherFailurePolicySelect = document.getElementById("night-tariff-weather-failure-policy");
  const weatherCheckButton = document.getElementById("night-tariff-weather-check");
  const saveButton = document.getElementById("night-tariff-save");
  const secretInput = document.querySelector("#night-tariff-form input[name='action_secret']");
  const shouldHydrateForm = !state.nightTariffFormDirty && !state.nightTariffFormHasFocus;

  if (shouldHydrateForm) {
    renderNightAcCurrentOptions(config.night_ac_charging_current || 30);
    if (enabledSelect) enabledSelect.value = String(Boolean(config.enabled));
    if (summerInput) summerInput.value = String(config.summer_trigger_time || "23:00");
    if (winterInput) winterInput.value = String(config.winter_trigger_time || "22:00");
    if (nightOutputPrioritySelect) nightOutputPrioritySelect.value = String(config.night_output_source_priority || "0");
    if (nightChargerPrioritySelect) nightChargerPrioritySelect.value = String(config.night_charger_source_priority || "0");
    if (nightAcCurrentSelect) nightAcCurrentSelect.value = String(config.night_ac_charging_current || 30);
    if (summerRevertInput) summerRevertInput.value = String(config.summer_revert_time || "07:00");
    if (winterRevertInput) winterRevertInput.value = String(config.winter_revert_time || "07:00");
    if (morningOutputPrioritySelect) morningOutputPrioritySelect.value = String(config.morning_output_source_priority || "1");
    if (morningChargerPrioritySelect) morningChargerPrioritySelect.value = String(config.morning_charger_source_priority || "1");
    if (weatherEnabledSelect) weatherEnabledSelect.value = String(Boolean(config.weather_aware_enabled));
    renderWeatherLocationOptions(config.weather_location || "Sofia, Bulgaria");
    if (weatherCloudInput) weatherCloudInput.value = String(config.weather_cloud_threshold_percent ?? 70);
    if (weatherPrecipitationInput) weatherPrecipitationInput.value = String(config.weather_precipitation_threshold_percent ?? 60);
    if (weatherSunshineInput) weatherSunshineInput.value = String(config.weather_sunshine_threshold_hours ?? 3);
    if (weatherFailurePolicySelect) weatherFailurePolicySelect.value = String(config.weather_failure_policy || "skip");
    const providerSelect = document.getElementById("night-tariff-weather-provider");
    if (providerSelect) providerSelect.value = config.weather_provider || "wttr";
    for (const name of ["weather_refresh_interval_minutes", "weather_pre_night_minutes"]) {
      const input = document.querySelector(`[name="${name}"]`);
      if (input) { input.value = String(config[name] ?? (name === "weather_pre_night_minutes" ? 5 : 90)); input.disabled = !isAdmin; }
    }
  }
  if (enabledSelect) enabledSelect.disabled = !isAdmin;
  const providerSelect = document.getElementById("night-tariff-weather-provider");
  if (providerSelect) providerSelect.disabled = !isAdmin;
  if (summerInput) summerInput.disabled = !isAdmin;
  if (winterInput) winterInput.disabled = !isAdmin;
  if (nightOutputPrioritySelect) nightOutputPrioritySelect.disabled = !isAdmin;
  if (nightChargerPrioritySelect) nightChargerPrioritySelect.disabled = !isAdmin;
  if (nightAcCurrentSelect) nightAcCurrentSelect.disabled = !isAdmin;
  if (summerRevertInput) summerRevertInput.disabled = !isAdmin;
  if (winterRevertInput) winterRevertInput.disabled = !isAdmin;
  if (morningOutputPrioritySelect) morningOutputPrioritySelect.disabled = !isAdmin;
  if (morningChargerPrioritySelect) morningChargerPrioritySelect.disabled = !isAdmin;
  if (weatherEnabledSelect) weatherEnabledSelect.disabled = !isAdmin;
  if (weatherLocationSelect) weatherLocationSelect.disabled = !isAdmin;
  if (weatherCustomInput) weatherCustomInput.disabled = !isAdmin;
  if (weatherCloudInput) weatherCloudInput.disabled = !isAdmin;
  if (weatherPrecipitationInput) weatherPrecipitationInput.disabled = !isAdmin;
  if (weatherSunshineInput) weatherSunshineInput.disabled = !isAdmin;
  if (weatherFailurePolicySelect) weatherFailurePolicySelect.disabled = !isAdmin;
  if (weatherCheckButton) weatherCheckButton.disabled = !isAdmin;
  if (saveButton) saveButton.disabled = !isAdmin;
  if (secretInput) secretInput.disabled = !isAdmin;
  const chargeNowBtn = document.getElementById("night-tariff-charge-now");
  const stopChargingBtn = document.getElementById("night-tariff-stop-charging");
  if (chargeNowBtn) chargeNowBtn.disabled = !isAdmin;
  if (stopChargingBtn) stopChargingBtn.disabled = !isAdmin;

  const statusCards = document.getElementById("automation-status-cards");
  const extraStatusCards = document.getElementById("automation-status-extra");
  const commandPreview = document.getElementById("night-tariff-command-preview");
  const lastNight = lastRuns.night_start || {};
  const lastMorning = lastRuns.morning_revert || {};
  const cards = [
    ["Current Season", runtime.is_summer_time ? "Summer time" : "Winter time"],
    ["Night Trigger", runtime.active_night_trigger_time || "n/a"],
    ["Morning Trigger", runtime.active_morning_trigger_time || "n/a"],
    ["Timezone", runtime.timezone || "Europe/Sofia"],
    ["Next Night Trigger", runtime.next_night_trigger_local || "n/a"],
    ["Next Morning Trigger", runtime.next_morning_trigger_local || "n/a"],
    ["Pending Recovery", runtime.pending_revert_at || "None"],
    ["Recovery Retry", runtime.revert_retry_at || "None"],
    ["Weather Gate", config.weather_aware_enabled ? "Enabled" : "Disabled"],
    ["Forecast Location", config.weather_location || "Sofia, Bulgaria"],
    ["Next Forecast Refresh", runtime.next_weather_refresh_local || "n/a"],
    ["Last Night Run", lastNight.last_run_at_local || "Never"],
    ["Last Night Status", lastNight.last_status || "n/a"],
    ["Last Morning Run", lastMorning.last_run_at_local || "Never"],
    ["Last Morning Status", lastMorning.last_status || "n/a"],
  ];
  const renderCards = (entries) => entries
      .map(([label, value]) => `<article class="stat-card"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></article>`)
      .join("");
  const primaryLabels = new Set(["Next Night Trigger", "Next Morning Trigger", "Pending Recovery", "Weather Gate", "Last Night Status", "Last Morning Status"]);
  if (statusCards) statusCards.innerHTML = renderCards(cards.filter(([label]) => primaryLabels.has(label)));
  if (extraStatusCards) extraStatusCards.innerHTML = renderCards(cards.filter(([label]) => !primaryLabels.has(label)));
  
  const statusMessage = document.getElementById("night-tariff-status-message");
  if (statusMessage && runtime.current_status_message) {
    statusMessage.textContent = runtime.current_status_message;
  }
  const acCurrentMessage = document.getElementById("night-tariff-ac-current-message");
  if (acCurrentMessage) {
    const configuredNightAcCurrent = Number(config.night_ac_charging_current || 30);
    acCurrentMessage.textContent = `Configured Night AC Charging Current: ${configuredNightAcCurrent} A`;
  }
  
  renderNightTariffActionLog(lastRuns);
  renderWeatherForecastStatus(runtime.last_weather_check || null);
  updateWeatherRequestPreview(runtime.weather_request_url);
  
  if (commandPreview) {
    updateNightTariffCommandPreviewFromForm();
  }
}

function renderNightTariffActionLog(lastRuns) {
  const container = document.getElementById("night-tariff-action-log");
  if (!container) return;
  const entries = [];
  for (const [key, run] of Object.entries(lastRuns || {})) {
    if (!run || !run.last_run_at_local) continue;
    const label = ({night_start: "Night Trigger", morning_revert: "Morning Revert", charge_now: "Manual Start", stop_charging: "Manual Stop"})[key] || escapeHtml(key);
    const statusClass = ["success", "skipped_good_weather"].includes(run.last_status) ? "chip-ok" : "chip-warn";
    const commands = (run.commands || []).map(c => {
      const ack = String(c.response || "").toUpperCase();
      const succeeded = c.status === "success";
      const icon = succeeded ? "\u2705" : "\u274C";
      const result = c.error ? `${ack || "ERROR"}: ${c.error}` : ack;
      return `<span style="margin-right:0.5rem;">${icon} <code>${escapeHtml(c.command)}</code> \u2192 <strong>${escapeHtml(result)}</strong></span>`;
    }).join("");
    const time = run.last_run_at_local ? new Date(run.last_run_at_local).toLocaleString() : "Unknown";
    const errorLine = run.last_error ? `<div style="color:var(--color-danger);margin-top:0.25rem;">Error: ${escapeHtml(run.last_error)}</div>` : "";
    const weather = run.weather || null;
    const weatherLine = weather
      ? `<div style="margin-top:0.35rem;font-size:0.8rem;color:var(--color-text-secondary);">Forecast: ${escapeHtml(weather.available ? `${weather.description || "available"}; ${weather.decision || "n/a"}` : weather.error || "unavailable")}</div>`
      : "";
    const positive = ["success", "skipped_good_weather"].includes(run.last_status);
    entries.push({ time: run.last_run_at_local, html: `<div style="padding:0.5rem 0.75rem;margin-bottom:0.5rem;background:var(--color-surface);border-radius:0.25rem;border-left:4px solid ${positive ? 'var(--color-ok, #4caf50)' : 'var(--color-danger, #f44336)'};"><div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap;"><strong>${label}</strong><span class="chip ${statusClass}" style="font-size:0.75rem;">${escapeHtml(run.last_status)}</span><span style="font-size:0.8rem;color:var(--color-text-secondary);">${escapeHtml(time)}</span></div><div style="margin-top:0.35rem;font-size:0.85rem;">${commands}</div>${weatherLine}${errorLine}</div>` });
  }
  if (entries.length === 0) {
    container.innerHTML = '<p style="font-size:0.85rem;color:var(--color-text-secondary);">No automation actions executed yet.</p>';
    return;
  }
  entries.sort((a, b) => (b.time || "").localeCompare(a.time || ""));
  container.innerHTML = entries.map(e => e.html).join("");
}

function updateNightTariffCommandPreviewFromForm() {
  const outputCommands = { "0": "POP00", "1": "POP01", "2": "POP02" };
  const chargerCommands = { "0": "PCP00", "1": "PCP01", "2": "PCP02", "3": "PCP03" };
  const outputSelect = document.getElementById("night-tariff-night-output-priority");
  const chargerSelect = document.getElementById("night-tariff-night-charger-priority");
  const acCurrentSelect = document.getElementById("night-tariff-night-ac-current");
  const commandPreview = document.getElementById("night-tariff-command-preview");
  if (!outputSelect || !chargerSelect || !acCurrentSelect || !commandPreview) return;
  const outputCommand = outputCommands[String(outputSelect.value || "0")] || "POP00";
  const chargerCommand = chargerCommands[String(chargerSelect.value || "0")] || "PCP00";
  const acCurrent = Number(acCurrentSelect.value || 30);
  const commandWidth = Number(state.nightTariffAutomation?.runtime?.utility_charging_command_width || 3);
  const acCurrentCommand = `MUCHGC${String(acCurrent).padStart(commandWidth, "0")}`;
  const outputLabel = OUTPUT_SOURCE_LABELS[String(outputSelect.value || "0")] || "Unknown output priority";
  const chargerLabel = CHARGER_SOURCE_LABELS[String(chargerSelect.value || "0")] || "Unknown charger priority";
  commandPreview.textContent = `Next night trigger command preview: ${outputCommand} (${outputLabel}) + ${chargerCommand} (${chargerLabel}) + ${acCurrentCommand} (${acCurrent}A)`;
}

function renderStats(data) {
  const metrics = data.metrics || {};
  const entries = prioritizeMetricEntries(
    metrics,
    [
      ...statHighlights.map(([key]) => key),
      "heat_sink_temperature",
      "battery_charge_power",
      "battery_discharge_power",
    ],
    10,
  );
  document.getElementById("stats-list").innerHTML = entries.slice(0, 10)
    .map(([key, value]) => `<dt>${titleCase(key)}</dt><dd>min ${value.min} / avg ${value.avg} / max ${value.max}</dd>`)
    .join("") || "<dt>History</dt><dd>No data yet</dd>";

  document.getElementById("stats-cards").innerHTML = statHighlights.map(([key, label]) => {
    const value = metrics[key];
    return `
      <article class="stat-card">
        <span>${label}</span>
        <strong>${value ? `${value.avg} avg` : "n/a"}</strong>
        <small>${value ? `min ${value.min} / max ${value.max}` : "Waiting for history"}</small>
      </article>
    `;
  }).join("");
}

function renderConfig(config) {
  const previousInterval = liveRefreshIntervalMs();
  state.systemStatus = { ...state.systemStatus, ...config };
  state.config = { ...state.config, ...config };
  renderRefreshCadence();
  if (state.currentPollTimer && previousInterval !== liveRefreshIntervalMs()) startCurrentPollingFallback();
  const quickSelect = document.getElementById("quick-interval");
  if (quickSelect) quickSelect.value = String(state.config.scan_interval);
  document.getElementById("https-chip").textContent = state.config.https_enabled ? `HTTPS :${state.config.https_port}` : "HTTP";
  renderNotifications();
}

function updateSessionState(session) {
  state.session = session;
  const loginForm = document.getElementById("login-form");
  const summary = document.getElementById("session-summary");
  const label = document.getElementById("session-user-label");
  if (session.authenticated) {
    loginForm.classList.add("hidden");
    summary.classList.remove("hidden");
    label.textContent = `${session.username} · ${session.role}`;
  } else {
    loginForm.classList.remove("hidden");
    summary.classList.add("hidden");
    label.textContent = "Guest";
  }
}

function renderNotifications() {
  const snapshot = state.latestSnapshot || {};
  const metrics = snapshot?.metrics || {};
  const alerts = Object.entries(snapshot?.alerts || {}).filter(([key, value]) => isActionableAlert(key, value));
  const notifications = [];
  state.recentEvents.forEach((event) => {
    notifications.push({
      title: event.title,
      detail: event.detail,
      meta: formatRuntimeEventTime(event.timestamp),
      kind: event.kind,
    });
  });
  if (state.systemStatus?.last_error) {
    notifications.push({
      title: "Backend polling error",
      detail: state.systemStatus.last_error,
      kind: "error",
    });
  }
  if (snapshot?.stale) {
    notifications.push({
      title: "Live data is stale",
      detail: "The dashboard is showing the last known sample because polling did not refresh cleanly.",
      kind: "error",
    });
  }
  alerts.forEach(([key, value]) => {
    notifications.push({
      title: key.toLowerCase() === "warnings" ? warningNotificationTitle(value) : titleCase(key),
      detail: humanizeAlertValue(key, value, metrics),
      kind: "alert",
    });
  });

  const persistentEvents = state.alertEvents || [];
  const undismissed = persistentEvents.filter((e) => !e.dismissed);
  const activePersistent = undismissed.filter((e) => !e.resolved_at);
  const resolvedPersistent = undismissed.filter((e) => e.resolved_at);
  const notice = window.LumitraceCommunity?.notice();
  const totalCount = notifications.length + activePersistent.length + (notice ? 1 : 0);
  const countEl = document.getElementById("notification-count");
  const button = document.getElementById("notification-toggle");
  const list = document.getElementById("notification-list");
  countEl.textContent = String(totalCount);
  button.classList.toggle("is-alerting", totalCount > 0);

  let html = "";

  if (notifications.length) {
    html += notifications.map((item) => `
      <article class="notification-item ${item.kind}">
        <strong>${item.title}</strong>
        ${item.meta ? `<time>${item.meta}</time>` : ""}
        <small>${item.detail}</small>
      </article>
    `).join("");
  }

  if (activePersistent.length) {
    html += `<div class="notification-divider">Active Incidents</div>`;
    html += activePersistent.map((evt) => {
      const ts = evt.created_at ? new Date(evt.created_at).toLocaleString() : "";
      const severityClass = evt.severity === "error" ? "error" : evt.severity === "info" ? "info" : "warn";
      return `
        <article class="notification-item ${severityClass}">
          <div class="notification-item-header">
            <strong>${evt.title}</strong>
            <button class="dismiss-alert-btn" data-alert-id="${evt.id}" title="Dismiss">&times;</button>
          </div>
          <time>${ts}</time>
          <small>${evt.detail}</small>
          <span class="alert-status alert-status-active">${evt.severity === "error" ? "Critical" : evt.severity === "warn" ? "Warning" : "Information"} - active</span>
        </article>`;
    }).join("");
  }
  if (resolvedPersistent.length) {
    html += `<div class="notification-divider">Recent Event Log</div>`;
    html += resolvedPersistent.map((evt) => {
      const ts = evt.created_at ? new Date(evt.created_at).toLocaleString() : "";
      const resolved = new Date(evt.resolved_at).toLocaleString();
      const severityClass = evt.severity === "error" ? "error" : evt.severity === "info" ? "info" : "warn";
      return `
        <article class="notification-item ${severityClass}">
          <div class="notification-item-header">
            <strong>${evt.title}</strong>
            <button class="dismiss-alert-btn" data-alert-id="${evt.id}" title="Dismiss">&times;</button>
          </div>
          <time>Started ${ts}</time>
          <small>${evt.detail}</small>
          <span class="alert-status alert-resolved">Resolved ${resolved}</span>
        </article>`;
    }).join("");
  }
  if (undismissed.length) {
    html += `<button class="dismiss-all-btn" id="dismiss-all-alerts">Dismiss All</button>`;
  }

  if (notice) {
    html += `<article class="notification-item">
      <strong>Software news</strong>
      <a class="cta-link" href="/about">${notice}</a>
    </article>`;
  }

  if (!html) {
    html = `
      <article class="notification-empty">
        <strong>No active alerts</strong>
        <small>The inverter, polling loop, and dashboard are currently quiet.</small>
      </article>
    `;
  }

  list.innerHTML = html;
}

function drawTrendChart() {
  const chart = document.getElementById("trend-chart");
  if (document.hidden || !chart || chart.getClientRects().length === 0) return;
  const width = 800;
  const height = 240;
  const padTop = 18;
  const padBottom = 34;
  const padLeft = 58;
  const padRight = 18;
  const history = state.history.slice(-Math.max(10, Number(state.trendWindow) || 60));
  if (!history.length) {
    chart.innerHTML = "";
    updateTrendLegend([], null);
    return;
  }
  const chartHasMetric = (key) => history.some((sample) => Object.prototype.hasOwnProperty.call(sample.metrics || {}, key));
  const pvSeries = [
    { key: "pv_total_power", label: "PV Total", color: "var(--pv)", cls: "pv-total" },
    { key: "pv_power", label: "PV1", color: "var(--pv-1)", cls: "pv1" },
    { key: "pv2_power", label: "PV2", color: "var(--pv-2)", cls: "pv2" },
  ].filter((item) => chartHasMetric(item.key));
  const flowSeries = [
    ...pvSeries.filter((item) => item.key === "pv_total_power"),
    { key: "ac_output_active_power", label: "Load", color: "var(--load)", cls: "load" },
    { key: "grid_power", label: "Grid", color: "var(--grid)", cls: "grid" },
    { key: "battery_discharge_power", label: "Batt Discharge", color: "var(--batt)", cls: "batt" },
    { key: "battery_charge_power", label: "Batt Charge", color: "var(--batt-charge)", cls: "batt-charge" },
  ].filter((item) => chartHasMetric(item.key));
  let series = flowSeries;
  if (state.trendView === "generation") {
    series = pvSeries;
  } else if (state.trendView === "battery") {
    series = flowSeries.filter((item) => item.key === "battery_discharge_power" || item.key === "battery_charge_power");
  } else if (state.trendView === "load-grid") {
    series = flowSeries.filter((item) => item.key === "ac_output_active_power" || item.key === "grid_power");
  }
  if (!series.length) {
    chart.innerHTML = "";
    updateTrendLegend([], null);
    return;
  }
  const maxValue = Math.max(1, ...history.flatMap((sample) => series.map((item) => Number(sample.metrics?.[item.key] || 0))));
  const drawableHeight = height - padTop - padBottom;
  const drawableWidth = width - padLeft - padRight;

  // Y-axis scale labels and horizontal grid
  const gridSteps = [0, 0.25, 0.5, 0.75, 1];
  const horizontalGrid = gridSteps.map((ratio) => {
    const y = padTop + (1 - ratio) * drawableHeight;
    const val = Math.round(maxValue * ratio);
    const label = val >= 1000 ? `${(val / 1000).toFixed(1)}k` : `${val}`;
    return `<line x1="${padLeft}" y1="${y}" x2="${width - padRight}" y2="${y}" class="trend-grid-line" />`
      + `<text x="${padLeft - 6}" y="${y + 4}" text-anchor="end" class="trend-axis-label">${label}</text>`;
  }).join("");

  // X-axis time labels
  const desiredTimeLabels = Math.min(4, Math.max(2, Math.floor(history.length / 12)));
  const verticalStep = Math.max(1, Math.ceil(history.length / desiredTimeLabels));
  let verticalGrid = "";
  for (let index = 0; index < history.length; index += verticalStep) {
    const x = padLeft + (index / Math.max(history.length - 1, 1)) * drawableWidth;
    verticalGrid += `<line x1="${x}" y1="${padTop}" x2="${x}" y2="${height - padBottom}" class="trend-grid-line trend-grid-vertical" />`;
    const ts = history[index]?.collected_at;
    if (ts) {
      const timePart = ts.includes("T") ? ts.split("T")[1]?.substring(0, 5) : ts.substring(11, 16);
      if (timePart) {
        verticalGrid += `<text x="${x}" y="${height - padBottom + 20}" text-anchor="middle" class="trend-axis-label trend-time-label">${timePart}</text>`;
      }
    }
  }

  // Unit label
  const unitLabel = `<text x="${padLeft - 6}" y="${padTop - 3}" text-anchor="end" class="trend-axis-label" style="font-weight:600;">W</text>`;

  const seriesMarkup = series.map((seriesItem) => {
    const points = history.map((sample, index) => {
      const x = padLeft + (index / Math.max(history.length - 1, 1)) * drawableWidth;
      const y = padTop + (1 - (Number(sample.metrics?.[seriesItem.key] || 0) / maxValue)) * drawableHeight;
      return `${x},${y}`;
    }).join(" ");
    return `<polyline fill="none" stroke="${seriesItem.color}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" points="${points}" />`;
  }).join("");

  chart.setAttribute("viewBox", `0 0 ${width} ${height}`);
  chart.innerHTML = `
    <g class="trend-grid">${horizontalGrid}${verticalGrid}</g>
    ${unitLabel}
    ${seriesMarkup}
  `;

  // Update legend with live values
  const latest = history[history.length - 1]?.metrics || {};
  updateTrendLegend(series, latest);
}

function updateTrendLegend(series, metrics) {
  const legend = document.getElementById("trend-legend");
  if (!legend) return;
  legend.innerHTML = series.map((s) => {
    const val = metrics ? Number(metrics[s.key] || 0) : null;
    const valStr = val !== null ? formatWatts(val) : "--";
    return `<span class="trend-legend-item"><i class="legend-dot ${s.cls}"></i><span class="trend-legend-label">${s.label}</span><strong class="trend-legend-val">${valStr}</strong></span>`;
  }).join("");
}

async function refreshCurrent() {
  if (state.currentRefreshInFlight) return;
  state.currentRefreshInFlight = true;
  try {
    const snapshot = await api("/api/v1/inverter/current");
    handleLiveSnapshot(snapshot, "api");
  } catch (error) {
    const label = document.getElementById("sample-time");
    if (label) label.textContent = `Connection interrupted. Last sample: ${state.latestSnapshot?.collected_at || "none"}. Retrying...`;
    throw error;
  } finally {
    state.currentRefreshInFlight = false;
  }
}

async function refreshStatistics() {
  const stats = await api("/api/v1/inverter/statistics?hours=24");
  renderStats(stats);
}

async function refreshTotals() {
  const totals = await api("/api/v1/inverter/totals/today");
  renderTotals(totals.energy_kwh || {}, totals);
}

async function refreshBatteryContext() {
  try {
    const status = await api("/api/v1/bms/status");
    state.batteryProfile = status.battery_profile || null;
  } catch {
    state.batteryProfile = await api("/api/v1/battery/profile").catch(() => null);
  }
  if (state.latestSnapshot) updateBatteryPanel(state.latestSnapshot);
}

async function refreshConfig() {
  const status = await api("/api/v1/system/status");
  renderConfig(status);
  return status;
}

async function refreshNightTariffAutomation() {
  try {
    const automation = await api("/api/v1/automation/night-tariff");
    renderNightTariffAutomation(automation);
  } catch (error) {
    const statusEl = document.getElementById("night-tariff-status");
    if (statusEl) { statusEl.style.display = "block"; statusEl.textContent = error.message; }
  }
}

async function refreshNightTariffCurrentOptions() {
  try {
    const payload = await api("/api/v1/inverter/settings/charging-current-options");
    state.nightAcChargingCurrentOptions = normalizeNightAcCurrentOptions(payload.max_utility_charging_current_options || []);
  } catch {
    state.nightAcChargingCurrentOptions = [];
  }
  if (state.nightTariffAutomation && !state.nightTariffFormDirty && !state.nightTariffFormHasFocus) {
    renderNightTariffAutomation(state.nightTariffAutomation);
  }
}

async function refreshNightTariffWeatherLocations() {
  try {
    const payload = await api("/api/v1/automation/night-tariff/weather-locations");
    state.weatherLocations = Array.isArray(payload.locations) ? payload.locations : [];
  } catch {
    state.weatherLocations = [];
  }
  if (state.nightTariffAutomation && !state.nightTariffFormDirty && !state.nightTariffFormHasFocus) {
    renderNightTariffAutomation(state.nightTariffAutomation);
  }
}

async function refreshSession() {
  try {
    const session = await api("/api/v1/users/me");
    updateSessionState(session);
  } catch {
    updateSessionState({ username: "guest", role: "guest", authenticated: false });
  }
}

function refreshDashboardBackgroundData(bootGeneration) {
  const stillCurrent = () => state.bootGeneration === bootGeneration;
  Promise.allSettled([
    refreshBatteryContext(),
    refreshStatistics(),
    refreshTotals(),
    refreshNightTariffAutomation(),
    fetchAlertEvents(),
  ]).then(() => {
    if (!stillCurrent()) return;
    Promise.allSettled([
      refreshNightTariffCurrentOptions(),
      refreshNightTariffWeatherLocations(),
    ]);
  });
}

function liveRefreshIntervalMs() {
  const seconds = Number(state.config?.scan_interval || 2);
  return Math.max(1000, Math.min(60000, seconds * 1000));
}

function renderRefreshCadence() {
  const chip = document.getElementById("refresh-chip");
  if (!chip) return;
  const actual = state.observedSampleIntervalSeconds;
  chip.textContent = `${state.config.scan_interval}s target${actual ? ` / ${actual.toFixed(1)}s actual` : ""}`;
  chip.title = "USB queries and retries limit the actual sample rate. Values change only when the inverter reports a change.";
}

function gridAvailability(snapshot, now = Date.now()) {
  const timestamp = Date.parse(snapshot?.collected_at);
  const maxAge = Math.max(15000, Number(state.config?.scan_interval || 2) * 3000,
    Math.min(30, Number(state.observedSampleIntervalSeconds || 0)) * 3000);
  const raw = snapshot?.metrics?.grid_voltage;
  const voltage = Number(raw);
  if (!snapshot || snapshot.stale || !Number.isFinite(timestamp) || now - timestamp > maxAge || timestamp - now > 60000 ||
      raw === null || raw === undefined || raw === "" || typeof raw === "boolean" || !Number.isFinite(voltage) || voltage < 0) {
    return { kind: "unknown", text: "Grid status unknown - no fresh voltage data" };
  }
  if (voltage < 50) return { kind: "absent", text: `Grid unavailable - ${voltage.toFixed(1)} V` };
  if (voltage < 90 || voltage > 280) return { kind: "warning", text: `Grid voltage out of range - ${voltage.toFixed(1)} V` };
  return { kind: "available", text: `Grid available - ${voltage.toFixed(1)} V` };
}

function renderGridAvailability(snapshot = state.latestSnapshot) {
  const card = document.getElementById("grid-availability");
  if (!card) return;
  const status = gridAvailability(snapshot);
  card.className = `grid-availability grid-${status.kind}`;
  if (card.textContent !== status.text) card.textContent = status.text;
  card.title = "Voltage indication: 90-280 V is shown as available; below 50 V as absent. This does not mean the inverter is using grid power or accepting the supply.";
}

function handleLiveSnapshot(snapshot, source = "api") {
  if (!snapshot) return;
  const incomingTime = Date.parse(snapshot.collected_at);
  const previousTime = Date.parse(state.latestSnapshot?.collected_at);
  if (Number.isFinite(incomingTime) && Number.isFinite(previousTime) && incomingTime < previousTime) return;
  if (incomingTime > previousTime) state.observedSampleIntervalSeconds = (incomingTime - previousTime) / 1000;
  state.latestSnapshot = snapshot;
  renderGridAvailability(snapshot);
  state.lastLiveUpdateMs = Date.now();
  state.lastLiveSource = source;
  const label = document.getElementById("sample-time");
  if (label) label.textContent = `${snapshot.stale ? "Stale data: " : ""}${snapshot.collected_at || "Waiting for data..."}`;
  const signature = JSON.stringify(snapshot);
  if (state.lastRenderedSnapshot === signature) return;
  const last = state.history[state.history.length - 1];
  if (last && last.collected_at === snapshot.collected_at) {
    state.history[state.history.length - 1] = snapshot;
  } else {
    state.history.push(snapshot);
    if (state.history.length > 180) state.history.shift();
  }
  if (!document.hidden) {
    renderSummary(snapshot);
    renderAlerts(snapshot);
    drawTrendChart();
    state.lastRenderedSnapshot = signature;
    renderRefreshCadence();
  } else {
    state.latestSnapshot = snapshot;
  }
}

function stopWebsocket() {
  if (state.liveSocketReconnectTimer) {
    window.clearTimeout(state.liveSocketReconnectTimer);
    state.liveSocketReconnectTimer = null;
  }
  const socket = state.liveSocket;
  state.liveSocket = null;
  state.liveSocketConnected = false;
  if (socket) {
    try {
      socket.close();
    } catch (_) {}
  }
}

function scheduleWebsocketReconnect() {
  if ((!state.session?.authenticated && !state.config?.guest_read_enabled) || state.liveSocketReconnectTimer) return;
  state.liveSocketReconnectTimer = window.setTimeout(() => {
    state.liveSocketReconnectTimer = null;
    setupWebsocket();
  }, 5000);
}

function startCurrentPollingFallback() {
  if (state.currentPollTimer) {
    window.clearInterval(state.currentPollTimer);
    state.currentPollTimer = null;
  }
  const tick = () => {
    if (document.hidden) return;
    renderGridAvailability();
    const staleAfterMs = Math.max(liveRefreshIntervalMs() * 2.5, 5000);
    const isStale = !state.lastLiveUpdateMs || Date.now() - state.lastLiveUpdateMs > staleAfterMs;
    if (!state.liveSocketConnected || isStale) {
      refreshCurrent().catch(() => undefined);
    }
  };
  state.currentPollTimer = window.setInterval(tick, liveRefreshIntervalMs());
}

function stopDashboardLoops() {
  stopWebsocket();
  if (state.currentPollTimer) {
    window.clearInterval(state.currentPollTimer);
    state.currentPollTimer = null;
  }
  if (state.maintenanceTimer) {
    window.clearInterval(state.maintenanceTimer);
    state.maintenanceTimer = null;
  }
}

function setupWebsocket() {
  stopWebsocket();
  const protocol = location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${protocol}://${location.host}/ws/live`);
  state.liveSocket = socket;
  socket.addEventListener("open", () => {
    if (state.liveSocket !== socket) return;
    state.liveSocketConnected = true;
  });
  socket.addEventListener("message", (event) => {
    if (state.liveSocket !== socket) return;
    try { handleLiveSnapshot(JSON.parse(event.data), "websocket"); }
    catch (error) { console.warn("Invalid live telemetry message", error); }
  });
  socket.addEventListener("close", () => {
    if (state.liveSocket !== socket) return;
    state.liveSocket = null;
    state.liveSocketConnected = false;
    scheduleWebsocketReconnect();
  });
  socket.addEventListener("error", () => {
    if (state.liveSocket !== socket) return;
    state.liveSocketConnected = false;
    try {
      socket.close();
    } catch (_) {}
  });
}

async function saveScanInterval(seconds) {
  const result = await api("/api/v1/config/scan-interval", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scan_interval: Number(seconds) }),
  });
  renderConfig(result);
  if (state.session?.authenticated || state.config?.guest_read_enabled) {
    startCurrentPollingFallback();
  }
}

document.getElementById("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  try {
    const session = await api("/api/v1/auth/login", { method: "POST", body: formData });
    updateSessionState({ ...session, authenticated: true });
    // Reload data now that we're authenticated
    await boot();
  } catch (error) {
    alert(`Login failed: ${error.message}`);
  }
});

document.getElementById("logout-compact").addEventListener("click", async () => {
  try {
    await api("/api/v1/auth/logout", { method: "POST" });
  } finally {
    stopDashboardLoops();
    updateSessionState({ username: "guest", role: "guest", authenticated: false });
    await boot();
  }
});

document.getElementById("quick-interval-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const scanInterval = Number(new FormData(event.target).get("scan_interval"));
  try {
    await saveScanInterval(scanInterval);
  } catch (error) {
    alert(`Interval update failed: ${error.message}`);
  }
});

document.getElementById("notification-toggle").addEventListener("click", () => {
  document.getElementById("notification-panel").classList.toggle("hidden");
});

document.getElementById("trend-filter-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  state.trendWindow = Number(formData.get("window") || 60);
  state.trendView = String(formData.get("view") || "all");
  drawTrendChart();
});

document.getElementById("trend-window-select").addEventListener("change", (event) => {
  state.trendWindow = Number(event.target.value || 60);
  drawTrendChart();
});

document.getElementById("trend-view-select").addEventListener("change", (event) => {
  state.trendView = String(event.target.value || "all");
  drawTrendChart();
});

async function applyNightChargingCurrent() {
  if (state.session?.role !== "admin" || state.chargingCurrentInFlight) return;
  const button = document.getElementById("night-tariff-apply-current");
  const select = document.getElementById("night-tariff-night-ac-current");
  const feedback = document.getElementById("night-tariff-current-feedback");
  const current = Number(select.value);
  state.chargingCurrentInFlight = true;
  button.disabled = true;
  feedback.textContent = "Applying current and verifying inverter settings...";
  try {
    const result = await api("/api/v1/automation/night-tariff/apply-current", {
      method: "POST", headers: { "Content-Type": "application/json", "X-Charging-Action": "apply-current" },
      body: JSON.stringify({ current }),
    });
    // Preserve other unsaved form edits and any selection made while the request ran.
    renderNightTariffAutomation(result.automation);
    feedback.textContent = `${result.current} A applied and saved (${result.command}). Other unsaved changes were not saved.`;
  } catch (error) {
    feedback.textContent = `Current update not confirmed: ${error.message}. Check inverter settings before retrying.`;
  } finally {
    state.chargingCurrentInFlight = false;
    button.disabled = state.session?.role !== "admin";
  }
}

document.getElementById("night-tariff-apply-current")?.addEventListener("click", applyNightChargingCurrent);

const automationHelp = document.getElementById("night-tariff-help");
document.getElementById("night-tariff-help-open")?.addEventListener("click", () => automationHelp?.showModal());
automationHelp?.addEventListener("click", (event) => {
  if (event.target === automationHelp) automationHelp.close();
});

document.getElementById("night-tariff-form")?.addEventListener("invalid", (event) => {
  event.target.closest("details")?.setAttribute("open", "");
}, true);

document.getElementById("night-tariff-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  const payload = {
    enabled: String(formData.get("enabled")) === "true",
    summer_trigger_time: String(formData.get("summer_trigger_time") || "23:00"),
    winter_trigger_time: String(formData.get("winter_trigger_time") || "22:00"),
    night_output_source_priority: String(formData.get("night_output_source_priority") || "0"),
    night_charger_source_priority: String(formData.get("night_charger_source_priority") || "0"),
    night_ac_charging_current: Number(formData.get("night_ac_charging_current") || 30),
    morning_revert_enabled: true,
    summer_revert_time: String(formData.get("summer_revert_time") || "07:00"),
    winter_revert_time: String(formData.get("winter_revert_time") || "07:00"),
    morning_output_source_priority: String(formData.get("morning_output_source_priority") || "1"),
    morning_charger_source_priority: String(formData.get("morning_charger_source_priority") || "1"),
    weather_aware_enabled: String(formData.get("weather_aware_enabled")) === "true",
    weather_provider: String(formData.get("weather_provider") || "wttr"),
    weather_refresh_interval_minutes: Number(formData.get("weather_refresh_interval_minutes") ?? 90),
    weather_pre_night_minutes: Number(formData.get("weather_pre_night_minutes") ?? 5),
    weather_location: selectedWeatherLocation(),
    weather_cloud_threshold_percent: Number(formData.get("weather_cloud_threshold_percent") ?? 70),
    weather_precipitation_threshold_percent: Number(formData.get("weather_precipitation_threshold_percent") ?? 60),
    weather_sunshine_threshold_hours: Number(formData.get("weather_sunshine_threshold_hours") ?? 3),
    weather_failure_policy: String(formData.get("weather_failure_policy") || "skip"),
    timezone: "Europe/Sofia",
    action_secret: String(formData.get("action_secret") || ""),
  };
  try {
    const result = await api("/api/v1/automation/night-tariff", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    state.nightTariffFormDirty = false;
    state.nightTariffFormHasFocus = false;
    renderNightTariffAutomation(result);
    updateNightTariffCommandPreviewFromForm();
    const statusEl = document.getElementById("night-tariff-status");
    if (statusEl) { statusEl.style.display = "block"; statusEl.textContent = "\u2705 Automation settings saved successfully."; setTimeout(() => { statusEl.style.display = "none"; statusEl.textContent = ""; }, 8000); }
    event.target.elements.namedItem("action_secret").value = "";
  } catch (error) {
    const statusEl = document.getElementById("night-tariff-status");
    if (statusEl) { statusEl.style.display = "block"; statusEl.textContent = "\u274C " + error.message; }
  }
});

document.getElementById("night-tariff-form").addEventListener("input", () => {
  state.nightTariffFormDirty = true;
  updateNightTariffCommandPreviewFromForm();
  toggleWeatherCustomLocation();
  updateWeatherRequestPreview();
});

document.getElementById("night-tariff-weather-check").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const form = document.getElementById("night-tariff-form");
  const formData = new FormData(form);
  const originalText = button.textContent;
  button.disabled = true;
  button.textContent = "Checking forecast...";
  renderWeatherForecastStatus(null);
  try {
    const forecast = await api("/api/v1/automation/night-tariff/weather-check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        weather_location: selectedWeatherLocation(),
        weather_provider: String(formData.get("weather_provider") || "wttr"),
        weather_cloud_threshold_percent: Number(formData.get("weather_cloud_threshold_percent") ?? 70),
        weather_precipitation_threshold_percent: Number(formData.get("weather_precipitation_threshold_percent") ?? 60),
        weather_sunshine_threshold_hours: Number(formData.get("weather_sunshine_threshold_hours") ?? 3),
        weather_failure_policy: String(formData.get("weather_failure_policy") || "skip"),
      }),
    });
    renderWeatherForecastStatus(forecast);
  } catch (error) {
    renderWeatherForecastStatus({ available: false, proceed: false, error: error.message });
  } finally {
    button.disabled = state.session?.role !== "admin";
    button.textContent = originalText;
  }
});

document.getElementById("night-tariff-form").addEventListener("focusin", () => {
  state.nightTariffFormHasFocus = true;
});

document.getElementById("night-tariff-form").addEventListener("focusout", (event) => {
  const form = document.getElementById("night-tariff-form");
  if (!form.contains(event.relatedTarget)) {
    state.nightTariffFormHasFocus = false;
  }
});

document.addEventListener("click", (event) => {
  const area = document.querySelector(".notification-area");
  const panel = document.getElementById("notification-panel");
  if (area && panel && !area.contains(event.target)) {
    panel.classList.add("hidden");
  }
  const dismissBtn = event.target.closest(".dismiss-alert-btn");
  if (dismissBtn) {
    event.stopPropagation();
    const alertId = dismissBtn.dataset.alertId;
    if (alertId) dismissAlertEvent(Number(alertId));
  }
  if (event.target.id === "dismiss-all-alerts") {
    event.stopPropagation();
    dismissAllAlertEvents();
  }
});

async function fetchAlertEvents() {
  try {
    state.alertEvents = await api("/api/v1/alert-events?limit=50");
  } catch (_) {
    state.alertEvents = [];
  }
  renderNotifications();
}

async function dismissAlertEvent(id) {
  try {
    await api(`/api/v1/alert-events/${id}/dismiss`, { method: "POST" });
    await fetchAlertEvents();
  } catch (err) {
    console.warn("Failed to dismiss alert:", err);
  }
}

async function dismissAllAlertEvents() {
  try {
    await api("/api/v1/alert-events/dismiss-all", { method: "POST" });
    await fetchAlertEvents();
  } catch (err) {
    console.warn("Failed to dismiss all alerts:", err);
  }
}

async function boot() {
  const bootGeneration = state.bootGeneration + 1;
  state.bootGeneration = bootGeneration;
  stopDashboardLoops();
  const currentPromise = refreshCurrent().catch((error) => error);
  const [, status] = await Promise.all([
    refreshSession().catch((error) => error),
    refreshConfig().catch(() => null),
  ]);
  if (state.bootGeneration !== bootGeneration) return;
  if (document.hidden) return;
  if (!state.session.authenticated && !status?.guest_read_enabled) {
    // Read-only dashboard access is disabled until authenticated.
    return;
  }
  setupWebsocket();
  startCurrentPollingFallback();
  const currentResult = await currentPromise;
  if (state.bootGeneration !== bootGeneration) return;
  if (currentResult instanceof Error) {
    await refreshCurrent().catch(() => undefined);
  }
  refreshDashboardBackgroundData(bootGeneration);
  state.maintenanceTimer = window.setInterval(refreshMaintenance, 10000);
}

async function refreshMaintenance() {
  if (document.hidden || state.maintenanceInFlight) return;
  state.maintenanceInFlight = true;
  try {
    await Promise.allSettled([refreshConfig(), refreshBatteryContext(),
      refreshNightTariffAutomation(), fetchAlertEvents(), refreshTotals()]);
  } finally { state.maintenanceInFlight = false; }
}

function resumeMonitoring() {
  if (document.hidden) return;
  state.lastRenderedSnapshot = null;
  if (state.latestSnapshot) handleLiveSnapshot(state.latestSnapshot, "cached");
  // Reconnect data without navigating or replacing dirty automation forms.
  if (!state.currentPollTimer) boot();
  else {
    if (!state.liveSocketConnected) setupWebsocket();
    refreshCurrent().catch(() => undefined);
    refreshMaintenance();
  }
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) stopDashboardLoops();
  else resumeMonitoring();
});
window.addEventListener("online", resumeMonitoring);
window.addEventListener("volmon:resume", resumeMonitoring);

boot();
