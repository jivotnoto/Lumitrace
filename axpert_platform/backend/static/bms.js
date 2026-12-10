const state = {
  session: { username: "guest", role: "guest", authenticated: false },
  protocols: [],
  selectedTransport: "can",
};

function titleCase(value) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function toValue(value) {
  return value === undefined || value === null ? "" : String(value);
}

function formatPercent(value, decimals = 1) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "n/a";
  return `${numeric.toFixed(decimals)}%`;
}

function formatTemperature(value) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "n/a";
  return `${numeric.toFixed(1)} C`;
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

function renderBmsStatus(status) {
  const live = status.live_metrics || {};
  document.getElementById("bms-status-cards").innerHTML = [
    ["Integration", status.integration_state],
    ["Transport", status.transport],
    ["Protocol", status.protocol],
    ["Interface", status.interface_name],
    ["Bluetooth Device", status.bluetooth_name || status.bluetooth_address || "n/a"],
    ["Battery SOC", live.battery_capacity !== undefined ? formatPercent(live.battery_capacity) : "n/a"],
    ["Battery Voltage", live.battery_voltage !== undefined ? `${live.battery_voltage} V` : "n/a"],
    ["Charge Current", live.battery_charging_current !== undefined ? `${live.battery_charging_current} A` : "n/a"],
    ["Discharge Current", live.battery_discharge_current !== undefined ? `${live.battery_discharge_current} A` : "n/a"],
    ["Battery Temp", formatTemperature(live.battery_temperature)],
    [
      "Temp Range",
      live.battery_temperature_min !== undefined || live.battery_temperature_max !== undefined
        ? `${formatTemperature(live.battery_temperature_min)} - ${formatTemperature(live.battery_temperature_max)}`
        : "n/a",
    ],
    ["Temp Sensors", live.battery_temperature_sensor_count ?? "n/a"],
    ["Bluetooth Poll Time", status.bluetooth_live_collected_at || "n/a"],
  ].map(([label, value]) => `
    <article class="stat-card">
      <span>${label}</span>
      <strong>${value ?? "n/a"}</strong>
    </article>
  `).join("");
  const statusLines = [status.message || ""];
  if (status.bluetooth_last_error) {
    statusLines.push(`Last BLE error: ${status.bluetooth_last_error}`);
  }
  document.getElementById("bms-status-message").textContent = statusLines.filter(Boolean).join("\n");
}

function renderBmsConfig(config) {
  const form = document.getElementById("bms-config-form");
  Object.entries(config || {}).forEach(([key, value]) => {
    const field = form.elements.namedItem(key);
    if (field) field.value = typeof value === "boolean" ? String(value) : toValue(value);
  });
  updateTransportFields(form.elements.namedItem("transport")?.value || "can");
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
  updateTransportFields(selected.transport || "can");
  if (Number(selected.baud_rate || 0) > 0) {
    form.elements.namedItem("baud_rate").value = String(selected.baud_rate);
  }
}

function updateTransportFields(transport) {
  state.selectedTransport = transport;
  document.querySelectorAll(".transport-field").forEach((element) => {
    element.classList.add("hidden");
    if (element.classList.contains(`transport-${transport}`)) {
      element.classList.remove("hidden");
    }
  });
  const protocolSelect = document.getElementById("bms-protocol-select");
  const matching = state.protocols.filter((item) => item.transport === transport);
  if (!matching.some((item) => item.id === protocolSelect.value) && matching.length > 0) {
    protocolSelect.value = matching[0].id;
  }
}

function renderBluetoothDevices(devices) {
  const tableRows = document.getElementById("bluetooth-device-rows");
  if (!devices || devices.length === 0) {
    tableRows.innerHTML = `<tr><td colspan="5">No BLE devices found during the scan window.</td></tr>`;
    return;
  }
  tableRows.innerHTML = devices.map((item) => `
    <tr>
      <td>${item.name || "Unknown"}</td>
      <td>${item.address || "n/a"}</td>
      <td>${item.rssi ?? "n/a"}</td>
      <td>${item.is_likely_bms ? "Yes" : "No"}</td>
      <td><button type="button" class="ghost-button use-bt-device" data-address="${item.address || ""}" data-name="${item.name || ""}">Use</button></td>
    </tr>
  `).join("");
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

document.getElementById("logout-compact").addEventListener("click", async () => {
  await api("/api/v1/auth/logout", { method: "POST" });
  updateSessionState({ username: "guest", role: "guest", authenticated: false });
});

document.getElementById("bms-protocol-select").addEventListener("change", (event) => {
  applyProtocolDefaults(event.target.value);
});

document.getElementById("bms-transport-select").addEventListener("change", (event) => {
  updateTransportFields(event.target.value);
  const matching = state.protocols.find((item) => item.transport === event.target.value);
  if (matching) {
    document.getElementById("bms-protocol-select").value = matching.id;
    applyProtocolDefaults(matching.id);
  }
});

document.getElementById("discover-bms").addEventListener("click", async () => {
  const status = document.getElementById("bluetooth-discovery-status");
  status.textContent = "Scanning for nearby BLE devices...";
  try {
    const result = await api("/api/v1/bms/bluetooth/discover?timeout_seconds=6");
    renderBluetoothDevices(result.devices || []);
    status.textContent = result.message || "Scan complete.";
  } catch (error) {
    status.textContent = `Discovery failed: ${error.message}`;
  }
});

document.getElementById("bluetooth-device-rows").addEventListener("click", (event) => {
  const button = event.target.closest(".use-bt-device");
  if (!button) return;
  const form = document.getElementById("bms-config-form");
  form.elements.namedItem("transport").value = "bluetooth";
  updateTransportFields("bluetooth");
  form.elements.namedItem("bluetooth_address").value = button.dataset.address || "";
  form.elements.namedItem("bluetooth_name").value = button.dataset.name || "";
  const btProtocol = state.protocols.find((item) => item.transport === "bluetooth");
  if (btProtocol) {
    form.elements.namedItem("protocol").value = btProtocol.id;
  }
});

document.getElementById("bms-config-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const payload = Object.fromEntries(new FormData(event.target).entries());
  payload.enabled = payload.enabled === "true";
  ["baud_rate", "battery_nodes", "poll_interval_seconds"].forEach((key) => {
    payload[key] = Number(payload[key] || 0);
  });
  payload.transport = String(payload.transport || "can").toLowerCase();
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
