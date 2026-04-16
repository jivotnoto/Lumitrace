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
    let detailStr = "";
    if (details.command) detailStr += `cmd: ${details.command} `;
    if (details.response) detailStr += `→ ${details.response} `;
    if (details.payload?.command) detailStr += `raw: ${details.payload.command} `;
    if (details.scan_interval != null) detailStr += `interval: ${details.scan_interval}s `;
    if (!detailStr) detailStr = Object.keys(details).length ? JSON.stringify(details).slice(0, 120) : "";
    const statusClass = ev.status === "success" ? "status-ok" : ev.status === "failure" ? "status-fail" : "";
    return `<tr>
      <td class="mono">${ev.created_at || ""}</td>
      <td>${escapeHtml(ev.actor || "system")}</td>
      <td>${escapeHtml(titleCase(ev.action))}</td>
      <td class="${statusClass}">${escapeHtml(ev.status)}</td>
      <td class="detail-cell" title="${escapeHtml(JSON.stringify(details))}">${escapeHtml(detailStr)}</td>
    </tr>`;
  }).join("");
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
