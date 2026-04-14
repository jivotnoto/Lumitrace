const state = {
  session: { username: "guest", role: "guest", authenticated: false },
  config: { scan_interval: 2, https_enabled: false, https_port: 8443 },
  inverterSettingOptions: {},
  currentBatterySettings: { configured: {}, live: {} },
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
  document.getElementById("tls-status").textContent = JSON.stringify(status, null, 2);
}

function renderConfig(config) {
  state.config = { ...state.config, ...config };
  const input = document.querySelector("#settings-form input[name='scan_interval']");
  if (input) input.value = state.config.scan_interval;
}

function toValue(value) {
  return value === undefined || value === null ? "" : String(value);
}

function renderBatteryTemplate(profile) {
  const computed = profile?.computed || {};
  document.getElementById("battery-template-cards").innerHTML = [
    ["Battery Model", profile.battery_model || "n/a"],
    ["Pack Nominal", `${computed.nominal_pack_voltage ?? 0} V`],
    ["Working Range", `${profile.working_voltage_min_pack ?? 0} - ${profile.working_voltage_max_pack ?? 0} V`],
    ["Top Balance", profile.top_balance_enabled ? `${computed.top_balance_pack_voltage ?? 0} V active` : "Disabled"],
    ["Bottom Balance", profile.bottom_balance_enabled ? `${computed.bottom_balance_pack_voltage ?? 0} V active` : "Disabled"],
    ["Top Balance Pack", `${computed.top_balance_pack_voltage ?? 0} V`],
    ["Bottom Balance Pack", `${computed.bottom_balance_pack_voltage ?? 0} V`],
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
}

function renderBatteryPresets(presets) {
  const container = document.getElementById("battery-preset-cards");
  container.innerHTML = (presets || []).map((preset) => `
    <article class="stat-card preset-profile-card">
      <span>${preset.profile_name}</span>
      <strong>${preset.preset_id === "standard_80_dod" ? "Standard 80% DoD" : preset.preset_id === "top_balance" ? "Top Balance" : "Bottom Balance"}</strong>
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
  document.getElementById("battery-current-cards").innerHTML = Object.entries(configured).map(([key, value]) => `
    <article class="stat-card">
      <span>${titleCase(key)}</span>
      <strong>${value ?? "n/a"}</strong>
    </article>
  `).join("");
  document.getElementById("battery-live-cards").innerHTML = Object.entries(live).map(([key, value]) => `
    <article class="stat-card">
      <span>${titleCase(key)}</span>
      <strong>${value ?? "n/a"}</strong>
    </article>
  `).join("");
  syncInverterSettingsForm();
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
    const [users, audit, tlsStatus, config, presets, batteryProfile, batteryPresets, currentBattery, inverterSettingOptions] = await Promise.all([
      api("/api/v1/admin/users"),
      api("/api/v1/admin/audit"),
      api("/api/v1/security/tls"),
      api("/api/v1/config"),
      api("/api/v1/inverter/command-presets"),
      api("/api/v1/battery/profile"),
      api("/api/v1/battery/presets"),
      api("/api/v1/battery/settings/current"),
      api("/api/v1/inverter/settings/options"),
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
  } catch (error) {
    renderUsers([]);
    renderAudit([]);
    renderTlsStatus({ detail: error.message || "Admin access required" });
    renderPresets([]);
    renderBatteryPresets([]);
    renderCurrentBatterySettings({ configured: {}, live: {} });
    renderInverterSettingOptions({});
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
    "bottom_balance_cell_voltage",
    "float_voltage_pack",
    "absorb_voltage_pack",
    "low_cutoff_pack",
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
  payload.bottom_balance_enabled = payload.bottom_balance_enabled === "true";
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
