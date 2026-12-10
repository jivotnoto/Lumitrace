const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const directory = path.join(__dirname, '../../axpert_platform/backend/static');

function page(storage = new Map()) {
  const elements = new Map();
  const listeners = new Map();
  function element(id) {
    if (!elements.has(id)) elements.set(id, {value:'',innerHTML:'',textContent:'',style:{},options:[],disabled:false,
      addEventListener(name, callback) { listeners.set(`${id}:${name}`, callback); },
      querySelector() { return {disabled:false}; }, classList:{toggle(){},add(){}}});
    return elements.get(id);
  }
  const context = vm.createContext({Date,JSON,URLSearchParams,console,document:{getElementById:element},
    window:{localStorage:{getItem:key=>storage.get(key) || null,setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)}}});
  const run = code => vm.runInContext(code, context);
  run(fs.readFileSync(path.join(directory,'statistics-preferences.js'),'utf8'));
  return {context,run,storage,elements,listeners,element};
}

function controller(d) {
  d.run(fs.readFileSync(path.join(directory,'statistics.js'),'utf8').replace(/initializeStatistics\(\);\s*$/, ''));
  d.run('var loaded=[]; load=async (...args)=>{loaded.push(args);};');
}

test('new or corrupt browser defaults always open Daily / last 1 day', async () => {
  for (const value of [null,'broken','null','{"period":"invalid","points":30}']) {
    const d = page();
    if (value) d.storage.set(d.run('STATISTICS_DEFAULTS_KEY'),value);
    controller(d);
    await d.run('initializeStatistics()');
    assert.equal(d.run('periodSelect.value'),'daily');
    assert.equal(d.run('pointsSelect.value'),'1');
    assert.equal(d.run('loaded[0][1]'),1);
  }
});

test('saved period, points, metric and series are restored on a new page instance', async () => {
  const d = page();
  d.run('saveStatisticsDefaults({period:"weekly",points:"8",metric:"cost",series:"grid"})');
  const reopened = page(d.storage);
  controller(reopened);
  await reopened.run('initializeStatistics()');
  assert.equal(reopened.run('periodSelect.value'),'weekly');
  assert.equal(reopened.run('pointsSelect.value'),'8');
  assert.equal(reopened.run('chartMetricSelect.value'),'cost');
  assert.equal(reopened.run('energySeriesSelect.value'),'grid');
  assert.equal(reopened.run('loaded[0].join(",")'),'weekly,8');
});

test('weekly saved counts are selected only after rebuilding select options', () => {
  const d = page();
  controller(d);
  const select = d.element('points-select');
  let value='1', html='<option value="1">1 day</option>';
  Object.defineProperty(select,'innerHTML',{get:()=>html,set:next=>{html=next;}});
  Object.defineProperty(select,'value',{get:()=>value,set:next=>{value=html.includes(`value="${next}"`)?next:'';}});
  d.run('applyStatisticsDefaults(normalizeStatisticsDefaults({period:"weekly",points:"8"}))');
  assert.equal(select.value,'8');
});

test('a saved 30-day daily view overrides the one-day fallback without a misleading label', async () => {
  const d = page();
  d.run('saveStatisticsDefaults({period:"daily",points:"30",metric:"energy",series:"all"})');
  controller(d);
  await d.run('initializeStatistics()');
  assert.equal(d.run('pointsSelect.value'),'30');
  assert.equal(d.element('points-label-text').textContent,'Show last');
  assert.equal(d.run('loaded[0][1]'),30);
});

test('save button persists current filters without reloading or touching server configuration', async () => {
  const d = page();
  controller(d);
  d.run('applyStatisticsDefaults(normalizeStatisticsDefaults({period:"monthly",points:"12",metric:"pvpower",series:"solar-load"}))');
  d.listeners.get('statistics-save-defaults:click')();
  const saved = JSON.parse(d.storage.get(d.run('STATISTICS_DEFAULTS_KEY')));
  assert.equal(saved.points,'12');
  assert.equal(saved.metric,'pvpower');
  assert.equal(d.run('loaded.length'),0);
  assert.match(d.element('statistics-defaults-status').textContent,/saved for this browser\/device/);
});

test('custom dates reopen exactly as saved and reset returns to one day', async () => {
  const d = page();
  d.storage.set('unrelated-theme-setting','keep');
  d.run('saveStatisticsDefaults({period:"custom",metric:"soc",dateFrom:"2026-10-01",dateTo:"2026-10-31"})');
  controller(d);
  await d.run('initializeStatistics()');
  assert.equal(d.run('loaded[0].join(",")'),'custom,1,2026-10-01,2026-10-31');
  d.listeners.get('statistics-reset-defaults:click')();
  assert.equal(d.run('periodSelect.value'),'daily');
  assert.equal(d.run('pointsSelect.value'),'1');
  assert.equal(d.storage.size,1);
  assert.equal(d.storage.get('unrelated-theme-setting'),'keep');
  assert.equal(d.run('loaded.at(-1)[1]'),1);
});

test('invalid values and invalid dates cannot become executable or broken defaults', () => {
  const d = page();
  const normalized = d.run('normalizeStatisticsDefaults({period:"custom",dateFrom:"2026-02-30",dateTo:"invalid",metric:"<script>"})');
  assert.equal(normalized.period,'daily');
  assert.equal(normalized.points,'1');
  assert.equal(normalized.metric,'energy');
  assert.equal(d.run('normalizeStatisticsDefaults({period:"yearly",points:"999"}).points'),'3');
});

test('unavailable storage does not break initial loading or falsely report a successful save', async () => {
  const d = page();
  d.context.window.localStorage={getItem(){throw new Error('blocked');},setItem(){throw new Error('blocked');}};
  controller(d);
  await d.run('initializeStatistics()');
  assert.equal(d.run('pointsSelect.value'),'1');
  d.listeners.get('statistics-save-defaults:click')();
  assert.match(d.element('statistics-defaults-status').textContent,/Unable to save defaults/);
});
