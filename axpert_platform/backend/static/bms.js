const state = {
  session: { username: "guest", role: "guest", authenticated: false },
  protocols: [],
};

function titleCase(value) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function toValue(value) {
  return value === undefined || value === null ? "" : String(value);
}

async function api(path, options = {}) {
  const response = await fetch(path, { credentials: "same-origin", ...options });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `${response.status}`);
  }
  const contentType = response.headers.get("content-type") || "";
  return contentType.includes("application/json") ? response.json() : response.text();
}

function updateSessionState(session) {
  state.session = session;
  document.getElementById("session-state").textContent = session.authenticated
    ? `Signed in as ${session.username} (${session.role})`
    : "Guest session";
}

function renderBmsStatus(status) {
  const live = status.live_metrics || {};
  document.getElementById("bms-status-cards").innerHTML = [
    ["Integration", status.integration_state],
    ["Transport", status.transport],
    ["Protocol", status.protocol],
    ["Interface", status.interface_name],
    ["Battery SOC", live.battery_capacity !== undefined ? `${live.battery_capacity} %` : "n/a"],
    ["Battery Voltage", live.battery_voltage !== undefined ? `${live.battery_voltage} V` : "n/a"],
    ["Charge Current", live.battery_charging_current !== undefined ? `${live.battery_charging_current} A` : "n/a"],
    ["Discharge Current", live.battery_discharge_current !== undefined ? `${live.battery_discharge_current} A` : "n/a"],
  ].map(([label, value]) => `
    <article class="stat-card">
      <span>${label}</span>
      <strong>${value ?? "n/a"}</strong>
    </article>
  `).join("");
  document.getElementById("bms-status-message").textContent = status.message || "";
}

function renderBmsConfig(config) {
  const form = document.getElementById("bms-config-form");
  Object.entries(config || {}).forEach(([key, value]) => {
    const field = form.elements.namedItem(key);
    if (field) field.value = typeof value === "boolean" ? String(value) : toValue(value);
  });
}

function renderProtocolOptions(protocols, selectedId) {
  state.protocols = protocols || [];
  const select = document.getElementById("bms-protocol-select");
  select.innerHTML = state.protocols.map((item) => `
    <option value="${item.id}">${item.label}</option>
  `).join("");
  if (selectedId) select.value = selectedId;
}

function applyProtocolDefaults(protocolId) {
  const selected = state.protocols.find((item) => item.id === protocolId);
  if (!selected) return;
  const form = document.getElementById("bms-config-form");
  form.elements.namedItem("transport").value = selected.transport || "";
  if (Number(selected.baud_rate || 0) > 0) {
    form.elements.namedItem("baud_rate").value = String(selected.baud_rate);
  }
}

function renderBatteryProfile(profile) {
  const computed = profile?.computed || {};
  document.getElementById("battery-profile-cards").innerHTML = [
    ["Profile", profile.profile_name],
    ["Preset", profile.preset_id || "custom"],
    ["Battery Model", profile.battery_model],
    ["Chemistry", profile.chemistry],
    ["Total Capacity", `${profile.total_ah} Ah`],
    ["Cell Count", profile.cell_count],
    ["Working Range", `${profile.working_voltage_min_pack} - ${profile.working_voltage_max_pack} V`],
    ["Nominal Pack", `${computed.nominal_pack_voltage} V`],
    ["Top Balance", profile.top_balance_enabled ? `${computed.top_balance_pack_voltage} V` : "Disabled"],
    ["Bottom Balance", profile.bottom_balance_enabled ? `${computed.bottom_balance_pack_voltage} V` : "Disabled"],
    ["Estimated Energy", `${computed.estimated_pack_energy_kwh} kWh`],
    ["Daily Life Profile", profile.daily_profile_enabled ? `${profile.daily_max_dod_percent}% DoD / ${computed.recommended_daily_soc_window}` : "Disabled"],
  ].map(([label, value]) => `
    <article class="stat-card">
      <span>${label}</span>
      <strong>${value ?? "n/a"}</strong>
    </article>
  `).join("");
}

async function refreshPage() {
  const [status, profile, protocols] = await Promise.all([
    api("/api/v1/bms/status"),
    api("/api/v1/battery/profile"),
    api("/api/v1/bms/protocols"),
  ]);
  renderBmsStatus(status);
  renderBatteryProfile(profile);
  try {
    const config = await api("/api/v1/bms/config");
    renderProtocolOptions(protocols, config.protocol);
    renderBmsConfig(config);
  } catch (error) {
    document.getElementById("bms-config-status").textContent = error.message;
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

document.getElementById("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  try {
    const session = await api("/api/v1/auth/login", { method: "POST", body: formData });
    updateSessionState({ ...session, authenticated: true });
    await refreshPage();
  } catch (error) {
    alert(`Login failed: ${error.message}`);
  }
});

document.getElementById("logout").addEventListener("click", async () => {
  await api("/api/v1/auth/logout", { method: "POST" });
  updateSessionState({ username: "guest", role: "guest", authenticated: false });
});

document.getElementById("bms-protocol-select").addEventListener("change", (event) => {
  applyProtocolDefaults(event.target.value);
});

document.getElementById("bms-config-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const payload = Object.fromEntries(new FormData(event.target).entries());
  payload.enabled = payload.enabled === "true";
  ["baud_rate", "battery_nodes", "poll_interval_seconds"].forEach((key) => {
    payload[key] = Number(payload[key] || 0);
  });
  try {
    const result = await api("/api/v1/bms/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    renderBmsConfig(result);
    document.getElementById("bms-config-status").textContent = JSON.stringify(result, null, 2);
    await refreshPage();
  } catch (error) {
    document.getElementById("bms-config-status").textContent = error.message;
  }
});

async function boot() {
  await Promise.allSettled([refreshSession(), refreshPage()]);
}

boot();
