async function api(path, options = {}) {
  const r = await fetch(path, { credentials: "same-origin", ...options });
  if (!r.ok) throw new Error(await r.text() || `${r.status}`);
  const ct = r.headers.get("content-type") || "";
  return ct.includes("application/json") ? r.json() : r.text();
}

function titleCase(v) { return v.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase()); }
function escapeHtml(s) { const d = document.createElement("div"); d.textContent = s; return d.innerHTML; }

let allEvents = [];
let knownActions = new Set();
let knownActors = new Set();

/* ── Session ───────────────────────────────────────── */
async function refreshSession() {
  try {
    const s = await api("/api/v1/users/me");
    const loginForm = document.getElementById("login-form");
    const summary = document.getElementById("session-summary");
    const label = document.getElementById("session-user-label");
    if (s.authenticated) {
      loginForm.classList.add("hidden");
      summary.classList.remove("hidden");
      label.textContent = `${s.username} · ${s.role}`;
    } else {
      loginForm.classList.remove("hidden");
      summary.classList.add("hidden");
    }
  } catch { /* guest */ }
}

document.getElementById("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { await api("/api/v1/auth/login", { method: "POST", body: new FormData(e.target) }); await refreshSession(); await loadAudit(); }
  catch (err) { alert(`Login failed: ${err.message}`); }
});

document.getElementById("logout-compact").addEventListener("click", async () => {
  await api("/api/v1/auth/logout", { method: "POST" }); location.reload();
});

/* ── Load & render ─────────────────────────────────── */
async function loadAudit() {
  const limit = document.getElementById("filter-limit").value || "500";
  const params = new URLSearchParams({ limit });
  const actor = document.getElementById("filter-actor").value;
  const action = document.getElementById("filter-action").value;
  const status = document.getElementById("filter-status").value;
  const from = document.getElementById("filter-from").value;
  const to = document.getElementById("filter-to").value;
  if (actor) params.set("actor", actor);
  if (action) params.set("action", action);
  if (status) params.set("status", status);
  if (from) params.set("from_date", new Date(from).toISOString());
  if (to) params.set("to_date", new Date(to).toISOString());
  try {
    allEvents = await api(`/api/v1/admin/audit?${params}`);
  } catch (e) {
    allEvents = [];
    document.getElementById("audit-tbody").innerHTML = `<tr><td colspan="5">${escapeHtml(e.message)}</td></tr>`;
    return;
  }
  // Update filter dropdowns
  allEvents.forEach(ev => { knownActions.add(ev.action); knownActors.add(ev.actor || "system"); });
  populateFilterDropdowns();
  applyClientFilters();
}

function populateFilterDropdowns() {
  const actionSel = document.getElementById("filter-action");
  const actorSel = document.getElementById("filter-actor");
  const currentAction = actionSel.value;
  const currentActor = actorSel.value;
  actionSel.innerHTML = `<option value="">All actions</option>` + [...knownActions].sort().map(a => `<option value="${a}" ${a === currentAction ? "selected" : ""}>${titleCase(a)}</option>`).join("");
  actorSel.innerHTML = `<option value="">All actors</option>` + [...knownActors].sort().map(a => `<option value="${a}" ${a === currentActor ? "selected" : ""}>${a}</option>`).join("");
}

function applyClientFilters() {
  const search = (document.getElementById("filter-search").value || "").toLowerCase().trim();
  let filtered = allEvents;
  if (search) {
    filtered = filtered.filter(ev => {
      const text = `${ev.action} ${ev.actor} ${ev.status} ${JSON.stringify(ev.details || {})}`.toLowerCase();
      return text.includes(search);
    });
  }
  renderTable(filtered);
  renderStats(filtered);
}

function renderTable(events) {
  document.getElementById("audit-count").textContent = `(${events.length})`;
  const tbody = document.getElementById("audit-tbody");
  if (!events.length) { tbody.innerHTML = `<tr><td colspan="5">No events found.</td></tr>`; return; }
  tbody.innerHTML = events.map(ev => {
    const details = ev.details || {};
    const detailStr = formatAuditDetail(ev.action, ev.status, details);
    const statusClass = ev.status === "success" ? "status-ok" : ev.status === "failure" ? "status-fail" : "";
    return `<tr>
      <td class="mono">${ev.created_at || ""}</td>
      <td>${escapeHtml(ev.actor || "system")}</td>
      <td>${escapeHtml(formatActionName(ev.action))}</td>
      <td class="${statusClass}">${escapeHtml(ev.status)}</td>
      <td class="detail-cell" title="${escapeHtml(JSON.stringify(details))}">${detailStr}</td>
    </tr>`;
  }).join("");
}

/* ── Human-readable formatting ─────────────────────── */
const COMMAND_LABELS = {
  POP00: "Output priority → Utility Solar Battery",
  POP01: "Output priority → Solar Utility Battery",
  POP02: "Output priority → Solar Battery Utility",
  PCP00: "Charger priority → Utility first",
  PCP01: "Charger priority → Solar first",
  PCP02: "Charger priority → Solar + Utility",
  PCP03: "Charger priority → Solar only",
  PGR00: "AC input range → Appliance",
  PGR01: "AC input range → UPS",
  PBT00: "Battery type → AGM",
  PBT01: "Battery type → Flooded",
  PBT02: "Battery type → User / Lithium",
  POPV220: "Output voltage → 220V",
  POPV230: "Output voltage → 230V",
  POPV240: "Output voltage → 240V",
  POPF50: "Output frequency → 50Hz",
  POPF60: "Output frequency → 60Hz",
  PBEQE: "Battery equalization → Enabled",
  PBEQD: "Battery equalization → Disabled",
  PBEQRE: "Realtime equalization → Activated",
  PBEQRD: "Realtime equalization → Deactivated",
  PF: "Restore factory defaults",
};

const NUMERIC_COMMAND_LABELS = {
  PCVV: "Bulk voltage",
  PBFT: "Float voltage",
  PSDV: "Cutoff voltage",
  MNCHGC: "Max charge current",
  MUCHGC: "Max utility charge current",
  PBCV: "Back-to-grid voltage",
  PBDV: "Back-to-discharge voltage",
  PBEQV: "Equalization voltage",
  PBEQT: "Equalization time",
  PBEQOT: "Equalization timeout",
  PBEQP: "Equalization period",
  PBEQMC: "Equalization max current",
};

const FLAG_LABELS = {
  a: "Buzzer", b: "Overload bypass", d: "Fault code record",
  j: "Power saving", k: "LCD auto-return", l: "Alarm on primary source",
  n: "Overload fault", u: "Overload auto-restart", v: "Over-temp restart",
  x: "Backlight", y: "Beeps on primary interrupt", z: "Bypass function",
};

const QUERY_LABELS = {
  QBEQI: "Read equalization settings",
  QFLAG: "Read feature flags",
  QLED: "Read LED status",
  QPIRI: "Read rated information",
  QPIGS: "Read general status",
  QPIWS: "Read warning status",
  QMOD: "Read operating mode",
  QDI: "Read factory defaults",
  QMCHGCR: "Read charging current options",
  QMUCHGCR: "Read utility charging options",
  QVFW: "Read firmware version",
  QGMN: "Read model number",
};

function formatActionName(action) {
  if (COMMAND_LABELS[action]) return COMMAND_LABELS[action];
  if (QUERY_LABELS[action]) return QUERY_LABELS[action];
  // PE/PD flag commands
  if (/^PE[a-z]$/.test(action)) return `Enable ${FLAG_LABELS[action[2]] || action[2]}`;
  if (/^PD[a-z]$/.test(action)) return `Disable ${FLAG_LABELS[action[2]] || action[2]}`;
  // Numeric write commands
  for (const [prefix, label] of Object.entries(NUMERIC_COMMAND_LABELS)) {
    if (action.startsWith(prefix) && action.length > prefix.length) return `Set ${label} → ${action.slice(prefix.length)}`;
  }
  const map = {
    login: "User login",
    command_auth: "Command authorization",
    set_scan_interval: "Set polling interval",
    set_mqtt_config: "MQTT configuration changed",
    set_grid_import_tariffs: "Grid import tariffs changed",
    restart_stack: "Restart managed broker",
    settings_snapshot: "Settings snapshot saved",
    update_account_secrets: "Account password/PIN changed",
    set_battery_profile: "Battery profile updated",
    apply_battery_preset: "Battery preset applied",
    create_user: "User created",
    delete_user: "User deleted",
    tls_generate: "TLS certificate generated",
    tls_import: "TLS certificate imported",
    restore_factory_defaults: "Factory defaults restored",
    snapshot_restore: "Settings snapshot restored",
    create_platform_backup: "Platform backup created",
    upload_platform_backup: "Platform backup uploaded",
    download_platform_backup: "Platform backup downloaded",
    delete_platform_backup: "Platform backup deleted",
    queue_platform_restore: "Platform restore queued",
    restore_platform_backup: "Platform backup restored",
  };
  return map[action] || titleCase(action);
}

function formatAuditDetail(action, status, details) {
  // Login events
  if (action === "login") {
    return status === "success" ? "Signed in successfully" : "Invalid credentials";
  }

  // Command authorization failures
  if (action === "command_auth") {
    const cmd = details.command || details.command_name || "unknown";
    return status === "failure" ? `Authorization denied for: ${escapeHtml(cmd)}` : `Authorized: ${escapeHtml(cmd)}`;
  }

  // Inverter setting commands (POP, PCP, PBT, PGR, etc.)
  if (COMMAND_LABELS[action]) {
    const resp = details.response || details.payload?.response || "";
    const ack = resp.includes("ACK") ? "✓ Applied" : resp.includes("NAK") ? "✗ Rejected by inverter" : resp ? escapeHtml(resp) : "";
    return ack;
  }

  // PE/PD flag toggle commands
  if (/^P[ED][a-z]$/.test(action)) {
    const resp = details.response || details.payload?.response || "";
    const ack = resp.includes("ACK") ? "✓ Applied" : resp.includes("NAK") ? "✗ Rejected" : "";
    return ack;
  }

  // Numeric write commands
  for (const prefix of Object.keys(NUMERIC_COMMAND_LABELS)) {
    if (action.startsWith(prefix) && action.length > prefix.length) {
      const resp = details.response || details.payload?.response || "";
      const ack = resp.includes("ACK") ? "✓ Applied" : resp.includes("NAK") ? "✗ Rejected" : "";
      return ack;
    }
  }

  // Query commands (QBEQI, QFLAG, QLED, etc.)
  if (QUERY_LABELS[action]) {
    return formatQueryResponse(action, details.response || "");
  }

  // Scan interval
  if (action === "set_scan_interval") {
    return `Polling interval set to ${details.scan_interval || "?"}s`;
  }

  // MQTT config
  if (action === "set_mqtt_config") {
    const parts = [];
    if (details.host) parts.push(`broker: ${details.host}:${details.port || 1883}`);
    if (details.username) parts.push(`user: ${details.username}`);
    if (details.password_changed) parts.push("password changed");
    if (details.restart_required) parts.push("restart required");
    return escapeHtml(parts.join(" · ") || "Configuration saved");
  }

  // Restart stack
  if (action === "restart_stack") {
    return details.target === "managed_local_broker" ? "Restarted local MQTT broker" : escapeHtml(details.target || "Stack restarted");
  }

  // Settings snapshot
  if (action === "settings_snapshot") {
    const cfg = details.configured || {};
    const keys = Object.keys(cfg);
    return keys.length ? `Saved ${keys.length} settings` : "Snapshot saved";
  }

  // Account secrets
  if (action === "update_account_secrets") {
    const parts = [];
    if (details.password_changed) parts.push("password");
    if (details.action_pin_changed) parts.push("PIN");
    return parts.length ? `Changed: ${parts.join(" and ")}` : "Account updated";
  }

  // Snapshot restore
  if (action === "snapshot_restore") {
    return details.commands_sent ? `Restored ${details.commands_sent} settings` : "Snapshot restored";
  }

  // Fallback
  const keys = Object.keys(details);
  return keys.length ? escapeHtml(JSON.stringify(details).slice(0, 120)) : "";
}

function formatQueryResponse(action, response) {
  if (!response) return "";
  if (action === "QBEQI") {
    const parts = response.trim().split(/\s+/);
    if (parts.length >= 6) {
      const enabled = parts[0] === "1" ? "Enabled" : "Disabled";
      return `Equalization: ${enabled}, Time: ${parts[1]}min, Period: ${parts[2]}d, Timeout: ${parts[3]}min, Max: ${parts[4]}A, Voltage: ${parts[5]}V`;
    }
  }
  if (action === "QFLAG") {
    const letters = response.replace(/[^a-zA-Z]/g, "");
    const names = [...letters].map(c => FLAG_LABELS[c.toLowerCase()] || c).join(", ");
    return names ? `Active: ${names}` : "No flags active";
  }
  if (action === "QLED") {
    const parts = response.trim().split(/\s+/);
    const statusMap = { "0": "Off", "1": "On", "2": "Flashing" };
    if (parts.length >= 2) return `LED: ${statusMap[parts[0]] || parts[0]}, Speed: ${parts[1] || "?"}`;
  }
  return escapeHtml(response.slice(0, 80));
}

function renderStats(events) {
  const total = events.length;
  const success = events.filter(e => e.status === "success").length;
  const failure = events.filter(e => e.status === "failure").length;
  const actors = new Set(events.map(e => e.actor || "system")).size;
  const actions = new Set(events.map(e => e.action)).size;
  const commands = events.filter(e => e.action === "command_auth" && e.status === "success").length;
  document.getElementById("audit-stats").innerHTML = [
    ["Total Events", total],
    ["Success", success],
    ["Failures", failure],
    ["Actors", actors],
    ["Action Types", actions],
    ["Commands Executed", commands],
  ].map(([l, v]) => `<article class="stat-card compact-stat"><span>${l}</span><strong>${v}</strong></article>`).join("");
}

/* ── Events ────────────────────────────────────────── */
document.getElementById("audit-filter-form").addEventListener("submit", (e) => { e.preventDefault(); loadAudit(); });
document.getElementById("clear-filters").addEventListener("click", () => {
  document.getElementById("filter-action").value = "";
  document.getElementById("filter-actor").value = "";
  document.getElementById("filter-status").value = "";
  document.getElementById("filter-search").value = "";
  document.getElementById("filter-from").value = "";
  document.getElementById("filter-to").value = "";
  loadAudit();
});
document.getElementById("filter-search").addEventListener("input", () => applyClientFilters());

async function boot() { await Promise.allSettled([refreshSession(), loadAudit()]); }
boot();
