const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

test('Grid Imported card shows API day and night energy within the same daily total', () => {
  const d = dashboard();
  d.run('renderTotals({grid_imported:7.5,load_consumed:10}, {period:"today",grid_import_cost:{tariffs:[{id:"day",label:"Day tariff",kwh:3.25},{id:"night",label:"Night tariff",kwh:4.25}],unpriced_grid_import_kwh:0}})');
  const html = d.elements.get('totals-grid').innerHTML;
  assert.match(html, /Grid Imported[\s\S]*7\.50 kWh[\s\S]*Today since 00:00[\s\S]*Day tariff<\/dt><dd>3\.25 kWh[\s\S]*Night tariff<\/dt><dd>4\.25 kWh/);
  assert.equal((html.match(/grid-import-tariffs/g) || []).length, 1);
});

test('tariff breakdown escapes custom names and keeps unclassified imports visible', () => {
  const d = dashboard();
  const html = d.run('renderGridImportTariffs({tariffs:[{label:"Peak <special>",kwh:1.2}],unpriced_grid_import_kwh:0.5})');
  assert.match(html, /Peak &lt;special&gt;/);
  assert.match(html, /Unclassified<\/dt><dd>0\.50 kWh/);
  assert.match(d.run('renderGridImportTariffs(null)'), /unavailable/);
});

test('grid voltage indicates availability independently of consumption and expires', () => {
  const d = dashboard();
  d.run('var sample = {collected_at: new Date().toISOString(), metrics: {grid_voltage: 230, grid_power: 0}}');
  assert.equal(d.run('gridAvailability(sample).kind'), 'available');
  for (const [voltage, kind] of [[0, 'absent'], [65, 'warning'], [290, 'warning'], [null, 'unknown']]) {
    d.context.voltage = voltage;
    assert.equal(d.run('sample.metrics.grid_voltage = voltage; gridAvailability(sample).kind'), kind);
  }
  assert.equal(d.run('sample.metrics.grid_voltage = 230; sample.stale = true; gridAvailability(sample).kind'), 'unknown');
  assert.equal(d.run('sample.stale = false; state.observedSampleIntervalSeconds = 3600; gridAvailability(sample, Date.now()+120000).kind'), 'unknown');
});

test('missing voltage from an incomplete inverter frame is unknown, not an outage', () => {
  const d = dashboard();
  assert.equal(d.run('gridAvailability({collected_at:new Date().toISOString(), metrics:{grid_voltage:null,grid_frequency:null}, alerts:{mode:"L"}}).kind'), 'unknown');
});

test('forecast error identifies provider, actual request, retry time and conditional policy', () => {
  const d = dashboard();
  d.run('updateWeatherRequestPreview = (url) => { window.lastWeatherURL = url; }');
  d.run('renderWeatherForecastStatus({available:false, provider:"open-meteo", proceed:false, error:"503 <overloaded>", next_retry_at_utc:"2026-11-02T15:05:00Z", request_url:"https://api.open-meteo.com/v1/forecast?latitude=42.6", automatic_refresh_interval_hours:1})');
  const html = d.elements.get('night-tariff-weather-status').innerHTML;
  assert.match(html, /Open-Meteo unavailable/);
  assert.match(html, /If still unavailable at night trigger/);
  assert.match(html, /Skip charging \(configured policy\)/);
  assert.match(html, /Next retry/);
  assert.match(html, /next scheduled\/pre-night check/);
  assert.match(html, /503 &lt;overloaded&gt;/);
  assert.match(d.context.window.lastWeatherURL, /api\.open-meteo.com\/v1\/forecast/);
  d.run('renderWeatherForecastStatus({available:false, provider:"wttr.in", proceed:true, error:"HTTPS connection failed"})');
  assert.match(d.elements.get('night-tariff-weather-status').innerHTML, /wttr.in unavailable[\s\S]*Charge anyway \(configured policy\)/);
  assert.match(d.elements.get('night-tariff-weather-status').innerHTML, /Check forecast/);
});

test('apply current sends only the selected current without PIN and keeps form edits', async () => {
  const d = dashboard();
  d.run('state.session = {role:"admin"}; state.nightTariffFormDirty = true; renderNightTariffAutomation = () => {}; document.getElementById("night-tariff-night-ac-current").value = "80";');
  let calls = 0;
  d.context.fetch = async (url, options) => {
    calls++;
    assert.match(url, /apply-current$/);
    assert.deepEqual(JSON.parse(options.body), {current: 80});
    assert.equal(options.headers['X-Charging-Action'], 'apply-current');
    return {ok:true, headers:{get:()=> 'application/json'}, json:async()=>({current:80,command:'MUCHGC0080',automation:{}})};
  };
  await d.run('applyNightChargingCurrent()');
  assert.equal(calls, 1);
  assert.equal(d.run('state.nightTariffFormDirty'), true);
  assert.equal(d.run('state.chargingCurrentInFlight'), false);
  d.run('state.session.role = "viewer"');
  await d.run('applyNightChargingCurrent()');
  assert.equal(calls, 1);
});

function dashboard() {
  const timers = new Map();
  let nextTimer = 0;
  const elements = new Map();
  const listeners = {};
  const context = vm.createContext({
    console, AbortController, Date, JSON, Promise,
    fetch: async () => ({ ok: true, headers: { get: () => 'application/json' }, json: async () => ({}) }),
    setTimeout: (fn) => { timers.set(++nextTimer, fn); return nextTimer; },
    clearTimeout: (id) => timers.delete(id),
    document: {
      hidden: false,
      getElementById: (id) => {
        if (!elements.has(id)) elements.set(id, { textContent: '', addEventListener() {} });
        return elements.get(id);
      },
      addEventListener: (name, handler) => { listeners[name] = handler; },
    },
    window: { addEventListener: (name, handler) => { listeners[name] = handler; } },
  });
  const source = fs.readFileSync(path.join(__dirname, '../../axpert_platform/backend/static/app.js'), 'utf8');
  vm.runInContext(source.replace(/\nboot\(\);\s*$/, '\n'), context);
  return { context, timers, elements, listeners, run: (code) => vm.runInContext(code, context) };
}

test('timed-out reads release the polling lock and subsequent reads recover', async () => {
  const d = dashboard();
  d.context.fetch = (_, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(Object.assign(new Error('timeout'), { name: 'AbortError' })));
  });
  const pending = d.run('refreshCurrent()');
  assert.equal(d.run('state.currentRefreshInFlight'), true);
  const rejected = assert.rejects(pending, /Read timed out/);
  [...d.timers.values()][0]();
  await rejected;
  assert.equal(d.run('state.currentRefreshInFlight'), false);
  assert.match(d.elements.get('sample-time').textContent, /Retrying/);
  d.run('handleLiveSnapshot = () => { state.lastLiveSource = "recovered"; }');
  d.context.fetch = async () => ({ ok: true, headers: { get: () => 'application/json' }, json: async () => ({}) });
  await d.run('refreshCurrent()');
  assert.equal(d.run('state.lastLiveSource'), 'recovered');
});

test('writes are neither timed out nor automatically retried', async () => {
  const d = dashboard();
  let calls = 0;
  d.context.fetch = async () => { calls++; throw new Error('network lost'); };
  await assert.rejects(d.run('api("/command", {method: "POST"})'), /network lost/);
  assert.equal(calls, 1);
  assert.equal(d.timers.size, 0);
});

test('timeout covers a stalled response body as well as headers', async () => {
  const d = dashboard();
  let bodyStarted;
  const ready = new Promise(resolve => bodyStarted = resolve);
  d.context.fetch = async (_, { signal }) => ({ ok: true, headers: { get: () => 'application/json' },
    json: () => new Promise((resolve, reject) => {
      signal.addEventListener('abort', () => reject(Object.assign(new Error('timeout'), { name: 'AbortError' })));
      bodyStarted();
    }) });
  const pending = d.run('api("/read")');
  const rejected = assert.rejects(pending, /Read timed out/);
  await ready;
  [...d.timers.values()][0]();
  await rejected;
});

test('duplicate snapshots do not redraw; changed stale state does redraw', () => {
  const d = dashboard();
  d.run('var draws = 0; renderSummary = () => draws++; renderAlerts = () => {}; drawTrendChart = () => {};');
  d.run('handleLiveSnapshot({collected_at:"t",metrics:{power:10}}); handleLiveSnapshot({collected_at:"t",metrics:{power:10}});');
  assert.equal(d.run('draws'), 1);
  d.run('handleLiveSnapshot({collected_at:"t",metrics:{power:10},stale:true})');
  assert.equal(d.run('draws'), 2);
  assert.equal(d.run('state.history.length'), 1);
});

test('older HTTP snapshots cannot roll back live battery values', () => {
  const d = dashboard();
  d.run('renderSummary = renderAlerts = drawTrendChart = () => {};');
  d.run('handleLiveSnapshot({collected_at:"2026-09-24T10:00:02Z",metrics:{battery_capacity:55}}, "websocket"); handleLiveSnapshot({collected_at:"2026-09-24T10:00:01Z",metrics:{battery_capacity:54}}, "api");');
  assert.equal(d.run('state.latestSnapshot.metrics.battery_capacity'), 55);
  assert.equal(d.run('state.history.length'), 1);
});

test('failed rendering retries the same sample instead of suppressing it', () => {
  const d = dashboard();
  d.run('renderSummary = () => { throw new Error("render failure"); };');
  assert.throws(() => d.run('handleLiveSnapshot({collected_at:"t",metrics:{}})'), /render failure/);
  d.run('var recovered = 0; renderSummary = () => recovered++; renderAlerts = drawTrendChart = () => {}; handleLiveSnapshot({collected_at:"t",metrics:{}});');
  assert.equal(d.run('recovered'), 1);
});

test('battery panel uses canonical live power on every new sample', () => {
  const d = dashboard();
  d.context.document.getElementById('battery-ring').style = {};
  d.run('renderSummary = updateBatteryPanel; renderAlerts = drawTrendChart = () => {};');
  d.run('handleLiveSnapshot({collected_at:"2026-09-24T10:00:01Z",metrics:{battery_capacity:55.1,battery_voltage:52,battery_charging_current:1,battery_charge_power:50}});');
  assert.equal(d.elements.get('battery-charge-power').textContent, '50 W');
  d.run('handleLiveSnapshot({collected_at:"2026-09-24T10:00:02Z",metrics:{battery_capacity:55.2,battery_voltage:53,battery_charging_current:2,battery_charge_power:100}});');
  assert.equal(d.elements.get('battery-percent').textContent, '55.2%');
  assert.equal(d.elements.get('battery-charge-power').textContent, '100 W');
  assert.match(d.elements.get('refresh-chip').textContent, /1.0s actual/);
});

test('battery card keeps high charging and consumption readings in watts', () => {
  const d = dashboard();
  d.elements.set('battery-ring',{style:{}});
  d.run('updateBatteryPanel({metrics:{battery_voltage:53.6,battery_capacity:85,battery_charging_current:13,battery_discharge_current:122,battery_charge_power:5432.4,battery_discharge_power:6543.2}})');
  assert.equal(d.elements.get('battery-charge-power').textContent,'5432 W');
  assert.equal(d.elements.get('battery-discharge-power').textContent,'6543 W');
  assert.equal(d.elements.get('battery-time-value').textContent,'-1111 W');
  assert.equal(d.run('formatWatts(6543.2)'),'7 kW');
});

test('watts-only battery formatting does not round multi-kilowatt readings to whole kW', () => {
  const d = dashboard();
  for (const [value, expected] of [[0,'0 W'],[696.8,'697 W'],[999.4,'999 W'],[1000.4,'1000 W'],[2999.4,'2999 W'],[3001.4,'3001 W'],[10567.8,'10568 W']]) {
    d.context.power=value;
    assert.equal(d.run('formatWatts(power,{wattsOnly:true})'),expected);
  }
});

test('battery power fallback uses volts times amps and keeps unknown readings unavailable', () => {
  const d = dashboard();
  d.elements.set('battery-ring',{style:{}});
  d.run('updateBatteryPanel({metrics:{battery_voltage:53.6,battery_charging_current:13,battery_discharge_current:100}})');
  assert.equal(d.elements.get('battery-charge-power').textContent,'697 W');
  assert.equal(d.elements.get('battery-discharge-power').textContent,'5360 W');
  d.run('updateBatteryPanel({metrics:{}})');
  assert.equal(d.elements.get('battery-charge-power').textContent,'n/a');
  assert.equal(d.elements.get('battery-discharge-power').textContent,'n/a');
});

test('maintenance requests do not overlap and stop while hidden', async () => {
  const d = dashboard();
  d.run('var calls = 0; var finish; refreshConfig = () => { calls++; return new Promise(r => finish = r); }; refreshBatteryContext = refreshNightTariffAutomation = fetchAlertEvents = refreshTotals = async () => {};');
  const first = d.run('refreshMaintenance()');
  await d.run('refreshMaintenance()');
  assert.equal(d.run('calls'), 1);
  d.run('finish()');
  await first;
  d.context.document.hidden = true;
  await d.run('refreshMaintenance()');
  assert.equal(d.run('calls'), 1);
});

test('resume reconnects reads without changing dirty automation form state', () => {
  const d = dashboard();
  d.run('state.nightTariffFormDirty = true; state.nightTariffFormHasFocus = true; state.currentPollTimer = 1; var connected = 0; setupWebsocket = () => connected++; refreshCurrent = async () => {}; refreshMaintenance = () => {};');
  d.run('resumeMonitoring()');
  assert.equal(d.run('connected'), 1);
  assert.equal(d.run('state.nightTariffFormDirty'), true);
  assert.equal(d.run('state.nightTariffFormHasFocus'), true);
});
