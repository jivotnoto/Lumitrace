async function api(path) {
  const response = await fetch(path, { credentials: "same-origin" });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

function configureObservabilityLinks() {
  const host = window.location.hostname || "localhost";
  document.getElementById("grafana-link").href = `http://${host}:3001/d/volmon-overview`;
  document.getElementById("prometheus-link").href = `http://${host}:9090`;
}

function titleCase(value) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function formatEnergy(value) {
  return `${Number(value || 0).toFixed(2)} kWh`;
}

function renderTotals(data) {
  const totals = data.totals || {};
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
  document.getElementById("statistics-summary").textContent = `${titleCase(data.period)} view · ${data.points} buckets`;
}

function renderMetricCards(data) {
  const metrics = data.metrics || {};
  document.getElementById("statistics-metrics").innerHTML = Object.entries(metrics).map(([key, value]) => `
    <article class="stat-card">
      <span>${titleCase(key)}</span>
      <strong>${value.avg}</strong>
      <small>min ${value.min} / max ${value.max}</small>
    </article>
  `).join("") || "<article class='stat-card'><span>No data</span><strong>n/a</strong><small>Waiting for more history</small></article>";
}

function renderBmsHealth(status) {
  const cards = [
    ["SOC From CAN", status.soc_from_can ?? "Pending direct CAN decode"],
    ["SOH From CAN", status.soh_from_can ?? "Pending direct CAN decode"],
    ["Source", status.soc_soh_source ?? "pending_direct_can_decode"],
    ["Configured Transport", status.transport ?? "n/a"],
  ];
  document.getElementById("bms-health-cards").innerHTML = cards.map(([label, value]) => `
    <article class="stat-card">
      <span>${label}</span>
      <strong>${value}</strong>
    </article>
  `).join("");
  document.getElementById("bms-health-caption").textContent = status.soc_soh_source === "pending_direct_can_decode"
    ? "Waiting for direct BMS CAN decoder support"
    : "Direct BMS source active";
}

function renderBuckets(data) {
  const rows = (data.buckets || []).slice().reverse().map((bucket) => `
    <tr>
      <td>${bucket.bucket}</td>
      <td>${Number(bucket.stats.pv_produced_kwh || 0).toFixed(2)}</td>
      <td>${Number(bucket.stats.load_consumed_kwh || 0).toFixed(2)}</td>
      <td>${Number(bucket.stats.grid_imported_kwh || 0).toFixed(2)}</td>
      <td>${Number(bucket.stats.battery_charge_kwh || 0).toFixed(2)}</td>
      <td>${Number(bucket.stats.battery_discharge_kwh || 0).toFixed(2)}</td>
      <td>${bucket.stats.battery_capacity_avg ?? "n/a"}</td>
      <td>${bucket.stats.heat_sink_temperature_avg ?? "n/a"}</td>
      <td>${bucket.stats.sample_count ?? 0}</td>
    </tr>
  `).join("");

  document.getElementById("bucket-caption").textContent = `${titleCase(data.period)} totals`;
  document.getElementById("bucket-table").innerHTML = `
    <table class="data-table">
      <thead>
        <tr>
          <th>${titleCase(data.period)} bucket</th>
          <th>PV kWh</th>
          <th>Load kWh</th>
          <th>Grid kWh</th>
          <th>Charge kWh</th>
          <th>Discharge kWh</th>
          <th>Avg SOC %</th>
          <th>Avg Temp C</th>
          <th>Samples</th>
        </tr>
      </thead>
      <tbody>${rows || "<tr><td colspan='9'>No data</td></tr>"}</tbody>
    </table>
  `;
}

function syncPointsOptions(period) {
  const select = document.getElementById("points-select");
  const values = {
    daily: ["7", "14", "30", "90"],
    weekly: ["4", "8", "12", "26", "52"],
    monthly: ["6", "12", "24", "36"],
    yearly: ["3", "5", "10", "15"],
  }[period] || ["30"];
  const current = select.value;
  select.innerHTML = values.map((value) => `<option value="${value}">${value}</option>`).join("");
  select.value = values.includes(current) ? current : values[0];
}

async function load(period = "daily", points = 30) {
  const [data, bmsStatus] = await Promise.all([
    api(`/api/v1/inverter/statistics/view?period=${encodeURIComponent(period)}&points=${encodeURIComponent(points)}`),
    api("/api/v1/bms/status"),
  ]);
  renderTotals(data);
  renderMetricCards(data);
  renderBmsHealth(bmsStatus);
  renderBuckets(data);
}

document.getElementById("period-select").addEventListener("change", (event) => {
  syncPointsOptions(event.target.value);
});

document.getElementById("window-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  await load(String(formData.get("period")), Number(formData.get("points")));
});

syncPointsOptions("daily");
configureObservabilityLinks();
load("daily", 14);
