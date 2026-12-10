const STATISTICS_DEFAULTS_KEY = "lumitrace.statistics.defaults.v1";
const STATISTICS_POINT_OPTIONS = {
  daily: ["1", "7", "14", "30", "60", "90"],
  weekly: ["1", "4", "8", "12", "26", "52"],
  monthly: ["1", "6", "12", "24", "36"],
  yearly: ["3", "5", "10", "15"],
};
const STATISTICS_DEFAULT_FILTERS = {
  period: "daily", points: "1", metric: "energy", series: "all", dateFrom: "", dateTo: "",
};

function normalizeStatisticsDefaults(value) {
  const raw = value && typeof value === "object" ? value : {};
  if (![...Object.keys(STATISTICS_POINT_OPTIONS), "custom"].includes(raw.period)) return { ...STATISTICS_DEFAULT_FILTERS };
  const period = raw.period;
  const values = STATISTICS_POINT_OPTIONS[period] || ["1"];
  const validDate = value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)
    && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;
  const result = {
    period,
    points: values.includes(String(raw.points)) ? String(raw.points) : values[0],
    metric: ["energy", "cost", "pvpower", "soc", "temp"].includes(raw.metric) ? raw.metric : "energy",
    series: ["all", "solar-load", "battery", "grid"].includes(raw.series) ? raw.series : "all",
    dateFrom: validDate(raw.dateFrom) ? raw.dateFrom : "",
    dateTo: validDate(raw.dateTo) ? raw.dateTo : "",
  };
  if (period === "custom" && ((!result.dateFrom && !result.dateTo)
      || (result.dateFrom && result.dateTo && result.dateFrom > result.dateTo))) {
    return { ...STATISTICS_DEFAULT_FILTERS };
  }
  return result;
}

function readStatisticsDefaults() {
  try {
    return normalizeStatisticsDefaults(JSON.parse(window.localStorage.getItem(STATISTICS_DEFAULTS_KEY)));
  } catch (_) {
    return { ...STATISTICS_DEFAULT_FILTERS };
  }
}

function saveStatisticsDefaults(filters) {
  const value = normalizeStatisticsDefaults(filters);
  window.localStorage.setItem(STATISTICS_DEFAULTS_KEY, JSON.stringify(value));
  return value;
}

function clearStatisticsDefaults() {
  window.localStorage.removeItem(STATISTICS_DEFAULTS_KEY);
}
