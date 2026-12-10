async function api(path, options = {}) {
  const response = await fetch(path, { credentials: "same-origin", ...options });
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
const tariffCostSummary = document.getElementById("tariff-cost-summary");
const tariffForm = document.getElementById("tariff-form");
const tariffProvider = document.getElementById("tariff-provider");
const tariffCurrency = document.getElementById("tariff-currency");
const tariffTimezone = document.getElementById("tariff-timezone");
const tariffEnabled = document.getElementById("tariff-enabled");
const tariffActionSecret = document.getElementById("tariff-action-secret");
const tariffPeriods = document.getElementById("tariff-periods");
const tariffStatus = document.getElementById("tariff-status");
const addTariffPeriodBtn = document.getElementById("add-tariff-period");

let activeRequestId = 0;
let lastData = null;
let lastBmsStatus = null;
let statsChart = null;
let currentPage = 1;
const PAGE_SIZE = 15;
let tariffConfig = null;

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

function formatMoney(v, currency = "BGN") {
  return `${Number(v || 0).toFixed(2)} ${currency || "BGN"}`;
}

function formatSavingsMoney(value, currency) {
  return value === null || value === undefined ? "n/a" : formatMoney(value, currency);
}

function formatTariffPrice(item, currency) {
  const minimum = Number(item.min_price_per_kwh ?? item.price_per_kwh ?? 0);
  const maximum = Number(item.max_price_per_kwh ?? item.price_per_kwh ?? 0);
  if (Math.abs(maximum - minimum) > 0.000001) {
    return `${num(minimum, 4)}–${num(maximum, 4)} ${currency}/kWh`;
  }
  return `${num(minimum, 4)} ${currency}/kWh`;
}

function num(v, decimals = 2) {
  return Number(v || 0).toFixed(decimals);
}

function formatPercent(v, decimals = 1) {
  const numeric = Number(v);
  if (!Number.isFinite(numeric)) return "n/a";
  return `${numeric.toFixed(decimals)}%`;
}

/* ── Totals cards ──────────────────────────────────────────────── */
function renderTotals(data) {
  const totals = data.totals || {};
  const costs = data.costs || {};
  const currency = costs.currency || "BGN";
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
  cards.push(`
    <article class="metric-card tariff-cost-card" style="border-top: 3px solid var(--grid)">
      <span>${costs.historical_adjustment ? "Grid Cost (Partial History)" : "Grid Import Cost"}</span>
      <strong>${formatSavingsMoney(costs.total_cost, currency)}</strong>
      <small>${formatEnergy(costs.priced_grid_import_kwh)} priced</small>
    </article>
  `);
  cards.push(`
    <article class="metric-card accent-card" style="border-top: 3px solid var(--pv)">
      <span>${costs.historical_adjustment ? "Net Savings (Partial History)" : costs.coverage?.legacy_days > 0 && !costs.coverage?.net_days ? "Legacy Gross Estimate" : "Estimated Net Savings"}</span>
      <strong style="${Number(costs.estimated_savings) < 0 ? "color:var(--danger)" : ""}">${formatSavingsMoney(costs.coverage?.legacy_days > 0 && !costs.coverage?.net_days ? costs.legacy_gross_savings : costs.estimated_savings, currency)}</strong>
      <small>${costs.historical_adjustment ? "Repriced observed intervals only for adjusted days; missing time is unknown" : costs.coverage?.legacy_days > 0 ? "Legacy gross and new-method net amounts are shown separately below" : "Load-only grid baseline minus all grid-import costs"}</small>
    </article>
  `);

  statisticsTotals.innerHTML = cards.join("");
}

function renderTariffCostSummary(data) {
  const costs = data.costs || {};
  const currency = costs.currency || "BGN";
  const tariffs = costs.tariffs || [];
  const cards = tariffs.map((item) => `
    <article class="stat-card tariff-cost-card" style="border-top: 3px solid ${item.color || "var(--accent)"}">
      <span>${item.label || titleCase(item.id || "tariff")}</span>
      <strong>${formatSavingsMoney(item.cost, currency)}</strong>
      <small>${formatEnergy(item.kwh)} imported · ${formatSavingsMoney(item.savings, currency)} net savings · ${formatSavingsMoney(item.gross_savings, currency)} gross local-supply value · ${formatTariffPrice(item, currency)} · ${(item.schedule_ranges || []).join("; ") || `${item.start} → ${item.end}`}</small>
    </article>
  `);
  if (Number(costs.unpriced_grid_import_kwh || 0) > 0) {
    cards.push(`
      <article class="stat-card stat-card-muted">
        <span>Unpriced Grid Import</span>
        <strong>${formatEnergy(costs.unpriced_grid_import_kwh)}</strong>
        <small>Add or extend a tariff period to price this energy.</small>
      </article>
    `);
  }
  cards.push(`
    <article class="stat-card accent-card">
      <span>Total Cost</span>
      <strong>${formatSavingsMoney(costs.total_cost, currency)}</strong>
      <small>${titleCase(String(costs.provider || "custom"))} · ${costs.timezone || "local time"}</small>
    </article>
  `);
  cards.push(`
    <article class="stat-card accent-card-alt">
      <span>${costs.historical_adjustment ? "Net Savings (Partial History)" : "Estimated Net Savings"}</span>
      <strong style="${Number(costs.estimated_savings) < 0 ? "color:var(--danger)" : ""}">${formatSavingsMoney(costs.estimated_savings, currency)}</strong>
      <small>Includes grid-charging spend; negative means extra spend in this window</small>
    </article>
  `);
  cards.push(`
    <article class="stat-card">
      <span>Load-Only Grid Baseline</span>
      <strong>${formatSavingsMoney(costs.estimated_cost_without_local_supply, currency)}</strong>
      <small>Measured AC load priced at each historical tariff</small>
    </article>
  `);
  cards.push(`<article class="stat-card"><span>Gross Local-Supply Value</span><strong>${formatSavingsMoney(costs.gross_avoided_grid_cost, currency)}</strong><small>Before grid charging / excess-import spend; not net savings</small></article>`);
  cards.push(`<article class="stat-card"><span>Grid Cost Above Load</span><strong>${formatSavingsMoney(costs.grid_excess_cost, currency)}</strong><small>Grid imports exceeding AC load, primarily charging</small></article>`);
  if (costs.historical_adjustment) {
    const history = costs.historical_adjustment;
    cards.push(`<article class="stat-card"><span>Observed History Coverage</span><strong>${num(history.coverage_percent, 3)}%</strong><small>${history.days} adjusted days; ${num(history.unobserved_seconds / 3600)} hours unobserved, not filled or priced</small></article>`);
    cards.push(`<article class="stat-card stat-card-muted"><span>Preserved Original Gross Estimate</span><strong>${formatMoney(history.original_gross_estimate, "EUR")}</strong><small>Original figures for adjusted days, not added to corrected net savings</small></article>`);
    cards.push(`<article class="stat-card stat-card-muted"><span>Preserved Original Grid Cost</span><strong>${formatMoney(history.original_grid_import_cost, "EUR")}</strong><small>Recorded before repricing; original database records remain untouched</small></article>`);
  }
  if (costs.coverage?.legacy_days > 0) {
    cards.push(`<article class="stat-card stat-card-muted"><span>Legacy Gross Estimate</span><strong>${formatMoney(costs.legacy_gross_savings, currency)}</strong><small>${costs.coverage.legacy_days} old-method days. Preserved as recorded; charging expense was not deducted.</small></article>`);
    if (costs.coverage.net_days > 0) cards.push(`<article class="stat-card"><span>New-Method Net Subtotal</span><strong>${formatSavingsMoney(costs.net_savings_new_method_days, currency)}</strong><small>${costs.coverage.net_days} new-method days only. Not added to legacy gross estimates.</small></article>`);
  }
  if (Number(costs.unpriced_load_kwh || 0) > 0) {
    cards.push(`<article class="stat-card stat-card-muted"><span>Unpriced Load</span><strong>${formatEnergy(costs.unpriced_load_kwh)}</strong><small>Net savings cover priced intervals only; missing prices are not assumed.</small></article>`);
  }
  tariffCostSummary.innerHTML = cards.join("");
  renderSavingsAccountingStatus(costs);
}

function renderSavingsAccountingStatus(costs) {
  const node = document.getElementById("savings-accounting-status");
  const coverage = costs.coverage || {};
  if (costs.currency_mismatch) {
    node.textContent = "Mixed currencies: combined monetary totals are unavailable. Select a single-currency date range. Preserved historical figures are EUR.";
    return;
  }
  if (costs.historical_adjustment_conflicts) {
    node.textContent = "A historical adjustment no longer matches its source record. Original data is shown instead; review the import audit before recalculating.";
    return;
  }
  if (costs.historical_adjustment) {
    const h = costs.historical_adjustment;
    node.textContent = `${h.days} historical days use approved official tariffs and observed-only partial estimates (${num(h.coverage_percent, 3)}% time coverage). Missing periods are unknown, not free energy. Energy cards retain original recorded totals; repriced tariff kWh are approximate. Coverage applies only to adjusted days; newer days keep their existing method. Original costs/gross figures are preserved separately. This is not a complete bill saving or battery cost-basis calculation.`;
    return;
  }
  node.textContent = costs.accounting_version === 2
    ? `Net method from ${costs.accounting_effective_from}: ${coverage.net_days || 0} net-method days; ${coverage.legacy_days || 0} legacy gross days; ${coverage.unpriced_days || 0} unpriced days. Mixed methods are never added into a full-period net total. Original records and prices are preserved.`
    : "Net savings accounting is unavailable.";
}

function renderTariffForm(config) {
  if (!config || !tariffForm) return;
  tariffConfig = config;
  tariffProvider.value = config.provider || "custom";
  if (![...tariffProvider.options].some((option) => option.value === tariffProvider.value)) {
    tariffProvider.value = "custom";
  }
  tariffCurrency.value = config.currency || "BGN";
  tariffTimezone.value = config.timezone || "Europe/Sofia";
  tariffEnabled.value = String(config.enabled !== false);
  tariffPeriods.innerHTML = (config.periods || []).map(renderTariffPeriodRow).join("");
  if (tariffStatus && !tariffStatus.textContent) {
    tariffStatus.textContent = "Prices are manual. A saved change applies from its save time forward and does not reprice earlier energy.";
  }
}

function renderTariffPeriodRow(period = {}) {
  return `
    <div class="tariff-period-row">
      <label>
        <span>Name</span>
        <input name="tariff_label" value="${escapeAttr(period.label || "Tariff")}" maxlength="48">
      </label>
      <label>
        <span>Start</span>
        <input type="time" name="tariff_start" value="${escapeAttr(period.start || "07:00")}" required>
      </label>
      <label>
        <span>End</span>
        <input type="time" name="tariff_end" value="${escapeAttr(period.end || "22:00")}" required>
      </label>
      <label>
        <span>Price / kWh</span>
        <input type="number" name="tariff_price" value="${Number(period.price_per_kwh || 0)}" min="0" max="100" step="0.000001" required>
      </label>
      <button type="button" class="ghost-button remove-tariff-period">Remove</button>
    </div>
  `;
}

function escapeAttr(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll('"', "&quot;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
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
  } else if (metric === "cost") {
    const currency = data.costs?.currency || "BGN";
    title = `Grid Cost & Estimated Savings (${currency})`;
    datasets = [
      {
        label: `Grid Cost ${currency}`,
        data: buckets.map((b) => Number(b.stats.grid_import_cost || 0)),
        borderColor: "#ff5f7e",
        backgroundColor: "rgba(255,95,126,0.16)",
        fill: true,
        tension: 0.35,
      },
      {
        label: `Net savings (new-method days) ${currency}`,
        data: buckets.map((b) => b.stats.savings_days_known > 0 && b.stats.net_savings_new_method_days != null ? Number(b.stats.net_savings_new_method_days) : null),
        borderColor: "#20d17c",
        backgroundColor: "rgba(32,209,124,0.14)",
        fill: true,
        tension: 0.35,
      },
      {
        label: `Legacy gross estimate ${currency}`,
        data: buckets.map(b => b.stats.savings_days_legacy > 0 ? Number(b.stats.legacy_gross_savings || 0) : null),
        borderColor: "#ffb224", borderDash: [5, 4], fill: false, tension: 0.35,
      },
    ];
  } else if (metric === "soc") {
    title = "Battery SOC Over Time";
    datasets = [
      {
        label: "Avg SOC %",
        data: buckets.map((b) => b.stats.battery_capacity_avg ?? null),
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

  if (metric === "cost" && data.costs?.currency_mismatch) {
    datasets.forEach(dataset => { dataset.data = buckets.map(() => null); });
    title = "Monetary chart unavailable: mixed currencies";
  } else if (metric === "cost" && data.costs?.historical_adjustment) {
    title += " · Partial Historical Estimates";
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
              if (metric === "soc") return ` ${ctx.dataset.label}: ${formatPercent(ctx.raw)}`;
              if (metric === "cost") return ` ${ctx.dataset.label}: ${formatMoney(ctx.raw, data.costs?.currency || "BGN")}`;
              const suffix = metric === "energy" ? " kWh" : metric === "temp" ? " C" : " W";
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
              metric === "energy" ? `${v} kWh` : metric === "cost" ? `${v} ${data.costs?.currency || "BGN"}` : metric === "soc" ? formatPercent(v) : metric === "temp" ? `${v}C` : `${v} W`,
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
  const live = status.live_metrics || {};
  const cards = [
    ["SOC From CAN", status.soc_from_can ?? "Pending direct CAN decode"],
    ["SOH From CAN", status.soh_from_can ?? "Pending direct CAN decode"],
    ["Battery Temp", live.battery_temperature !== undefined && live.battery_temperature !== null ? `${Number(live.battery_temperature).toFixed(1)} C` : "Pending BMS temperature"],
    [
      "BMS Temp Range",
      live.battery_temperature_min !== undefined || live.battery_temperature_max !== undefined
        ? `${Number(live.battery_temperature_min).toFixed(1)} C - ${Number(live.battery_temperature_max).toFixed(1)} C`
        : "n/a",
    ],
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
  if (tariffCostSummary) {
    tariffCostSummary.innerHTML = `
      <article class="stat-card stat-card-muted">
        <span>Grid Import Pricing</span>
        <strong>Unavailable</strong>
        <small>Cost summary could not be loaded.</small>
      </article>`;
  }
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
      <td class="num-cell">${formatSavingsMoney(data.costs?.currency_mismatch ? null : bucket.stats.grid_import_cost, data.costs?.currency || "BGN")}</td>
      <td class="num-cell">${formatSavingsMoney(!data.costs?.currency_mismatch && bucket.stats.savings_days_known > 0 ? bucket.stats.net_savings_new_method_days : null, data.costs?.currency || "BGN")}</td>
      <td class="num-cell">${!data.costs?.currency_mismatch && bucket.stats.savings_days_legacy > 0 ? formatMoney(bucket.stats.legacy_gross_savings, data.costs?.currency || "BGN") : "n/a"}</td>
      <td class="num-cell">${num(bucket.stats.locally_supplied_kwh)}</td>
      <td class="num-cell">${num(bucket.stats.grid_import_priced_kwh)}</td>
      <td class="num-cell">${num(bucket.stats.battery_charge_kwh)}</td>
      <td class="num-cell">${num(bucket.stats.battery_discharge_kwh)}</td>
      <td class="num-cell">${num(bucket.stats.pv_total_power_avg)}</td>
      <td class="num-cell">${num(bucket.stats.pv_power_avg)}</td>
      <td class="num-cell">${num(bucket.stats.pv2_power_avg)}</td>
      <td class="num-cell">${formatPercent(bucket.stats.battery_capacity_avg)}</td>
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
          <th>Grid Cost</th>
          <th>Net: new-method days</th>
          <th>Legacy gross estimate</th>
          <th>Local Supply kWh</th>
          <th>Priced kWh</th>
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
      <tbody>${rows || "<tr><td colspan='17' class='empty-state'>No data</td></tr>"}</tbody>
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
  const headers = ["Bucket", "PV kWh", "Load kWh", "Grid kWh", "Grid Cost", "Net Savings New Method Days", "Legacy Gross Estimate", "Load Only Grid Baseline", "Locally Supplied kWh", "Locally Supplied Priced kWh", "Locally Supplied Unpriced kWh", "Grid Priced kWh", "Grid Unpriced kWh", "Charge kWh", "Discharge kWh", "Avg PV Total W", "Avg PV1 W", "Avg PV2 W", "Avg SOC %", "Avg Temp C", "Samples"];
  headers.push("Minimum Battery SOC %", "Maximum Battery SOC %", "Peak Battery Charge W", "Peak Battery Charge Time UTC", "Peak Battery Discharge W", "Peak Battery Discharge Time UTC");
  headers.push("Historical Partial Estimate", "Observed Seconds", "Calendar Seconds", "Preserved Original Gross EUR", "Preserved Original Grid Cost EUR");
  const csvRows = [headers.join(",")];
  for (const b of lastData.buckets) {
    csvRows.push(
      [
        b.bucket,
        num(b.stats.pv_produced_kwh),
        num(b.stats.load_consumed_kwh),
        num(b.stats.grid_imported_kwh),
        lastData.costs?.currency_mismatch ? "" : num(b.stats.grid_import_cost, 4),
        !lastData.costs?.currency_mismatch && b.stats.savings_days_known > 0 && b.stats.net_savings_new_method_days != null ? num(b.stats.net_savings_new_method_days, 4) : "",
        !lastData.costs?.currency_mismatch && b.stats.savings_days_legacy > 0 ? num(b.stats.legacy_gross_savings, 4) : "",
        lastData.costs?.currency_mismatch || b.stats.estimated_cost_without_local_supply == null ? "" : num(b.stats.estimated_cost_without_local_supply, 4),
        num(b.stats.locally_supplied_kwh),
        num(b.stats.locally_supplied_priced_kwh),
        num(b.stats.locally_supplied_unpriced_kwh),
        num(b.stats.grid_import_priced_kwh),
        num(b.stats.grid_import_unpriced_kwh),
        num(b.stats.battery_charge_kwh),
        num(b.stats.battery_discharge_kwh),
        num(b.stats.pv_total_power_avg),
        num(b.stats.pv_power_avg),
        num(b.stats.pv2_power_avg),
        b.stats.battery_capacity_avg ?? "",
        b.stats.heat_sink_temperature_avg ?? "",
        b.stats.sample_count ?? 0,
        b.stats.battery_soc_min ?? "", b.stats.battery_soc_max ?? "",
        b.stats.battery_charge_peak_w ?? "", b.stats.battery_charge_peak_at ?? "",
        b.stats.battery_discharge_peak_w ?? "", b.stats.battery_discharge_peak_at ?? "",
        b.stats.savings_adjusted_days > 0 ? "yes" : "no",
        b.stats.savings_observed_seconds ?? "", b.stats.savings_calendar_seconds ?? "",
        b.stats.original_gross_estimate ?? "", b.stats.original_grid_import_cost ?? "",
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

const POINTS_BY_PERIOD = STATISTICS_POINT_OPTIONS;

const SPECIAL_LABELS = {
  "weekly|1": "Current week",
  "monthly|1": "Current month",
};

function syncPointsOptions(period) {
  if (period === "custom") {
    pointsLabel.style.display = "none";
    if (pointsLabelText) pointsLabelText.textContent = "Show last";
    dateRangeSection.style.display = "";
    // Custom ranges start with one day; saved explicit dates are restored first.
    if (!dateToInput.value) {
      const today = new Date();
      dateToInput.value = today.toISOString().slice(0, 10);
    }
    if (!dateFromInput.value) {
      dateFromInput.value = dateToInput.value;
    }
    return;
  }
  pointsLabel.style.display = "";
  if (pointsLabelText) {
    pointsLabelText.textContent = "Show last";
  }
  dateRangeSection.style.display = "none";
  const unit = UNIT_LABELS[period] || "entries";
  const values = POINTS_BY_PERIOD[period] || ["30"];
  const current = pointsSelect.value;
  pointsSelect.innerHTML = values.map((v) => {
    const specialKey = `${period}|${v}`;
    const label = SPECIAL_LABELS[specialKey] || `${v} ${unit}`;
    return `<option value="${v}">${label}</option>`;
  }).join("");
  // Keep previous value if it still exists in new options
  const prevMatch = values.find((v) => v === current);
  pointsSelect.value = prevMatch || values[0];
}

/* ── Main data loader ──────────────────────────────────────────── */
async function load(period = "daily", points = 1, dateFrom = null, dateTo = null) {
  const requestId = ++activeRequestId;
  setLoadingState(true);
  const label = period === "custom" ? "custom range" : titleCase(period);
  setSummary(`Loading ${label} statistics...`, "loading");

  try {
    let url;
    if (period === "custom" && (dateFrom || dateTo)) {
      const params = new URLSearchParams({ period: "daily", include_battery_history: "false" });
      if (dateFrom) params.set("date_from", dateFrom);
      if (dateTo) params.set("date_to", dateTo);
      url = `/api/v1/inverter/statistics/view?${params}`;
    } else {
      url = `/api/v1/inverter/statistics/view?period=${encodeURIComponent(period)}&points=${encodeURIComponent(points)}&include_battery_history=false`;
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
    tariffConfig = data.tariff_config || tariffConfig;
    renderTotals(data);
    renderTariffCostSummary(data);
    if (data.tariff_config) renderTariffForm(data.tariff_config);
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

addTariffPeriodBtn?.addEventListener("click", () => {
  tariffPeriods.insertAdjacentHTML("beforeend", renderTariffPeriodRow({
    label: "New tariff",
    start: "00:00",
    end: "01:00",
    price_per_kwh: 0,
  }));
});

tariffPeriods?.addEventListener("click", (event) => {
  const button = event.target.closest(".remove-tariff-period");
  if (!button) return;
  const rows = tariffPeriods.querySelectorAll(".tariff-period-row");
  if (rows.length <= 1) {
    tariffStatus.textContent = "At least one tariff period is required.";
    return;
  }
  button.closest(".tariff-period-row")?.remove();
});

tariffForm?.addEventListener("submit", async (event) => {
  event.preventDefault();
  tariffStatus.textContent = "Saving tariff configuration...";
  const payload = {
    enabled: tariffEnabled.value === "true",
    provider: tariffProvider.value,
    currency: tariffCurrency.value,
    timezone: tariffTimezone.value || "Europe/Sofia",
    vat_included: true,
    periods: [...tariffPeriods.querySelectorAll(".tariff-period-row")].map((row, index) => ({
      id: `tariff_${index + 1}`,
      label: row.querySelector("[name='tariff_label']")?.value || `Tariff ${index + 1}`,
      start: row.querySelector("[name='tariff_start']")?.value || "00:00",
      end: row.querySelector("[name='tariff_end']")?.value || "00:00",
      price_per_kwh: Number(row.querySelector("[name='tariff_price']")?.value || 0),
    })),
    action_secret: tariffActionSecret.value,
  };
  try {
    const result = await api("/api/v1/grid-import/tariffs", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    tariffActionSecret.value = "";
    renderTariffForm(result.config);
    const effective = result.effective_from ? new Date(result.effective_from).toLocaleString() : "now";
    tariffStatus.textContent = `Saved. New prices apply from ${effective}; earlier statistics keep their previous prices. Rebuilt ${result.rebuilt_days || 0} daily aggregate(s).`;
    const period = periodSelect.value;
    if (period === "custom") {
      await load("custom", 0, dateFromInput.value || null, dateToInput.value || null);
    } else {
      await load(period, Number(pointsSelect.value));
    }
  } catch (error) {
    tariffStatus.textContent = `Error: ${error.message || error}`;
  }
});

/* ── Init ──────────────────────────────────────────────────────── */
function applyStatisticsDefaults(filters) {
  periodSelect.value = filters.period;
  dateFromInput.value = filters.dateFrom;
  dateToInput.value = filters.dateTo;
  chartMetricSelect.value = filters.metric;
  energySeriesSelect.value = filters.series;
  syncPointsOptions(filters.period);
  pointsSelect.value = filters.points;
}

function loadSelectedStatistics() {
  return periodSelect.value === "custom"
    ? load("custom", 1, dateFromInput.value, dateToInput.value)
    : load(periodSelect.value, Number(pointsSelect.value));
}

document.getElementById("statistics-save-defaults").addEventListener("click", () => {
  const status = document.getElementById("statistics-defaults-status");
  const filters = { period: periodSelect.value, points: pointsSelect.value, metric: chartMetricSelect.value,
    series: energySeriesSelect.value, dateFrom: dateFromInput.value, dateTo: dateToInput.value };
  if (filters.period === "custom" && ((!filters.dateFrom && !filters.dateTo)
      || (filters.dateFrom && filters.dateTo && filters.dateFrom > filters.dateTo))) {
    status.textContent = "Choose a valid custom date range before saving.";
    return;
  }
  try {
    saveStatisticsDefaults(filters);
    status.textContent = "Defaults saved for this browser/device. Custom dates are saved as entered.";
  } catch (_) {
    status.textContent = "Unable to save defaults: browser storage is unavailable. Your filters are still active.";
  }
});

document.getElementById("statistics-reset-defaults").addEventListener("click", () => {
  const status = document.getElementById("statistics-defaults-status");
  try {
    clearStatisticsDefaults();
    applyStatisticsDefaults(STATISTICS_DEFAULT_FILTERS);
    status.textContent = "Defaults reset to Daily / last 1 day.";
    loadSelectedStatistics();
  } catch (_) {
    status.textContent = "Unable to clear defaults: browser storage is unavailable.";
  }
});

function initializeStatistics() {
  applyStatisticsDefaults(readStatisticsDefaults());
  return loadSelectedStatistics();
}

initializeStatistics();
