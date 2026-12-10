let batteryPeriodData = null;
let batteryDayData = null;
let batteryDayChart = null;
let batteryDayRequestId = 0;
let batteryDayController = null;

function batteryNumber(value, suffix = "", decimals = 1) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "n/a";
  return `${Number(value).toFixed(decimals)}${suffix}`;
}

function batteryTime(stamp, timezone, dateOnly = false) {
  if (!stamp || !Number.isFinite(Date.parse(stamp))) return "n/a";
  if (dateOnly) {
    const parts = new Intl.DateTimeFormat("en-CA", { timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date(stamp));
    const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
    return `${values.year}-${values.month}-${values.day}`;
  }
  return new Intl.DateTimeFormat("en-GB", { timeZone: timezone, dateStyle: "short", timeStyle: "medium" }).format(new Date(stamp));
}

function batteryThreshold() {
  const input = document.getElementById("battery-discharge-threshold");
  return Math.max(0, Math.min(1_000_000, Number(input.value) || 0));
}

function batteryCards(entries) {
  return entries.map(([label, value]) => `<article class="stat-card"><span>${escapeAttr(label)}</span><strong>${escapeAttr(value)}</strong></article>`).join("");
}

function renderBatteryStatistics(data) {
  batteryPeriodData = data;
  const summary = data?.battery || {};
  document.getElementById("battery-history-summary").innerHTML = data ? batteryCards([
    ["Charged", formatEnergy(summary.charged_kwh)],
    ["Discharged", formatEnergy(summary.discharged_kwh)],
    ["Inverter SOC minimum", batteryNumber(summary.battery_soc_min, "%")],
    ["Inverter SOC maximum", batteryNumber(summary.battery_soc_max, "%")],
    ["Peak charge", batteryNumber(summary.battery_charge_peak_w, " W", 0)],
    ["Peak discharge", batteryNumber(summary.battery_discharge_peak_w, " W", 0)],
  ]) : '<p class="empty-state">Battery statistics unavailable. Refresh the time window to retry.</p>';
  const dayInput = document.getElementById("battery-day-input");
  if (!dayInput.value && data?.buckets?.length) {
    dayInput.value = data.buckets.at(-1).dates?.at(-1) || "";
  }
  renderBatteryPeriods();
}

function batteryPeriodRows(data, threshold) {
  return (data?.buckets || []).filter((row) => threshold === 0 || (row.stats.battery_discharge_peak_w !== null && Number(row.stats.battery_discharge_peak_w) >= threshold))
    .slice().sort((a, b) => Number(b.stats.battery_discharge_peak_w || 0) - Number(a.stats.battery_discharge_peak_w || 0));
}

function renderBatteryPeriods() {
  const data = batteryPeriodData;
  const rows = batteryPeriodRows(data, batteryThreshold());
  const timezone = data?.timezone || "Europe/Sofia";
  document.getElementById("battery-period-caption").textContent = data
    ? `${rows.length} matching ${data.period} periods; highest discharge first. Detail available for ${data.battery?.days_with_detail || 0}/${data.battery?.days_in_period || 0} recorded days. Times: ${timezone}.`
    : "Select a time window to inspect battery use.";
  document.getElementById("battery-period-table").innerHTML = `<table class="data-table"><thead><tr><th>Period</th><th>Charged kWh</th><th>Discharged kWh</th><th>SOC min / max</th><th>Peak discharge</th><th>Peak time</th><th>Inspect</th></tr></thead><tbody>${rows.slice(0, 100).map((row) => {
    const s = row.stats;
    const peakDay = s.battery_discharge_peak_at ? batteryTime(s.battery_discharge_peak_at, timezone, true) : row.dates?.at(-1);
    return `<tr><td>${escapeAttr(row.bucket)}</td><td>${num(s.battery_charge_kwh)}</td><td>${num(s.battery_discharge_kwh)}</td><td>${batteryNumber(s.battery_soc_min, "%")} / ${batteryNumber(s.battery_soc_max, "%")}</td><td>${batteryNumber(s.battery_discharge_peak_w, " W", 0)}</td><td>${escapeAttr(batteryTime(s.battery_discharge_peak_at, timezone))}</td><td>${peakDay ? `<button type="button" class="ghost-button battery-view-day" data-battery-day="${escapeAttr(peakDay)}">View day</button>` : "n/a"}</td></tr>`;
  }).join("") || '<tr><td colspan="7">No matching periods. Set the minimum discharge power to 0 to show all records.</td></tr>'}</tbody></table>${rows.length > 100 ? '<p>Showing the 100 highest periods. Narrow the time window to see more.</p>' : ""}`;
}

function batteryDayPeaks(data, threshold) {
  return (data?.series || []).filter((point) => point.discharge_peak_w !== null && point.discharge_peak_w > 0 && point.discharge_peak_w >= threshold)
    .slice().sort((a, b) => b.discharge_peak_w - a.discharge_peak_w);
}

function renderBatteryDayPeaks() {
  const data = batteryDayData;
  const peaks = batteryDayPeaks(data, batteryThreshold());
  document.getElementById("battery-peaks-caption").textContent = data
    ? `${data.day}: ${peaks.length} ${data.resolution_seconds ? `${data.resolution_seconds}-second intervals` : "recorded readings"} with discharge at least ${batteryThreshold()} W. Showing the 100 highest; times in ${data.timezone}.`
    : "";
  document.getElementById("battery-peaks-table").innerHTML = data ? `<table class="data-table"><thead><tr><th>Exact reading time</th><th>Discharge power</th><th>Discharge current</th><th>Inverter SOC</th></tr></thead><tbody>${peaks.slice(0, 100).map((p) => `<tr><td>${escapeAttr(batteryTime(p.discharge_peak_at, data.timezone))}</td><td>${batteryNumber(p.discharge_peak_w, " W", 0)}</td><td>${batteryNumber(p.discharge_peak_a, " A")}</td><td>${batteryNumber(p.discharge_peak_soc, "%")}</td></tr>`).join("") || '<tr><td colspan="4">No matching discharge readings in retained data for this day.</td></tr>'}</tbody></table>` : "";
  document.getElementById("battery-day-export").disabled = !peaks.length;
}

function renderBatteryDay(data) {
  batteryDayData = data;
  const s = data.summary;
  document.getElementById("battery-day-summary").innerHTML = batteryCards([
    ["Observed charge", s.battery_history_samples ? formatEnergy(s.charged_kwh) : "n/a"], ["Observed discharge", s.battery_history_samples ? formatEnergy(s.discharged_kwh) : "n/a"],
    ["SOC start / end", `${batteryNumber(s.battery_soc_start, "%")} / ${batteryNumber(s.battery_soc_end, "%")}`],
    ["SOC min / max", `${batteryNumber(s.battery_soc_min, "%")} / ${batteryNumber(s.battery_soc_max, "%")}`],
    ["Peak charge", batteryNumber(s.battery_charge_peak_w, " W", 0)], ["Peak discharge", batteryNumber(s.battery_discharge_peak_w, " W", 0)],
  ]);
  const coverage = data.coverage;
  document.getElementById("battery-day-status").textContent = s.battery_history_samples
    ? `${data.day} (${data.timezone}): ${s.battery_history_samples} readings; ${(coverage.observed_seconds / 3600).toFixed(2)} observed hours. Resolution: ${data.resolution_seconds ? `${data.resolution_seconds} seconds, preserving peaks` : "every recorded reading"}. ${data.resolution_note || ""}`
    : `No retained battery samples for ${data.day}. Saved period energy can still be available above.`;
  renderBatteryDayPeaks();
  if (batteryDayChart) { batteryDayChart.destroy(); batteryDayChart = null; }
  document.getElementById("battery-day-chart-wrap").classList.toggle("hidden", typeof Chart === "undefined" || !s.battery_history_samples);
  if (!s.battery_history_samples) return;
  if (typeof Chart === "undefined") {
    document.getElementById("battery-day-status").textContent += " Chart library unavailable; the readings table remains available.";
    return;
  }
  const times = new Intl.DateTimeFormat("en-GB", { timeZone: data.timezone, hour: "2-digit", minute: "2-digit", second: "2-digit", timeZoneName: "short" });
  batteryDayChart = new Chart(document.getElementById("battery-day-chart"), {
    type: "line",
    data: {
      datasets: [
        { label: "Inverter SOC %", data: data.series.map((p) => ({ x: Date.parse(p.collected_at), y: p.soc })), yAxisID: "soc", borderColor: "#20d17c", pointRadius: 0, spanGaps: false },
        { label: "Charge peak W", data: data.series.map((p) => ({ x: Date.parse(p.collected_at), y: p.charge_peak_w })), yAxisID: "power", borderColor: "#17b8d4", pointRadius: 0, spanGaps: false },
        { label: "Discharge peak W", data: data.series.map((p) => ({ x: Date.parse(p.collected_at), y: p.discharge_peak_w })), yAxisID: "power", borderColor: "#ff8a3d", pointRadius: 0, spanGaps: false },
      ],
    },
    options: { responsive: true, maintainAspectRatio: false, animation: false, parsing: false, interaction: { mode: "index", intersect: false },
    plugins: { tooltip: { callbacks: { title: (items) => items.length ? batteryTime(new Date(items[0].parsed.x).toISOString(), data.timezone) : "" } } }, scales: {
      x: { type: "linear", ticks: { maxTicksLimit: 12, callback: (value) => times.format(new Date(Number(value))) } }, soc: { min: 0, max: 100, title: { display: true, text: "SOC %" } },
      power: { position: "right", beginAtZero: true, grid: { drawOnChartArea: false }, title: { display: true, text: "Power W" } },
    } },
  });
}

async function loadBatteryDay() {
  const day = document.getElementById("battery-day-input").value;
  if (!day) return;
  const requestId = ++batteryDayRequestId;
  batteryDayController?.abort();
  const controller = new AbortController();
  batteryDayController = controller;
  const timeout = setTimeout(() => controller.abort(), 30000);
  const button = document.getElementById("battery-day-load");
  button.disabled = true;
  batteryDayData = null;
  if (batteryDayChart) { batteryDayChart.destroy(); batteryDayChart = null; }
  document.getElementById("battery-day-chart-wrap").classList.add("hidden");
  document.getElementById("battery-day-summary").innerHTML = "";
  renderBatteryDayPeaks();
  document.getElementById("battery-day-status").textContent = `Loading ${day} battery history...`;
  try {
    const resolution = Number(document.getElementById("battery-detail-resolution").value || 10);
    const data = await api(`/api/v1/inverter/statistics/battery/day?day=${encodeURIComponent(day)}&threshold_w=${batteryThreshold()}&resolution_seconds=${resolution}`, { signal: controller.signal });
    if (requestId === batteryDayRequestId) renderBatteryDay(data);
  } catch (error) {
    if (requestId === batteryDayRequestId) document.getElementById("battery-day-status").textContent = `Unable to load this day: ${error.message}. Use Load day to retry.`;
  } finally {
    clearTimeout(timeout);
    if (requestId === batteryDayRequestId) button.disabled = false;
  }
}

document.getElementById("battery-discharge-threshold").addEventListener("input", () => { renderBatteryPeriods(); renderBatteryDayPeaks(); });
document.getElementById("battery-day-form").addEventListener("submit", (event) => { event.preventDefault(); loadBatteryDay(); });
document.getElementById("battery-period-table").addEventListener("click", (event) => {
  const button = event.target.closest("[data-battery-day]");
  if (!button) return;
  document.getElementById("battery-day-input").value = button.dataset.batteryDay;
  document.getElementById("battery-day-details").open = true;
  loadBatteryDay();
});
document.getElementById("battery-day-export").addEventListener("click", () => {
  if (!batteryDayData) return;
  const rows = batteryDayPeaks(batteryDayData, batteryThreshold());
  const csv = ["Timestamp UTC,Discharge W,Discharge A,Inverter SOC %", ...rows.map((p) => [p.discharge_peak_at, p.discharge_peak_w, p.discharge_peak_a ?? "", p.discharge_peak_soc ?? ""].join(","))].join("\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  const link = document.createElement("a");
  link.href = url; link.download = `battery-discharge-${batteryDayData.day}.csv`; link.click(); URL.revokeObjectURL(url);
});
