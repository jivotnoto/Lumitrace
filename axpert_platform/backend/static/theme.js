const THEME_STORAGE_KEY = "axpert_theme_mode";
const THEME_OPTIONS = ["auto", "dark", "light", "cool", "ember", "forest", "midnight"];

/* ── Licence overlay (shared across all pages) ──────────────── */
function showLicenseOverlay(msg) {
  if (document.getElementById('license-overlay')) return;
  const o = document.createElement('div'); o.id = 'license-overlay';
  o.innerHTML = `<div class="license-overlay-box">
    <h2>\u26a0\ufe0f Licence Required</h2>
    <p>${msg || 'No valid licence installed.'}</p>
    <div id="lic-login-section">
      <p class="lic-hint">Sign in as admin to upload a licence</p>
      <form id="lic-login-form" autocomplete="off">
        <input type="text" id="lic-user" placeholder="Username" required>
        <input type="password" id="lic-pass" placeholder="Password" required>
        <button type="submit">Sign in</button>
      </form>
    </div>
    <div id="lic-upload-section" style="display:none">
      <p class="lic-hint">Select a <code>.json</code> licence file</p>
      <form id="lic-upload-form">
        <input type="file" id="lic-file" accept=".json" required>
        <button type="submit">Install Licence</button>
      </form>
    </div>
    <p id="lic-status" class="lic-status"></p>
  </div>`;
  document.body.appendChild(o);

  const statusEl = document.getElementById('lic-status');
  function setStatus(msg, ok) { statusEl.textContent = msg; statusEl.className = 'lic-status ' + (ok ? 'lic-ok' : 'lic-err'); }

  document.getElementById('lic-login-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    setStatus('Signing in\u2026', true);
    try {
      const fd = new FormData();
      fd.append('username', document.getElementById('lic-user').value);
      fd.append('password', document.getElementById('lic-pass').value);
      const r = await fetch('/api/v1/auth/login', { method: 'POST', body: fd, credentials: 'same-origin' });
      if (!r.ok) { setStatus('Login failed \u2014 check credentials', false); return; }
      document.getElementById('lic-login-section').style.display = 'none';
      document.getElementById('lic-upload-section').style.display = 'block';
      setStatus('Signed in \u2014 now upload your licence file', true);
    } catch (err) { setStatus('Network error: ' + err.message, false); }
  });

  document.getElementById('lic-upload-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const file = document.getElementById('lic-file').files[0];
    if (!file) { setStatus('Select a file first', false); return; }
    setStatus('Installing\u2026', true);
    try {
      const fd = new FormData();
      fd.append('license_file', file);
      const r = await fetch('/api/v1/license/install', { method: 'POST', body: fd, credentials: 'same-origin' });
      if (r.ok) { setStatus('Licence installed \u2014 reloading\u2026', true); setTimeout(() => location.reload(), 800); return; }
      const j = await r.json().catch(() => null);
      setStatus((j && j.detail) || 'Upload failed (' + r.status + ')', false);
    } catch (err) { setStatus('Network error: ' + err.message, false); }
  });
}

function resolveAutoTheme() {
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

function applyTheme(themeMode) {
  const mode = THEME_OPTIONS.includes(themeMode) ? themeMode : "auto";
  const resolved = mode === "auto" ? resolveAutoTheme() : mode;
  document.documentElement.dataset.theme = resolved;
  document.documentElement.dataset.themeMode = mode;
}

function buildThemeControl(initialMode) {
  const wrapper = document.createElement("div");
  wrapper.className = "theme-switch";

  const label = document.createElement("label");
  label.setAttribute("for", "theme-mode-select");
  label.textContent = "Theme";

  const select = document.createElement("select");
  select.id = "theme-mode-select";
  select.name = "theme_mode";
  select.innerHTML = `
    <option value="auto">Automatic</option>
    <option value="dark">Dark</option>
    <option value="light">White</option>
    <option value="cool">Cool Neon</option>
    <option value="ember">Ember</option>
    <option value="forest">Forest</option>
    <option value="midnight">Midnight</option>
  `;
  select.value = initialMode;

  select.addEventListener("change", () => {
    localStorage.setItem(THEME_STORAGE_KEY, select.value);
    applyTheme(select.value);
  });

  wrapper.append(label, select);
  return wrapper;
}

function mountThemeControl() {
  const panel = document.querySelector(".auth-panel") || document.querySelector(".hero-copy");
  if (!panel || panel.querySelector(".theme-switch")) return;
  const savedMode = localStorage.getItem(THEME_STORAGE_KEY) || "auto";
  const control = buildThemeControl(savedMode);

  const nav = panel.querySelector(".top-nav");
  if (nav) {
    nav.insertAdjacentElement("beforebegin", control);
  } else {
    panel.prepend(control);
  }
}

(function initTheme() {
  const savedMode = localStorage.getItem(THEME_STORAGE_KEY) || "auto";
  applyTheme(savedMode);
  mountThemeControl();

  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;
  if (media && typeof media.addEventListener === "function") {
    media.addEventListener("change", () => {
      const mode = localStorage.getItem(THEME_STORAGE_KEY) || "auto";
      if (mode === "auto") applyTheme("auto");
    });
  }
})();
