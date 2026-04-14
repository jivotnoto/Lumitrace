async function api(path) {
  const response = await fetch(path, { credentials: "same-origin" });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

function titleCase(value) {
  return value
    .replaceAll("_", " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

function formatEnergy(value) {
  return `${Number(value || 0).toFixed(2)} kWh`;
}

function renderTotals(data) {
  const totals = data.energy_kwh || {};
  const load = Number(totals.load_consumed || 0);
  const pv = Number(totals.pv_produced || 0);
  const grid = Number(totals.grid_imported || 0);
  const solarCoverage = load > 0 ? (pv / load) * 100 : 0;
  const selfSufficiency = load > 0 ? Math.max(((load - grid) / load) * 100, 0) : 0;

  const cards = [
    ...Object.entries(totals).map(([key, value]) => `
      <article class="metric-card">
        <span>${titleCase(key)}</span>
        <strong>${formatEnergy(value)}</strong>
      </article>
    `),
    `
      <article class="metric-card accent-card">
        <span>Solar Coverage</span>
        <strong>${solarCoverage.toFixed(1)}%</strong>
      </article>
    `,
    `
      <article class="metric-card accent-card-alt">
        <span>Self Sufficiency</span>
        <strong>${selfSufficiency.toFixed(1)}%</strong>
      </article>
    `,
  ];

  document.getElementById("statistics-totals").innerHTML = cards.join("");
  document.getElementById("statistics-summary").textContent = `Window: last ${data.window_hours} hours`;
}

function renderDaily(stats, daysToShow) {
  const daily = (stats.daily || []).slice(-daysToShow).reverse();
  const rows = daily.map((day) => `
    <tr>
      <td>${day.bucket_date}</td>
      <td>${day.stats.pv_power_avg ?? "n/a"} W</td>
      <td>${day.stats.load_power_avg ?? "n/a"} W</td>
      <td>${day.stats.grid_power_avg ?? "n/a"} W</td>
      <td>${day.stats.sample_count ?? 0}</td>
    </tr>
  `).join("");
  document.getElementById("daily-totals").innerHTML = `
    <table class="data-table">
      <thead><tr><th>Date</th><th>PV Avg</th><th>Load Avg</th><th>Grid Avg</th><th>Samples</th></tr></thead>
      <tbody>${rows || "<tr><td colspan='5'>No data</td></tr>"}</tbody>
    </table>
  `;
}

function renderMetricStats(stats) {
  const preferredOrder = [
    "pv_power",
    "ac_output_active_power",
    "grid_power",
    "battery_voltage",
    "battery_capacity",
    "battery_charging_current",
    "battery_discharge_current",
    "heat_sink_temperature",
  ];
  const metrics = stats.metrics || {};
  const ordered = preferredOrder
    .filter((key) => metrics[key])
    .map((key) => [key, metrics[key]])
    .concat(Object.entries(metrics).filter(([key]) => !preferredOrder.includes(key)));

  const rows = ordered.map(([key, value]) => `
    <tr>
      <td>${titleCase(key)}</td>
      <td>${value.min}</td>
      <td>${value.avg}</td>
      <td>${value.max}</td>
    </tr>
  `).join("");
  document.getElementById("metric-stats").innerHTML = `
    <table class="data-table">
      <thead><tr><th>Metric</th><th>Min</th><th>Avg</th><th>Max</th></tr></thead>
      <tbody>${rows || "<tr><td colspan='4'>No data</td></tr>"}</tbody>
    </table>
  `;
}

async function load(hours = 24) {
  const [totals, stats] = await Promise.all([
    api(`/api/v1/inverter/totals?hours=${hours}`),
    api("/api/v1/inverter/statistics"),
  ]);
  renderTotals(totals);
  renderDaily(stats, Math.max(1, Math.ceil(Number(hours) / 24)));
  renderMetricStats(stats);
}

document.getElementById("window-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const hours = Number(new FormData(event.target).get("hours"));
  await load(hours);
});

load();
