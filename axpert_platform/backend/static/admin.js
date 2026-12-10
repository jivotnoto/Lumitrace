const state = {
  session: { username: "guest", role: "guest", authenticated: false },
  config: { scan_interval: 2, mqtt_enabled: false, mqtt_host: "mosquitto", mqtt_port: 1883, mqtt_username: "axpert", mqtt_password_configured: false, mqtt_topic_prefix: "axpert_platform", mqtt_client_id: "lumitrace", mqtt_device_name: "Lumitrace", mqtt_discovery_enabled: true, mqtt_discovery_prefix: "homeassistant", mqtt_enable_commands: false, mqtt_connected: false, mqtt_local_broker_managed: false },
  inverterSettingOptions: {},
  numericSettings: {},
  chargingCurrentOptions: {},
  currentBatterySettings: { configured: {}, live: {} },
  batteryProfile: {},
  bmsConfig: {},
  tlsStatus: {},
  flagStates: {},
  equalization: {},
  ledData: {},
  snapshots: [],
  settingsHistory: [],
  selectedSnapshotIndex: -1,
  inverterDeviceConfig: {},
  inverterDeviceCapabilities: {},
  backups: [],
  restoreMonitorJobId: "",
};
const RESTORE_SESSION_KEY = "lumitrace_restore_monitor";
let batterySettingsRefreshPromise = null;

function titleCase(v) { return v.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase()); }
function toValue(v) { return v == null ? "" : String(v); }
function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, character => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}
function formatBytes(value) {
  const bytes = Number(value || 0);
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

async function api(path, options = {}) {
  const r = await fetch(path, { credentials: "same-origin", ...options });
  const ct = r.headers.get("content-type") || "";
  if (!r.ok) {
    if (ct.includes("application/json")) {
      const payload = await r.clone().json().catch(() => ({}));
      throw new Error(payload.detail || JSON.stringify(payload) || `${r.status}`);
    }
    throw new Error(await r.text() || `${r.status}`);
  }
  return ct.includes("application/json") ? r.json() : r.text();
}

/* ── Session ───────────────────────────────────────────────────── */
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
  renderOperationsSummary();
}

/* ── Renderers ─────────────────────────────────────────────────── */
function renderUsers(users) {
  const list = document.getElementById("user-list");
  list.innerHTML = users.map(u => {
    const isCurrentUser = u.username === state.session.username;
    return `<li>
      <div class="list-row">
        <div><strong>${u.username}</strong> <span class="role-pill">${u.role}</span><br><small>${u.created_at}</small></div>
        <button type="button" class="ghost-button-sm user-delete-btn" data-user-id="${u.id}" data-username="${u.username}" ${isCurrentUser ? "disabled" : ""}>Delete</button>
      </div>
    </li>`;
  }).join("") || "<li>Sign in as admin to load users.</li>";
  list.querySelectorAll(".user-delete-btn").forEach(btn => {
    btn.addEventListener("click", () => deleteUser(Number(btn.dataset.userId), btn.dataset.username || "user"));
  });
}

function renderTlsStatus(status) {
  state.tlsStatus = status || {};
  document.getElementById("tls-status").textContent = JSON.stringify(status, null, 2);
  renderOperationsSummary();
}

function renderBackups(backups) {
  state.backups = Array.isArray(backups) ? backups : [];
  const container = document.getElementById("backup-list");
  if (!container) return;
  if (!state.backups.length) {
    container.innerHTML = '<div class="empty-state">No platform backups have been created yet.</div>';
    syncRestoreBackupSelect();
    return;
  }

  const rows = state.backups.map(backup => {
    const counts = backup.database_table_counts || {};
    const created = backup.created_at ? new Date(backup.created_at).toLocaleString() : "Unknown";
    const checksum = String(backup.sha256 || "");
    const valid = backup.valid !== false;
    return `<tr>
      <td><strong>${escapeHtml(created)}</strong><br><small>${escapeHtml(backup.created_by || "unknown")}</small></td>
      <td>${formatBytes(backup.size_bytes)}</td>
      <td>${escapeHtml((backup.components || []).join(", ") || "database")}</td>
      <td>${Number(counts.samples || 0).toLocaleString()} samples<br><small>${Number(counts.daily_aggregates || 0).toLocaleString()} days · ${Number(counts.users || 0)} users</small></td>
      <td><code title="${escapeHtml(checksum)}">${escapeHtml(checksum.slice(0, 12) || "unavailable")}</code></td>
      <td><span class="role-pill">${valid ? "Ready" : "Invalid"}</span></td>
      <td>
        <div class="action-group backup-row-actions">
          <button type="button" class="ghost-button-sm backup-download-btn" data-backup-id="${escapeHtml(backup.id)}" ${valid ? "" : "disabled"}>Download</button>
          <button type="button" class="ghost-button-sm backup-restore-btn" data-backup-id="${escapeHtml(backup.id)}" ${valid ? "" : "disabled"}>Restore</button>
          <button type="button" class="ghost-button-sm backup-delete-btn" data-backup-id="${escapeHtml(backup.id)}">Delete</button>
        </div>
      </td>
    </tr>`;
  }).join("");
  container.innerHTML = `<table class="data-table backup-table">
    <thead><tr><th>Created</th><th>Size</th><th>Components</th><th>Database</th><th>SHA-256</th><th>Status</th><th>Actions</th></tr></thead>
    <tbody>${rows}</tbody>
  </table>`;
  container.querySelectorAll(".backup-download-btn").forEach(button => {
    button.addEventListener("click", () => downloadBackup(button.dataset.backupId || ""));
  });
  container.querySelectorAll(".backup-delete-btn").forEach(button => {
    button.addEventListener("click", () => deleteBackup(button.dataset.backupId || ""));
  });
  container.querySelectorAll(".backup-restore-btn").forEach(button => {
    button.addEventListener("click", () => selectBackupForRestore(button.dataset.backupId || ""));
  });
  syncRestoreBackupSelect();
}

function requiredRestoreConfirmation(backupId) {
  return backupId ? `RESTORE ${backupId}` : "";
}

function syncRestoreConfirmationHelp() {
  const select = document.getElementById("backup-restore-select");
  const confirmation = document.getElementById("backup-restore-confirmation");
  const help = document.getElementById("backup-restore-confirmation-help");
  if (!select || !confirmation || !help) return;
  const required = requiredRestoreConfirmation(select.value);
  confirmation.placeholder = required || "Select a backup first";
  help.textContent = required
    ? `Type exactly: ${required}`
    : "Select a backup to reveal the required confirmation phrase.";
}

function syncRestoreBackupSelect() {
  const select = document.getElementById("backup-restore-select");
  if (!select) return;
  const current = select.value;
  const readyBackups = state.backups.filter(backup => backup.valid !== false);
  select.innerHTML = `<option value="">Select a verified backup</option>${readyBackups.map(backup => {
    const created = backup.created_at ? new Date(backup.created_at).toLocaleString() : "Unknown date";
    return `<option value="${escapeHtml(backup.id)}">${escapeHtml(created)} · ${formatBytes(backup.size_bytes)}</option>`;
  }).join("")}`;
  if (readyBackups.some(backup => backup.id === current)) select.value = current;
  syncRestoreConfirmationHelp();
}

function selectBackupForRestore(backupId) {
  const select = document.getElementById("backup-restore-select");
  if (!select || !backupId) return;
  select.value = backupId;
  syncRestoreConfirmationHelp();
  document.getElementById("backup-restore-card")?.scrollIntoView({ behavior: "smooth", block: "center" });
  document.getElementById("backup-restore-confirmation")?.focus({ preventScroll: true });
}

function renderRestoreProgress(payload, connectionMessage = "") {
  const progress = document.getElementById("backup-restore-progress");
  const phase = document.getElementById("backup-restore-phase");
  const message = document.getElementById("backup-restore-message");
  const statusEl = document.getElementById("backup-restore-status");
  if (!progress || !phase || !message || !statusEl) return;
  const status = String(payload?.status || "queued");
  progress.classList.remove("hidden", "is-complete", "is-error");
  if (status === "completed") progress.classList.add("is-complete");
  if (["failed", "rolled_back", "rollback_failed"].includes(status)) progress.classList.add("is-error");
  phase.textContent = titleCase(String(payload?.phase || status));
  message.textContent = connectionMessage || payload?.message || "Restore is running.";
  const details = [];
  if (payload?.emergency_archive) details.push(`Emergency archive: ${payload.emergency_archive}`);
  if (payload?.failed_data_directory) details.push(`Failed restore retained: ${payload.failed_data_directory}`);
  if (payload?.error) details.push(`Error: ${payload.error}`);
  if (status === "completed") details.push("Reload this page and log in with the credentials stored in the restored backup.");
  if (status === "rolled_back") details.push("The previous users, settings, and statistics were restored automatically.");
  statusEl.textContent = details.join("\n");
}

async function monitorRestoreJob(jobId, token) {
  if (!jobId || !token || state.restoreMonitorJobId === jobId) return;
  state.restoreMonitorJobId = jobId;
  sessionStorage.setItem(RESTORE_SESSION_KEY, JSON.stringify({ jobId, token }));
  let consecutiveConnectionFailures = 0;
  for (let attempt = 0; attempt < 900; attempt += 1) {
    try {
      const response = await fetch(
        `/api/v1/restore-jobs/${encodeURIComponent(jobId)}`,
        {
          cache: "no-store",
          credentials: "same-origin",
          headers: { "X-Restore-Status-Token": token },
        },
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `Status check failed (${response.status})`);
      }
      const payload = await response.json();
      consecutiveConnectionFailures = 0;
      renderRestoreProgress(payload);
      if (["completed", "failed", "rolled_back", "rollback_failed"].includes(payload.status)) {
        sessionStorage.removeItem(RESTORE_SESSION_KEY);
        state.restoreMonitorJobId = "";
        return;
      }
    } catch (error) {
      consecutiveConnectionFailures += 1;
      const waitingMessage = consecutiveConnectionFailures > 2
        ? "Connection interrupted while containers restart. Waiting for Lumitrace to return..."
        : `Waiting for restore status: ${error.message || error}`;
      renderRestoreProgress({ status: "starting", phase: "reconnecting" }, waitingMessage);
    }
    await new Promise(resolve => setTimeout(resolve, 2000));
  }
  renderRestoreProgress(
    { status: "failed", phase: "status_timeout" },
    "Restore status timed out. Check the server restore-jobs directory before retrying.",
  );
  state.restoreMonitorJobId = "";
}

function resumeRestoreMonitor() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(RESTORE_SESSION_KEY) || "null");
    if (saved?.jobId && saved?.token) monitorRestoreJob(saved.jobId, saved.token);
  } catch (_) {
    sessionStorage.removeItem(RESTORE_SESSION_KEY);
  }
}

function renderConfig(config) {
  state.config = { ...state.config, ...config };
  const si = document.querySelector("#settings-form input[name='scan_interval']");
  if (si) si.value = state.config.scan_interval;
  const mqttForm = document.getElementById("mqtt-config-form");
  if (mqttForm) {
    const fields = { mqtt_enabled: Boolean, mqtt_host: String, mqtt_port: Number, mqtt_username: String, mqtt_topic_prefix: String, mqtt_client_id: String, mqtt_device_name: String, mqtt_discovery_enabled: Boolean, mqtt_discovery_prefix: String, mqtt_enable_commands: Boolean };
    Object.entries(fields).forEach(([key, type]) => {
      const el = mqttForm.elements.namedItem(key);
      if (el) el.value = type === Boolean ? String(Boolean(state.config[key])) : toValue(state.config[key]);
    });
  }
  renderOperationsSummary();
  if (config?.device_config) {
    renderInverterDeviceConfig(config.device_config);
  }
}

function renderInverterDeviceCapabilities(payload) {
  const capabilities = payload?.capabilities || {};
  state.inverterDeviceCapabilities = capabilities;
  const capsEl = document.getElementById("inverter-device-capabilities");
  if (capsEl) capsEl.textContent = JSON.stringify(capabilities, null, 2);

  const driverSelect = document.getElementById("inv-driver");
  if (driverSelect) {
    const drivers = capabilities.drivers || [];
    driverSelect.innerHTML = drivers.map((d) => `<option value="${d}">${d}</option>`).join("");
  }

  const protocolSelect = document.getElementById("inv-tcp-protocol");
  if (protocolSelect) {
    const protocols = capabilities.tcp_protocols || ["auto", "standard", "proprietary"];
    protocolSelect.innerHTML = protocols.map((p) => `<option value="${p}">${p}</option>`).join("");
  }
}

function renderInverterSerialPorts(payload) {
  const ports = payload?.serial_ports || [];
  state.inverterSerialPorts = ports;
  const select = document.getElementById("inv-scan-serial-port");
  if (!select) return;

  const current = select.value;
  const options = [
    '<option value="">Auto: scan all detected adapters</option>',
    ...ports.map((port) => `<option value="${port.path}">${port.label || port.path}</option>`),
  ];
  select.innerHTML = options.join("");
  if (current && ports.some((port) => port.path === current)) {
    select.value = current;
  }
}

function renderInverterDeviceConfig(config) {
  state.inverterDeviceConfig = config || {};
  const form = document.getElementById("inverter-device-form");
  if (!form) return;

  const setValue = (name, value) => {
    const field = form.elements.namedItem(name);
    if (field && value != null) field.value = String(value);
  };

  setValue("driver", config.driver || "axpert_usb");
  setValue("slave_id", config.slave_id ?? 1);
  setValue("serial_port", config.serial_port || "/dev/ttyUSB0");
  setValue("baud_rate", config.baud_rate ?? 9600);
  setValue("tcp_host", config.tcp_host || "127.0.0.1");
  setValue("tcp_port", config.tcp_port ?? 8899);
  setValue("tcp_protocol", config.tcp_protocol || "auto");
  setValue("timeout_seconds", config.timeout_seconds ?? 3.0);
  setValue("max_register_batch", config.max_register_batch ?? 32);

  syncInverterModelSelect();
  setValue("model", config.model || "");
}

function syncInverterModelSelect() {
  const caps = state.inverterDeviceCapabilities || {};
  const byDriver = caps.models_by_driver || {};
  const driver = document.getElementById("inv-driver")?.value || "axpert_usb";
  const models = byDriver[driver] || [];
  const modelSelect = document.getElementById("inv-model");
  if (!modelSelect) return;
  const current = modelSelect.value;
  modelSelect.innerHTML = models.map((m) => `<option value="${m}">${m}</option>`).join("");
  if (models.includes(current)) modelSelect.value = current;
}

function applyInverterModelDefaults() {
  const caps = state.inverterDeviceCapabilities || {};
  const defaults = caps.model_defaults || {};
  const model = document.getElementById("inv-model")?.value || "";
  const modelDefaults = defaults[model] || {};
  const form = document.getElementById("inverter-device-form");
  if (!form) return;

  const setIfPresent = (name, value) => {
    if (value == null) return;
    const field = form.elements.namedItem(name);
    if (field) field.value = String(value);
  };

  setIfPresent("baud_rate", modelDefaults.baud_rate);
  setIfPresent("tcp_port", modelDefaults.tcp_port);
  setIfPresent("tcp_protocol", modelDefaults.tcp_protocol);
}

function getInverterDevicePayloadFromForm() {
  const form = document.getElementById("inverter-device-form");
  const fd = new FormData(form);
  return {
    driver: String(fd.get("driver") || "axpert_usb"),
    model: String(fd.get("model") || ""),
    serial_port: String(fd.get("serial_port") || "/dev/ttyUSB0"),
    baud_rate: Number(fd.get("baud_rate") || 9600),
    slave_id: Number(fd.get("slave_id") || 1),
    tcp_host: String(fd.get("tcp_host") || "127.0.0.1"),
    tcp_port: Number(fd.get("tcp_port") || 8899),
    tcp_protocol: String(fd.get("tcp_protocol") || "auto"),
    timeout_seconds: Number(fd.get("timeout_seconds") || 3.0),
    max_register_batch: Number(fd.get("max_register_batch") || 32),
  };
}

function renderBatteryTemplate(profile) {
  state.batteryProfile = profile || {};
  const c = profile?.computed || {};
  document.getElementById("battery-template-cards").innerHTML = [
    ["Model", profile.battery_model || "n/a"],
    ["Pack Nominal", `${c.nominal_pack_voltage ?? 0} V`],
    ["Working Range", `${profile.working_voltage_min_pack ?? 0}–${profile.working_voltage_max_pack ?? 0} V`],
    ["Bulk", `${profile.absorb_voltage_pack ?? 0} V`],
    ["Float", `${profile.float_voltage_pack ?? 0} V`],
    ["Cutoff", `${profile.low_cutoff_pack ?? 0} V`],
    ["Back-to-grid", `${profile.back_to_grid_voltage ?? 0} V`],
    ["Back-to-discharge", `${profile.back_to_discharge_voltage ?? 0} V`],
    ["Energy", `${c.estimated_pack_energy_kwh ?? 0} kWh`],
    ["Daily Profile", profile.daily_profile_enabled ? `${profile.daily_max_dod_percent}% DoD` : "Off"],
  ].map(([l, v]) => `<article class="stat-card compact-stat"><span>${l}</span><strong>${v}</strong></article>`).join("");
  const form = document.getElementById("battery-profile-form");
  if (form) Object.entries(profile || {}).forEach(([k, v]) => { const f = form.elements.namedItem(k); if (f && k !== "computed") f.value = toValue(v); });
  renderOperationsSummary();
}

function renderBatteryPresets(presets) {
  const container = document.getElementById("battery-preset-cards");
  const labels = { standard_80_dod: "Standard 80% DoD", top_balance: "Top Balance" };
  container.innerHTML = (presets || []).map(p => `
    <article class="stat-card preset-profile-card compact-stat">
      <span>${p.profile_name}</span>
      <strong>${labels[p.preset_id] || titleCase(p.preset_id)}</strong>
      <button type="button" class="apply-preset-button" data-preset-id="${p.preset_id}">Apply</button>
    </article>
  `).join("");
  container.querySelectorAll(".apply-preset-button").forEach(btn => {
    btn.addEventListener("click", async () => {
      try {
        const result = await api("/api/v1/battery/profile/apply-preset", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ preset_id: btn.dataset.presetId, action_secret: document.getElementById("battery-preset-secret").value }) });
        renderBatteryTemplate(result);
        document.getElementById("battery-profile-status").textContent = JSON.stringify(result, null, 2);
      } catch (e) { document.getElementById("battery-profile-status").textContent = e.message; }
    });
  });
}

function renderCurrentBatterySettings(payload) {
  state.currentBatterySettings = payload || { configured: {}, live: {} };
  const cfg = payload?.configured || {};
  const live = payload?.live || {};
  const settingLabels = {
    battery_type: "Battery Type", battery_cutoff_voltage: "Cutoff Voltage",
    battery_bulk_voltage: "Bulk Voltage", battery_float_voltage: "Float Voltage",
    max_ac_charging_current: "Max AC Chg Current", max_charging_current: "Max Chg Current",
    charger_source_priority: "Charger Priority", output_source_priority: "Output Priority",
    ac_input_range: "AC Input Range", machine_type: "Machine Type",
    ac_output_voltage: "Output Voltage", ac_output_frequency: "Output Frequency",
    battery_nominal_voltage: "Battery Nominal V", battery_recharge_voltage: "Recharge Voltage",
    battery_redischarge_voltage: "Back to Discharge Voltage",
    max_battery_discharge_current: "Max Discharge Current",
    battery_recharge_capacity: "Back to Grid Capacity",
    battery_redischarge_capacity: "Back to Discharge Capacity",
    battery_cutoff_capacity: "Battery Cut-off Capacity",
  };
  const enumLabels = {
    battery_type: { "0": "AGM", "1": "Flooded", "2": "User/Lithium", "3": "Pylon", "4": "Weco", "5": "Soltaro", "6": "BAK", "7": "LG Resu", "8": "BYD" },
    output_source_priority: { "0": "Utility Solar Battery", "1": "Solar Utility Battery", "2": "Solar Battery Utility" },
    charger_source_priority: { "0": "Utility first", "1": "Solar first", "2": "Solar+Utility", "3": "Solar only" },
    ac_input_range: { "0": "Appliance", "1": "UPS" },
  };
  const unitSuffixes = {
    battery_cutoff_voltage: " V", battery_bulk_voltage: " V", battery_float_voltage: " V",
    max_ac_charging_current: " A", max_charging_current: " A",
    ac_output_voltage: " V", ac_output_frequency: " Hz",
    battery_nominal_voltage: " V", battery_recharge_voltage: " V", battery_redischarge_voltage: " V",
    max_battery_discharge_current: " A",
    battery_recharge_capacity: " %", battery_redischarge_capacity: " %", battery_cutoff_capacity: " %",
  };
  const displayConfiguredValue = (key, value) => (
    enumLabels[key]?.[String(value)] ?? ((value != null ? String(value) : "Not reported") + (value != null ? (unitSuffixes[key] || "") : ""))
  );
  document.getElementById("battery-current-cards").innerHTML = Object.entries(cfg).map(([k, v]) => {
    const label = settingLabels[k] || titleCase(k);
    const display = displayConfiguredValue(k, v);
    return `<article class="stat-card compact-stat"><span>${label}</span><strong>${display}</strong></article>`;
  }).join("") || "<p>Not loaded</p>";

  const parameterKeys = [
    "battery_type", "battery_cutoff_voltage", "battery_bulk_voltage", "battery_float_voltage",
    "max_ac_charging_current", "max_charging_current", "max_battery_discharge_current", "charger_source_priority",
    "battery_recharge_voltage", "battery_redischarge_voltage", "battery_recharge_capacity", "battery_redischarge_capacity",
    "battery_cutoff_capacity",
  ];
  const parameterCards = document.getElementById("battery-params-current-cards");
  if (parameterCards) {
    parameterCards.innerHTML = parameterKeys.map((key) => `
      <article class="stat-card compact-stat">
        <span>${settingLabels[key] || titleCase(key)}</span>
        <strong>${displayConfiguredValue(key, cfg[key])}</strong>
      </article>
    `).join("");
  }

  const source = document.getElementById("battery-settings-source");
  const status = document.getElementById("battery-settings-read-status");
  if (source && status) {
    if (payload?.configured_fresh) {
      const queriedAt = payload.configured_queried_at ? new Date(payload.configured_queried_at).toLocaleString() : "just now";
      source.textContent = "Live inverter settings loaded";
      status.textContent = `Fresh QPIRI response received ${queriedAt}. Form values below match this read.`;
    } else {
      source.textContent = "Cached inverter settings shown";
      status.textContent = payload?.configured_error
        ? `Fresh QPIRI read failed: ${payload.configured_error}. Values may be stale.`
        : "The inverter has not returned fresh settings yet.";
    }
  }
  document.getElementById("battery-live-cards").innerHTML = Object.entries(live).map(([k, v]) =>
    `<article class="stat-card compact-stat"><span>${titleCase(k)}</span><strong>${v ?? "n/a"}</strong></article>`
  ).join("") || "<p>Not loaded</p>";
  syncDropdownsFromConfig();
  syncNumericSettingsForm();
  renderOperationsSummary();
}

function renderInverterSettingOptions(options) {
  state.inverterSettingOptions = options || {};
  const mapping = {
    battery_type: "battery-type-select",
    ac_input_range: "ac-input-range-select",
    output_source_priority: "output-source-priority-select",
    charger_source_priority: "charger-source-priority-select",
    output_voltage: "output-voltage-select",
    output_frequency: "output-frequency-select",
    battery_equalization: "battery-equalization-select",
    battery_equalization_realtime: "battery-equalization-realtime-select",
    back_to_grid_capacity: "back-to-grid-capacity-select",
    back_to_discharge_capacity: "back-to-discharge-capacity-select",
    battery_cutoff_capacity: "battery-cutoff-capacity-select",
  };
  Object.entries(mapping).forEach(([k, id]) => {
    const sel = document.getElementById(id);
    if (!sel) return;
    const items = state.inverterSettingOptions[k] || [];
    sel.innerHTML = items.map(i => `<option value="${i.value}">${i.label}</option>`).join("");
  });
  syncDropdownsFromConfig();
}

function renderNumericSettings(specs, chargingCurrentOptions = {}) {
  state.numericSettings = specs || {};
  state.chargingCurrentOptions = chargingCurrentOptions || {};
  const grid = document.getElementById("numeric-settings-grid");
  const labels = {
    set_battery_bulk_voltage: "Bulk (CV) Voltage",
    set_battery_float_voltage: "Float Voltage",
    set_battery_cutoff_voltage: "Low Cutoff Voltage",
    set_max_charging_current: "Max Charge Current",
    set_max_utility_charging_current: "Max Utility Charge Current",
    set_max_ac_charging_current: "Max AC Charge Current",
    set_back_to_grid_voltage: "Back to Grid Voltage",
    set_back_to_discharge_voltage: "Back to Discharge Voltage",
  };
  // Only show non-equalization numeric settings here
  const eqKeys = ["set_equalization_voltage", "set_equalization_time", "set_equalization_timeout", "set_equalization_period", "set_equalization_max_current"];
  const duplicateAliases = ["set_max_ac_charging_current"];
  const pylonManagedVoltageKeys = ["set_battery_bulk_voltage", "set_battery_float_voltage", "set_battery_cutoff_voltage"];
  const batteryType = String(state.currentBatterySettings?.configured?.battery_type ?? "");
  const utilityFallback = [2, 10, ...Array.from({ length: 14 }, (_, index) => 20 + index * 10)];
  const totalFallback = Array.from({ length: 15 }, (_, index) => 10 + index * 10);
  const supportedCurrents = {
    set_max_charging_current: state.chargingCurrentOptions.max_charging_current_options?.length
      ? state.chargingCurrentOptions.max_charging_current_options : totalFallback,
    set_max_utility_charging_current: state.chargingCurrentOptions.max_utility_charging_current_options?.length
      ? state.chargingCurrentOptions.max_utility_charging_current_options : utilityFallback,
  };
  const editableFields = Object.entries(specs).filter(([key]) => !eqKeys.includes(key) && !duplicateAliases.includes(key)).map(([key, spec]) => {
    const managedByBms = batteryType === "3" && pylonManagedVoltageKeys.includes(key);
    const currentOptions = supportedCurrents[key];
    const control = currentOptions
      ? `<select name="${key}">${currentOptions.map((value) => `<option value="${value}">${value} ${spec.unit}</option>`).join("")}</select>`
      : `<input type="number" name="${key}" min="${spec.min}" max="${spec.max}" step="${spec.step}" placeholder="Not reported by inverter" ${managedByBms ? "readonly aria-readonly=\"true\"" : ""}>`;
    return `
      <label class="${managedByBms ? "bms-managed-field" : ""}">
        <span>${labels[key] || titleCase(key)} (${spec.unit})</span>
        ${control}
        <small class="live-field-reading" data-current-for="${key}">Waiting for inverter...</small>
      </label>
    `;
  }).join("");
  grid.innerHTML = `${editableFields}
    <label class="bms-managed-field">
      <span>Max Battery Discharge Current (A)</span>
      <input type="number" name="read_max_battery_discharge_current" placeholder="Not reported by inverter" readonly aria-readonly="true">
      <small class="live-field-reading" data-current-for="read_max_battery_discharge_current">Waiting for inverter...</small>
    </label>
  `;
  const note = document.getElementById("numeric-settings-note");
  if (note) {
    note.textContent = batteryType === "3"
      ? "All values below come from live QPIRI. Pylon/BMS-managed voltage fields stay visible but read-only; editable fields send only changes."
      : "Values are loaded from the current inverter QPIRI response. Only changed fields are sent.";
  }
  syncNumericSettingsForm();
}

function renderFlags(flagData) {
  state.flagStates = flagData?.flags || {};
  const grid = document.getElementById("flags-grid");
  grid.innerHTML = Object.entries(state.flagStates).map(([letter, info]) => `
    <label>
      <span>${info.label}</span>
      <select name="${info.command_name}" data-flag="${letter}" data-current="${info.enabled ? "1" : "0"}">
        <option value="1" ${info.enabled ? "selected" : ""}>Enabled</option>
        <option value="0" ${!info.enabled ? "selected" : ""}>Disabled</option>
      </select>
    </label>
  `).join("");
}

function renderEqualization(eq) {
  state.equalization = eq || {};
  const cards = document.getElementById("equalization-status-cards");
  if (eq.error) {
    cards.innerHTML = `<article class="stat-card compact-stat"><span>Error</span><strong>${eq.error}</strong></article>`;
    return;
  }
  cards.innerHTML = [
    ["Status", eq.enabled ? "Enabled" : "Disabled"],
    ["Time", `${eq.time_minutes ?? 0} min`],
    ["Period", `${eq.period_days ?? 0} days`],
    ["Timeout", `${eq.timeout_minutes ?? 0} min`],
    ["Max Current", `${eq.max_current ?? 0} A`],
    ["Voltage", `${eq.voltage ?? 0} V`],
    ["Realtime", eq.realtime_active ? "Active" : "Inactive"],
  ].map(([l, v]) => `<article class="stat-card compact-stat"><span>${l}</span><strong>${v}</strong></article>`).join("");
  // Sync form values from live equalization data
  const form = document.getElementById("equalization-form");
  if (form) {
    const map = { set_equalization_voltage: eq.voltage, set_equalization_time: eq.time_minutes, set_equalization_timeout: eq.timeout_minutes, set_equalization_period: eq.period_days, set_equalization_max_current: eq.max_current };
    Object.entries(map).forEach(([k, v]) => { const inp = form.elements.namedItem(k); if (inp && v != null) { inp.value = String(v); inp.placeholder = String(v); } });
    const eqSel = document.getElementById("battery-equalization-select");
    if (eqSel) eqSel.value = eq.enabled ? "1" : "0";
  }
}

function renderLed(led) {
  state.ledData = led || {};
  const cards = document.getElementById("led-status-cards");
  const raw = document.getElementById("led-raw");
  if (led.error) {
    cards.innerHTML = `<article class="stat-card compact-stat"><span>Error</span><strong>${led.error}</strong></article>`;
    raw.textContent = "";
    return;
  }
  const colorSwatches = (led.colors || []).map(c =>
    `<span style="display:inline-block;width:1.5rem;height:1.5rem;border-radius:6px;background:${c.hex};border:1px solid rgba(128,128,128,0.3);vertical-align:middle;margin-right:0.35rem" title="RGB(${c.r},${c.g},${c.b})"></span>`
  ).join("");
  cards.innerHTML = [
    ["LED Status", led.enabled ? "Enabled" : "Disabled"],
    ["Effect", led.effect || "n/a"],
    ["Color Preset", led.color_preset || "Custom"],
    ["Colors", colorSwatches || "n/a"],
  ].map(([l, v]) => `<article class="stat-card compact-stat"><span>${l}</span><strong>${v}</strong></article>`).join("");
  raw.textContent = led.color_data || "";
}

function renderSnapshots(snapshots) {
  state.snapshots = snapshots || [];
  const container = document.getElementById("snapshots-list");
  if (!snapshots.length) { container.innerHTML = "<p>No snapshots saved yet.</p>"; return; }
  container.innerHTML = `<table class="audit-table"><thead><tr><th>#</th><th>Date</th><th>Taken by</th><th>Settings summary</th><th></th></tr></thead><tbody>` +
    snapshots.slice().reverse().map((s, i) => {
      const idx = snapshots.length - 1 - i;
      const cfg = s.configured || {};
      const keys = Object.keys(cfg).slice(0, 4).map(k => `${titleCase(k)}: ${cfg[k]}`).join(", ");
      return `<tr>
        <td>${idx + 1}</td><td>${s.taken_at || "?"}</td><td>${s.taken_by || "system"}</td><td>${keys || "empty"}</td>
        <td class="table-actions">
          <button type="button" class="ghost-button-sm snapshot-view-btn" data-idx="${idx}">View / Restore</button>
          <button type="button" class="ghost-button-sm snapshot-delete-btn" data-idx="${idx}">Delete</button>
        </td>
      </tr>`;
    }).join("") + `</tbody></table>`;
  container.querySelectorAll(".snapshot-view-btn").forEach(btn => {
    btn.addEventListener("click", () => showSnapshotDetail(Number(btn.dataset.idx)));
  });
  container.querySelectorAll(".snapshot-delete-btn").forEach(btn => {
    btn.addEventListener("click", () => deleteSnapshot(Number(btn.dataset.idx)));
  });
}

function renderSettingsHistory(events) {
  state.settingsHistory = events || [];
  const container = document.getElementById("settings-history-list");
  if (!container) return;
  if (!state.settingsHistory.length) {
    container.innerHTML = "<p>No settings changes recorded yet.</p>";
    return;
  }
  container.innerHTML = `<table class="audit-table"><thead><tr><th>Time</th><th>User</th><th>Action</th><th>Status</th></tr></thead><tbody>` +
    state.settingsHistory.slice(0, 20).map((event) => `
      <tr>
        <td>${event.created_at || event.timestamp || "?"}</td>
        <td>${event.actor || event.username || event.principal || "system"}</td>
        <td>${titleCase(event.action || "event")}</td>
        <td>${event.status || "n/a"}</td>
      </tr>
    `).join("") + `</tbody></table>`;
}

function showSnapshotDetail(idx) {
  state.selectedSnapshotIndex = idx;
  const snap = state.snapshots[idx];
  if (!snap) return;
  const detail = document.getElementById("snapshot-detail");
  detail.classList.remove("hidden");
  document.getElementById("snapshot-detail-title").textContent = `Snapshot #${idx + 1} — ${snap.taken_at || "?"}`;
  const cfg = snap.configured || {};
  const flags = snap.flags || {};
  const eq = snap.equalization || {};
  const enumLabels = {
    battery_type: { "0": "AGM", "1": "Flooded", "2": "User/Lithium", "3": "Pylon", "4": "Weco", "5": "Soltaro", "6": "BAK", "7": "LG Resu", "8": "BYD" },
    output_source_priority: { "0": "Utility Solar Battery", "1": "Solar Utility Battery", "2": "Solar Battery Utility" },
    charger_source_priority: { "0": "Utility", "1": "Solar", "2": "Solar+Utility", "3": "Solar only" },
    ac_input_range: { "0": "Appliance", "1": "UPS" },
  };
  const unitSuffixes = {
    battery_cutoff_voltage: " V", battery_bulk_voltage: " V", battery_float_voltage: " V",
    battery_recharge_voltage: " V", battery_recharge_capacity: " %",
    battery_redischarge_capacity: " %", battery_cutoff_capacity: " %",
    max_ac_charging_current: " A", max_charging_current: " A",
    ac_output_voltage: " V", ac_output_frequency: " Hz",
  };
  let cards = Object.entries(cfg).map(([k, v]) => {
    const display = enumLabels[k]?.[String(v)] ?? ((v != null ? String(v) : "n/a") + (unitSuffixes[k] || ""));
    return `<article class="stat-card compact-stat"><span>${titleCase(k)}</span><strong>${display}</strong></article>`;
  }).join("");
  if (Object.keys(eq).length) {
    cards += `<article class="stat-card compact-stat"><span>Equalization</span><strong>${eq.enabled ? "On" : "Off"} · ${eq.voltage ?? 0}V</strong></article>`;
  }
  const flagEntries = Object.entries(flags);
  if (flagEntries.length) {
    const enabled = flagEntries.filter(([, f]) => f.enabled).map(([, f]) => f.label);
    cards += `<article class="stat-card compact-stat"><span>Flags enabled</span><strong>${enabled.join(", ") || "none"}</strong></article>`;
  }
  document.getElementById("snapshot-detail-cards").innerHTML = cards || "<p>Empty snapshot</p>";
  document.getElementById("snapshot-restore-status").textContent = "";
}

function syncDropdownsFromConfig() {
  const cfg = state.currentBatterySettings?.configured || {};
  const mapping = {
    battery_type: "battery-type-select",
    ac_input_range: "ac-input-range-select",
    output_source_priority: "output-source-priority-select",
    charger_source_priority: "charger-source-priority-select",
    back_to_grid_capacity: "back-to-grid-capacity-select",
    back_to_discharge_capacity: "back-to-discharge-capacity-select",
    battery_cutoff_capacity: "battery-cutoff-capacity-select",
  };
  const valueMap = {
    ...cfg,
    back_to_grid_capacity: cfg.battery_recharge_capacity,
    back_to_discharge_capacity: cfg.battery_redischarge_capacity,
    battery_cutoff_capacity: cfg.battery_cutoff_capacity,
  };
  Object.entries(mapping).forEach(([k, id]) => {
    const select = document.getElementById(id);
    if (!select) return;
    const reading = document.querySelector(`[data-current-for="${k}"]`);
    select.querySelectorAll("option[data-current-state]").forEach((option) => option.remove());
    const value = valueMap[k];
    if (value == null || value === "") {
      const unavailable = new Option("Not reported by inverter", "", true, true);
      unavailable.disabled = true;
      unavailable.dataset.currentState = "unavailable";
      select.prepend(unavailable);
      if (reading) reading.textContent = "Not reported by QPIRI";
      return;
    }
    const stringValue = String(value);
    const matchingOption = Array.from(select.options).find((option) => option.value === stringValue);
    if (matchingOption) {
      select.value = stringValue;
      if (reading) reading.textContent = `Live inverter value: ${matchingOption.textContent}`;
      return;
    }
    const current = new Option(`Current inverter value: ${stringValue}`, stringValue, true, true);
    current.dataset.currentState = "unlisted";
    select.prepend(current);
    if (reading) reading.textContent = `Live inverter value: ${stringValue} (not in supported list)`;
  });
  // Sync output voltage dropdown: match nearest configured value
  const ovSel = document.getElementById("output-voltage-select");
  if (ovSel && cfg.ac_output_voltage != null) {
    const v = Math.round(Number(cfg.ac_output_voltage));
    const options = Array.from(ovSel.options);
    const match = options.find(o => Math.abs(Number(o.value) - v) < 6);
    if (match) ovSel.value = match.value;
  }
  // Sync output frequency dropdown
  const ofSel = document.getElementById("output-frequency-select");
  if (ofSel && cfg.ac_output_frequency != null) {
    const f = Math.round(Number(cfg.ac_output_frequency));
    ofSel.value = String(f);
  }
}

function syncNumericSettingsForm() {
  const cfg = state.currentBatterySettings?.configured || {};
  const live = state.currentBatterySettings?.live || {};
  const valueMap = {
    set_battery_bulk_voltage: cfg.battery_bulk_voltage ?? live.battery_bulk_voltage,
    set_battery_float_voltage: cfg.battery_float_voltage ?? live.battery_float_voltage,
    set_battery_cutoff_voltage: cfg.battery_cutoff_voltage ?? live.battery_cutoff_voltage,
    set_max_charging_current: cfg.max_charging_current ?? live.max_charging_current,
    set_max_utility_charging_current: cfg.max_ac_charging_current ?? live.max_ac_charging_current,
    set_max_ac_charging_current: cfg.max_ac_charging_current,
    set_back_to_grid_voltage: cfg.battery_recharge_voltage,
    set_back_to_discharge_voltage: cfg.battery_redischarge_voltage,
    read_max_battery_discharge_current: cfg.max_battery_discharge_current,
  };
  const form = document.getElementById("inverter-numeric-form");
  Object.entries(valueMap).forEach(([k, v]) => {
    const inp = form?.elements.namedItem(k);
    if (!inp) return;
    const reading = form.querySelector(`[data-current-for="${k}"]`);
    inp.querySelectorAll?.("option[data-current-state]").forEach((option) => option.remove());
    if (v != null) {
      const stringValue = String(v);
      if (inp.tagName === "SELECT" && !Array.from(inp.options).some((option) => option.value === stringValue)) {
        const current = new Option(`Current inverter value: ${stringValue}`, stringValue, true, true);
        current.dataset.currentState = "unlisted";
        inp.prepend(current);
      }
      inp.value = stringValue;
      if ("placeholder" in inp) inp.placeholder = stringValue;
      inp.dataset.originalValue = stringValue;
      if (reading) reading.textContent = `Live inverter value: ${stringValue}${k.includes("voltage") ? " V" : k.includes("current") ? " A" : ""}${inp.readOnly ? " · managed by Pylon/BMS" : ""}`;
    } else {
      inp.value = "";
      delete inp.dataset.originalValue;
      if (inp.tagName === "SELECT") {
        const unavailable = new Option("Not reported by inverter", "", true, true);
        unavailable.disabled = true;
        unavailable.dataset.currentState = "unavailable";
        inp.prepend(unavailable);
      }
      if (reading) reading.textContent = "Not reported by QPIRI";
    }
  });
}

function renderBmsConfigSummary(config) { state.bmsConfig = config || {}; renderOperationsSummary(); }

function renderOperationsSummary() {
  const s = state.session;
  const el = (id) => document.getElementById(id);
  if (s.authenticated) { el("ops-session-title").textContent = `${s.username} · ${s.role}`; el("ops-session-summary").textContent = "Protected forms unlocked."; }
  else { el("ops-session-title").textContent = "Guest"; el("ops-session-summary").textContent = "Sign in to manage settings."; }
  const h = Boolean(state.config?.https_enabled);
  el("ops-security-title").textContent = h ? `HTTPS :${state.config?.https_port || 8443}` : "HTTP Only";
  el("ops-security-summary").textContent = h ? "TLS active." : "HTTPS not active.";
  if (state.config?.mqtt_enabled) el("ops-security-summary").textContent += ` MQTT ${state.config.mqtt_connected ? "connected" : "configured"} at ${state.config.mqtt_host}:${state.config.mqtt_port}.`;
  const p = state.batteryProfile || {};
  if (p.profile_name) { el("ops-battery-title").textContent = p.profile_name; el("ops-battery-summary").textContent = `${p.battery_model || ""}${p.computed?.estimated_pack_energy_kwh ? ` · ${p.computed.estimated_pack_energy_kwh} kWh` : ""}`; }
  else { el("ops-battery-title").textContent = "No profile"; el("ops-battery-summary").textContent = "Save a battery profile to configure."; }
  const b = state.bmsConfig || {};
  if (b.protocol) { el("ops-bms-title").textContent = b.protocol; el("ops-bms-summary").textContent = `${b.transport || "unknown"}${b.baud_rate ? ` · ${b.baud_rate} baud` : ""}`; }
  else { el("ops-bms-title").textContent = "No BMS"; el("ops-bms-summary").textContent = "Configure on the BMS page."; }
}

/* ── Data loading ──────────────────────────────────────────────── */
async function refreshCurrentBatterySettings() {
  if (batterySettingsRefreshPromise) return batterySettingsRefreshPromise;
  const button = document.getElementById("refresh-battery-settings-btn");
  const source = document.getElementById("battery-settings-source");
  const status = document.getElementById("battery-settings-read-status");
  if (button) button.disabled = true;
  if (source) source.textContent = "Reading current settings from inverter...";
  if (status) status.textContent = "Sending a fresh read-only QPIRI query. No settings are being changed.";

  batterySettingsRefreshPromise = api("/api/v1/battery/settings/current")
    .then((payload) => {
      renderCurrentBatterySettings(payload);
      return payload;
    })
    .catch((error) => {
      if (source) source.textContent = "Unable to read inverter settings";
      if (status) status.textContent = error.message || String(error);
      throw error;
    })
    .finally(() => {
      if (button) button.disabled = false;
      batterySettingsRefreshPromise = null;
    });
  return batterySettingsRefreshPromise;
}

async function refreshAdmin() {
  await refreshCurrentBatterySettings().catch(() => null);
  const batteryRequests = {
    inverterOptions: api("/api/v1/inverter/settings/options"),
    numericOptions: api("/api/v1/inverter/settings/numeric"),
    chargingCurrentOptions: api("/api/v1/inverter/settings/charging-current-options"),
  };
  const batteryEntries = Object.entries(batteryRequests);
  const batterySettled = await Promise.allSettled(batteryEntries.map(([, request]) => request));
  const batteryData = Object.fromEntries(batteryEntries.map(([key], index) => [key, batterySettled[index].status === "fulfilled" ? batterySettled[index].value : null]));
  renderInverterSettingOptions(batteryData.inverterOptions || {});
  renderNumericSettings(batteryData.numericOptions || {}, batteryData.chargingCurrentOptions || {});

  const requests = {
    users: api("/api/v1/admin/users"),
    tlsStatus: api("/api/v1/security/tls"),
    config: api("/api/v1/config"),
    batteryProfile: api("/api/v1/battery/profile"),
    batteryPresets: api("/api/v1/battery/presets"),
    flagData: api("/api/v1/inverter/settings/flags"),
    equalization: api("/api/v1/inverter/settings/equalization"),
    ledData: api("/api/v1/inverter/settings/led"),
    snapshots: api("/api/v1/inverter/settings/snapshots"),
    settingsHistory: api("/api/v1/inverter/settings/changelog"),
    bmsConfig: api("/api/v1/bms/config"),
    inverterDeviceConfig: api("/api/v1/inverter/device-config"),
    inverterDeviceCapabilities: api("/api/v1/inverter/device-capabilities"),
    inverterSerialPorts: api("/api/v1/inverter/device-config/serial-ports"),
    backups: api("/api/v1/admin/backups"),
  };
  const entries = Object.entries(requests);
  const settled = await Promise.allSettled(entries.map(([, request]) => request));
  const data = Object.fromEntries(entries.map(([key], index) => [key, settled[index].status === "fulfilled" ? settled[index].value : null]));

  renderUsers(data.users || []);
  renderTlsStatus(data.tlsStatus || { detail: "Admin access required" });
  renderConfig(data.config || {});
  renderBatteryTemplate(data.batteryProfile || {});
  renderBatteryPresets(data.batteryPresets || []);
  renderFlags(data.flagData || {});
  renderEqualization(data.equalization || {});
  renderLed(data.ledData || {});
  renderSnapshots(data.snapshots || []);
  renderSettingsHistory(data.settingsHistory || []);
  renderBmsConfigSummary(data.bmsConfig || {});
  renderInverterDeviceCapabilities(data.inverterDeviceCapabilities || {});
  renderInverterSerialPorts(data.inverterSerialPorts || {});
  renderInverterDeviceConfig(data.inverterDeviceConfig?.device_config || state.config?.device_config || {});
  renderBackups(data.backups || []);
}

async function refreshSession() {
  try { updateSessionState(await api("/api/v1/users/me")); } catch { updateSessionState({ username: "guest", role: "guest", authenticated: false }); }
}

/* ── Shared form submit helper ─────────────────────────────────── */
async function submitDropdownForm(formId, statusId, settingKeys) {
  const form = document.getElementById(formId);
  const fd = new FormData(form);
  const actionSecret = String(fd.get("action_secret") || "");
  const cfg = state.currentBatterySettings?.configured || {};
  const currentValues = {
    ...cfg,
    back_to_grid_capacity: cfg.battery_recharge_capacity,
    back_to_discharge_capacity: cfg.battery_redischarge_capacity,
    battery_cutoff_capacity: cfg.battery_cutoff_capacity,
  };
  const pending = settingKeys.map(k => {
    const v = String(fd.get(k) || "");
    const opt = (state.inverterSettingOptions[k] || []).find(i => String(i.value) === v);
    if (!opt || String(currentValues[k] ?? "") === v) return null;
    return opt;
  }).filter(Boolean);
  if (!pending.length) { document.getElementById(statusId).textContent = "No changes to apply."; return; }
  try {
    const results = [];
    for (const opt of pending) results.push(await api(`/api/v1/inverter/commands/${opt.command_name}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ command: opt.command, action_secret: actionSecret }) }));
    document.getElementById(statusId).textContent = JSON.stringify(results, null, 2);
    await refreshAdmin();
  } catch (err) { document.getElementById(statusId).textContent = err.message; }
}

async function deleteUser(userId, username) {
  const secret = prompt(`Admin PIN / password required to delete user "${username}".`);
  if (!secret) return;
  if (!confirm(`Delete user "${username}"? This cannot be undone.`)) return;
  try {
    await api(`/api/v1/admin/users/${encodeURIComponent(userId)}`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_secret: secret }),
    });
    await refreshAdmin();
  } catch (err) {
    alert(`Delete user failed: ${err.message}`);
  }
}

async function deleteSnapshot(idx) {
  if (idx < 0 || idx >= state.snapshots.length) return;
  const snap = state.snapshots[idx] || {};
  const secret = prompt(`Admin PIN / password required to delete snapshot #${idx + 1}.`);
  if (!secret) return;
  if (!confirm(`Delete snapshot #${idx + 1} from ${snap.taken_at || "unknown time"}? This cannot be undone.`)) return;
  try {
    await api(`/api/v1/inverter/settings/snapshots/${encodeURIComponent(idx)}`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_secret: secret }),
    });
    if (state.selectedSnapshotIndex === idx) {
      state.selectedSnapshotIndex = -1;
      document.getElementById("snapshot-detail")?.classList.add("hidden");
    }
    await refreshAdmin();
  } catch (err) {
    alert(`Delete snapshot failed: ${err.message}`);
  }
}

async function downloadBackup(backupId) {
  if (!backupId) return;
  const secret = prompt("Admin PIN / password required to download this secret-bearing backup.");
  if (!secret) return;
  const statusEl = document.getElementById("backup-create-status");
  statusEl.textContent = "Preparing secure download...";
  try {
    const response = await fetch(`/api/v1/admin/backups/${encodeURIComponent(backupId)}/download`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_secret: secret }),
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.detail || `Download failed (${response.status})`);
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = backupId;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
    statusEl.textContent = `Downloaded ${backupId}. Store it securely; it contains secrets.`;
  } catch (error) {
    statusEl.textContent = `Download failed: ${error.message || error}`;
  }
}

async function deleteBackup(backupId) {
  if (!backupId || !confirm(`Delete backup ${backupId}? This cannot be undone.`)) return;
  const secret = prompt("Admin PIN / password required to delete this backup.");
  if (!secret) return;
  const statusEl = document.getElementById("backup-create-status");
  try {
    await api(`/api/v1/admin/backups/${encodeURIComponent(backupId)}`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_secret: secret }),
    });
    statusEl.textContent = `Deleted ${backupId}.`;
    renderBackups(await api("/api/v1/admin/backups"));
  } catch (error) {
    statusEl.textContent = `Delete failed: ${error.message || error}`;
  }
}

/* ── Event listeners ───────────────────────────────────────────── */
document.getElementById("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { const s = await api("/api/v1/auth/login", { method: "POST", body: new FormData(e.target) }); updateSessionState({ ...s, authenticated: true }); await refreshAdmin(); }
  catch (err) { alert(`Login failed: ${err.message}`); }
});

document.getElementById("logout-compact").addEventListener("click", async () => {
  await api("/api/v1/auth/logout", { method: "POST" }); updateSessionState({ username: "guest", role: "guest", authenticated: false }); await refreshAdmin();
});

// Output Settings form
document.getElementById("output-settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await submitDropdownForm("output-settings-form", "output-settings-status", ["output_source_priority", "ac_input_range", "output_voltage", "output_frequency"]);
});

// Battery Type & Charger form
document.getElementById("battery-type-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await submitDropdownForm("battery-type-form", "battery-type-status", ["battery_type", "charger_source_priority"]);
});

// Pylon / lithium SOC threshold form
document.getElementById("battery-capacity-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await submitDropdownForm("battery-capacity-form", "battery-capacity-status", ["back_to_grid_capacity", "back_to_discharge_capacity", "battery_cutoff_capacity"]);
});

// Numeric voltage/current form
document.getElementById("inverter-numeric-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const actionSecret = String(fd.get("action_secret") || "");
  const pending = Object.keys(state.numericSettings).filter((key) => {
    const input = e.target.elements.namedItem(key);
    const value = fd.get(key);
    if (!input || value == null || value === "") return false;
    if (input.dataset.originalValue == null) return true;
    return Number(value) !== Number(input.dataset.originalValue);
  });
  if (!pending.length) { document.getElementById("inverter-numeric-status").textContent = "No settings were changed."; return; }
  try {
    const results = [];
    for (const k of pending) {
      const value = Number(fd.get(k));
      results.push(await api(`/api/v1/inverter/commands/${k}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ value, action_secret: actionSecret }) }));
    }
    document.getElementById("inverter-numeric-status").textContent = JSON.stringify(results, null, 2);
    await refreshAdmin();
  } catch (err) { document.getElementById("inverter-numeric-status").textContent = err.message; }
});

// Equalization form
document.getElementById("equalization-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const actionSecret = String(fd.get("action_secret") || "");
  const results = [];
  try {
    // Handle dropdown equalization settings
    for (const k of ["battery_equalization", "battery_equalization_realtime"]) {
      const v = String(fd.get(k) || "");
      const opt = (state.inverterSettingOptions[k] || []).find(i => String(i.value) === v);
      if (opt) results.push(await api(`/api/v1/inverter/commands/${opt.command_name}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ command: opt.command, action_secret: actionSecret }) }));
    }
    // Handle numeric equalization settings
    for (const k of ["set_equalization_voltage", "set_equalization_time", "set_equalization_timeout", "set_equalization_period", "set_equalization_max_current"]) {
      const v = fd.get(k);
      if (v != null && v !== "") {
        results.push(await api(`/api/v1/inverter/commands/${k}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ value: Number(v), action_secret: actionSecret }) }));
      }
    }
    document.getElementById("equalization-status").textContent = results.length ? JSON.stringify(results, null, 2) : "No changes.";
    await refreshAdmin();
  } catch (err) { document.getElementById("equalization-status").textContent = err.message; }
});

// Flags form
document.getElementById("flags-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const actionSecret = String(fd.get("action_secret") || "");
  const results = [];
  try {
    for (const [letter, info] of Object.entries(state.flagStates)) {
      const sel = e.target.querySelector(`[data-flag="${letter}"]`);
      if (!sel) continue;
      const wantEnabled = sel.value === "1";
      if (wantEnabled === info.enabled) continue;
      const command = wantEnabled ? `PE${letter}` : `PD${letter}`;
      results.push(await api(`/api/v1/inverter/commands/${info.command_name}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ command, action_secret: actionSecret }) }));
    }
    document.getElementById("flags-status").textContent = results.length ? JSON.stringify(results, null, 2) : "No flag changes.";
    await refreshAdmin();
  } catch (err) { document.getElementById("flags-status").textContent = err.message; }
});

// Take snapshot
document.getElementById("take-snapshot-btn").addEventListener("click", async () => {
  try {
    const result = await api("/api/v1/inverter/settings/snapshot", { method: "POST" });
    renderSnapshots([...(state.snapshots || []), result]);
    alert("Snapshot saved.");
  } catch (err) { alert(`Snapshot failed: ${err.message}`); }
});

// Restore factory defaults
document.getElementById("restore-defaults-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!confirm("Are you absolutely sure you want to restore ALL inverter settings to factory defaults?")) return;
  const fd = new FormData(e.target);
  try {
    const result = await api("/api/v1/inverter/commands/restore_factory_defaults", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Object.fromEntries(fd.entries())) });
    document.getElementById("restore-defaults-status").textContent = JSON.stringify(result, null, 2);
    await refreshAdmin();
  } catch (err) { document.getElementById("restore-defaults-status").textContent = err.message; }
});

document.getElementById("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { const r = await api("/api/v1/config/scan-interval", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scan_interval: Number(new FormData(e.target).get("scan_interval")) }) }); renderConfig(r); document.getElementById("settings-status").textContent = JSON.stringify(r, null, 2); }
  catch (err) { document.getElementById("settings-status").textContent = err.message; }
});

document.getElementById("backup-create-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const statusEl = document.getElementById("backup-create-status");
  const submitButton = form.querySelector("button[type='submit']");
  const formData = new FormData(form);
  const payload = {
    include_tls: form.elements.namedItem("include_tls").checked,
    include_mqtt: form.elements.namedItem("include_mqtt").checked,
    include_runtime_environment: form.elements.namedItem("include_runtime_environment").checked,
    retention_count: Number(formData.get("retention_count") || 10),
    action_secret: String(formData.get("action_secret") || ""),
  };
  submitButton.disabled = true;
  submitButton.textContent = "Creating Backup...";
  statusEl.textContent = "Creating a consistent SQLite backup and verifying checksums...";
  try {
    const result = await api("/api/v1/admin/backups", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    form.elements.namedItem("action_secret").value = "";
    const backup = result.backup || {};
    statusEl.textContent = `Created ${backup.filename} (${formatBytes(backup.size_bytes)}). SHA-256: ${backup.sha256 || "unavailable"}`;
    renderBackups(await api("/api/v1/admin/backups"));
  } catch (error) {
    statusEl.textContent = `Backup failed: ${error.message || error}`;
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = "Create Backup";
  }
});

document.getElementById("backup-upload-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const statusEl = document.getElementById("backup-upload-status");
  const submitButton = form.querySelector("button[type='submit']");
  submitButton.disabled = true;
  submitButton.textContent = "Uploading & Validating...";
  statusEl.textContent = "Uploading the archive. Nothing will be restored during this step.";
  try {
    const result = await api("/api/v1/admin/backups/upload", {
      method: "POST",
      body: new FormData(form),
    });
    const backup = result.backup || {};
    statusEl.textContent = `Uploaded and verified ${backup.filename} (${formatBytes(backup.size_bytes)}).`;
    form.reset();
    renderBackups(await api("/api/v1/admin/backups"));
    selectBackupForRestore(backup.id || "");
  } catch (error) {
    statusEl.textContent = `Upload rejected: ${error.message || error}`;
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = "Upload & Validate";
  }
});

document.getElementById("backup-restore-select")?.addEventListener("change", syncRestoreConfirmationHelp);

document.getElementById("backup-restore-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const formData = new FormData(form);
  const backupId = String(formData.get("backup_id") || "");
  const confirmation = String(formData.get("confirmation") || "");
  const actionSecret = String(formData.get("action_secret") || "");
  const expected = requiredRestoreConfirmation(backupId);
  const statusEl = document.getElementById("backup-restore-status");
  if (!backupId) {
    statusEl.textContent = "Select a verified backup first.";
    return;
  }
  if (confirmation !== expected) {
    statusEl.textContent = `Confirmation does not match. Type exactly: ${expected}`;
    return;
  }
  if (!confirm(`Restore ${backupId}? Lumitrace will restart and current users/settings/statistics will move to the backup timestamp.`)) return;

  const submitButton = form.querySelector("button[type='submit']");
  submitButton.disabled = true;
  submitButton.textContent = "Validating Backup...";
  renderRestoreProgress({
    status: "validating",
    phase: "preflight_validation",
    message: "Checking the archive before starting the detached restore worker.",
  });
  try {
    const result = await api(`/api/v1/admin/backups/${encodeURIComponent(backupId)}/restore`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_secret: actionSecret, confirmation }),
    });
    form.elements.namedItem("action_secret").value = "";
    form.elements.namedItem("confirmation").value = "";
    statusEl.textContent = "Restore worker started. Keep this page open; temporary connection loss is expected.";
    monitorRestoreJob(result.job?.job_id || "", result.status_token || "");
  } catch (error) {
    statusEl.textContent = `Restore was not started: ${error.message || error}`;
    renderRestoreProgress({
      status: "failed",
      phase: "not_started",
      message: "Production data was not changed.",
    });
    submitButton.disabled = false;
    submitButton.textContent = "Validate & Restore";
  }
});

document.getElementById("mqtt-config-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const p = Object.fromEntries(new FormData(e.target).entries());
  p.mqtt_enabled = p.mqtt_enabled === "true"; p.mqtt_discovery_enabled = p.mqtt_discovery_enabled === "true"; p.mqtt_enable_commands = p.mqtt_enable_commands === "true"; p.mqtt_port = Number(p.mqtt_port || 1883);
  try { const r = await api("/api/v1/config/mqtt", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(p) }); renderConfig(r); document.getElementById("mqtt-config-status").textContent = JSON.stringify(r, null, 2); e.target.elements.namedItem("mqtt_password").value = ""; e.target.elements.namedItem("action_secret").value = ""; }
  catch (err) { document.getElementById("mqtt-config-status").textContent = err.message; }
});

document.getElementById("restart-stack-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { const r = await api("/api/v1/system/restart-stack", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Object.fromEntries(new FormData(e.target).entries())) }); renderConfig(r); document.getElementById("restart-stack-status").textContent = JSON.stringify(r, null, 2); e.target.reset(); }
  catch (err) { document.getElementById("restart-stack-status").textContent = err.message; }
});

document.getElementById("inv-driver")?.addEventListener("change", () => {
  syncInverterModelSelect();
  applyInverterModelDefaults();
});

document.getElementById("inv-model")?.addEventListener("change", () => {
  applyInverterModelDefaults();
});

document.getElementById("inverter-device-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const statusEl = document.getElementById("inverter-device-status");
  const form = document.getElementById("inverter-device-form");
  const actionSecret = String(new FormData(form).get("action_secret") || "");
  if (!actionSecret) {
    statusEl.textContent = "Admin PIN / password is required.";
    return;
  }
  try {
    const payload = { ...getInverterDevicePayloadFromForm(), action_secret: actionSecret };
    const result = await api("/api/v1/inverter/device-config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    statusEl.textContent = JSON.stringify(result, null, 2);
    await refreshAdmin();
  } catch (err) {
    statusEl.textContent = err.message;
  }
});

document.getElementById("inverter-device-test")?.addEventListener("click", async () => {
  const statusEl = document.getElementById("inverter-device-status");
  const form = document.getElementById("inverter-device-form");
  const actionSecret = String(new FormData(form).get("action_secret") || "");
  if (!actionSecret) {
    statusEl.textContent = "Admin PIN / password is required.";
    return;
  }
  try {
    const payload = { ...getInverterDevicePayloadFromForm(), action_secret: actionSecret };
    const result = await api("/api/v1/inverter/device-config/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    statusEl.textContent = JSON.stringify(result, null, 2);
  } catch (err) {
    statusEl.textContent = err.message;
  }
});

document.getElementById("inverter-device-reconnect")?.addEventListener("click", async () => {
  const statusEl = document.getElementById("inverter-device-status");
  const form = document.getElementById("inverter-device-form");
  const actionSecret = String(new FormData(form).get("action_secret") || "");
  if (!actionSecret) {
    statusEl.textContent = "Admin PIN / password is required.";
    return;
  }
  try {
    const savePayload = { ...getInverterDevicePayloadFromForm(), action_secret: actionSecret };
    await api("/api/v1/inverter/device-config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(savePayload),
    });
    const reconnectResult = await api("/api/v1/inverter/device-config/reconnect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_secret: actionSecret }),
    });
    statusEl.textContent = JSON.stringify(reconnectResult, null, 2);
    await refreshAdmin();
  } catch (err) {
    statusEl.textContent = err.message;
  }
});

document.getElementById("inverter-device-scan")?.addEventListener("click", async () => {
  const statusEl = document.getElementById("inverter-device-status");
  const form = document.getElementById("inverter-device-form");
  const actionSecret = String(new FormData(form).get("action_secret") || "");
  if (!actionSecret) {
    statusEl.textContent = "Admin PIN / password is required.";
    return;
  }
  try {
    const payload = getInverterDevicePayloadFromForm();
    const scanPort = String(new FormData(form).get("scan_serial_port") || "");
    const result = await api("/api/v1/inverter/device-config/protocol-scan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action_secret: actionSecret,
        serial_port: payload.serial_port,
        scan_ports: scanPort ? [scanPort] : undefined,
        timeout_seconds: payload.timeout_seconds,
      }),
    });
    statusEl.textContent = JSON.stringify(result, null, 2);
    if (result?.detected?.recommended_device_config) {
      renderInverterDeviceConfig(result.detected.recommended_device_config);
      statusEl.textContent += "\n\nDetected config has been loaded into the form. Save and reconnect to apply.";
    }
  } catch (err) {
    statusEl.textContent = err.message;
  }
});

document.getElementById("generate-cert").addEventListener("click", async () => {
  try { renderTlsStatus(await api("/api/v1/security/tls/generate", { method: "POST" })); } catch (e) { renderTlsStatus({ error: e.message }); }
});

document.getElementById("tls-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { renderTlsStatus(await api("/api/v1/security/tls/import", { method: "POST", body: new FormData(e.target) })); } catch (err) { renderTlsStatus({ error: err.message }); }
});

document.getElementById("create-user-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { await api("/api/v1/admin/users", { method: "POST", body: new FormData(e.target) }); e.target.reset(); await refreshAdmin(); } catch (err) { alert(`Create user failed: ${err.message}`); }
});

document.getElementById("account-secrets-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { const r = await api("/api/v1/account/secrets", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Object.fromEntries(new FormData(e.target).entries())) }); document.getElementById("account-secrets-status").textContent = JSON.stringify(r, null, 2); e.target.reset(); }
  catch (err) { document.getElementById("account-secrets-status").textContent = err.message; }
});

document.getElementById("battery-profile-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const p = Object.fromEntries(new FormData(e.target).entries());
  ["total_ah","cell_count","nominal_cell_voltage","working_voltage_min_pack","working_voltage_max_pack","top_balance_cell_voltage","float_voltage_pack","absorb_voltage_pack","low_cutoff_pack","back_to_grid_voltage","back_to_discharge_voltage","rated_charge_discharge_current","max_charge_current","max_discharge_current","daily_max_dod_percent","daily_reserve_soc_percent","daily_target_max_soc_percent"].forEach(k => { p[k] = Number(p[k] || 0); });
  p.top_balance_enabled = p.top_balance_enabled === "true"; p.daily_profile_enabled = p.daily_profile_enabled === "true";
  try { const r = await api("/api/v1/battery/profile", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(p) }); renderBatteryTemplate(r); document.getElementById("battery-profile-status").textContent = JSON.stringify(r, null, 2); }
  catch (err) { document.getElementById("battery-profile-status").textContent = err.message; }
});

document.getElementById("refresh-battery-settings-btn")?.addEventListener("click", () => {
  refreshCurrentBatterySettings().catch(() => null);
});

document.querySelector('a[href="#battery-params-section"]')?.addEventListener("click", () => {
  refreshCurrentBatterySettings().catch(() => null);
});

window.addEventListener("hashchange", () => {
  if (window.location.hash === "#battery-params-section") {
    refreshCurrentBatterySettings().catch(() => null);
  }
});

// Snapshot restore
document.getElementById("snapshot-restore-btn").addEventListener("click", async () => {
  const idx = state.selectedSnapshotIndex;
  if (idx < 0 || idx >= state.snapshots.length) return;
  const secret = document.getElementById("snapshot-restore-secret").value;
  if (!secret) { document.getElementById("snapshot-restore-status").textContent = "PIN / password required."; return; }
  if (!confirm(`Restore ALL inverter settings from snapshot #${idx + 1}? This will send multiple commands to the inverter.`)) return;
  try {
    const r = await api("/api/v1/inverter/settings/snapshot/restore", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ snapshot_index: idx, action_secret: secret }) });
    document.getElementById("snapshot-restore-status").textContent = JSON.stringify(r, null, 2);
    await refreshAdmin();
  } catch (err) { document.getElementById("snapshot-restore-status").textContent = err.message; }
});

async function boot() {
  resumeRestoreMonitor();
  await Promise.allSettled([refreshSession(), refreshAdmin()]);
}
boot();
