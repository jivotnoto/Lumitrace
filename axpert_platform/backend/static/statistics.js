async function api(path) {
  const response = await fetch(path, { credentials: "same-origin" });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

/* ── DOM refs ──────────────────────────────────────────────────── */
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
const pointsLabelText = document.getElementById("points-label-text");
const pointsLabel = document.getElementById("points-label");
const dateRangeSection = document.getElementById("date-range-section");
const dateFromInput = document.getElementById("date-from-input");
const dateToInput = document.getElementById("date-to-input");
const chartMetricSelect = document.getElementById("chart-metric-select");
const energySeriesSelect = document.getElementById("energy-series-select");
const chartTitle = document.getElementById("chart-title");
const tableSearch = document.getElementById("table-search");
const tablePagination = document.getElementById("table-pagination");
const exportCsvBtn = document.getElementById("export-csv-btn");
const refreshButton = windowForm.querySelector("button[type='submit']");

let activeRequestId = 0;
let lastData = null;
let lastBmsStatus = null;
let statsChart = null;
let currentPage = 1;
const PAGE_SIZE = 15;

/* ── Chart.js defaults ─────────────────────────────────────────── */
if (typeof Chart !== "undefined") {
  Chart.defaults.color = "#94abc4";
  Chart.defaults.borderColor = "rgba(136,183,224,0.1)";
  Chart.defaults.font.family = "'Segoe UI','Aptos',sans-serif";
}

/* ── Helpers ───────────────────────────────────────────────────── */

function setSummary(message, tone = "idle") {
  statisticsSummary.textContent = message;
  statisticsSummary.classList.toggle("is-loading", tone === "loading");
  statisticsSummary.classList.toggle("is-error", tone === "error");
}

function setLoadingState(isLoading) {
  refreshButton.disabled = isLoading;
  refreshButton.textContent = isLoading ? "Loading..." : "Refresh";
}

function titleCase(value) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function metricLabel(key) {
  const labels = {
    pv_total_power_avg: "PV Total Avg",
    pv_power_avg: "PV1 Avg",
    pv2_power_avg: "PV2 Avg",
    load_power_avg: "Load Avg",
    grid_power_avg: "Grid Avg",
    battery_soc_avg: "Battery SOC Avg",
    battery_voltage_avg: "Battery Voltage Avg",
    temperature_avg: "Heat Sink Temp Avg",
  };
  return labels[key] || titleCase(key);
}

function formatEnergy(v) {
  return `${Number(v || 0).toFixed(2)} kWh`;
}

function num(v, decimals = 2) {
  return Number(v || 0).toFixed(decimals);
}

/* ── Totals cards ──────────────────────────────────────────────── */
function renderTotals(data) {
  const totals = data.totals || {};
  const load = Number(totals.load_consumed || 0);
  const pv = Number(totals.pv_produced || 0);
  const grid = Number(totals.grid_imported || 0);
  const solarCoverage = load > 0 ? (pv / load) * 100 : 0;
  const selfSufficiency = load > 0 ? Math.max(((load - grid) / load) * 100, 0) : 0;

  const colorMap = {
    pv_produced: "var(--pv)",
    load_consumed: "var(--load)",
    grid_imported: "var(--grid)",
    battery_charge: "var(--batt)",
    battery_discharge: "var(--accent-2)",
  };

  const cards = Object.entries(totals).map(([key, value]) => {
    const color = colorMap[key] || "var(--accent)";
    return `
      <article class="metric-card" style="border-top: 3px solid ${color}">
        <span>${titleCase(key)}</span>
        <strong>${formatEnergy(value)}</strong>
      </article>`;
  });

  cards.push(`
    <article class="metric-card accent-card" style="border-top: 3px solid var(--accent)">
      <span>Solar Coverage</span>
      <strong>${solarCoverage.toFixed(1)}%</strong>
      <small>PV / Load ratio</small>
    </article>
  `);
  cards.push(`
    <article class="metric-card accent-card-alt" style="border-top: 3px solid var(--accent-2)">
      <span>Self Sufficiency</span>
      <strong>${selfSufficiency.toFixed(1)}%</strong>
      <small>(Load − Grid) / Load</small>
    </article>
  `);

  statisticsTotals.innerHTML = cards.join("");
}

/* ── Chart ─────────────────────────────────────────────────────── */
function renderChart(data, metric) {
  const buckets = (data.buckets || []).slice();
  const labels = buckets.map((b) => b.bucket);
  const energySeriesMode = energySeriesSelect?.value || "all";

  if (statsChart) {
    statsChart.destroy();
    statsChart = null;
  }

  const canvas = document.getElementById("stats-chart");
  if (!canvas || typeof Chart === "undefined") return;

  let datasets = [];
  let title = "Energy Over Time";

  if (metric === "energy") {
    title = "Energy Production & Consumption";
    const allDatasets = [
      {
        label: "PV Produced",
        data: buckets.map((b) => Number(b.stats.pv_produced_kwh || 0)),
        borderColor: "#ffb224",
        backgroundColor: "rgba(255,178,36,0.15)",
        fill: true,
        tension: 0.35,
      },
      {
        label: "Load Consumed",
        data: buckets.map((b) => Number(b.stats.load_consumed_kwh || 0)),
        borderColor: "#49a6ff",
        backgroundColor: "rgba(73,166,255,0.1)",
        fill: true,
        tension: 0.35,
      },
      {
        label: "Grid Imported",
        data: buckets.map((b) => Number(b.stats.grid_imported_kwh || 0)),
        borderColor: "#ff5f7e",
        backgroundColor: "rgba(255,95,126,0.1)",
        fill: true,
        tension: 0.35,
      },
      {
        label: "Battery Charge",
        data: buckets.map((b) => Number(b.stats.battery_charge_kwh || 0)),
        borderColor: "#20d17c",
        backgroundColor: "rgba(32,209,124,0.08)",
        fill: false,
        tension: 0.35,
        borderDash: [5, 3],
      },
      {
        label: "Battery Discharge",
        data: buckets.map((b) => Number(b.stats.battery_discharge_kwh || 0)),
        borderColor: "#14c6b7",
        backgroundColor: "rgba(20,198,183,0.08)",
        fill: false,
        tension: 0.35,
        borderDash: [5, 3],
      },
    ];
    if (energySeriesMode === "solar-load") {
      datasets = allDatasets.filter((dataset) => dataset.label === "PV Produced" || dataset.label === "Load Consumed");
    } else if (energySeriesMode === "battery") {
      datasets = allDatasets.filter((dataset) => dataset.label.includes("Battery"));
    } else if (energySeriesMode === "grid") {
      datasets = allDatasets.filter((dataset) => dataset.label === "Grid Imported");
    } else {
      datasets = allDatasets;
    }
  } else if (metric === "pvpower") {
    title = "PV Power by Tracker";
    datasets = [
      {
        label: "PV Total W",
        data: buckets.map((b) => Number(b.stats.pv_total_power_avg || 0)),
        borderColor: "#ffb224",
        backgroundColor: "rgba(255,178,36,0.12)",
        fill: true,
        tension: 0.35,
      },
      {
        label: "PV1 W",
        data: buckets.map((b) => Number(b.stats.pv_power_avg || 0)),
        borderColor: "#ffd166",
        backgroundColor: "rgba(255,209,102,0.08)",
        fill: false,
        tension: 0.35,
      },
      {
        label: "PV2 W",
        data: buckets.map((b) => Number(b.stats.pv2_power_avg || 0)),
        borderColor: "#ff8a3d",
        backgroundColor: "rgba(255,138,61,0.08)",
        fill: false,
        tension: 0.35,
      },
    ];
  } else if (metric === "soc") {
    title = "Battery SOC Over Time";
    datasets = [
      {
        label: "Avg SOC %",
        data: buckets.map((b) => Number(b.stats.battery_capacity_avg || 0)),
        borderColor: "#20d17c",
        backgroundColor: "rgba(32,209,124,0.15)",
        fill: true,
        tension: 0.35,
      },
    ];
  } else if (metric === "temp") {
    title = "Heat Sink Temperature";
    datasets = [
      {
        label: "Avg Temp C",
        data: buckets.map((b) => Number(b.stats.heat_sink_temperature_avg || 0)),
        borderColor: "#ff8a3d",
        backgroundColor: "rgba(255,138,61,0.15)",
        fill: true,
        tension: 0.35,
      },
    ];
  }

  chartTitle.textContent = title;

  statsChart = new Chart(canvas, {
    type: "line",
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: {
          position: "bottom",
          labels: { padding: 16, usePointStyle: true, pointStyle: "circle" },
        },
        tooltip: {
          backgroundColor: "rgba(8,18,34,0.95)",
          borderColor: "rgba(136,183,224,0.25)",
          borderWidth: 1,
          cornerRadius: 12,
          titleFont: { weight: "600" },
          callbacks: {
            label: (ctx) => {
              const suffix = metric === "energy" ? " kWh" : metric === "soc" ? "%" : metric === "temp" ? " C" : " W";
              return ` ${ctx.dataset.label}: ${num(ctx.raw)}${suffix}`;
            },
          },
        },
      },
      scales: {
        x: {
          grid: { display: true, color: "rgba(136,183,224,0.08)", drawTicks: false },
          ticks: { maxRotation: 45, maxTicksLimit: 20 },
        },
        y: {
          beginAtZero: true,
          grid: { color: "rgba(136,183,224,0.12)" },
          ticks: {
            callback: (v) =>
              metric === "energy" ? `${v} kWh` : metric === "soc" ? `${v}%` : metric === "temp" ? `${v}C` : `${v} W`,
          },
        },
      },
    },
  });
}

/* ── Operating averages ────────────────────────────────────────── */
function renderMetricCards(data) {
  const metrics = data.metrics || {};
  statisticsMetrics.innerHTML =
    Object.entries(metrics)
      .map(
        ([key, value]) => `
      <article class="stat-card">
        <span>${metricLabel(key)}</span>
        <strong>${value.avg}</strong>
        <small>
          <span class="metric-range-label">min</span> ${value.min}
          <span class="metric-range-sep">/</span>
          <span class="metric-range-label">max</span> ${value.max}
        </small>
      </article>`
      )
      .join("") ||
    `<article class="stat-card"><span>No data</span><strong>n/a</strong>
     <small>Waiting for more history</small></article>`;
}

/* ── BMS health ────────────────────────────────────────────────── */
function renderBmsHealth(status) {
  const cards = [
    ["SOC From CAN", status.soc_from_can ?? "Pending direct CAN decode"],
    ["SOH From CAN", status.soh_from_can ?? "Pending direct CAN decode"],
    ["Source", status.soc_soh_source ?? "pending_direct_can_decode"],
    ["Configured Transport", status.transport ?? "n/a"],
  ];
  bmsHealthCards.innerHTML = cards
    .map(
      ([label, value]) => `
      <article class="stat-card">
        <span>${label}</span>
        <strong>${value}</strong>
      </article>`
    )
    .join("");
  bmsHealthCaption.textContent =
    status.soc_soh_source === "pending_direct_can_decode"
      ? "Waiting for direct BMS CAN decoder support"
      : "Direct BMS source active";
}

function renderBmsUnavailable() {
  bmsHealthCards.innerHTML = `
    <article class="stat-card stat-card-muted">
      <span>BMS status unavailable</span>
      <strong>Unavailable</strong>
      <small>The main statistics view is still available.</small>
    </article>`;
  bmsHealthCaption.textContent = "BMS endpoint unavailable";
}

function renderStatisticsUnavailable() {
  statisticsTotals.innerHTML = `
    <article class="metric-card metric-card-wide">
      <span>Statistics unavailable</span>
      <strong>Retry needed</strong>
      <small>Check backend connectivity and refresh the view.</small>
    </article>`;
  statisticsMetrics.innerHTML = `
    <article class="stat-card stat-card-muted">
      <span>Operating Averages</span>
      <strong>Unavailable</strong>
      <small>No statistics response was returned.</small>
    </article>`;
  bucketCaption.textContent = "Statistics unavailable";
  bucketTable.innerHTML =
    "<div class='empty-state'>Unable to load grouped totals right now.</div>";
}

/* ── Table with search + pagination ────────────────────────────── */
function getFilteredBuckets(data) {
  const query = (tableSearch.value || "").toLowerCase().trim();
  const rows = (data.buckets || []).slice().reverse();
  if (!query) return rows;
  return rows.filter((b) => b.bucket.toLowerCase().includes(query));
}

function renderBuckets(data) {
  const filtered = getFilteredBuckets(data);
  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  if (currentPage > totalPages) currentPage = totalPages;
  const start = (currentPage - 1) * PAGE_SIZE;
  const pageRows = filtered.slice(start, start + PAGE_SIZE);

  const rows = pageRows
    .map(
      (bucket) => `
    <tr>
      <td>${bucket.bucket}</td>
      <td class="num-cell">${num(bucket.stats.pv_produced_kwh)}</td>
      <td class="num-cell">${num(bucket.stats.load_consumed_kwh)}</td>
      <td class="num-cell">${num(bucket.stats.grid_imported_kwh)}</td>
      <td class="num-cell">${num(bucket.stats.battery_charge_kwh)}</td>
      <td class="num-cell">${num(bucket.stats.battery_discharge_kwh)}</td>
      <td class="num-cell">${num(bucket.stats.pv_total_power_avg)}</td>
      <td class="num-cell">${num(bucket.stats.pv_power_avg)}</td>
      <td class="num-cell">${num(bucket.stats.pv2_power_avg)}</td>
      <td class="num-cell">${bucket.stats.battery_capacity_avg ?? "n/a"}</td>
      <td class="num-cell">${bucket.stats.heat_sink_temperature_avg ?? "n/a"}</td>
      <td class="num-cell">${bucket.stats.sample_count ?? 0}</td>
    </tr>`
    )
    .join("");

  const period = data.period || "daily";
  const unit = UNIT_LABELS[period] || "entries";
  bucketCaption.textContent = `${titleCase(period)} totals · ${filtered.length} ${unit}`;
  bucketTable.innerHTML = `
    <table class="data-table">
      <thead>
        <tr>
          <th>${titleCase(data.period)}</th>
          <th>PV kWh</th>
          <th>Load kWh</th>
          <th>Grid kWh</th>
          <th>Charge kWh</th>
          <th>Discharge kWh</th>
          <th>Avg PV Total W</th>
          <th>Avg PV1 W</th>
          <th>Avg PV2 W</th>
          <th>Avg SOC %</th>
          <th>Avg Temp C</th>
          <th>Samples</th>
        </tr>
      </thead>
      <tbody>${rows || "<tr><td colspan='12' class='empty-state'>No data</td></tr>"}</tbody>
    </table>`;

  renderPagination(totalPages);
}

function renderPagination(totalPages) {
  if (totalPages <= 1) {
    tablePagination.innerHTML = "";
    return;
  }
  let buttons = "";
  buttons += `<button class="page-btn ${currentPage === 1 ? "disabled" : ""}" data-page="${currentPage - 1}" ${currentPage === 1 ? "disabled" : ""}>&laquo;</button>`;
  for (let p = 1; p <= totalPages; p++) {
    buttons += `<button class="page-btn ${p === currentPage ? "active" : ""}" data-page="${p}">${p}</button>`;
  }
  buttons += `<button class="page-btn ${currentPage === totalPages ? "disabled" : ""}" data-page="${currentPage + 1}" ${currentPage === totalPages ? "disabled" : ""}>&raquo;</button>`;
  tablePagination.innerHTML = buttons;
}

/* ── CSV export ────────────────────────────────────────────────── */
function exportCsv() {
  if (!lastData || !lastData.buckets || lastData.buckets.length === 0) return;
  const headers = ["Bucket", "PV kWh", "Load kWh", "Grid kWh", "Charge kWh", "Discharge kWh", "Avg PV Total W", "Avg PV1 W", "Avg PV2 W", "Avg SOC %", "Avg Temp C", "Samples"];
  const csvRows = [headers.join(",")];
  for (const b of lastData.buckets) {
    csvRows.push(
      [
        b.bucket,
        num(b.stats.pv_produced_kwh),
        num(b.stats.load_consumed_kwh),
        num(b.stats.grid_imported_kwh),
        num(b.stats.battery_charge_kwh),
        num(b.stats.battery_discharge_kwh),
        num(b.stats.pv_total_power_avg),
        num(b.stats.pv_power_avg),
        num(b.stats.pv2_power_avg),
        b.stats.battery_capacity_avg ?? "",
        b.stats.heat_sink_temperature_avg ?? "",
        b.stats.sample_count ?? 0,
      ].join(",")
    );
  }
  const blob = new Blob([csvRows.join("\n")], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `statistics-${lastData.period}-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

/* ── Points options helper ─────────────────────────────────────── */
const UNIT_LABELS = {
  daily: "days",
  weekly: "weeks",
  monthly: "months",
  yearly: "years",
};

const POINTS_BY_PERIOD = {
  daily:   ["1", "7", "14", "30", "60", "90"],
  weekly:  ["4", "8", "12", "26", "52"],
  monthly: ["6", "12", "24", "36"],
  yearly:  ["3", "5", "10", "15"],
};

function syncPointsOptions(period) {
  if (period === "custom") {
    pointsLabel.style.display = "none";
    if (pointsLabelText) pointsLabelText.textContent = "Show last";
    dateRangeSection.style.display = "";
    // Default date range to last 30 days if not already set
    if (!dateToInput.value) {
      const today = new Date();
      dateToInput.value = today.toISOString().slice(0, 10);
    }
    if (!dateFromInput.value) {
      const from = new Date();
      from.setDate(from.getDate() - 29);
      dateFromInput.value = from.toISOString().slice(0, 10);
    }
    return;
  }
  pointsLabel.style.display = "";
  if (pointsLabelText) {
    pointsLabelText.textContent = period === "daily" ? "Show last (default 1 day)" : "Show last";
  }
  dateRangeSection.style.display = "none";
  const unit = UNIT_LABELS[period] || "entries";
  const values = POINTS_BY_PERIOD[period] || ["30"];
  const current = pointsSelect.value;
  pointsSelect.innerHTML = values.map((v) => `<option value="${v}">${v} ${unit}</option>`).join("");
  // Keep previous value if it still exists in new options
  const prevMatch = values.find((v) => v === current);
  pointsSelect.value = prevMatch || values[0];
}

/* ── Main data loader ──────────────────────────────────────────── */
async function load(period = "daily", points = 30, dateFrom = null, dateTo = null) {
  const requestId = ++activeRequestId;
  setLoadingState(true);
  const label = period === "custom" ? "custom range" : titleCase(period);
  setSummary(`Loading ${label} statistics...`, "loading");

  try {
    let url;
    if (period === "custom" && (dateFrom || dateTo)) {
      const params = new URLSearchParams({ period: "daily" });
      if (dateFrom) params.set("date_from", dateFrom);
      if (dateTo) params.set("date_to", dateTo);
      url = `/api/v1/inverter/statistics/view?${params}`;
    } else {
      url = `/api/v1/inverter/statistics/view?period=${encodeURIComponent(period)}&points=${encodeURIComponent(points)}`;
    }

    const data = await api(url);
    let bmsStatus = null;
    try {
      bmsStatus = await api("/api/v1/bms/status");
    } catch (_) {
      bmsStatus = null;
    }

    if (requestId !== activeRequestId) return;

    lastData = data;
    lastBmsStatus = bmsStatus;
    renderTotals(data);
    renderMetricCards(data);
    renderChart(data, chartMetricSelect.value);
    currentPage = 1;
    renderBuckets(data);
    bmsStatus ? renderBmsHealth(bmsStatus) : renderBmsUnavailable();
    const count = data.buckets ? data.buckets.length : 0;
    if (period === "custom" && (dateFrom || dateTo)) {
      const fromLabel = dateFrom || "start";
      const toLabel = dateTo || "today";
      setSummary(`Custom range ${fromLabel} → ${toLabel} · ${count} days`);
    } else {
      const unit = UNIT_LABELS[period] || "entries";
      setSummary(`${titleCase(data.period)} view · ${count} ${unit}`);
    }
  } catch (_) {
    if (requestId !== activeRequestId) return;
    renderStatisticsUnavailable();
    renderBmsUnavailable();
    setSummary("Unable to load statistics right now.", "error");
  } finally {
    if (requestId === activeRequestId) setLoadingState(false);
  }
}

/* ── Event listeners ───────────────────────────────────────────── */
periodSelect.addEventListener("change", async (e) => {
  const period = String(e.target.value);
  syncPointsOptions(period);
  if (period !== "custom") {
    await load(period, Number(pointsSelect.value));
  }
});

chartMetricSelect.addEventListener("change", () => {
  if (lastData) renderChart(lastData, chartMetricSelect.value);
});

energySeriesSelect?.addEventListener("change", () => {
  if (lastData) renderChart(lastData, chartMetricSelect.value);
});

windowForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const period = periodSelect.value;
  if (period === "custom") {
    await load("custom", 0, dateFromInput.value || null, dateToInput.value || null);
  } else {
    const fd = new FormData(e.target);
    await load(String(fd.get("period")), Number(fd.get("points")));
  }
});

tableSearch.addEventListener("input", () => {
  if (lastData) {
    currentPage = 1;
    renderBuckets(lastData);
  }
});

tablePagination.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-page]");
  if (!btn || btn.disabled) return;
  currentPage = Number(btn.dataset.page);
  if (lastData) renderBuckets(lastData);
});

exportCsvBtn.addEventListener("click", exportCsv);

/* ── Init ──────────────────────────────────────────────────────── */
syncPointsOptions(periodSelect.value);
load(periodSelect.value, Number(pointsSelect.value));
