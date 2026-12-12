import test from 'node:test';
import assert from 'node:assert/strict';
import { setupPolling } from '../static/polling.js';

test('切换周期优先于轮询，忽略迟到响应和错误，过期后停止刷新', async (t) => {
  const requests = [];
  const status = { append(login) { this.login = login; } };
  const input = { value: '24h' };
  const links = ['7d', '30d'].map(period => ({
    dataset: { period }, href: '?client=shadowrocket&period=' + period,
    addEventListener(_, click) { this.click = () => click({ preventDefault() {} }); },
    classList: { toggle() {} }, setAttribute() {}, removeAttribute() {},
  }));
  const canvas = { dataset: { period: '24h', scopeQuery: 'device_id=2' } };
  let visible, timer;
  globalThis.document = {
    querySelector: selector => ({ '#chart-status': status, 'input[name="period"]': input })[selector],
    querySelectorAll: () => links, createElement: () => ({}),
    addEventListener(_, callback) { visible = callback; },
  };
  globalThis.location = { pathname: '/users/1/devices/2', search: '?client=shadowrocket' };
  globalThis.history = { replaceState(_, __, href) { location.search = href; } };
  t.mock.method(globalThis, 'fetch', url => new Promise((resolve, reject) => requests.push({ url, resolve, reject })));
  t.mock.method(globalThis, 'setTimeout', callback => { timer = callback; });
  t.mock.method(globalThis, 'clearTimeout', () => { timer = null; });
  const periods = [];
  setupPolling(canvas, { update: metrics => periods.push(metrics.period) });
  const poll = timer();
  let delayed;
  requests[0].resolve({ ok: true, json: () => new Promise(resolve => { delayed = resolve; }) });
  await Promise.resolve();
  const first = links[0].click();
  const last = links[1].click();
  visible();
  assert.equal(requests.length, 3);
  assert.match(requests[2].url, /device_id=2&period=30d/);
  requests[2].resolve({ ok: true, json: async () => ({ metrics: { period: '30d' } }) });
  await last;
  delayed({ metrics: { period: '24h' } });
  requests[1].reject(new Error());
  await Promise.all([poll, first]);
  assert.deepEqual(periods, ['30d']);
  assert.equal(location.href, undefined);
  assert.equal(location.search, links[1].href);
  assert.equal(input.value, '30d');
  const next = timer();
  assert.match(requests[3].url, /period=30d/);
  requests[3].resolve({ status: 401 });
  await next;
  visible();
  assert.match(status.textContent, /登录已过期/);
  assert.equal(decodeURIComponent(status.login.href), '/login?next=' + location.pathname + location.search);
  assert.equal(requests.length, 4);
  assert.equal(timer, null);
});
