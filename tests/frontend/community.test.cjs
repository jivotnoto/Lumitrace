const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../../axpert_platform/backend/static/community.js'), 'utf8');

test('offline until requested; release messages are bounded and dismiss on About', async () => {
  const values = new Map();
  const elements = {};
  let click, requests = 0, tag = 'v0.10.0';
  function load() {
    const window = {};
    vm.runInNewContext(source, {
      window, document: { getElementById: id => elements[id] },
      localStorage: { getItem: k => values.get(k), setItem: (k,v) => values.set(k,v) },
      AbortController, setTimeout, clearTimeout,
      fetch: async (url, opts) => {
        requests++;
        assert.equal(opts.credentials, 'omit');
        assert.equal(opts.referrerPolicy, 'no-referrer');
        return {ok: true, json: async () => ({tag_name: tag})};
      },
    });
    return window.LumitraceCommunity;
  }
  assert.match(load().notice(), /Community Edition/);
  elements['release-check'] = {addEventListener: (_, fn) => { click = fn; }};
  elements['community-version'] = {};
  elements['release-result'] = {};
  const news = load();
  assert.equal(news.notice(), '');
  assert.equal(requests, 0);
  await click();
  assert.match(news.notice(), /0.10.0/);
  assert.equal(load().notice(), '');
  tag = '<invalid>';
  await click();
  assert.match(elements['release-result'].textContent, /unavailable|No public/);
  assert.equal(requests, 2);
});
