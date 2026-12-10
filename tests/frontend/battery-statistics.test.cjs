const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function view() {
  const elements = new Map();
  const context = vm.createContext({
    Date, Intl, URLSearchParams, AbortController, setTimeout, clearTimeout, console,
    document: { getElementById: (id) => {
      if (!elements.has(id)) elements.set(id, { value: '', textContent: '', innerHTML: '', disabled: false,
        style: {}, options: [], querySelector() { return { disabled: false, textContent: '' }; },
        addEventListener() {}, classList: { add() {}, toggle() {} } });
      return elements.get(id);
    } },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../../axpert_platform/backend/static/battery-statistics.js'), 'utf8'), context);
  return { context, elements, run: (code) => vm.runInContext(code, context) };
}

test('period search ranks peak discharge and preserves unknown records only in all-records mode', () => {
  const d = view();
  d.run('var data = {buckets:[{bucket:"a",stats:{battery_discharge_peak_w:2000}},{bucket:"b",stats:{battery_discharge_peak_w:8000}},{bucket:"old",stats:{}}]}');
  assert.equal(d.run('batteryPeriodRows(data,2500).map(row=>row.bucket).join(",")'), 'b');
  assert.equal(d.run('batteryPeriodRows(data,0).length'), 3);
});

test('SOC zero stays zero while missing SOC is n/a, and peak dates use Sofia time', () => {
  const d = view();
  assert.equal(d.run('batteryNumber(0,"%")'), '0.0%');
  assert.equal(d.run('batteryNumber(null,"%")'), 'n/a');
  assert.equal(d.run('batteryTime("2026-10-24T22:30:00Z","Europe/Sofia",true)'), '2026-10-25');
});

test('high discharge search keeps the highest samples above the selected threshold', () => {
  const d = view();
  assert.equal(d.run('batteryDayPeaks({series:[{discharge_peak_w:null},{discharge_peak_w:0},{discharge_peak_w:5000},{discharge_peak_w:2000}]},2500).map(p=>p.discharge_peak_w).join(",")'), '5000');
});

test('an older day response cannot replace a newer selection', async () => {
  const d = view();
  let resolveFirst;
  d.context.api = (url) => url.includes('2026-10-01') ? new Promise(resolve => { resolveFirst = resolve; }) : Promise.resolve({day:'2026-10-02'});
  d.run('var rendered = []; renderBatteryDay = data => rendered.push(data.day); document.getElementById("battery-day-input").value = "2026-10-01";');
  const first = d.run('loadBatteryDay()');
  d.run('document.getElementById("battery-day-input").value = "2026-10-02"');
  await d.run('loadBatteryDay()');
  resolveFirst({day:'2026-10-01'});
  await first;
  assert.equal(d.run('rendered.join(",")'), '2026-10-02');
});

test('native day chart spaces observations by actual elapsed time', () => {
  const d = view();
  let config;
  d.context.Chart = function(canvas, options) { config = options; this.destroy = () => {}; };
  d.context.escapeAttr = value => String(value);
  d.context.formatEnergy = value => `${value || 0} kWh`;
  d.run('renderBatteryDay({day:"2026-10-10",timezone:"Europe/Sofia",resolution_seconds:0,summary:{battery_history_samples:2},coverage:{observed_seconds:0},series:[{collected_at:"2026-10-10T08:00:00Z",soc:50,charge_peak_w:0,discharge_peak_w:1000},{collected_at:"2026-10-10T09:00:00Z",soc:49,charge_peak_w:0,discharge_peak_w:1000}]})');
  assert.equal(config.options.scales.x.type, 'linear');
  const points = config.data.datasets[0].data;
  assert.equal(points[1].x - points[0].x, 3600000);
});

test('Energy Statistics loads lightweight totals without battery history rendering', async () => {
  const d = view();
  let chart;
  d.context.Chart = function(canvas, config) { chart = config; this.destroy = () => {}; };
  d.context.Chart.defaults = {font:{}};
  const source = fs.readFileSync(path.join(__dirname, '../../axpert_platform/backend/static/statistics.js'), 'utf8');
  d.run(fs.readFileSync(path.join(__dirname, '../../axpert_platform/backend/static/statistics-preferences.js'), 'utf8'));
  d.run(source.replace(/initializeStatistics\(\);\s*$/, ''));
  d.run('var requests=[]; renderBatteryStatistics=()=>{throw new Error("Battery history must not render on Statistics");}; document.getElementById("chart-metric-select").value="energy"; api=async path => { requests.push(path); if(path.includes("bms")) throw new Error("no BMS"); return {period:"daily",timezone:"Europe/Sofia",totals:{battery_charge:1.25,battery_discharge:2.5},battery:null,buckets:[{bucket:"2026-10-10",dates:["2026-10-10"],stats:{battery_charge_kwh:1.25,battery_discharge_kwh:2.5}}]}; };');
  await d.run('load()');
  assert.match(d.elements.get('statistics-summary').textContent, /Daily view/);
  assert.match(d.run('requests[0]'), /points=1&include_battery_history=false/);
  assert.ok(chart);
  assert.equal(d.elements.get('battery-history-summary')?.innerHTML || '', '');
});

test('Battery History standalone page loads period summaries and no day detail until requested', async () => {
  const d = view();
  d.run(fs.readFileSync(path.join(__dirname, '../../axpert_platform/backend/static/statistics-preferences.js'), 'utf8'));
  const source = fs.readFileSync(path.join(__dirname, '../../axpert_platform/backend/static/battery-history-page.js'), 'utf8');
  d.run(source.replace(/initializeBatteryHistory\(\);\s*$/, ''));
  d.run('document.getElementById("battery-window-period").value="daily"; document.getElementById("battery-window-points").value="1"; document.getElementById("battery-discharge-threshold").value="0"; var requests=[]; api=async path => {requests.push(path); return {period:"daily",timezone:"Europe/Sofia",battery:{charged_kwh:1.25,discharged_kwh:2.5,days_in_period:1,days_with_detail:1},buckets:[]};};');
  await d.run('initializeBatteryHistory()');
  assert.equal(d.run('requests.length'), 1);
  assert.match(d.run('requests[0]'), /include_battery_history=true&points=1/);
  assert.doesNotMatch(d.run('requests[0]'), /battery\/day/);
  assert.match(d.elements.get('battery-history-summary').innerHTML, /1.25 kWh/);
  assert.match(d.elements.get('battery-window-status').textContent, /Choose View day/);
});

test('standalone battery charts retain the Statistics theme without loading its controller', () => {
  const d = view();
  d.context.Chart = {defaults:{font:{}}};
  d.run(fs.readFileSync(path.join(__dirname, '../../axpert_platform/backend/static/statistics-preferences.js'), 'utf8'));
  d.run(fs.readFileSync(path.join(__dirname, '../../axpert_platform/backend/static/battery-history-page.js'), 'utf8').replace(/initializeBatteryHistory\(\);\s*$/, ''));
  assert.equal(d.context.Chart.defaults.color,'#94abc4');
  assert.equal(d.context.Chart.defaults.borderColor,'rgba(136,183,224,0.1)');
  assert.match(d.context.Chart.defaults.font.family,/Segoe UI/);
});

function savingsView() {
  const d = view();
  d.run(fs.readFileSync(path.join(__dirname, '../../axpert_platform/backend/static/statistics-preferences.js'), 'utf8'));
  d.run(fs.readFileSync(path.join(__dirname, '../../axpert_platform/backend/static/statistics.js'), 'utf8').replace(/initializeStatistics\(\);\s*$/, ''));
  return d;
}

test('night charging is displayed as negative net spend, not positive gross savings', () => {
  const d = savingsView();
  d.run('renderTariffCostSummary({costs:{currency:"BGN",accounting_version:2,accounting_effective_from:"2026-11-18",total_cost:1.5,estimated_savings:-1.5,estimated_cost_without_local_supply:0,gross_avoided_grid_cost:0,grid_excess_cost:1.5,coverage:{total_days:1,net_days:1,legacy_days:0}}})');
  const html = d.elements.get('tariff-cost-summary').innerHTML;
  assert.match(html,/Estimated Net Savings[\s\S]*-1\.50 BGN/);
  assert.match(html,/Load-Only Grid Baseline[\s\S]*0\.00 BGN/);
  assert.match(html,/color:var\(--danger\)/);
});

test('legacy estimates keep their original amount and mixed windows do not add gross to net', () => {
  const d = savingsView();
  d.run('renderTotals({totals:{},costs:{currency:"BGN",estimated_savings:null,legacy_gross_savings:2.7,coverage:{total_days:1,net_days:0,legacy_days:1}}})');
  assert.match(d.elements.get('statistics-totals').innerHTML,/Legacy Gross Estimate[\s\S]*2\.70 BGN/);
  d.run('renderTariffCostSummary({costs:{currency:"BGN",accounting_version:2,accounting_effective_from:"2026-11-18",estimated_savings:null,legacy_gross_savings:2.7,net_savings_new_method_days:1.2,coverage:{total_days:2,net_days:1,legacy_days:1}}})');
  const html = d.elements.get('tariff-cost-summary').innerHTML;
  assert.match(html,/Estimated Net Savings[\s\S]*n\/a/);
  assert.match(html,/Legacy Gross Estimate[\s\S]*2\.70 BGN/);
  assert.match(html,/New-Method Net Subtotal[\s\S]*1\.20 BGN/);
  assert.doesNotMatch(html,/3\.90 BGN/);
  assert.match(d.elements.get('savings-accounting-status').textContent,/never added/);
});

test('cost charts keep legacy gross separate and leave unknown net readings as gaps', () => {
  const d = savingsView();
  let chart;
  d.context.Chart = function(canvas,config) { chart=config; this.destroy=()=>{}; };
  d.run('renderChart({period:"daily",costs:{currency:"BGN"},buckets:[{bucket:"2026-11-17",stats:{savings_days_legacy:1,legacy_gross_savings:2.7}},{bucket:"2026-11-18",stats:{savings_days_known:1,net_savings_new_method_days:1.2}}]},"cost")');
  assert.match(chart.data.datasets[1].label,/Net savings \(new-method days\)/);
  assert.equal(chart.data.datasets[1].data[0],null);
  assert.equal(chart.data.datasets[1].data[1],1.2);
  assert.match(chart.data.datasets[2].label,/Legacy gross/);
  assert.equal(chart.data.datasets[2].data[0],2.7);
  assert.equal(chart.data.datasets[2].data[1],null);
});

test('historical tariff labels use the recorded price rather than the latest configuration', () => {
  const d = savingsView();
  assert.equal(d.run('formatTariffPrice({price_per_kwh:9.99,min_price_per_kwh:0.15,max_price_per_kwh:0.15},"BGN")'),'0.1500 BGN/kWh');
  assert.match(d.run('formatTariffPrice({price_per_kwh:9.99,min_price_per_kwh:0.15,max_price_per_kwh:0.30},"BGN")'),/0\.1500.*0\.3000 BGN\/kWh/);
});

test('CSV keeps legacy amounts separate instead of exporting unknown net as zero', () => {
  const d = savingsView();
  let csv;
  d.context.Blob = class {constructor(parts) {this.parts=parts;}};
  d.context.URL = {createObjectURL:blob=>{csv=blob.parts.join('');return 'blob:test';},revokeObjectURL(){}};
  d.context.document.createElement=()=>({click(){}});
  d.run('lastData={period:"daily",buckets:[{bucket:"2026-11-17",stats:{savings_days_legacy:1,legacy_gross_savings:2.7,estimated_savings:null}},{bucket:"2026-11-18",stats:{savings_days_known:1,net_savings_new_method_days:-1.5,estimated_cost_without_local_supply:0}}]}; exportCsv()');
  const lines=csv.split('\n').map(line=>line.split(','));
  assert.equal(lines[0][5],'Net Savings New Method Days');
  assert.equal(lines[0][6],'Legacy Gross Estimate');
  assert.equal(lines[1][5],'');
  assert.equal(lines[1][6],'2.7000');
  assert.equal(lines[2][5],'-1.5000');
  assert.equal(lines[2][6],'');
});

test('adjusted history displays partial coverage and preserves originals separately', () => {
  const d = savingsView();
  d.run('renderTariffCostSummary({costs:{currency:"EUR",estimated_savings:674.92,historical_adjustment:{days:220,coverage_percent:98.82,unobserved_seconds:224303.797,original_gross_estimate:790.3203,original_grid_import_cost:430.8146}}})');
  const html = d.elements.get('tariff-cost-summary').innerHTML;
  assert.match(html,/Net Savings \(Partial History\)[\s\S]*674\.92 EUR/);
  assert.match(html,/Observed History Coverage[\s\S]*98\.820%/);
  assert.match(html,/Preserved Original Gross Estimate[\s\S]*790\.32 EUR/);
  assert.match(d.elements.get('savings-accounting-status').textContent,/Missing periods are unknown/);
});

test('mixed-currency status never presents an unknown total as zero', () => {
  const d = savingsView();
  d.run('renderTariffCostSummary({costs:{currency:"EUR",currency_mismatch:true,total_cost:null,estimated_savings:null}})');
  assert.match(d.elements.get('savings-accounting-status').textContent,/Mixed currencies/);
  assert.match(d.elements.get('tariff-cost-summary').innerHTML,/Total Cost[\s\S]*n\/a/);
});
