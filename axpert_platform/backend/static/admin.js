const state = {
  session: { username: "guest", role: "guest", authenticated: false },
  config: {
    scan_interval: 2,
    https_enabled: false,
    https_port: 8443,
    mqtt_enabled: false,
    mqtt_host: "mosquitto",
    mqtt_port: 1883,
    mqtt_username: "axpert",
    mqtt_password_configured: false,
    mqtt_topic_prefix: "axpert_platform",
    mqtt_client_id: "axpert-platform",
    mqtt_device_name: "Axpert Platform",
    mqtt_discovery_enabled: true,
    mqtt_discovery_prefix: "homeassistant",
    mqtt_enable_commands: false,
    mqtt_connected: false,
    mqtt_local_broker_managed: false,
  },
  inverterSettingOptions: {},
  currentBatterySettings: { configured: {}, live: {} },
  batteryProfile: {},
  bmsConfig: {},
  tlsStatus: {},
};

function titleCase(value) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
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
  document.getElementById("session-user-label").textContent = session.authenticated
    ? `${session.username} · ${session.role}`
    : "Guest";
  document.getElementById("login-form").classList.toggle("hidden", session.authenticated);
  document.getElementById("session-summary").classList.toggle("hidden", !session.authenticated);
  renderOperationsSummary();
}

function renderUsers(users) {
  document.getElementById("user-list").innerHTML = users.map((user) =>
    `<li><strong>${user.username}</strong><br><span class="role-pill">${user.role}</span><br><small>${user.created_at}</small></li>`
  ).join("") || "<li>Sign in as admin to load users.</li>";
}

function renderAudit(events) {
  document.getElementById("audit-list").innerHTML = events.map((event) =>
    `<li><strong>${titleCase(event.action)}</strong><br>${event.actor || "system"} · ${event.status}<br><small>${event.created_at}</small></li>`
  ).join("") || "<li>Sign in as admin to load audit events.</li>";
}

function renderTlsStatus(status) {
  state.tlsStatus = status || {};
  document.getElementById("tls-status").textContent = JSON.stringify(status, null, 2);
  renderOperationsSummary();
}

function renderConfig(config) {
  state.config = { ...state.config, ...config };
  const input = document.querySelector("#settings-form input[name='scan_interval']");
  if (input) input.value = state.config.scan_interval;
  const mqttForm = document.getElementById("mqtt-config-form");
  if (mqttForm) {
    mqttForm.elements.namedItem("mqtt_enabled").value = String(Boolean(state.config.mqtt_enabled));
    mqttForm.elements.namedItem("mqtt_host").value = toValue(state.config.mqtt_host);
    mqttForm.elements.namedItem("mqtt_port").value = toValue(state.config.mqtt_port);
    mqttForm.elements.namedItem("mqtt_username").value = toValue(state.config.mqtt_username);
    mqttForm.elements.namedItem("mqtt_topic_prefix").value = toValue(state.config.mqtt_topic_prefix);
    mqttForm.elements.namedItem("mqtt_client_id").value = toValue(state.config.mqtt_client_id);
    mqttForm.elements.namedItem("mqtt_device_name").value = toValue(state.config.mqtt_device_name);
    mqttForm.elements.namedItem("mqtt_discovery_enabled").value = String(Boolean(state.config.mqtt_discovery_enabled));
    mqttForm.elements.namedItem("mqtt_discovery_prefix").value = toValue(state.config.mqtt_discovery_prefix);
    mqttForm.elements.namedItem("mqtt_enable_commands").value = String(Boolean(state.config.mqtt_enable_commands));
  }
  renderOperationsSummary();
}

function toValue(value) {
  return value === undefined || value === null ? "" : String(value);
}

function renderBatteryTemplate(profile) {
  state.batteryProfile = profile || {};
  const computed = profile?.computed || {};
  document.getElementById("battery-template-cards").innerHTML = [
    ["Battery Model", profile.battery_model || "n/a"],
    ["Pack Nominal", `${computed.nominal_pack_voltage ?? 0} V`],
    ["Working Range", `${profile.working_voltage_min_pack ?? 0} - ${profile.working_voltage_max_pack ?? 0} V`],
    ["Top Balance", profile.top_balance_enabled ? `${computed.top_balance_pack_voltage ?? 0} V active` : "Disabled"],
    ["Top Balance Pack", `${computed.top_balance_pack_voltage ?? 0} V`],
    ["Bulk", `${profile.absorb_voltage_pack ?? 0} V`],
    ["Float", `${profile.float_voltage_pack ?? 0} V`],
    ["Cutoff", `${profile.low_cutoff_pack ?? 0} V`],
    ["Back To Grid", `${profile.back_to_grid_voltage ?? 0} V`],
    ["Back To Discharge", `${profile.back_to_discharge_voltage ?? 0} V`],
    ["Estimated Energy", `${computed.estimated_pack_energy_kwh ?? 0} kWh`],
    ["Daily Life Profile", profile.daily_profile_enabled ? `${profile.daily_max_dod_percent}% DoD / ${computed.recommended_daily_soc_window}` : "Disabled"],
  ].map(([label, value]) => `
    <article class="stat-card">
      <span>${label}</span>
      <strong>${value}</strong>
    </article>
  `).join("");

  const form = document.getElementById("battery-profile-form");
  if (!form) return;
  Object.entries(profile || {}).forEach(([key, value]) => {
    const field = form.elements.namedItem(key);
    if (field && key !== "computed") field.value = toValue(value);
  });
  renderOperationsSummary();
}

function renderBatteryPresets(presets) {
  const container = document.getElementById("battery-preset-cards");
  const presetLabel = {
    standard_80_dod: "Standard 80% DoD",
    top_balance: "Top Balance",
  };
  container.innerHTML = (presets || []).map((preset) => `
    <article class="stat-card preset-profile-card">
      <span>${preset.profile_name}</span>
      <strong>${presetLabel[preset.preset_id] || titleCase(preset.preset_id)}</strong>
      <small>${preset.notes || ""}</small>
      <button type="button" class="apply-preset-button" data-preset-id="${preset.preset_id}">Apply Profile</button>
    </article>
  `).join("");
  container.querySelectorAll(".apply-preset-button").forEach((button) => {
    button.addEventListener("click", async () => {
      try {
        const actionSecret = document.getElementById("battery-preset-secret").value;
        const result = await api("/api/v1/battery/profile/apply-preset", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ preset_id: button.dataset.presetId, action_secret: actionSecret }),
        });
        renderBatteryTemplate(result);
        document.getElementById("battery-profile-status").textContent = JSON.stringify(result, null, 2);
      } catch (error) {
        document.getElementById("battery-profile-status").textContent = error.message;
      }
    });
  });
}

function renderCurrentBatterySettings(payload) {
  state.currentBatterySettings = payload || { configured: {}, live: {} };
  const configured = payload?.configured || {};
  const live = payload?.live || {};
  document.getElementById("battery-current-cards").innerHTML = (Object.entries(configured).length ? Object.entries(configured) : [["status", "No inverter settings loaded"]]).map(([key, value]) => `
    <article class="stat-card">
      <span>${titleCase(key)}</span>
      <strong>${value ?? "n/a"}</strong>
    </article>
  `).join("");
  document.getElementById("battery-live-cards").innerHTML = (Object.entries(live).length ? Object.entries(live) : [["status", "No live battery data loaded"]]).map(([key, value]) => `
    <article class="stat-card">
      <span>${titleCase(key)}</span>
      <strong>${value ?? "n/a"}</strong>
    </article>
  `).join("");
  syncInverterSettingsForm();
  renderOperationsSummary();
}

function renderInverterSettingOptions(options) {
  state.inverterSettingOptions = options || {};
  const mapping = {
    battery_type: "battery-type-select",
    ac_input_range: "ac-input-range-select",
    output_source_priority: "output-source-priority-select",
    charger_source_priority: "charger-source-priority-select",
  };
  Object.entries(mapping).forEach(([key, elementId]) => {
    const select = document.getElementById(elementId);
    const entries = state.inverterSettingOptions[key] || [];
    select.innerHTML = entries.map((item) => `<option value="${item.value}">${item.label}</option>`).join("");
  });
  syncInverterSettingsForm();
}

function syncInverterSettingsForm() {
  const configured = state.currentBatterySettings?.configured || {};
  const mapping = {
    battery_type: "battery-type-select",
    ac_input_range: "ac-input-range-select",
    output_source_priority: "output-source-priority-select",
    charger_source_priority: "charger-source-priority-select",
  };
  Object.entries(mapping).forEach(([key, elementId]) => {
    const select = document.getElementById(elementId);
    if (select && configured[key] !== undefined && configured[key] !== null) {
      select.value = String(configured[key]);
    }
  });
}

function renderBmsConfigSummary(config) {
  state.bmsConfig = config || {};
  renderOperationsSummary();
}

function renderOperationsSummary() {
  const sessionTitle = document.getElementById("ops-session-title");
  const sessionSummary = document.getElementById("ops-session-summary");
  const securityTitle = document.getElementById("ops-security-title");
  const securitySummary = document.getElementById("ops-security-summary");
  const batteryTitle = document.getElementById("ops-battery-title");
  const batterySummary = document.getElementById("ops-battery-summary");
  const bmsTitle = document.getElementById("ops-bms-title");
  const bmsSummary = document.getElementById("ops-bms-summary");
  if (!sessionTitle || !sessionSummary || !securityTitle || !securitySummary || !batteryTitle || !batterySummary || !bmsTitle || !bmsSummary) {
    return;
  }

  if (state.session.authenticated) {
    sessionTitle.textContent = `${state.session.username} · ${state.session.role}`;
    sessionSummary.textContent = "Protected forms are unlocked for your role. Admin-only sections still require endpoint permission checks.";
  } else {
    sessionTitle.textContent = "Guest";
    sessionSummary.textContent = "Read-only session. Sign in as admin to manage users, battery templates, TLS, and protected settings.";
  }

  const httpsEnabled = Boolean(state.config?.https_enabled);
  securityTitle.textContent = httpsEnabled ? `HTTPS Live :${state.config?.https_port || 8443}` : "HTTP Only";
  securitySummary.textContent = httpsEnabled
    ? "TLS material is present. Use the HTTPS URL on your LAN clients and trust the certificate if it is self-signed."
    : "HTTPS is not active right now. Generate or import a certificate to expose the secure admin endpoint.";

  if (state.config?.mqtt_enabled) {
    securitySummary.textContent += ` MQTT ${state.config.mqtt_connected ? "is connected" : "is configured but not connected"} at ${state.config.mqtt_host}:${state.config.mqtt_port}.`;
  }

  const profile = state.batteryProfile || {};
  const computed = profile.computed || {};
  if (profile.profile_name) {
    batteryTitle.textContent = profile.profile_name;
    const profileModes = [
      profile.top_balance_enabled ? "Top balance on" : null,
      profile.daily_profile_enabled ? `${profile.daily_max_dod_percent || 0}% DoD daily` : null,
    ].filter(Boolean).join(" · ");
    batterySummary.textContent = `${profile.battery_model || "Battery model not set"}${profileModes ? ` · ${profileModes}` : ""}${computed.estimated_pack_energy_kwh ? ` · ${computed.estimated_pack_energy_kwh} kWh` : ""}`;
  } else {
    batteryTitle.textContent = "No battery profile";
    batterySummary.textContent = "Save a battery profile to keep commissioning, balancing, and normal daily limits in one place.";
  }

  const bms = state.bmsConfig || {};
  if (bms.protocol || bms.transport) {
    bmsTitle.textContent = bms.protocol || "Configured";
    bmsSummary.textContent = `${bms.transport || "transport unknown"}${bms.baud_rate ? ` · ${bms.baud_rate} baud` : ""}${bms.interface_name ? ` · ${bms.interface_name}` : ""}`;
  } else {
    bmsTitle.textContent = "No BMS config";
    bmsSummary.textContent = "BMS communication parameters are not loaded yet. Configure protocol, transport, and interface on the BMS page.";
  }
}

function groupPresets(presets) {
  return presets.reduce((groups, preset) => {
    groups[preset.group] = groups[preset.group] || [];
    groups[preset.group].push(preset);
    return groups;
  }, {});
}

function renderPresets(presets) {
  const groups = groupPresets(presets || []);
  const target = document.getElementById("preset-buttons");
  target.innerHTML = Object.entries(groups).map(([group, items]) => `
    <section class="preset-group">
      <h3>${group}</h3>
      <div class="preset-group-grid">
        ${items.map((item) => `
          <button type="button" class="preset-button" data-command-name="${item.command_name}" data-command="${item.command}">
            <strong>${item.label}</strong>
            <span>${item.command}</span>
          </button>
        `).join("")}
      </div>
    </section>
  `).join("");

  target.querySelectorAll(".preset-button").forEach((button) => {
    button.addEventListener("click", () => {
      document.querySelector("#control-form select[name='command_name']").value = button.dataset.commandName || "";
      document.querySelector("#control-form input[name='command']").value = button.dataset.command || "";
    });
  });
}

async function refreshAdmin() {
  try {
    const [users, audit, tlsStatus, config, presets, batteryProfile, batteryPresets, currentBattery, inverterSettingOptions, bmsConfig] = await Promise.all([
      api("/api/v1/admin/users"),
      api("/api/v1/admin/audit"),
      api("/api/v1/security/tls"),
      api("/api/v1/config"),
      api("/api/v1/inverter/command-presets"),
      api("/api/v1/battery/profile"),
      api("/api/v1/battery/presets"),
      api("/api/v1/battery/settings/current"),
      api("/api/v1/inverter/settings/options"),
      api("/api/v1/bms/config"),
    ]);
    renderUsers(users);
    renderAudit(audit);
    renderTlsStatus(tlsStatus);
    renderConfig(config);
    renderPresets(presets);
    renderBatteryTemplate(batteryProfile);
    renderBatteryPresets(batteryPresets);
    renderCurrentBatterySettings(currentBattery);
    renderInverterSettingOptions(inverterSettingOptions);
    renderBmsConfigSummary(bmsConfig);
  } catch (error) {
    renderUsers([]);
    renderAudit([]);
    renderTlsStatus({ detail: error.message || "Admin access required" });
    renderPresets([]);
    renderBatteryPresets([]);
    renderCurrentBatterySettings({ configured: {}, live: {} });
    renderInverterSettingOptions({});
    renderBmsConfigSummary({});
    const batteryStatus = document.getElementById("battery-profile-status");
    if (batteryStatus) batteryStatus.textContent = error.message || "Admin access required";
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
    await refreshAdmin();
  } catch (error) {
    alert(`Login failed: ${error.message}`);
  }
});

document.getElementById("logout").addEventListener("click", async () => {
  await api("/api/v1/auth/logout", { method: "POST" });
  updateSessionState({ username: "guest", role: "guest", authenticated: false });
  await refreshAdmin();
});

document.getElementById("logout-compact").addEventListener("click", async () => {
  await api("/api/v1/auth/logout", { method: "POST" });
  updateSessionState({ username: "guest", role: "guest", authenticated: false });
  await refreshAdmin();
});

document.getElementById("settings-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const scanInterval = Number(new FormData(event.target).get("scan_interval"));
  try {
    const result = await api("/api/v1/config/scan-interval", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scan_interval: scanInterval }),
    });
    renderConfig(result);
    document.getElementById("settings-status").textContent = JSON.stringify(result, null, 2);
  } catch (error) {
    document.getElementById("settings-status").textContent = error.message;
  }
});

document.getElementById("mqtt-config-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  const payload = Object.fromEntries(formData.entries());
  payload.mqtt_enabled = payload.mqtt_enabled === "true";
  payload.mqtt_discovery_enabled = payload.mqtt_discovery_enabled === "true";
  payload.mqtt_enable_commands = payload.mqtt_enable_commands === "true";
  payload.mqtt_port = Number(payload.mqtt_port || 1883);
  try {
    const result = await api("/api/v1/config/mqtt", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    renderConfig(result);
    document.getElementById("mqtt-config-status").textContent = JSON.stringify(result, null, 2);
    event.target.elements.namedItem("mqtt_password").value = "";
    event.target.elements.namedItem("action_secret").value = "";
  } catch (error) {
    document.getElementById("mqtt-config-status").textContent = error.message;
  }
});

document.getElementById("restart-stack-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  const payload = Object.fromEntries(formData.entries());
  try {
    const result = await api("/api/v1/system/restart-stack", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    renderConfig(result);
    document.getElementById("restart-stack-status").textContent = JSON.stringify(result, null, 2);
    event.target.reset();
  } catch (error) {
    document.getElementById("restart-stack-status").textContent = error.message;
  }
});

document.getElementById("generate-cert").addEventListener("click", async () => {
  try {
    renderTlsStatus(await api("/api/v1/security/tls/generate", { method: "POST" }));
  } catch (error) {
    renderTlsStatus({ error: error.message });
  }
});

document.getElementById("tls-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  try {
    renderTlsStatus(await api("/api/v1/security/tls/import", { method: "POST", body: formData }));
  } catch (error) {
    renderTlsStatus({ error: error.message });
  }
});

document.getElementById("create-user-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  try {
    await api("/api/v1/admin/users", { method: "POST", body: formData });
    event.target.reset();
    await refreshAdmin();
  } catch (error) {
    alert(`Create user failed: ${error.message}`);
  }
});

document.getElementById("account-secrets-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  const payload = Object.fromEntries(formData.entries());
  try {
    const result = await api("/api/v1/account/secrets", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    document.getElementById("account-secrets-status").textContent = JSON.stringify(result, null, 2);
    event.target.reset();
  } catch (error) {
    document.getElementById("account-secrets-status").textContent = error.message;
  }
});

document.getElementById("battery-profile-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  const payload = Object.fromEntries(formData.entries());
  [
    "total_ah",
    "cell_count",
    "nominal_cell_voltage",
    "working_voltage_min_pack",
    "working_voltage_max_pack",
    "top_balance_cell_voltage",
    "float_voltage_pack",
    "absorb_voltage_pack",
    "low_cutoff_pack",
    "back_to_grid_voltage",
    "back_to_discharge_voltage",
    "rated_charge_discharge_current",
    "max_charge_current",
    "max_discharge_current",
    "daily_max_dod_percent",
    "daily_reserve_soc_percent",
    "daily_target_max_soc_percent",
  ].forEach((key) => {
    payload[key] = Number(payload[key] || 0);
  });
  payload.top_balance_enabled = payload.top_balance_enabled === "true";
  payload.daily_profile_enabled = payload.daily_profile_enabled === "true";
  try {
    const result = await api("/api/v1/battery/profile", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    renderBatteryTemplate(result);
    document.getElementById("battery-profile-status").textContent = JSON.stringify(result, null, 2);
  } catch (error) {
    document.getElementById("battery-profile-status").textContent = error.message;
  }
});

document.getElementById("inverter-settings-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  const actionSecret = String(formData.get("action_secret") || "");
  const configured = state.currentBatterySettings?.configured || {};
  const keys = ["battery_type", "ac_input_range", "output_source_priority", "charger_source_priority"];
  const pending = keys
    .map((key) => {
      const selectedValue = String(formData.get(key) || "");
      const option = (state.inverterSettingOptions[key] || []).find((item) => String(item.value) === selectedValue);
      if (!option || String(configured[key] ?? "") === selectedValue) return null;
      return option;
    })
    .filter(Boolean);

  if (!pending.length) {
    document.getElementById("inverter-settings-status").textContent = "No inverter battery setting changes to apply.";
    return;
  }

  try {
    const results = [];
    for (const option of pending) {
      results.push(await api(`/api/v1/inverter/commands/${option.command_name}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: option.command, action_secret: actionSecret }),
      }));
    }
    document.getElementById("inverter-settings-status").textContent = JSON.stringify(results, null, 2);
    await refreshAdmin();
  } catch (error) {
    document.getElementById("inverter-settings-status").textContent = error.message;
  }
});

document.getElementById("control-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = new FormData(event.target);
  try {
    const response = await api(`/api/v1/inverter/commands/${data.get("command_name")}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ command: data.get("command"), action_secret: data.get("action_secret") }),
    });
    document.getElementById("command-result").textContent = JSON.stringify(response, null, 2);
  } catch (error) {
    document.getElementById("command-result").textContent = error.message;
  }
});

async function boot() {
  await Promise.allSettled([refreshSession(), refreshAdmin()]);
}

boot();
