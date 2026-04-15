const state = {
  session: { username: "guest", role: "guest", authenticated: false },
  config: { scan_interval: 2, mqtt_enabled: false, mqtt_host: "mosquitto", mqtt_port: 1883, mqtt_username: "axpert", mqtt_password_configured: false, mqtt_topic_prefix: "axpert_platform", mqtt_client_id: "axpert-platform", mqtt_device_name: "Axpert Platform", mqtt_discovery_enabled: true, mqtt_discovery_prefix: "homeassistant", mqtt_enable_commands: false, mqtt_connected: false, mqtt_local_broker_managed: false },
  inverterSettingOptions: {},
  numericSettings: {},
  currentBatterySettings: { configured: {}, live: {} },
  batteryProfile: {},
  bmsConfig: {},
  tlsStatus: {},
};

function titleCase(v) { return v.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase()); }
function toValue(v) { return v == null ? "" : String(v); }

async function api(path, options = {}) {
  const r = await fetch(path, { credentials: "same-origin", ...options });
  if (!r.ok) throw new Error(await r.text() || `${r.status}`);
  const ct = r.headers.get("content-type") || "";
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
  document.getElementById("user-list").innerHTML = users.map(u =>
    `<li><strong>${u.username}</strong> <span class="role-pill">${u.role}</span><br><small>${u.created_at}</small></li>`
  ).join("") || "<li>Sign in as admin to load users.</li>";
}

function renderAudit(events) {
  document.getElementById("audit-list").innerHTML = events.map(e =>
    `<li><strong>${titleCase(e.action)}</strong> · ${e.actor || "system"} · ${e.status}<br><small>${e.created_at}</small></li>`
  ).join("") || "<li>Sign in as admin to load audit events.</li>";
}

function renderTlsStatus(status) {
  state.tlsStatus = status || {};
  document.getElementById("tls-status").textContent = JSON.stringify(status, null, 2);
  renderOperationsSummary();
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
  document.getElementById("battery-current-cards").innerHTML = (Object.entries(cfg).length ? Object.entries(cfg) : [["status", "Not loaded"]]).map(([k, v]) =>
    `<article class="stat-card compact-stat"><span>${titleCase(k)}</span><strong>${v ?? "n/a"}</strong></article>`
  ).join("");
  document.getElementById("battery-live-cards").innerHTML = (Object.entries(live).length ? Object.entries(live) : [["status", "Not loaded"]]).map(([k, v]) =>
    `<article class="stat-card compact-stat"><span>${titleCase(k)}</span><strong>${v ?? "n/a"}</strong></article>`
  ).join("");
  syncInverterSettingsForm();
  syncNumericSettingsForm();
  renderOperationsSummary();
}

function renderInverterSettingOptions(options) {
  state.inverterSettingOptions = options || {};
  const mapping = { battery_type: "battery-type-select", ac_input_range: "ac-input-range-select", output_source_priority: "output-source-priority-select", charger_source_priority: "charger-source-priority-select" };
  Object.entries(mapping).forEach(([k, id]) => {
    const sel = document.getElementById(id);
    const items = state.inverterSettingOptions[k] || [];
    sel.innerHTML = items.map(i => `<option value="${i.value}">${i.label}</option>`).join("");
  });
  syncInverterSettingsForm();
}

function renderNumericSettings(specs) {
  state.numericSettings = specs || {};
  const grid = document.getElementById("numeric-settings-grid");
  const labels = {
    set_battery_bulk_voltage: "Bulk (CV) voltage",
    set_battery_float_voltage: "Float voltage",
    set_battery_cutoff_voltage: "Low cutoff voltage",
    set_max_charging_current: "Max charge current",
    set_max_utility_charging_current: "Max utility charge current",
  };
  grid.innerHTML = Object.entries(specs).map(([key, spec]) => `
    <label>
      <span>${labels[key] || titleCase(key)} (${spec.unit})</span>
      <input type="number" name="${key}" min="${spec.min}" max="${spec.max}" step="${spec.step}" placeholder="${spec.min}–${spec.max} ${spec.unit}">
    </label>
  `).join("");
  syncNumericSettingsForm();
}

function syncInverterSettingsForm() {
  const cfg = state.currentBatterySettings?.configured || {};
  const mapping = { battery_type: "battery-type-select", ac_input_range: "ac-input-range-select", output_source_priority: "output-source-priority-select", charger_source_priority: "charger-source-priority-select" };
  Object.entries(mapping).forEach(([k, id]) => { const sel = document.getElementById(id); if (sel && cfg[k] != null) sel.value = String(cfg[k]); });
}

function syncNumericSettingsForm() {
  const cfg = state.currentBatterySettings?.configured || {};
  const live = state.currentBatterySettings?.live || {};
  const valueMap = {
    set_battery_bulk_voltage: cfg.battery_bulk_charging_voltage ?? live.battery_bulk_charging_voltage,
    set_battery_float_voltage: cfg.battery_float_charging_voltage ?? live.battery_float_charging_voltage,
    set_battery_cutoff_voltage: cfg.battery_under_voltage ?? live.battery_under_voltage,
    set_max_charging_current: cfg.max_charging_current ?? live.max_charging_current,
    set_max_utility_charging_current: cfg.max_utility_charging_current ?? live.max_utility_charging_current,
  };
  const form = document.getElementById("inverter-numeric-form");
  Object.entries(valueMap).forEach(([k, v]) => {
    const inp = form?.elements.namedItem(k);
    if (inp && v != null) inp.placeholder = String(v);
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

function renderPresets(presets) {
  const target = document.getElementById("preset-buttons");
  const groups = (presets || []).reduce((g, p) => { (g[p.group] = g[p.group] || []).push(p); return g; }, {});
  target.innerHTML = Object.entries(groups).map(([group, items]) => `
    <section class="preset-group"><h3>${group}</h3><div class="preset-group-grid">${items.map(i => `<button type="button" class="preset-button" data-command-name="${i.command_name}" data-command="${i.command}"><strong>${i.label}</strong><span>${i.command}</span></button>`).join("")}</div></section>
  `).join("");
  target.querySelectorAll(".preset-button").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelector("#control-form select[name='command_name']").value = btn.dataset.commandName || "";
      document.querySelector("#control-form input[name='command']").value = btn.dataset.command || "";
    });
  });
}

/* ── Data loading ──────────────────────────────────────────────── */
async function refreshAdmin() {
  try {
    const [users, audit, tlsStatus, config, presets, batteryProfile, batteryPresets, currentBattery, inverterOptions, numericOptions, bmsConfig] = await Promise.all([
      api("/api/v1/admin/users"), api("/api/v1/admin/audit"), api("/api/v1/security/tls"), api("/api/v1/config"),
      api("/api/v1/inverter/command-presets"), api("/api/v1/battery/profile"), api("/api/v1/battery/presets"),
      api("/api/v1/battery/settings/current"), api("/api/v1/inverter/settings/options"), api("/api/v1/inverter/settings/numeric"),
      api("/api/v1/bms/config"),
    ]);
    renderUsers(users); renderAudit(audit); renderTlsStatus(tlsStatus); renderConfig(config); renderPresets(presets);
    renderBatteryTemplate(batteryProfile); renderBatteryPresets(batteryPresets); renderCurrentBatterySettings(currentBattery);
    renderInverterSettingOptions(inverterOptions); renderNumericSettings(numericOptions); renderBmsConfigSummary(bmsConfig);
  } catch (e) {
    renderUsers([]); renderAudit([]); renderTlsStatus({ detail: e.message || "Admin access required" }); renderPresets([]);
    renderBatteryPresets([]); renderCurrentBatterySettings({ configured: {}, live: {} }); renderInverterSettingOptions({}); renderNumericSettings({}); renderBmsConfigSummary({});
  }
}

async function refreshSession() {
  try { updateSessionState(await api("/api/v1/users/me")); } catch { updateSessionState({ username: "guest", role: "guest", authenticated: false }); }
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

document.getElementById("inverter-settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const actionSecret = String(fd.get("action_secret") || "");
  const cfg = state.currentBatterySettings?.configured || {};
  const keys = ["battery_type", "ac_input_range", "output_source_priority", "charger_source_priority"];
  const pending = keys.map(k => {
    const v = String(fd.get(k) || "");
    const opt = (state.inverterSettingOptions[k] || []).find(i => String(i.value) === v);
    if (!opt || String(cfg[k] ?? "") === v) return null;
    return opt;
  }).filter(Boolean);
  if (!pending.length) { document.getElementById("inverter-settings-status").textContent = "No changes to apply."; return; }
  try {
    const results = [];
    for (const opt of pending) results.push(await api(`/api/v1/inverter/commands/${opt.command_name}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ command: opt.command, action_secret: actionSecret }) }));
    document.getElementById("inverter-settings-status").textContent = JSON.stringify(results, null, 2);
    await refreshAdmin();
  } catch (err) { document.getElementById("inverter-settings-status").textContent = err.message; }
});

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

document.getElementById("control-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const d = new FormData(e.target);
  try { const r = await api(`/api/v1/inverter/commands/${d.get("command_name")}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ command: d.get("command"), action_secret: d.get("action_secret") }) }); document.getElementById("command-result").textContent = JSON.stringify(r, null, 2); }
  catch (err) { document.getElementById("command-result").textContent = err.message; }
});

async function boot() { await Promise.allSettled([refreshSession(), refreshAdmin()]); }
boot();
