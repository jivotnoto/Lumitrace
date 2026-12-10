if (typeof Chart !== "undefined") {
  Chart.defaults.color = "#94abc4";
  Chart.defaults.borderColor = "rgba(136,183,224,0.1)";
  Chart.defaults.font.family = "'Segoe UI','Aptos',sans-serif";
}

async function api(path, options = {}) {
  const response = await fetch(path, { credentials: "same-origin", ...options });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

function num(value, decimals = 2) { return Number(value || 0).toFixed(decimals); }
function formatEnergy(value) { return `${num(value)} kWh`; }
function escapeAttr(value) {
  return String(value ?? "").replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}

const batteryWindowPeriod = document.getElementById("battery-window-period");
const batteryWindowPoints = document.getElementById("battery-window-points");
let batteryWindowRequestId = 0;
let batteryWindowController = null;

function syncBatteryWindow() {
  const period = batteryWindowPeriod.value;
  const custom = period === "custom";
  document.getElementById("battery-window-points-label").classList.toggle("hidden", custom);
  document.getElementById("battery-window-dates").classList.toggle("hidden", !custom);
  if (custom) {
    const today = batteryTime(new Date().toISOString(), "Europe/Sofia", true);
    for (const id of ["battery-window-from", "battery-window-to"]) {
      const input = document.getElementById(id);
      if (!input.value) input.value = today;
    }
    return;
  }
  const previous = batteryWindowPoints.value;
  const options = STATISTICS_POINT_OPTIONS[period] || ["1"];
  const unit = { daily: "days", weekly: "weeks", monthly: "months", yearly: "years" }[period];
  batteryWindowPoints.innerHTML = options.map(value => `<option value="${value}">${value} ${unit}</option>`).join("");
  batteryWindowPoints.value = options.includes(previous) ? previous : options[0];
}

async function loadBatteryWindow() {
  const requestId = ++batteryWindowRequestId;
  batteryWindowController?.abort();
  const controller = new AbortController();
  batteryWindowController = controller;
  const timeout = setTimeout(() => controller.abort(), 30000);
  const status = document.getElementById("battery-window-status");
  const button = document.getElementById("battery-window-refresh");
  status.textContent = "Loading battery period summaries...";
  button.disabled = true;
  try {
    const period = batteryWindowPeriod.value;
    const params = new URLSearchParams({ period: period === "custom" ? "daily" : period, include_battery_history: "true" });
    if (period === "custom") {
      const from = document.getElementById("battery-window-from").value;
      const to = document.getElementById("battery-window-to").value;
      if ((!from && !to) || (from && to && from > to)) throw new Error("Choose a valid date range");
      if (from) params.set("date_from", from);
      if (to) params.set("date_to", to);
    } else {
      params.set("points", batteryWindowPoints.value);
    }
    const data = await api(`/api/v1/inverter/statistics/view?${params}`, { signal: controller.signal });
    if (requestId !== batteryWindowRequestId) return;
    renderBatteryStatistics(data);
    status.textContent = `${data.buckets?.length || 0} ${data.period} periods loaded. Choose View day for detailed readings.`;
  } catch (error) {
    if (requestId !== batteryWindowRequestId) return;
    renderBatteryStatistics(null);
    status.textContent = `Unable to load battery history: ${error.name === "AbortError" ? "request timed out" : error.message}. Use Refresh to retry.`;
  } finally {
    clearTimeout(timeout);
    if (requestId === batteryWindowRequestId) button.disabled = false;
  }
}

document.getElementById("battery-window-form").addEventListener("submit", event => { event.preventDefault(); loadBatteryWindow(); });
batteryWindowPeriod.addEventListener("change", () => { syncBatteryWindow(); if (batteryWindowPeriod.value !== "custom") loadBatteryWindow(); });

function initializeBatteryHistory() {
  syncBatteryWindow();
  return loadBatteryWindow();
}

initializeBatteryHistory();
