const state = {
  history: [],
  session: { username: "guest", role: "guest", authenticated: false },
};

const summaryKeys = [
  ["pv_power", "PV Power", "W"],
  ["ac_output_active_power", "Load", "W"],
  ["grid_power", "Grid", "W"],
  ["battery_voltage", "Battery", "V"],
  ["battery_capacity", "Capacity", "%"],
  ["heat_sink_temperature", "Temp", "C"],
];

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

function renderSummary(snapshot) {
  const container = document.getElementById("summary-grid");
  const metrics = snapshot?.metrics || {};
  container.innerHTML = summaryKeys.map(([key, label, unit]) => `
    <article class="metric-card">
      <span>${label}</span>
      <strong>${formatMetric(metrics[key], unit)}</strong>
    </article>
  `).join("");
  document.getElementById("sample-time").textContent = snapshot?.collected_at || "Waiting for data…";
}

function renderAlerts(snapshot) {
  const alerts = snapshot?.alerts || {};
  document.getElementById("alert-list").innerHTML = Object.entries(alerts)
    .map(([key, value]) => `<dt>${key}</dt><dd>${value || "none"}</dd>`)
    .join("") || "<dt>status</dt><dd>no alerts</dd>";
}

function renderStats(data) {
  const entries = Object.entries(data.metrics || {}).slice(0, 10);
  document.getElementById("stats-list").innerHTML = entries
    .map(([key, value]) => `<dt>${key}</dt><dd>avg ${value.avg} / max ${value.max}</dd>`)
    .join("") || "<dt>history</dt><dd>No data yet</dd>";
}

function renderUsers(users) {
  document.getElementById("user-list").innerHTML = users.map((user) =>
    `<li><strong>${user.username}</strong><br>${user.role}</li>`
  ).join("") || "<li>Sign in as admin to load users.</li>";
}

function renderAudit(events) {
  document.getElementById("audit-list").innerHTML = events.map((event) =>
    `<li><strong>${event.action}</strong><br>${event.actor || "system"} · ${event.status}<br><small>${event.created_at}</small></li>`
  ).join("") || "<li>Sign in as admin to load audit events.</li>";
}

function renderTlsStatus(status) {
  document.getElementById("tls-status").textContent = JSON.stringify(status, null, 2);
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
  const history = state.history.slice(-40);
  if (!history.length) {
    chart.innerHTML = "";
    return;
  }
  const series = [
    { key: "pv_power", color: "var(--pv)" },
    { key: "ac_output_active_power", color: "var(--load)" },
    { key: "grid_power", color: "var(--grid)" },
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

async function refreshAdmin() {
  try {
    const [users, audit, tlsStatus] = await Promise.all([
      api("/api/v1/admin/users"),
      api("/api/v1/admin/audit"),
      api("/api/v1/security/tls"),
    ]);
    renderUsers(users);
    renderAudit(audit);
    renderTlsStatus(tlsStatus);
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
  await Promise.allSettled([refreshSession(), refreshCurrent(), refreshStatistics(), refreshAdmin()]);
  setupWebsocket();
}

boot();
