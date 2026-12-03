import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { LOGIN_ERRORS, LoginInventoryError, validLoginPassword, validateLoginPage, validateLoginRevocation,
  createLoginInventoryClient, mountLoginInventory } from '../../apps/web/src/login-inventory.mjs';
import { mountAccountSecurity } from '../../apps/web/src/account-security.mjs';
import { ManagementClient } from '../../apps/web/src/management-client.mjs';

const row = (login_id = 'login_a', is_current = false, patch = {}) => ({ login_id, kind: 'cookie', created_at: null, expires_at: 253402300799, is_current, ...patch });
const page = (logins = [row()], next_after = null) => ({ logins, limit: 50, next_after, scope: 'account_credentials', device_identity: 'not_attested' });
const receipt = (loginId = 'login_a', self = false, patch = {}) => ({ ok: true, revoked_login_id: loginId, requires_login: self, revoked_tracks: 2, scope: 'selected_credential_only', ...patch });
const many = (prefix = 'a') => Array.from({ length: 50 }, (_, index) => row(prefix + String(index).padStart(3, '0')));
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; };
const flush = () => new Promise(resolve => setImmediate(resolve));
function response(value, options = {}) {
  const bytes = options.bytes ?? new TextEncoder().encode(JSON.stringify(value));
  const headers = { 'Content-Type': 'application/json; charset=utf-8', 'Content-Length': String(bytes.byteLength), ...options.headers };
  const counters = { reads: 0, cancels: 0 };
  const chunks = options.chunks ?? [bytes]; let index = 0;
  return { status: options.status ?? 200, headers: { get: name => headers[name] ?? null }, counters,
    body: { cancel() { counters.cancels++; return Promise.resolve(); }, getReader() {
      return { async read() { counters.reads++; return index < chunks.length ? { done: false, value: chunks[index++] } : { done: true }; },
        async cancel() { counters.cancels++; }, releaseLock() {} };
    } }, json() { throw new Error('unbounded reader forbidden'); } };
}
function clientHarness(respond = path => response(path.includes('/revoke') ? receipt() : page()), options = {}) {
  let account = { userId: 'account-a', generation: 1, csrf: 'fixture-csrf' };
  const calls = [], revoked = [], invalidated = [], timers = new Map(); let timerId = 0, locks = 0, releases = 0;
  const client = createLoginInventoryClient({ getAccount: () => account, fetchImpl: (path, init) => { calls.push({ path, init }); return respond(path, init); },
    onSelfRevoked: (value, captured) => { revoked.push({ value, captured }); options.onSelfRevoked?.(value, captured); },
    onInvalidated: (error, captured) => { invalidated.push({ error, captured }); options.onInvalidated?.(error, captured); },
    beginAccountSecurity: () => { locks++; if (options.refuseLock) return null; const release = options.begin?.(); return () => { releases++; release?.(); }; },
    timers: { setTimeout(callback, ms) { assert.equal(ms, 15000); timers.set(++timerId, callback); return timerId; }, clearTimeout(id) { timers.delete(id); } } });
  return { client, calls, revoked, invalidated, timers, get account() { return account; }, set account(value) { account = value; },
    get locks() { return locks; }, get releases() { return releases; } };
}
const errorCode = code => error => error instanceof LoginInventoryError && error.code === code && !/raw|fixture-password|<script>/u.test(error.message);

class FakeNode {
  constructor(document, tag) {
    Object.assign(this, { ownerDocument: document, tagName: tag.toUpperCase(), children: [], parentNode: null, attributes: new Map(), listeners: new Map(),
      id: '', className: '', value: '', checked: false, disabled: false, hidden: false, dataset: {}, _text: '' });
    this.classList = { add: name => { this.className += ' ' + name; }, toggle: (name, force) => {
      const names = new Set(this.className.split(/\s+/u)); if (force) names.add(name); else names.delete(name); this.className = [...names].join(' '); } };
  }
  get textContent() { return this._text + this.children.map(node => node.textContent).join(''); }
  set textContent(value) { this.replaceChildren(); this._text = String(value); }
  set innerHTML(_value) { throw new Error('HTML sink forbidden'); }
  set outerHTML(_value) { throw new Error('HTML sink forbidden'); }
  insertAdjacentHTML() { throw new Error('HTML sink forbidden'); }
  append(...nodes) { for (const node of nodes) { assert.ok(node instanceof FakeNode); if (node.parentNode) node.parentNode.children.splice(node.parentNode.children.indexOf(node), 1); this.children.push(node); node.parentNode = this; } }
  replaceChildren(...nodes) { for (const node of this.children) node.parentNode = null; this.children = []; this._text = ''; this.append(...nodes); }
  setAttribute(name, value) { assert.doesNotMatch(name, /^on|^style$|^action$|^formaction$/iu); this.attributes.set(name, String(value)); }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  removeAttribute(name) { this.attributes.delete(name); }
  addEventListener(name, handler) { const handlers = this.listeners.get(name) ?? new Set(); handlers.add(handler); this.listeners.set(name, handlers); }
  removeEventListener(name, handler) { this.listeners.get(name)?.delete(handler); }
  dispatch(name = 'click') {
    if (this.disabled) return; let prevented = false;
    for (const handler of [...this.listeners.get(name) ?? []]) handler({ target: this, preventDefault() { prevented = true; } });
    if (name === 'submit') assert.equal(prevented, true);
    if (name === 'click' && this.type === 'submit') { let form = this.parentNode; while (form?.tagName !== 'FORM') form = form.parentNode; form.dispatch('submit'); }
  }
  focus() { this.ownerDocument.activeElement = this; }
}
class FakeDocument {
  createElement(tag) { assert.match(tag, /^(section|h2|h3|p|div|label|span|input|button|form)$/u); return new FakeNode(this, tag); }
}
const all = root => [root, ...root.children.flatMap(all)];
function get(h, suffix) { const found = all(h.root).find(node => node.id === 'account-login-' + suffix); assert.ok(found, suffix); return found; }
const context = patch => ({ viewer: false, user: { id: 'account-a' }, tenant: null, session: null, selection: 1, phase: 'idle', captureBusy: false, actionBusy: false, ...patch });
function panelHarness(respond, options = {}) {
  const document = new FakeDocument(), root = document.createElement('section'); root.id = 'account-login-inventory';
  const h = clientHarness(respond, options), errors = [];
  const panel = mountLoginInventory({ root, client: h.client, onError: error => errors.push(error) });
  panel.update(context()); return { ...h, root, document, panel, errors, base: h };
}
async function load(h) { get(h, 'load').dispatch(); await flush(); }
function select(h, id = 'login_a') { get(h, 'select-' + id).dispatch(); }
function fill(h, value = ' literal é fixture-password ', confirmed = true) { get(h, 'current-password').value = value; get(h, 'confirm').checked = confirmed; }
async function submit(h) { get(h, 'revoke').dispatch(); await flush(); }

test('01 strict page model projects only login credentials, unknown creation and actual current flag', () => {
  const value = page([row('a', true), row('b', false, { kind: 'bearer', created_at: 0, expires_at: 100.5 })]);
  const result = validateLoginPage(value); assert.deepEqual(result, value); assert.notEqual(result, value); assert.ok(Object.isFrozen(result.logins[0]));
  assert.deepEqual(validateLoginPage(page([])).logins, []); assert.equal(result.device_identity, 'not_attested');
});

test('02 rejects extra fields, invalid discriminators, coercion, unsafe IDs, wrong order and cursor bounds', () => {
  const invalid = [ { ...page(), user_id: 'secret' }, { ...page(), scope: 'workspace' }, { ...page(), device_identity: 'attested' },
    { ...page(), limit: '50' }, { ...page(), limit: 49 }, page(new Array(1)), page([row('a'), row('a')]), page([row('b'), row('a')]),
    page([row('a', true), row('b', true)]), page(many().concat(row('z'))), page([], 'a'), page([row()], 'login_a') ];
  for (const patch of [{ login_id: 'a\n' }, { login_id: '<script>' }, { login_id: 'a'.repeat(129) }, { kind: 'viewer' }, { is_current: 1 },
    { created_at: '1' }, { created_at: undefined }, { created_at: -1 }, { created_at: 3, expires_at: 2 }, { expires_at: 0 }, { expires_at: Infinity }, { expires_at: 253402300800 }, { token: 'secret' }]) invalid.push(page([row('a', false, patch)]));
  for (const value of invalid) assert.throws(() => validateLoginPage(value), errorCode('login_invalid_response'));
  assert.throws(() => validateLoginPage(page([row('a')]), 'a'), errorCode('login_invalid_response'));
  assert.throws(() => validateLoginPage(page(), 'a\n'), errorCode('login_invalid_request'));
  const rows = many(); assert.equal(validateLoginPage(page(rows, rows.at(-1).login_id)).next_after, 'a049');
});

test('03 receipt matches exact selected ID and loaded is_current; no optimistic global teardown', () => {
  assert.deepEqual(validateLoginRevocation(receipt('a', true), 'a', true), receipt('a', true));
  for (const patch of [{ ok: 1 }, { revoked_login_id: 'b' }, { requires_login: false }, { requires_login: 1 }, { revoked_tracks: '2' },
    { revoked_tracks: -1 }, { revoked_tracks: 1.5 }, { revoked_tracks: Number.MAX_SAFE_INTEGER + 1 }, { scope: 'all' }, { token: 'secret' }]) {
    assert.throws(() => validateLoginRevocation(receipt('a', true, patch), 'a', true), errorCode('login_invalid_response'));
  }
});

test('04 password scalar/UTF8/control limits preserve literal Unicode spelling with no normalization', () => {
  for (const value of ['', ' ', '\u3000', '\u0000', '\u0085', '\ud800', '\udfff', 'x'.repeat(1025), '😀'.repeat(1025)]) assert.equal(validLoginPassword(value), false);
  for (const value of ['a', ' e\u0301 ', '😀'.repeat(1024), '粤'.repeat(1024)]) assert.equal(validLoginPassword(value), true);
});

test('05 list is explicit fixed50 keyset account-only cookie transport without selected workspace or content', async () => {
  const rows = many(), h = clientHarness(path => response(path.includes('after=') ? page([row('z')]) : page(rows, 'a049')));
  assert.equal(h.calls.length, 0); const first = await h.client.list(); assert.equal(first.logins.length, 50);
  await h.client.list(first.next_after); assert.deepEqual(h.calls.map(call => call.path), ['/v1/auth/logins?limit=50', '/v1/auth/logins?limit=50&after=a049']);
  assert.deepEqual(h.calls[0].init.headers, { Accept: 'application/json' }); assert.equal(h.calls[0].init.credentials, 'same-origin');
  assert.equal(h.calls[0].init.cache, 'no-store'); assert.equal(h.calls[0].init.redirect, 'error'); assert.equal(h.client.page.logins.length, 1);
  assert.equal(h.locks, 2); assert.equal(h.releases, 2); assert.equal(h.timers.size, 0);
});

test('06 revoke requires loaded row and true confirmation, sends literal password only to exact fixed POST', async () => {
  const h = clientHarness(); await assert.rejects(h.client.revoke('login_a', 'pw', true), errorCode('login_invalid_request'));
  await h.client.list(); for (const [id, password, confirmed] of [['foreign', 'pw', true], ['login_a', 'pw', 'true'], ['login_a', '\ud800', true]]) {
    await assert.rejects(h.client.revoke(id, password, confirmed), errorCode('login_invalid_request'));
  }
  const password = ' literal e\u0301 password '; await h.client.revoke('login_a', password, true);
  assert.equal(h.calls.length, 2); const wire = h.calls[1]; assert.equal(wire.path, '/v1/auth/logins/revoke');
  assert.deepEqual(JSON.parse(wire.init.body), { login_id: 'login_a', current_password: password, confirmed: true });
  assert.equal(wire.init.headers['X-CSRF-Token'], 'fixture-csrf'); assert.equal(wire.init.headers['Idempotency-Key'], undefined);
  assert.ok(Buffer.byteLength(wire.init.body) <= 65536); assert.equal(h.client.page, null);
  await assert.rejects(h.client.revoke('login_a', password, true), errorCode('login_invalid_request'));
});

test('07 dedicated streaming parser rejects wrong MIME, charset, encoding and noncanonical lengths', async () => {
  for (const headers of [{ 'Content-Type': 'text/html' }, { 'Content-Type': 'application/json; charset=latin1' }, { 'Content-Type': 'application/json\n' },
    { 'Content-Encoding': 'gzip' }, { 'Content-Encoding': '' }, { 'Content-Length': '01' }, { 'Content-Length': '1\n' }, { 'Content-Length': '-1' }, { 'Content-Length': '1.0' }]) {
    const h = clientHarness(() => response(page(), { headers })); await assert.rejects(h.client.list(), errorCode('login_invalid_response'));
  }
});

test('08 streamed byte bound, dishonest length, fatal UTF8 and split Unicode remain finite', async () => {
  for (const options of [{ bytes: new Uint8Array(262145), headers: { 'Content-Length': null } }, { headers: { 'Content-Length': '262145' } }]) {
    const h = clientHarness(() => response(page(), options)); await assert.rejects(h.client.list(), errorCode('login_too_large'));
  }
  for (const options of [{ headers: { 'Content-Length': '1' } }, { bytes: new Uint8Array([0xff]), headers: { 'Content-Length': null } }]) {
    const h = clientHarness(() => response(page(), options)); await assert.rejects(h.client.list(), errorCode('login_invalid_response'));
  }
  const bytes = new TextEncoder().encode(JSON.stringify(page()) + ' '.repeat(262144 - Buffer.byteLength(JSON.stringify(page()))));
  const h = clientHarness(() => response(page(), { bytes, chunks: [bytes.subarray(0, 12), bytes.subarray(12)] }));
  assert.equal((await h.client.list()).logins.length, 1);
});

test('09 current 401 precedes body/cancel; old account 401 never invalidates successor', async () => {
  for (const changed of [false, true]) {
    const wait = deferred(), wire = response({}, { status: 401 }), h = clientHarness(() => wait.promise); const operation = h.client.list(); h.client.cancel();
    if (changed) h.account = { ...h.account, generation: 2 }; wait.resolve(wire);
    await assert.rejects(operation, errorCode(changed ? 'login_scope_changed' : 'login_required'));
    assert.equal(wire.counters.reads, 0); assert.equal(h.invalidated.length, changed ? 0 : 1);
  }
});

test('10 wrong-password 403 is fixed by status even without parseable payload and never resource denial', async () => {
  const wire = response({ error: { message: 'raw fixture-password <script>' } }, { status: 403 });
  const h = clientHarness(path => path.includes('/revoke') ? wire : response(page()));
  await h.client.list(); await assert.rejects(h.client.revoke('login_a', 'fixture-password', true), errorCode('login_wrong_password'));
  assert.equal(wire.counters.reads, 0); assert.equal(h.invalidated.length, 0); assert.equal(h.revoked.length, 0); assert.equal(h.account.userId, 'account-a');
  assert.equal(h.client.page, null); assert.equal(h.calls.length, 2);
});

test('11 404/409/uncertain failure and timeout consume baseline, never retry POST and require explicit reload', async () => {
  for (const [status, code] of [[404, 'login_not_found'], [409, 'login_conflict'], [500, 'login_failed']]) {
    const h = clientHarness(path => response(page(), path.includes('/revoke') ? { status } : {})); await h.client.list();
    await assert.rejects(h.client.revoke('login_a', 'pw', true), errorCode(code));
    await assert.rejects(h.client.revoke('login_a', 'pw', true), errorCode('login_invalid_request')); assert.equal(h.calls.length, 2); assert.equal(h.invalidated.length, 0);
  }
  const wait = deferred(), h = clientHarness(path => path.includes('/revoke') ? wait.promise : response(page())); await h.client.list();
  const operation = h.client.revoke('login_a', 'pw', true); [...h.timers.values()][0](); wait.reject(new TypeError('raw private'));
  await assert.rejects(operation, errorCode('login_timeout')); assert.equal(h.client.page, null); assert.equal(h.calls.length, 2);
});

test('12 verified self receipt after Cancel still clears captured credential but never new login generation', async () => {
  for (const changed of [false, true]) {
    const wait = deferred(), h = clientHarness(path => path.includes('/revoke') ? wait.promise : response(page([row('login_a', true)])));
    await h.client.list(); const operation = h.client.revoke('login_a', 'pw', true); h.client.cancel();
    if (changed) h.account = { ...h.account, generation: 2 }; wait.resolve(response(receipt('login_a', true)));
    if (changed) await assert.rejects(operation, errorCode('login_scope_changed')); else assert.equal((await operation).requires_login, true);
    assert.equal(h.revoked.length, changed ? 0 : 1); assert.equal(h.invalidated.length, 0);
  }
});

test('13 nonself cancel and requires_login mismatches do not globally clear or mutate newer loaded page', async () => {
  const wait = deferred(), h = clientHarness(path => path.includes('/revoke') ? wait.promise : response(page()));
  await h.client.list(); const operation = h.client.revoke('login_a', 'pw', true); h.client.cancel(); await h.client.list();
  wait.resolve(response(receipt())); await assert.rejects(operation, errorCode('login_cancelled')); assert.equal(h.client.page.logins.length, 1);
  const bad = clientHarness(path => response(path.includes('/revoke') ? receipt('login_a', true) : page()));
  await bad.client.list(); await assert.rejects(bad.client.revoke('login_a', 'pw', true), errorCode('login_invalid_response')); assert.equal(bad.revoked.length, 0);
});

test('14 plain DOM has explicit load, next, revoke and cancel with accessible password and no automatic GET', async () => {
  const h = panelHarness(); assert.equal(h.calls.length, 0); assert.match(h.root.textContent, /登录凭据不等于物理设备/u);
  for (const suffix of ['load', 'next', 'revoke', 'cancel']) assert.ok(get(h, suffix).textContent);
  const password = get(h, 'current-password'); assert.equal(password.type, 'password'); assert.equal(password.autocomplete, 'current-password');
  assert.equal(password.parentNode.getAttribute('for'), password.id); assert.equal(password.getAttribute('aria-describedby'), 'account-login-status');
  assert.equal(get(h, 'confirm').checked, false); assert.equal(get(h, 'status').getAttribute('role'), 'status');
  h.panel.update(context({ session: { title: 'metadata' } })); assert.equal(h.calls.length, 0);
  await load(h); assert.equal(h.calls.length, 1); assert.equal(get(h, 'revoke').disabled, true);
});

test('15 explicit Next replaces 50-row page and clears selection/confirmation without accumulating IDs', async () => {
  const h = panelHarness(path => response(path.includes('after=') ? page([row('z')]) : page(many(), 'a049'))); await load(h);
  assert.equal(all(h.root).filter(node => node.id.startsWith('account-login-select-')).length, 50); select(h, 'a000'); fill(h);
  const oldPassword = get(h, 'current-password'); get(h, 'next').dispatch(); await flush();
  assert.equal(oldPassword.value, ''); assert.equal(get(h, 'confirm').checked, false); assert.equal(get(h, 'revoke').disabled, true);
  assert.equal(all(h.root).filter(node => node.id.startsWith('account-login-select-')).length, 1); assert.equal(get(h, 'next').disabled, true);
  assert.equal(h.calls[1].path, '/v1/auth/logins?limit=50&after=a049');
});

test('16 selection resets confirmation; secure password clears synchronously on submit before pending POST', async () => {
  const wait = deferred(), h = panelHarness(path => path.includes('/revoke') ? wait.promise : response(page([row('login_a'), row('login_b')])));
  await load(h); select(h); fill(h); select(h, 'login_b'); assert.equal(get(h, 'current-password').value, ''); assert.equal(get(h, 'confirm').checked, false);
  fill(h, ' original e\u0301 '); const password = get(h, 'current-password'); get(h, 'revoke').dispatch();
  assert.equal(password.value, ''); assert.equal(get(h, 'confirm').checked, false); assert.equal(h.calls.length, 2);
  assert.equal(JSON.parse(h.calls[1].init.body).current_password, ' original e\u0301 ');
  get(h, 'revoke').dispatch(); assert.equal(h.calls.length, 2); wait.resolve(response(receipt('login_b'))); await flush();
  assert.match(h.root.textContent, /当前登录、其他登录与观看邀请保留/u); assert.equal(get(h, 'revoke').disabled, true);
});

test('17 no unselected revoke; local errors, Cancel and reset erase secret/confirmation and stale handlers', async () => {
  const h = panelHarness(); await load(h); const form = get(h, 'revoke').parentNode; form.dispatch('submit'); assert.equal(h.calls.length, 1);
  select(h); fill(h, 'secret', false); await submit(h); assert.equal(h.calls.length, 1); assert.equal(get(h, 'current-password').value, '');
  assert.equal(get(h, 'confirm').getAttribute('aria-invalid'), 'true'); assert.equal(h.document.activeElement, get(h, 'status'));
  fill(h); const oldPassword = get(h, 'current-password'), oldConfirm = get(h, 'confirm'), stale = [...form.listeners.get('submit')][0];
  get(h, 'cancel').dispatch(); assert.equal(oldPassword.value, ''); assert.equal(oldPassword.disabled, true); assert.equal(oldConfirm.checked, false);
  stale({ preventDefault() {} }); await flush(); assert.equal(h.calls.length, 1);
  await load(h); select(h); fill(h); const detached = get(h, 'current-password'); detached.parentNode.replaceChildren(); h.panel.reset();
  assert.equal(detached.value, ''); assert.equal(detached.disabled, true); assert.equal(h.root.hidden, true);
});

test('18 metadata polls preserve selection, lifecycle scope/start/stop reset it, and all busy controls except Cancel interlock', async () => {
  const h = panelHarness(); await load(h); select(h); fill(h); const input = get(h, 'current-password');
  h.panel.update(context({ session: { id: 's', title: 'new' } })); assert.equal(input.value, '');
  await load(h); select(h); fill(h); const same = get(h, 'current-password');
  h.panel.update(context({ session: { id: 's', title: 'poll', version: 8 } })); assert.equal(get(h, 'current-password'), same); assert.notEqual(same.value, '');
  h.panel.update(context({ session: { id: 's' }, actionBusy: true })); assert.equal(get(h, 'load').disabled, true); assert.equal(get(h, 'cancel').disabled, false);
  h.panel.update(context({ session: { id: 's' }, captureBusy: true, phase: 'recording' })); assert.equal(same.value, ''); assert.equal(get(h, 'revoke').disabled, true);
  h.panel.update(context({ session: { id: 's' }, phase: 'released' })); assert.equal(get(h, 'load').disabled, false); assert.equal(get(h, 'revoke').disabled, true);
  h.panel.update(context({ viewer: true })); assert.equal(h.root.hidden, true); assert.equal(h.calls.length, 2);
});

test('19 optional child extends legacy account panel with sibling security lock and no password/revokeall regression', async () => {
  const document = new FakeDocument(), root = document.createElement('section'); root.id = 'account-security'; let ctx = context();
  const management = new ManagementClient(async () => ({ ok: true, requires_login: true })); management.setContext(ctx);
  let panel, acquired = 0, released = 0;
  management.beginAccountSecurity = () => { acquired++; management.securityBusy = true; ctx = { ...ctx, actionBusy: true }; management.setContext(ctx); panel.update(ctx); return () => { released++; management.securityBusy = false; ctx = { ...ctx, actionBusy: false }; management.setContext(ctx); panel.update(ctx); }; };
  const h = clientHarness(undefined, { begin: () => management.beginAccountSecurity() });
  panel = mountAccountSecurity({ root, client: management, loginClient: h.client }); panel.update(ctx);
  assert.ok(all(root).find(node => node.id === 'account-security-password-submit')); assert.ok(all(root).find(node => node.id === 'account-security-revokeall-submit'));
  const wrapper = { root }; get(wrapper, 'load').dispatch(); await flush(); assert.equal(acquired, 1); assert.equal(released, 1);
  select(wrapper); fill(wrapper); const oldPassword = get(wrapper, 'current-password'); panel.clearLogins(); assert.equal(oldPassword.value, '');
  panel.update(ctx); assert.equal(get(wrapper, 'revoke').disabled, true); assert.equal(h.calls.length, 1); panel.destroy();
});

test('20 scoped source/account wiring bounds transport, has no storage/logging/autoload, protects new login and retains targeted scope copy', async () => {
  const source = await readFile(new URL('../../apps/web/src/login-inventory.mjs', import.meta.url), 'utf8');
  const app = await readFile(new URL('../../apps/web/src/app.mjs', import.meta.url), 'utf8');
  const account = await readFile(new URL('../../apps/web/src/account-security.mjs', import.meta.url), 'utf8');
  assert.doesNotMatch(source, /innerHTML|outerHTML|insertAdjacentHTML|localStorage|sessionStorage|indexedDB|console\.|WebSocket|setInterval|clipboard|Idempotency-Key/u);
  assert.match(source, /RESPONSE_BYTES = 256 \* 1024, REQUEST_BYTES = 65536/u); assert.match(source, /encode\(body\)\.byteLength > REQUEST_BYTES/u);
  assert.ok(source.indexOf('response.status === 401') < source.indexOf('const payload = await readLoginJSON'));
  assert.ok(source.indexOf('onSelfRevoked(result, account)') < source.indexOf("if (!current()) fail(timedOut"));
  assert.match(app, /getAccount: \(\) => !state\.viewer.*userId: state\.user\.id, generation: accountCredentialGeneration, csrf: state\.csrf/u);
  const callback = app.slice(app.indexOf('onSelfRevoked(_result'), app.indexOf('const sessionCreation'));
  assert.match(callback, /currentLoginAccount\(captured\)/u); assert.match(callback, /expireIdentity\(\)/u); assert.doesNotMatch(callback, /全部.*邀请.*撤销/u);
  assert.match(app, /visibilitychange.*document\.hidden.*clearLogins/u); assert.match(app, /pagehide.*accountSecurity\?\.destroy/u);
  assert.match(account, /mountLoginInventory/u); assert.deepEqual(LOGIN_ERRORS, ['login_failed', 'login_cancelled', 'login_busy', 'login_required', 'login_scope_changed',
    'login_invalid_request', 'login_invalid_response', 'login_too_large', 'login_timeout', 'login_conflict', 'login_not_found', 'login_wrong_password', 'login_reload_required']);
});
