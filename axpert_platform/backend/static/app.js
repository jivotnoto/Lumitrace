const state = {
  history: [],
  session: { username: "guest", role: "guest", authenticated: false },
  config: { scan_interval: 2, https_enabled: false, https_port: 8443 },
};

const summaryKeys = [
  ["pv_power", "PV Power", "W"],
  ["ac_output_active_power", "Load", "W"],
  ["grid_power", "Grid", "W"],
  ["battery_voltage", "Battery", "V"],
  ["battery_capacity", "Capacity", "%"],
  ["heat_sink_temperature", "Temp", "C"],
];

const statHighlights = [
  ["pv_power", "PV Power"],
  ["ac_output_active_power", "Load Power"],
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
  return value
    .replaceAll("_", " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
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

function formatMetric(value, unit = "") {
  if (value === undefined || value === null || value === "") return "n/a";
  return `${value}${unit ? ` ${unit}` : ""}`;
}

function formatEnergy(value) {
  if (value === undefined || value === null) return "0.00 kWh";
  return `${Number(value).toFixed(2)} kWh`;
}

function renderSummary(snapshot) {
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
}

function updateBatteryPanel(snapshot) {
  const metrics = snapshot?.metrics || {};
  const alerts = snapshot?.alerts || {};
  const soc = Number(metrics.battery_capacity || 0);
  const circumference = 301.44;
  const offset = circumference - ((Math.max(0, Math.min(100, soc)) / 100) * circumference);
  document.getElementById("battery-ring").style.strokeDashoffset = String(offset);
  document.getElementById("battery-percent").textContent = Number.isFinite(soc) && soc > 0 ? `${soc}%` : "n/a";
  document.getElementById("battery-voltage").textContent = formatMetric(metrics.battery_voltage, "V");
  document.getElementById("battery-charge-current").textContent = formatMetric(metrics.battery_charging_current, "A");
  document.getElementById("battery-discharge-current").textContent = formatMetric(metrics.battery_discharge_current, "A");
  document.getElementById("battery-targets").textContent =
    `${formatMetric(metrics.battery_cutoff_voltage, "V")} / ${formatMetric(metrics.battery_bulk_voltage, "V")} / ${formatMetric(metrics.battery_float_voltage, "V")}`;
  document.getElementById("battery-mode").textContent = alerts.mode ? `Mode ${alerts.mode}` : "Mode unknown";
}

function renderSystemOverview(snapshot) {
  const metrics = snapshot?.metrics || {};
  document.getElementById("system-list").innerHTML = `
    <dt>Inverter Model</dt><dd>${snapshot?.static_info?.model_name || snapshot?.static_info?.model_id || "n/a"}</dd>
    <dt>Firmware</dt><dd>${snapshot?.static_info?.firmware_version || "n/a"}</dd>
    <dt>Machine Type</dt><dd>${metrics.machine_type || "n/a"}</dd>
    <dt>Output Source Priority</dt><dd>${metrics.output_source_priority || "n/a"}</dd>
    <dt>Charger Source Priority</dt><dd>${metrics.charger_source_priority || "n/a"}</dd>
    <dt>AC Input Range</dt><dd>${metrics.ac_input_range || "n/a"}</dd>
  `;
}

function renderAlerts(snapshot) {
  const alerts = snapshot?.alerts || {};
  document.getElementById("alert-list").innerHTML = Object.entries(alerts)
    .map(([key, value]) => `<dt>${titleCase(key)}</dt><dd>${value || "none"}</dd>`)
    .join("") || "<dt>Status</dt><dd>No alerts</dd>";
  const staleChip = document.getElementById("stale-chip");
  if (snapshot?.stale) {
    staleChip.textContent = "Stale data";
    staleChip.className = "chip chip-danger";
  } else {
    staleChip.textContent = "Live";
    staleChip.className = "chip chip-ok";
  }
}

function renderTotals(totals) {
  const entries = Object.entries(totals || {});
  const load = Number(totals?.load_consumed || 0);
  const pv = Number(totals?.pv_produced || 0);
  const grid = Number(totals?.grid_imported || 0);
  const solarCoverage = load > 0 ? Math.min((pv / load) * 100, 999) : 0;
  const batteryShift = Number(totals?.battery_discharge || 0) - Number(totals?.battery_charge || 0);

  document.getElementById("totals-grid").innerHTML = [
    ...entries.map(([key, value]) => `
      <article class="metric-card total-card">
        <span>${totalLabels[key] || titleCase(key)}</span>
        <strong>${formatEnergy(value)}</strong>
        <small>Last 24 hours</small>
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

function renderStats(data) {
  const entries = Object.entries(data.metrics || {});
  document.getElementById("stats-list").innerHTML = entries.slice(0, 12)
    .map(([key, value]) => `<dt>${titleCase(key)}</dt><dd>min ${value.min} / avg ${value.avg} / max ${value.max}</dd>`)
    .join("") || "<dt>History</dt><dd>No data yet</dd>";

  document.getElementById("stats-cards").innerHTML = statHighlights.map(([key, label]) => {
    const value = data.metrics?.[key];
    return `
      <article class="stat-card">
        <span>${label}</span>
        <strong>${value ? `${value.avg} avg` : "n/a"}</strong>
        <small>${value ? `min ${value.min} / max ${value.max}` : "Waiting for history"}</small>
      </article>
    `;
  }).join("");
}

function renderUsers(users) {
  document.getElementById("user-list").innerHTML = users.map((user) =>
    `<li><strong>${user.username}</strong><br>${user.role}<br><small>${user.created_at}</small></li>`
  ).join("") || "<li>Sign in as admin to load users.</li>";
}

function renderAudit(events) {
  document.getElementById("audit-list").innerHTML = events.map((event) =>
    `<li><strong>${event.action}</strong><br>${event.actor || "system"} · ${event.status}<br><small>${event.created_at}</small></li>`
  ).join("") || "<li>Sign in as admin to load audit events.</li>";
}

function renderTlsStatus(status) {
  document.getElementById("tls-status").textContent = JSON.stringify(status, null, 2);
  document.getElementById("https-chip").textContent = state.config.https_enabled ? `HTTPS :${state.config.https_port}` : "HTTP";
}

function renderConfig(config) {
  state.config = { ...state.config, ...config };
  document.getElementById("refresh-chip").textContent = `${state.config.scan_interval}s polling`;
  const settingsInput = document.querySelector("#settings-form input[name='scan_interval']");
  if (settingsInput) settingsInput.value = state.config.scan_interval;
  const quickSelect = document.getElementById("quick-interval");
  if (quickSelect) quickSelect.value = String(state.config.scan_interval);
  document.getElementById("https-chip").textContent = state.config.https_enabled ? `HTTPS :${state.config.https_port}` : "HTTP";
}

function updateSessionState(session) {
  state.session = session;
  document.getElementById("session-state").textContent = session.authenticated
    ? `Signed in as ${session.username} (${session.role})`
    : "Guest session";
}

function drawTrendChart() {
  const chart = document.getElementById("trend-chart");
  const width = 800;
  const height = 240;
  const history = state.history.slice(-50);
  if (!history.length) {
    chart.innerHTML = "";
    return;
  }
  const series = [
    { key: "pv_power", color: "var(--pv)" },
    { key: "ac_output_active_power", color: "var(--load)" },
    { key: "grid_power", color: "var(--grid)" },
    { key: "battery_charge_power", color: "var(--batt)" },
  ];
  const maxValue = Math.max(1, ...history.flatMap((sample) => series.map((item) => Number(sample.metrics?.[item.key] || 0))));
  chart.innerHTML = series.map((seriesItem) => {
    const points = history.map((sample, index) => {
      const x = (index / Math.max(history.length - 1, 1)) * width;
      const y = height - ((Number(sample.metrics?.[seriesItem.key] || 0) / maxValue) * (height - 20)) - 10;
      return `${x},${y}`;
    }).join(" ");
    return `<polyline fill="none" stroke="${seriesItem.color}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" points="${points}" />`;
  }).join("");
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

async function refreshCurrent() {
  const snapshot = await api("/api/v1/inverter/current");
  state.history.push(snapshot);
  if (state.history.length > 120) state.history.shift();
  renderSummary(snapshot);
  renderAlerts(snapshot);
  drawTrendChart();
}

async function refreshStatistics() {
  const stats = await api("/api/v1/inverter/statistics");
  renderStats(stats);
}

async function refreshTotals() {
  const totals = await api("/api/v1/inverter/totals?hours=24");
  renderTotals(totals.energy_kwh || {});
}

async function refreshConfig() {
  const status = await api("/api/v1/system/status");
  renderConfig(status);
}

async function refreshPresets() {
  const presets = await api("/api/v1/inverter/command-presets");
  renderPresets(presets);
}

async function refreshAdmin() {
  try {
    const [users, audit, tlsStatus, config] = await Promise.all([
      api("/api/v1/admin/users"),
      api("/api/v1/admin/audit"),
      api("/api/v1/security/tls"),
      api("/api/v1/config"),
    ]);
    renderUsers(users);
    renderAudit(audit);
    renderTlsStatus(tlsStatus);
    renderConfig(config);
  } catch {
    renderUsers([]);
    renderAudit([]);
    renderTlsStatus({ detail: "Admin access required" });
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

function setupWebsocket() {
  const protocol = location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${protocol}://${location.host}/ws/live`);
  socket.addEventListener("message", (event) => {
    const snapshot = JSON.parse(event.data);
    state.history.push(snapshot);
    if (state.history.length > 120) state.history.shift();
    renderSummary(snapshot);
    renderAlerts(snapshot);
    drawTrendChart();
  });
}

async function saveScanInterval(seconds) {
  const result = await api("/api/v1/config/scan-interval", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scan_interval: Number(seconds) }),
  });
  renderConfig(result);
  document.getElementById("settings-status").textContent = JSON.stringify(result, null, 2);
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

document.getElementById("settings-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const scanInterval = Number(new FormData(event.target).get("scan_interval"));
  try {
    await saveScanInterval(scanInterval);
  } catch (error) {
    document.getElementById("settings-status").textContent = error.message;
  }
});

document.getElementById("quick-interval-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const scanInterval = Number(new FormData(event.target).get("scan_interval"));
  try {
    await saveScanInterval(scanInterval);
  } catch (error) {
    document.getElementById("settings-status").textContent = `Quick update failed: ${error.message}`;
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
  await Promise.allSettled([
    refreshSession(),
    refreshConfig(),
    refreshCurrent(),
    refreshStatistics(),
    refreshTotals(),
    refreshPresets(),
    refreshAdmin(),
  ]);
  setupWebsocket();
}

boot();
