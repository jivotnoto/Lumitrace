const state = {
  history: [],
  session: { username: "guest", role: "guest", authenticated: false },
  config: { scan_interval: 2, https_enabled: false, https_port: 8443 },
  nightTariffAutomation: null,
  nightTariffFormDirty: false,
  nightTariffFormHasFocus: false,
  systemStatus: { last_error: null },
  latestSnapshot: null,
  batteryProfile: null,
  recentEvents: [],
  runtimeEventState: { initialized: false, lastMode: null, lastChargeState: "idle", lowBatteryActive: false, fullBatteryActive: false, lastEventKey: null },
  trendWindow: 60,
  trendView: "all",
  alertEvents: [],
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

function titleCase(value) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function looksActiveAlert(value) {
  if (value === undefined || value === null) return false;
  if (typeof value === "boolean") return value;
  if (typeof value === "number") return value !== 0;
  const text = String(value).trim().toLowerCase();
  return !["", "0", "00", "none", "normal", "ok", "false"].includes(text);
}

async function api(path, options = {}) {
  const response = await fetch(path, { credentials: "same-origin", ...options });
  const contentType = response.headers.get("content-type") || "";
  if (!response.ok) {
    if (contentType.includes("application/json")) {
      const payload = await response.clone().json().catch(() => ({}));
      throw new Error(payload.detail || JSON.stringify(payload) || `${response.status}`);
    }
    const text = await response.text();
    throw new Error(text || `${response.status}`);
  }
  return contentType.includes("application/json") ? response.json() : response.text();
}

function formatMetric(value, unit = "") {
  if (value === undefined || value === null || value === "") return "n/a";
  return `${value}${unit ? ` ${unit}` : ""}`;
}

function numValue(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function formatEnergy(value) {
  if (value === undefined || value === null) return "0.00 kWh";
  return `${Number(value).toFixed(2)} kWh`;
}

function formatWatts(value) {
  const numeric = Number(value || 0);
  if (!Number.isFinite(numeric)) return "--";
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

function decodeStatusBinary(binary) {
  const flags = [];
  for (let i = 0; i < binary.length && i < STATUS_BINARY_LABELS.length; i++) {
    if (binary[i] === "1") flags.push(STATUS_BINARY_LABELS[i]);
  }
  return flags;
}

function humanizeAlertValue(key, value) {
  const k = key.toLowerCase();
  if (k === "warnings") {
    const decoded = decodeWarnings(String(value));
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
  const runtime = state.runtimeEventState;

  if (!runtime.initialized) {
    runtime.initialized = true;
    runtime.lastMode = mode || null;
    runtime.lastChargeState = chargeState;
    runtime.lowBatteryActive = soc !== null && soc <= LOW_BATTERY_THRESHOLD && discharging;
    runtime.fullBatteryActive = soc !== null && soc >= FULL_BATTERY_THRESHOLD && charging;
    return;
  }

  if (mode && mode !== runtime.lastMode) {
    if (mode === "B") {
      const socText = soc === null ? "" : ` at ${Math.round(soc)}% SOC`;
      pushRuntimeEvent({
        kind: "warn",
        nativeKind: "mode_battery",
        title: "Running on battery",
        detail: `The inverter switched to battery mode${socText}.`,
        timestamp: snapshot.collected_at,
      });
    } else if (mode === "L" && runtime.lastMode === "B") {
      const socText = soc === null ? "" : ` at ${Math.round(soc)}% SOC`;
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
    const socText = soc === null ? "" : ` at ${Math.round(soc)}% SOC`;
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
        detail: `Battery climbed back to ${Math.round(soc)}% SOC.`,
        timestamp: snapshot.collected_at,
      });
      runtime.lowBatteryActive = false;
    }
    if (soc <= LOW_BATTERY_THRESHOLD && discharging && !runtime.lowBatteryActive) {
      pushRuntimeEvent({
        kind: "warn",
        nativeKind: "battery_low",
        title: "Battery reserve reached",
        detail: `Battery dropped to ${Math.round(soc)}% while discharging.`,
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
        detail: `Battery reached ${Math.round(soc)}% and is still charging.`,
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
  container.innerHTML = summaryKeys.map(([key, label, unit]) => `
    <article class="metric-card">
      <span>${label}</span>
      <strong>${formatMetric(metrics[key], unit)}</strong>
      <small>${titleCase(key)}</small>
    </article>
  `).join("");
  document.getElementById("sample-time").textContent = snapshot?.collected_at || "Waiting for data...";
  updateBatteryPanel(snapshot);
  renderSystemOverview(snapshot);
  evaluateRuntimeEvents(snapshot);
  renderNotifications();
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
  const chargePower = numValue(metrics.battery_charging_power) ?? (voltage !== null && chargeCurrent !== null ? voltage * chargeCurrent : null);
  const dischargePower = numValue(metrics.battery_discharge_power) ?? (voltage !== null && dischargeCurrent !== null ? voltage * dischargeCurrent : null);
  const socValue = numValue(metrics.battery_capacity);
  const soc = socValue ?? 0;
  const circumference = 301.44;
  const offset = circumference - ((Math.max(0, Math.min(100, soc)) / 100) * circumference);
  document.getElementById("battery-ring").style.strokeDashoffset = String(offset);
  document.getElementById("battery-percent").textContent = socValue !== null ? `${Math.round(soc)}%` : "n/a";
  document.getElementById("battery-voltage").textContent = formatMetric(metrics.battery_voltage, "V");
  document.getElementById("battery-charge-current").textContent = formatMetric(metrics.battery_charging_current, "A");
  document.getElementById("battery-charge-power").textContent = chargePower === null ? "n/a" : formatWatts(chargePower);
  document.getElementById("battery-discharge-current").textContent = formatMetric(metrics.battery_discharge_current, "A");
  document.getElementById("battery-discharge-power").textContent = dischargePower === null ? "n/a" : formatWatts(dischargePower);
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
    battTimeValue.textContent = Math.abs(netBatteryPower) >= ACTIVE_BATTERY_POWER_THRESHOLD ? formatWatts(netBatteryPower) : "Idle";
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
  const activeAlerts = Object.entries(alerts).filter(([, value]) => looksActiveAlert(value));
  document.getElementById("alert-list").innerHTML = activeAlerts.length
    ? activeAlerts.map(([key, value]) => `<dt>${titleCase(key)}</dt><dd>${humanizeAlertValue(key, value)}</dd>`).join("")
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

  const enabledSelect = document.getElementById("night-tariff-enabled");
  const summerInput = document.getElementById("night-tariff-summer-time");
  const winterInput = document.getElementById("night-tariff-winter-time");
  const nightOutputPrioritySelect = document.getElementById("night-tariff-night-output-priority");
  const nightChargerPrioritySelect = document.getElementById("night-tariff-night-charger-priority");
  const nightAcCurrentSelect = document.getElementById("night-tariff-night-ac-current");
  const morningEnabledSelect = document.getElementById("night-tariff-morning-enabled");
  const summerRevertInput = document.getElementById("night-tariff-summer-revert-time");
  const winterRevertInput = document.getElementById("night-tariff-winter-revert-time");
  const morningOutputPrioritySelect = document.getElementById("night-tariff-morning-output-priority");
  const morningChargerPrioritySelect = document.getElementById("night-tariff-morning-charger-priority");
  const saveButton = document.getElementById("night-tariff-save");
  const secretInput = document.querySelector("#night-tariff-form input[name='action_secret']");
  const shouldHydrateForm = !state.nightTariffFormDirty && !state.nightTariffFormHasFocus;

  if (shouldHydrateForm) {
    if (enabledSelect) enabledSelect.value = String(Boolean(config.enabled));
    if (summerInput) summerInput.value = String(config.summer_trigger_time || "23:00");
    if (winterInput) winterInput.value = String(config.winter_trigger_time || "22:00");
    if (nightOutputPrioritySelect) nightOutputPrioritySelect.value = String(config.night_output_source_priority || "0");
    if (nightChargerPrioritySelect) nightChargerPrioritySelect.value = String(config.night_charger_source_priority || "0");
    if (nightAcCurrentSelect) nightAcCurrentSelect.value = String(config.night_ac_charging_current || 30);
    if (morningEnabledSelect) morningEnabledSelect.value = String(Boolean(config.morning_revert_enabled));
    if (summerRevertInput) summerRevertInput.value = String(config.summer_revert_time || "07:00");
    if (winterRevertInput) winterRevertInput.value = String(config.winter_revert_time || "07:00");
    if (morningOutputPrioritySelect) morningOutputPrioritySelect.value = String(config.morning_output_source_priority || "1");
    if (morningChargerPrioritySelect) morningChargerPrioritySelect.value = String(config.morning_charger_source_priority || "1");
  }
  if (enabledSelect) enabledSelect.disabled = !isAdmin;
  if (summerInput) summerInput.disabled = !isAdmin;
  if (winterInput) winterInput.disabled = !isAdmin;
  if (nightOutputPrioritySelect) nightOutputPrioritySelect.disabled = !isAdmin;
  if (nightChargerPrioritySelect) nightChargerPrioritySelect.disabled = !isAdmin;
  if (nightAcCurrentSelect) nightAcCurrentSelect.disabled = !isAdmin;
  if (morningEnabledSelect) morningEnabledSelect.disabled = !isAdmin;
  if (summerRevertInput) summerRevertInput.disabled = !isAdmin;
  if (winterRevertInput) winterRevertInput.disabled = !isAdmin;
  if (morningOutputPrioritySelect) morningOutputPrioritySelect.disabled = !isAdmin;
  if (morningChargerPrioritySelect) morningChargerPrioritySelect.disabled = !isAdmin;
  if (saveButton) saveButton.disabled = !isAdmin;
  if (secretInput) secretInput.disabled = !isAdmin;

  const statusCards = document.getElementById("automation-status-cards");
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
    ["Last Night Run", lastNight.last_run_at_local || "Never"],
    ["Last Night Status", lastNight.last_status || "n/a"],
    ["Last Morning Run", lastMorning.last_run_at_local || "Never"],
    ["Last Morning Status", lastMorning.last_status || "n/a"],
  ];
  if (statusCards) {
    statusCards.innerHTML = cards
      .map(([label, value]) => `<article class="stat-card"><span>${label}</span><strong>${value}</strong></article>`)
      .join("");
  }
  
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
    const label = key === "night_start" ? "Night Trigger" : key === "morning_revert" ? "Morning Revert" : key;
    const statusClass = run.last_status === "success" ? "chip-ok" : "chip-warn";
    const commands = (run.commands || []).map(c => {
      const ack = String(c.response || "").toUpperCase();
      const icon = ack === "ACK" ? "\u2705" : "\u274C";
      return `<span style="margin-right:0.5rem;">${icon} <code>${c.command}</code> \u2192 <strong>${ack}</strong></span>`;
    }).join("");
    const time = run.last_run_at_local ? new Date(run.last_run_at_local).toLocaleString() : "Unknown";
    const errorLine = run.last_error ? `<div style="color:var(--color-danger);margin-top:0.25rem;">Error: ${run.last_error}</div>` : "";
    entries.push({ time: run.last_run_at_local, html: `<div style="padding:0.5rem 0.75rem;margin-bottom:0.5rem;background:var(--color-surface);border-radius:0.25rem;border-left:4px solid ${run.last_status === 'success' ? 'var(--color-ok, #4caf50)' : 'var(--color-danger, #f44336)'};"><div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap;"><strong>${label}</strong><span class="chip ${statusClass}" style="font-size:0.75rem;">${run.last_status}</span><span style="font-size:0.8rem;color:var(--color-text-secondary);">${time}</span></div><div style="margin-top:0.35rem;font-size:0.85rem;">${commands}</div>${errorLine}</div>` });
  }
  if (entries.length === 0) {
    container.innerHTML = '<p style="font-size:0.85rem;color:var(--color-text-secondary);">No automation actions executed yet.</p>';
    return;
  }
  entries.sort((a, b) => (b.time || "").localeCompare(a.time || ""));
  container.innerHTML = '<p style="margin:0 0 0.5rem;font-size:0.9rem;color:var(--color-text-secondary);"><strong>Execution Log:</strong></p>' + entries.map(e => e.html).join("");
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
  const acCurrentCommand = `MUCHGC${String(acCurrent).padStart(3, "0")}`;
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
  state.systemStatus = { ...state.systemStatus, ...config };
  state.config = { ...state.config, ...config };
  document.getElementById("refresh-chip").textContent = `${state.config.scan_interval}s polling`;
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
  const alerts = Object.entries(snapshot?.alerts || {}).filter(([, value]) => looksActiveAlert(value));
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
      title: titleCase(key),
      detail: humanizeAlertValue(key, value),
      kind: "alert",
    });
  });

  const persistentEvents = state.alertEvents || [];
  const undismissed = persistentEvents.filter((e) => !e.dismissed);
  const totalCount = notifications.length + undismissed.length;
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

  if (undismissed.length) {
    html += `<div class="notification-divider">Alert History</div>`;
    html += undismissed.map((evt) => {
      const ts = evt.created_at ? new Date(evt.created_at).toLocaleString() : "";
      const resolved = evt.resolved_at ? `<span class="alert-resolved">Resolved ${new Date(evt.resolved_at).toLocaleString()}</span>` : "";
      const severityClass = evt.severity === "error" ? "error" : evt.severity === "info" ? "info" : "warn";
      return `
        <article class="notification-item ${severityClass}">
          <div class="notification-item-header">
            <strong>${evt.title}</strong>
            <button class="dismiss-alert-btn" data-alert-id="${evt.id}" title="Dismiss">&times;</button>
          </div>
          <time>${ts}</time>
          <small>${evt.detail}</small>
          ${resolved}
        </article>`;
    }).join("");
    html += `<button class="dismiss-all-btn" id="dismiss-all-alerts">Dismiss All</button>`;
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
  const snapshot = await api("/api/v1/inverter/current");
  state.history.push(snapshot);
  if (state.history.length > 180) state.history.shift();
  renderSummary(snapshot);
  renderAlerts(snapshot);
  drawTrendChart();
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

async function refreshSession() {
  try {
    const session = await api("/api/v1/users/me");
    updateSessionState(session);
  } catch {
    updateSessionState({ username: "guest", role: "guest", authenticated: false });
  }
}

let _lastTotalsRefresh = 0;

function setupWebsocket() {
  const protocol = location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${protocol}://${location.host}/ws/live`);
  socket.addEventListener("message", (event) => {
    const snapshot = JSON.parse(event.data);
    state.history.push(snapshot);
    if (state.history.length > 180) state.history.shift();
    renderSummary(snapshot);
    renderAlerts(snapshot);
    drawTrendChart();
    const now = Date.now();
    if (now - _lastTotalsRefresh >= 15000) {
      _lastTotalsRefresh = now;
      refreshTotals().catch(() => undefined);
    }
  });
}

async function saveScanInterval(seconds) {
  const result = await api("/api/v1/config/scan-interval", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scan_interval: Number(seconds) }),
  });
  renderConfig(result);
}

document.getElementById("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  try {
    const session = await api("/api/v1/auth/login", { method: "POST", body: formData });
    updateSessionState({ ...session, authenticated: true });
    // Reload data now that we're authenticated
    boot();
  } catch (error) {
    alert(`Login failed: ${error.message}`);
  }
});

document.getElementById("logout-compact").addEventListener("click", async () => {
  await api("/api/v1/auth/logout", { method: "POST" });
  updateSessionState({ username: "guest", role: "guest", authenticated: false });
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
    morning_revert_enabled: String(formData.get("morning_revert_enabled")) === "true",
    summer_revert_time: String(formData.get("summer_revert_time") || "07:00"),
    winter_revert_time: String(formData.get("winter_revert_time") || "07:00"),
    morning_output_source_priority: String(formData.get("morning_output_source_priority") || "1"),
    morning_charger_source_priority: String(formData.get("morning_charger_source_priority") || "1"),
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
    renderNightTariffAutomation(result);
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
  await refreshSession();
  if (!state.session.authenticated) {
    // Show only login form until authenticated
    return;
  }
  await Promise.allSettled([refreshConfig(), refreshBatteryContext(), refreshCurrent(), refreshStatistics(), refreshTotals(), refreshNightTariffAutomation(), fetchAlertEvents()]);
  setupWebsocket();
  window.setInterval(() => {
    refreshConfig().catch(() => undefined);
    refreshBatteryContext().catch(() => undefined);
    refreshNightTariffAutomation().catch(() => undefined);
    fetchAlertEvents().catch(() => undefined);
    refreshTotals().catch(() => undefined);
  }, 10000);
}

boot();
