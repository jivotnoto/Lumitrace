const THEME_STORAGE_KEY = "axpert_theme_mode";
const THEME_OPTIONS = ["auto", "dark", "light", "cool", "ember", "forest", "midnight"];

/* ── Licence overlay (shared across all pages) ──────────────── */
function showLicenseOverlay(msg) {
  if (document.getElementById('license-overlay')) return;
  const o = document.createElement('div'); o.id = 'license-overlay';
  o.innerHTML = `<div class="license-overlay-box"><h2>\u26a0\ufe0f Licence Required</h2><p>${msg || 'No valid licence installed.'}</p><p>Upload a licence file via <a href="/admin">Admin \u2192 Licence</a>.</p></div>`;
  document.body.appendChild(o);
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
