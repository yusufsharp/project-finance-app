// Exercise the same policy with a deterministic clock. Concurrency and real
// shared-memory expiration are checked separately by scripts/verify_hw8.py.
import assert from 'node:assert/strict';
import test from 'node:test';
import waf from '../frontend/waf.js';

function setup(t) {
  let now = 0;
  t.mock.method(Date, 'now', () => now);
  const keys = new Map();
  globalThis.ngx = {shared: {ip_slots: {
    add(key, stamp) {
      if (keys.get(key) > now - 60_000) return false;
      keys.set(key, stamp);
      return true;
    },
    get: key => keys.get(key),
  }}};
  t.after(() => { delete globalThis.ngx; });
  return ms => { now += ms; };
}
function request(uri='/api', method='GET', type='application/json', address='192.0.2.1') {
  const variables = {allowed_peer: '1'};
  const r = {uri, method, headersIn:{'Content-Type':type}, remoteAddress:address, variables, error() {}};
  return {rule:waf.check(r), ...variables};
}

test('ten independent slots per IP in a rolling minute, no renewal on rejection', t => {
  const advance = setup(t);
  for (let i=0; i<10; i++) {
    assert.equal(request().rule, '');
    advance(5000);
  }
  assert.equal(request('/styles.css').retry_after,'10');
  assert.equal(request('/api','GET','','192.0.2.2').rule, '');
  advance(9999);
  assert.equal(request('/health/frontend').retry_after,'1');
  advance(1);
  assert.equal(request().rule, '');
  assert.equal(request().retry_after,'5');
});

test('loopback readiness is separate from application traffic', t => {
  setup(t);
  for (let i=0;i<20;i++) assert.equal(request('/health/frontend','GET','','127.0.0.1').rule,'');
  for (let i=0;i<10;i++) assert.equal(request('/api','GET','','127.0.0.1').rule,'');
  assert.equal(request('/api','GET','','127.0.0.1').rule,'ip-window');
});

test('route methods and media type reflect the ledger contract', t => {
  setup(t);
  assert.equal(request('/operations','DELETE').allowed_methods, 'GET, POST');
  assert.equal(request('/operations/uuid','DELETE','').rule, '');
  assert.equal(request('/users/uuid','PUT','application/json; charset="UTF-8"').rule, '');
  assert.equal(request('/auth/login','POST','text/plain').rule,'json');
  assert.equal(request('/auth/logout','POST','').rule, '');
  assert.equal(request('/operations','POST','').rule,'json');
  assert.equal(request('/api','POST').rule,'method');
  assert.equal(request('/architecture.html','HEAD').rule,'');
  assert.equal(request('/users','POST','application/jsonp').rule,'json');
});

test('an allocation error cannot accidentally open a slot', t => {
  setup(t);
  ngx.shared.ip_slots.add=()=>{throw new Error('test');};
  assert.equal(request().rule,'unavailable');
});
