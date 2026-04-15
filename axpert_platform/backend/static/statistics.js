async function api(path) {
  const response = await fetch(path, { credentials: "same-origin" });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

const statisticsSummary = document.getElementById("statistics-summary");
const statisticsTotals = document.getElementById("statistics-totals");
const statisticsMetrics = document.getElementById("statistics-metrics");
const bucketCaption = document.getElementById("bucket-caption");
const bucketTable = document.getElementById("bucket-table");
const bmsHealthCards = document.getElementById("bms-health-cards");
const bmsHealthCaption = document.getElementById("bms-health-caption");
const windowForm = document.getElementById("window-form");
const periodSelect = document.getElementById("period-select");
const pointsSelect = document.getElementById("points-select");
const refreshButton = windowForm.querySelector("button[type='submit']");

let activeRequestId = 0;

function configureObservabilityLinks() {
  const host = window.location.hostname || "localhost";
  document.getElementById("grafana-link").href = `http://${host}:3001/d/volmon-overview`;
  document.getElementById("prometheus-link").href = `http://${host}:9090`;
}

function setSummary(message, tone = "idle") {
  statisticsSummary.textContent = message;
  statisticsSummary.classList.toggle("is-loading", tone === "loading");
  statisticsSummary.classList.toggle("is-error", tone === "error");
}

function setLoadingState(isLoading) {
  refreshButton.disabled = isLoading;
  refreshButton.textContent = isLoading ? "Loading..." : "Refresh View";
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
  bmsHealthCards.innerHTML = cards.map(([label, value]) => `
    <article class="stat-card">
      <span>${label}</span>
      <strong>${value}</strong>
    </article>
  `).join("");
  bmsHealthCaption.textContent = status.soc_soh_source === "pending_direct_can_decode"
    ? "Waiting for direct BMS CAN decoder support"
    : "Direct BMS source active";
}

function renderBmsUnavailable() {
  bmsHealthCards.innerHTML = `
    <article class="stat-card stat-card-muted">
      <span>BMS status unavailable</span>
      <strong>Unavailable</strong>
      <small>The main statistics view is still available.</small>
    </article>
  `;
  bmsHealthCaption.textContent = "BMS endpoint unavailable";
}

function renderStatisticsUnavailable() {
  statisticsTotals.innerHTML = `
    <article class="metric-card metric-card-wide">
      <span>Statistics unavailable</span>
      <strong>Retry needed</strong>
      <small>Check backend connectivity and refresh the view.</small>
    </article>
  `;
  statisticsMetrics.innerHTML = `
    <article class="stat-card stat-card-muted">
      <span>Operating Averages</span>
      <strong>Unavailable</strong>
      <small>No statistics response was returned.</small>
    </article>
  `;
  bucketCaption.textContent = "Statistics unavailable";
  bucketTable.innerHTML = "<div class='empty-state'>Unable to load grouped totals right now.</div>";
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

  bucketCaption.textContent = `${titleCase(data.period)} totals`;
  bucketTable.innerHTML = `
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
  const requestId = ++activeRequestId;
  setLoadingState(true);
  setSummary(`Loading ${titleCase(period)} statistics...`, "loading");

  try {
    const data = await api(`/api/v1/inverter/statistics/view?period=${encodeURIComponent(period)}&points=${encodeURIComponent(points)}`);
    let bmsStatus = null;

    try {
      bmsStatus = await api("/api/v1/bms/status");
    } catch (_error) {
      bmsStatus = null;
    }

    if (requestId !== activeRequestId) {
      return;
    }

    renderTotals(data);
    renderMetricCards(data);
    renderBuckets(data);
    if (bmsStatus) {
      renderBmsHealth(bmsStatus);
    } else {
      renderBmsUnavailable();
    }
    setSummary(`${titleCase(data.period)} view · ${data.points} buckets`);
  } catch (_error) {
    if (requestId !== activeRequestId) {
      return;
    }

    renderStatisticsUnavailable();
    renderBmsUnavailable();
    setSummary("Unable to load statistics right now.", "error");
  } finally {
    if (requestId === activeRequestId) {
      setLoadingState(false);
    }
  }
}

periodSelect.addEventListener("change", async (event) => {
  syncPointsOptions(event.target.value);
  await load(String(event.target.value), Number(pointsSelect.value));
});

windowForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  await load(String(formData.get("period")), Number(formData.get("points")));
});

syncPointsOptions(periodSelect.value);
configureObservabilityLinks();
load(periodSelect.value, Number(pointsSelect.value));
