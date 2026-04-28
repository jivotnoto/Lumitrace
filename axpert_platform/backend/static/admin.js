const state = {
  session: { username: "guest", role: "guest", authenticated: false },
  config: { scan_interval: 2, mqtt_enabled: false, mqtt_host: "mosquitto", mqtt_port: 1883, mqtt_username: "axpert", mqtt_password_configured: false, mqtt_topic_prefix: "axpert_platform", mqtt_client_id: "lumitrace", mqtt_device_name: "Lumitrace", mqtt_discovery_enabled: true, mqtt_discovery_prefix: "homeassistant", mqtt_enable_commands: false, mqtt_connected: false, mqtt_local_broker_managed: false },
  inverterSettingOptions: {},
  numericSettings: {},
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
};

function titleCase(v) { return v.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase()); }
function toValue(v) { return v == null ? "" : String(v); }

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

function renderLicenseInfo(lic) {
  const el = document.getElementById("license-info");
  if (!el) return;
  if (!lic || (!lic.valid && !lic.error)) {
    el.innerHTML = '<div class="admin-readout"><span>Status</span><strong style="color:var(--muted)">No licence data</strong></div>';
    return;
  }
  const badge = lic.valid
    ? '<strong style="color:var(--ok)">✓ Licensed</strong>'
    : `<strong style="color:var(--danger)">✗ ${lic.error || "Unlicensed"}</strong>`;
  const rows = [
    `<div class="admin-readout"><span>Status</span>${badge}</div>`,
  ];
  if (lic.licensee) rows.push(`<div class="admin-readout"><span>Licensee</span><strong>${lic.licensee}</strong></div>`);
  if (lic.email) rows.push(`<div class="admin-readout"><span>Email</span><strong>${lic.email}</strong></div>`);
  if (lic.license_id) rows.push(`<div class="admin-readout"><span>Licence ID</span><strong>${lic.license_id}</strong></div>`);
  if (lic.license_type) rows.push(`<div class="admin-readout"><span>Type</span><strong>${lic.license_type}</strong></div>`);
  if (lic.issued_at) rows.push(`<div class="admin-readout"><span>Issued</span><strong>${lic.issued_at}</strong></div>`);
  rows.push(`<div class="admin-readout"><span>Expires</span><strong>${lic.expires_at || "Never (perpetual)"}</strong></div>`);
  if (lic.max_inverters) rows.push(`<div class="admin-readout"><span>Max Inverters</span><strong>${lic.max_inverters}</strong></div>`);
  if (lic.features && lic.features.length) rows.push(`<div class="admin-readout"><span>Features</span><strong>${lic.features.join(", ")}</strong></div>`);
  if (lic.verifier_key_fingerprint) rows.push(`<div class="admin-readout"><span>Verifier Key</span><strong style="font-family:monospace;word-break:break-all">${lic.verifier_key_fingerprint}</strong></div>`);
  el.innerHTML = rows.join("");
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
    battery_nominal_voltage: " V", battery_recharge_voltage: " V",
    battery_recharge_capacity: " %", battery_redischarge_capacity: " %", battery_cutoff_capacity: " %",
  };
  document.getElementById("battery-current-cards").innerHTML = Object.entries(cfg).map(([k, v]) => {
    const label = settingLabels[k] || titleCase(k);
    const display = enumLabels[k]?.[String(v)] ?? ((v != null ? String(v) : "n/a") + (unitSuffixes[k] || ""));
    return `<article class="stat-card compact-stat"><span>${label}</span><strong>${display}</strong></article>`;
  }).join("") || "<p>Not loaded</p>";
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

function renderNumericSettings(specs) {
  state.numericSettings = specs || {};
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
  const pylonManagedVoltageKeys = ["set_battery_bulk_voltage", "set_battery_float_voltage", "set_battery_cutoff_voltage"];
  const batteryType = String(state.currentBatterySettings?.configured?.battery_type ?? "");
  grid.innerHTML = Object.entries(specs).filter(([key]) => !eqKeys.includes(key) && !(batteryType === "3" && pylonManagedVoltageKeys.includes(key))).map(([key, spec]) => `
    <label>
      <span>${labels[key] || titleCase(key)} (${spec.unit})</span>
      <input type="number" name="${key}" min="${spec.min}" max="${spec.max}" step="${spec.step}" placeholder="${spec.min}–${spec.max} ${spec.unit}">
    </label>
  `).join("");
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
  Object.entries(mapping).forEach(([k, id]) => { const sel = document.getElementById(id); if (sel && valueMap[k] != null) sel.value = String(valueMap[k]); });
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
    set_back_to_discharge_voltage: cfg.battery_recharge_voltage,
  };
  const form = document.getElementById("inverter-numeric-form");
  Object.entries(valueMap).forEach(([k, v]) => {
    const inp = form?.elements.namedItem(k);
    if (inp && v != null) {
      inp.value = String(v);
      inp.placeholder = String(v);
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
async function refreshAdmin() {
  const requests = {
    users: api("/api/v1/admin/users"),
    tlsStatus: api("/api/v1/security/tls"),
    licenseStatus: api("/api/v1/license/status"),
    config: api("/api/v1/config"),
    batteryProfile: api("/api/v1/battery/profile"),
    batteryPresets: api("/api/v1/battery/presets"),
    currentBattery: api("/api/v1/battery/settings/current"),
    inverterOptions: api("/api/v1/inverter/settings/options"),
    numericOptions: api("/api/v1/inverter/settings/numeric"),
    flagData: api("/api/v1/inverter/settings/flags"),
    equalization: api("/api/v1/inverter/settings/equalization"),
    ledData: api("/api/v1/inverter/settings/led"),
    snapshots: api("/api/v1/inverter/settings/snapshots"),
    settingsHistory: api("/api/v1/inverter/settings/changelog"),
    bmsConfig: api("/api/v1/bms/config"),
  };
  const entries = Object.entries(requests);
  const settled = await Promise.allSettled(entries.map(([, request]) => request));
  const data = Object.fromEntries(entries.map(([key], index) => [key, settled[index].status === "fulfilled" ? settled[index].value : null]));

  renderUsers(data.users || []);
  renderTlsStatus(data.tlsStatus || { detail: "Admin access required" });
  renderLicenseInfo(data.licenseStatus || {});
  renderConfig(data.config || {});
  renderBatteryTemplate(data.batteryProfile || {});
  renderBatteryPresets(data.batteryPresets || []);
  renderCurrentBatterySettings(data.currentBattery || { configured: {}, live: {} });
  renderInverterSettingOptions(data.inverterOptions || {});
  renderNumericSettings(data.numericOptions || {});
  renderFlags(data.flagData || {});
  renderEqualization(data.equalization || {});
  renderLed(data.ledData || {});
  renderSnapshots(data.snapshots || []);
  renderSettingsHistory(data.settingsHistory || []);
  renderBmsConfigSummary(data.bmsConfig || {});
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
  const pending = Object.keys(state.numericSettings).filter(k => { const v = fd.get(k); return v != null && v !== ""; });
  if (!pending.length) { document.getElementById("inverter-numeric-status").textContent = "No values entered."; return; }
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

document.getElementById("generate-cert").addEventListener("click", async () => {
  try { renderTlsStatus(await api("/api/v1/security/tls/generate", { method: "POST" })); } catch (e) { renderTlsStatus({ error: e.message }); }
});

document.getElementById("license-upload-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const statusEl = document.getElementById("license-status");
  try {
    const result = await api("/api/v1/license/install", { method: "POST", body: new FormData(e.target) });
    renderLicenseInfo(result);
    statusEl.textContent = "Licence installed successfully.";
    e.target.reset();
  } catch (err) {
    statusEl.textContent = err.message;
  }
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

async function boot() { await Promise.allSettled([refreshSession(), refreshAdmin()]); }
boot();
