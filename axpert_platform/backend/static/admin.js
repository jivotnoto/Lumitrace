const state = {
  session: { username: "guest", role: "guest", authenticated: false },
  config: { scan_interval: 2, https_enabled: false, https_port: 8443 },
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
    const [users, audit, tlsStatus, config, presets] = await Promise.all([
      api("/api/v1/admin/users"),
      api("/api/v1/admin/audit"),
      api("/api/v1/security/tls"),
      api("/api/v1/config"),
      api("/api/v1/inverter/command-presets"),
    ]);
    renderUsers(users);
    renderAudit(audit);
    renderTlsStatus(tlsStatus);
    renderConfig(config);
    renderPresets(presets);
  } catch (error) {
    renderUsers([]);
    renderAudit([]);
    renderTlsStatus({ detail: error.message || "Admin access required" });
    renderPresets([]);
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
