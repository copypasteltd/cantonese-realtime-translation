/** CODE BUILD ONLY: in-memory streamed fetch, fake DOM and VM; no servers, devices or real network. */
import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFile } from 'node:fs/promises';
import { validateCaptureGate, createCaptureGateClient, mountCaptureGatePanel, CaptureGateError, CAPTURE_GATE_ERRORS } from '../../apps/web/src/capture-gate.mjs';
import { mountManagementPanel } from '../../apps/web/src/management-panel.mjs';
import { ManagementClient } from '../../apps/web/src/management-client.mjs';
import { createApiClient, ApiError } from '../../apps/web/src/api.mjs';
import { mountTranscriptManager } from '../../apps/web/src/transcript-manager.mjs';
import { mountAccountSecurity } from '../../apps/web/src/account-security.mjs';
import * as core from '../../apps/web/src/core.mjs';
import { SessionEventFeed, partialSegments, translationDrafts } from '../../packages/session-state/src/event-feed.mjs';
import { CreationOperation } from '../../packages/protocol/src/creation-key.mjs';

const documentGate = (paused = false, version = 0, sessionId = 's1') => ({ session_id: sessionId, paused, version, scope: 'new_tracks_only', requires_explicit_start: true, applies_after_all_tracks_ended: true });
const context = () => ({ viewer: false, user: { id: 'controller' }, tenant: { id: 'tenant-a' }, workspaceRole: 'member', selection: 1,
  lifecycleGeneration: 1, captureBusy: false, actionBusy: false, phase: 'idle', session: { id: 's1', state: 'idle', completed: false,
    version: 981, tracks: [], segments: [], permissions: { read: true, control: true, capture: false, owner: false } } });
const defer = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; };
const flush = async () => { for (let i = 0; i < 8; i++) await new Promise(setImmediate); };
const fixedError = code => error => error instanceof CaptureGateError && error.code === code;
function streamResponse(value, { status = 200, mime = 'application/json; charset=utf-8', encoding = 'identity', length, chunks, raw } = {}) {
  const bytes = new TextEncoder().encode(raw ?? JSON.stringify(value));
  const parts = chunks ?? [bytes]; let offset = 0;
  const observed = { reads: 0, cancels: 0, unlocked: 0, json: 0 };
  const reader = { async read() { observed.reads++; return offset < parts.length ? { value: parts[offset++], done: false } : { done: true }; },
    async cancel() { observed.cancels++; }, releaseLock() { observed.unlocked++; } };
  return { status, ok: status === 200, observed, headers: { get(name) { return ({ 'content-type': mime, 'content-encoding': encoding, 'content-length': length ?? null })[name.toLowerCase()] ?? null; } },
    body: { getReader: () => reader, async cancel() { observed.cancels++; } }, async json() { observed.json++; throw new Error('unbounded JSON is forbidden'); } };
}
function clientHarness(respond = () => streamResponse(documentGate())) {
  let current = context(), credential = { userId: 'controller', generation: 1, backend: 'https://fixture.invalid', csrf: 'fixture-csrf' }, clock = 1000000;
  const calls = [], unauthorized = [], resources = [], scheduled = new Map(); let serial = 0;
  const client = createCaptureGateClient({ getContext: () => current, getAccount: () => credential, now: () => clock,
    fetchImpl(path, options) { calls.push({ path, options }); return respond(path, options); },
    onUnauthorized: (...args) => unauthorized.push(args), onResourceInvalidated: (...args) => resources.push(args),
    timers: { setTimeout(fn, ms) { const key = ++serial; scheduled.set(key, { fn, ms }); return key; }, clearTimeout(key) { scheduled.delete(key); } } });
  return { client, calls, unauthorized, resources, scheduled, get current() { return current; }, set current(value) { current = value; },
    get credential() { return credential; }, set credential(value) { credential = value; }, setClock(value) { clock = value; } };
}
const saveInput = (loaded, paused = true) => ({ loadToken: loaded.loadToken, expectedVersion: loaded.document.version, paused, confirmed: true });

class Node {
  constructor(document, tag) { this.ownerDocument = document; this.tagName = tag.toUpperCase(); this.children = []; this.parentNode = null;
    this.attributes = new Map(); this.events = new Map(); this.dataset = {}; this.className = ''; this._text = ''; this._value = ''; this.hidden = false; this.disabled = false; this.checked = false;
    this.classList = { add: (...names) => names.forEach(name => this.classList.toggle(name, true)), contains: name => this.className.split(' ').includes(name),
      toggle: (name, force) => { const names = new Set(this.className.split(' ').filter(Boolean)), yes = force ?? !names.has(name); if (yes) names.add(name); else names.delete(name); this.className = [...names].join(' '); return yes; } }; }
  get textContent() { return this._text + this.children.map(node => node.textContent).join(''); }
  set textContent(value) { this.replaceChildren(); this._text = String(value); }
  get value() { return this._value; } set value(value) { this._value = String(value); }
  append(...nodes) { for (const node of nodes) { if (node.tagName === '#FRAGMENT') { this.append(...[...node.children]); continue; } node.remove(); node.parentNode = this; this.children.push(node); if (this.tagName === 'SELECT' && this.children.length === 1) this._value = node.value; } }
  remove() { if (this.parentNode) { this.parentNode.children = this.parentNode.children.filter(node => node !== this); this.parentNode = null; } }
  replaceChildren(...nodes) { for (const node of this.children) node.parentNode = null; this.children = []; this._text = ''; this.append(...nodes); }
  insertBefore(node, before) { if (!before) return this.append(node); const index = this.children.indexOf(before); assert.ok(index >= 0); node.remove(); node.parentNode = this; this.children.splice(index, 0, node); }
  setAttribute(name, value) { assert.doesNotMatch(name, /^on|^style$/i); this.attributes.set(name, String(value)); }
  getAttribute(name) { return this.attributes.get(name) ?? null; } removeAttribute(name) { this.attributes.delete(name); }
  querySelectorAll(selector) { return this.children.flatMap(node => [node, ...node.querySelectorAll('*')]).filter(node => selector === '*' || (selector.startsWith('.') ? node.classList.contains(selector.slice(1)) : node.tagName === selector.toUpperCase())); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
  addEventListener(type, fn) { const list = this.events.get(type) ?? new Set(); list.add(fn); this.events.set(type, list); }
  removeEventListener(type, fn) { this.events.get(type)?.delete(fn); }
  dispatch(type = 'click', extra = {}) { if (this.disabled) return; for (const fn of [...this.events.get(type) ?? []]) fn({ target: this, preventDefault() {}, ...extra }); }
  focus() { this.ownerDocument.activeElement = this; } select() {}
  click() { this.dispatch(); }
  set innerHTML(_) { throw new Error('HTML injection forbidden'); } set outerHTML(_) { throw new Error('HTML injection forbidden'); }
}
class Document {
  constructor() { this.body = new Node(this, 'body'); }
  createElement(tag) { return new Node(this, tag); } createDocumentFragment() { return new Node(this, '#fragment'); }
  getElementById(id) { return [this.body, ...this.body.querySelectorAll('*')].find(node => node.id === id) ?? null; }
}
function panelHarness(respond, onConfirmed) {
  const h = clientHarness(respond), document = new Document(), root = document.createElement('section'); document.body.append(root);
  const panel = mountCaptureGatePanel({ root, client: h.client, onConfirmed }); panel.update(h.current);
  return { ...h, h, document, root, panel, action(name) { return root.querySelectorAll('button').find(node => node.dataset.action === 'capture-gate-' + name); },
    get confirm() { return document.getElementById('capture-gate-confirm'); }, get status() { return document.getElementById('capture-gate-status'); },
    async click(name) { this.action(name).dispatch(); await flush(); }, chooseAndConfirm(paused = true) { this.action(paused ? 'pause' : 'resume').dispatch(); this.confirm.checked = true; this.confirm.dispatch('change'); } };
}

test('01 exact six-field validator rejects coercions, missing/extra keys, scope, ID and unsafe version with finite errors', () => {
  assert.deepEqual(validateCaptureGate(documentGate(), 's1'), documentGate());
  assert.ok(Object.isFrozen(validateCaptureGate(documentGate(true, Number.MAX_SAFE_INTEGER), 's1')));
  for (const patch of [{ paused: null }, { paused: 0 }, { paused: 'false' }, { version: true }, { version: '0' }, { version: -1 },
    { version: Number.MAX_SAFE_INTEGER + 1 }, { version: 1.1 }, { session_id: 's2' }, { scope: 'all_tracks' }, { requires_explicit_start: 1 },
    { applies_after_all_tracks_ended: false }, { private_audit: 'must-not-leak' }]) assert.throws(() => validateCaptureGate({ ...documentGate(), ...patch }, 's1'), fixedError('invalid_response'));
  const missing = documentGate(); delete missing.paused; assert.throws(() => validateCaptureGate(missing, 's1'), fixedError('invalid_response'));
  for (const bad of ['', 'x'.repeat(129), 's1\n', 'a/b', '音轨']) assert.throws(() => validateCaptureGate(documentGate(false, 0, bad), bad), fixedError('invalid_request'));
  assert.equal(new CaptureGateError('arbitrary-secret').code, 'gate_failed'); assert.equal(CAPTURE_GATE_ERRORS.length, 14);
});

test('02 controller actual redacted snapshot loads without owner/tenant_id; no provider-readiness dependency; exact three-field CAS independent of session version', async () => {
  const h = clientHarness((_path, options) => streamResponse(options.method === 'POST' ? documentGate(true, 1) : documentGate()));
  const loaded = await h.client.load(); h.current.session.version = 7000;
  const receipt = await h.client.save(saveInput(loaded));
  assert.equal(receipt.requiresReload, true); assert.equal(receipt.document.version, 1); assert.equal(h.client.hasLoaded(), false);
  assert.deepEqual(h.calls.map(call => call.path), ['/v1/sessions/s1/capture-gate', '/v1/sessions/s1/capture-gate']);
  const { options } = h.calls[1]; assert.deepEqual(JSON.parse(options.body), { expected_version: 0, paused: true, confirmed: true });
  assert.equal(options.credentials, 'same-origin'); assert.equal(options.redirect, 'error'); assert.equal(options.cache, 'no-store');
  assert.equal(options.headers['X-CSRF-Token'], 'fixture-csrf'); assert.equal(options.headers['Idempotency-Key'], undefined); assert.ok(new TextEncoder().encode(options.body).byteLength <= 4096);
  assert.throws(() => h.client.save(saveInput(loaded)), fixedError('reload_required'));
  for (const tenant_id of [null, 'tenant-b']) { h.current.session.tenant_id = tenant_id; await assert.rejects(h.client.load(), fixedError('permission_required')); }
  h.client.destroy();
});

test('03 streaming enforces actual 128KiB, MIME UTF8, identity encoding, declared length and fatal decoder; never response.json()', async () => {
  const badResponses = [streamResponse(documentGate(), { mime: 'text/html' }), streamResponse(documentGate(), { mime: 'application/json; charset=iso-8859-1' }),
    streamResponse(documentGate(), { encoding: 'gzip' }), streamResponse(documentGate(), { length: '00' }), streamResponse(documentGate(), { length: '1' }),
    streamResponse(documentGate(), { chunks: [Uint8Array.of(0xff)] }), streamResponse(documentGate(), { raw: '{invalid' }),
    streamResponse(documentGate(), { chunks: [new Uint8Array(65536).fill(32), new Uint8Array(65537).fill(32)] }), streamResponse(documentGate(), { length: '131073' })];
  for (const response of badResponses) {
    const h = clientHarness(() => response); await assert.rejects(h.client.load(), error => ['invalid_response', 'too_large'].includes(error.code));
    assert.equal(response.observed.json, 0); assert.ok(response.observed.cancels > 0); assert.equal(h.client.hasLoaded(), false); h.client.destroy();
  }
  const bytes = new TextEncoder().encode(JSON.stringify(documentGate())); const good = streamResponse(null, { length: String(bytes.byteLength), chunks: [bytes.slice(0, 27), bytes.slice(27)] });
  const h = clientHarness(() => good); await h.client.load(); assert.equal(good.observed.reads, 3); assert.equal(good.observed.unlocked, 1); h.client.destroy();
});

test('04 loaded token, confirmation, changed action, exact input and overflow fences reject before HTTP', async () => {
  const h = clientHarness(); assert.throws(() => h.client.save({}), fixedError('reload_required')); const loaded = await h.client.load();
  for (const patch of [{ loadToken: {} }, { expectedVersion: h.current.session.version }, { expectedVersion: true }, { paused: 'true' }, { paused: false }, { confirmed: false }, { extra: 1 }]) {
    assert.throws(() => h.client.save({ ...saveInput(loaded), ...patch }), fixedError('invalid_request'));
  }
  assert.equal(h.calls.length, 1); h.client.destroy();
  const max = clientHarness(() => streamResponse(documentGate(false, Number.MAX_SAFE_INTEGER))); const full = await max.client.load();
  assert.throws(() => max.client.save(saveInput(full)), fixedError('invalid_request')); assert.equal(max.calls.length, 1); max.client.destroy();
});

test('05 current credential401 is authoritative before Cancel/resource switch/body; an old account/backend cannot clear new state', async () => {
  const wait = defer(), response = streamResponse(null, { status: 401, mime: 'text/plain', raw: 'private-credential-error' }); const h = clientHarness(() => wait.promise);
  const pending = h.client.load(); h.client.cancel(); h.current = { ...context(), selection: 2, tenant: { id: 'tenant-b' }, session: { ...context().session, id: 's2' } };
  wait.resolve(response); await assert.rejects(pending, fixedError('login_required')); assert.equal(h.unauthorized.length, 1); assert.equal(response.observed.reads, 0); h.client.destroy();
  for (const change of ['generation', 'backend']) {
    const old = defer(); let count = 0; const race = clientHarness(() => ++count === 1 ? old.promise : streamResponse(documentGate()));
    const stale = race.client.load(); race.client.cancel(); race.credential = { ...race.credential, [change]: change === 'generation' ? 2 : 'https://other.invalid' };
    const fresh = await race.client.load(); old.resolve(streamResponse(null, { status: 401 })); await assert.rejects(stale, fixedError('scope_changed'));
    assert.equal(race.unauthorized.length, 0); assert.equal(race.client.hasLoaded(), true); assert.equal(race.client.cancel({}), false); assert.equal(race.client.hasLoaded(), true); assert.ok(fresh.loadToken); race.client.destroy();
  }
});

test('06 full-resource403404410 clear after Cancel but old session and old lifecycle cannot clear a new loaded baseline', async () => {
  for (const status of [403, 404, 410]) {
    const wait = defer(); const response = streamResponse(null, { status, raw: 'PRIVATE: not rendered' }); const h = clientHarness(() => wait.promise);
    const pending = h.client.load(); h.client.cancel(); wait.resolve(response);
    await assert.rejects(pending, fixedError(status === 410 ? 'expired' : 'forbidden')); assert.equal(h.resources.length, 1); assert.equal(response.observed.reads, 0); h.client.destroy();
    const old = defer(); let count = 0; const race = clientHarness(() => ++count === 1 ? old.promise : streamResponse(documentGate(false, 8, 's2')));
    const stale = race.client.load(); race.client.cancel(); race.current = { ...context(), selection: 2, lifecycleGeneration: 2, session: { ...context().session, id: 's2' } };
    await race.client.load(); old.resolve(streamResponse(null, { status })); await assert.rejects(stale, fixedError('scope_changed'));
    assert.equal(race.resources.length, 0); assert.equal(race.client.hasLoaded(), true); race.client.destroy();
  }
});

test('07 conflict, network uncertainty and invalid receipts consume baseline with no retry or hidden GET', async () => {
  const failures = [() => streamResponse(null, { status: 409, raw: 'server-private-message' }), () => { throw new Error('network secret'); },
    () => streamResponse(documentGate(true, 7)), () => streamResponse(documentGate(false, 1))];
  for (const failure of failures) {
    const h = clientHarness((_path, options) => options.method === 'POST' ? failure() : streamResponse(documentGate())); const loaded = await h.client.load();
    await assert.rejects(h.client.save(saveInput(loaded)), error => ['conflict', 'gate_failed', 'invalid_response'].includes(error.code) && !/secret|private/.test(error.message));
    assert.equal(h.client.hasLoaded(), false); assert.throws(() => h.client.save(saveInput(loaded)), fixedError('reload_required')); assert.equal(h.calls.length, 2); h.client.destroy();
  }
});

test('08 15-second timeout and load lifetime expiry consume authorization; cancellation never restores a baseline', async () => {
  const wait = defer(); const h = clientHarness((_path, options) => options.method === 'POST' ? wait.promise : streamResponse(documentGate())); const loaded = await h.client.load();
  const pending = h.client.save(saveInput(loaded)); const timer = [...h.scheduled.values()][0]; assert.equal(timer.ms, 15000); timer.fn();
  wait.resolve(streamResponse(documentGate(true, 1))); await assert.rejects(pending, fixedError('timeout')); assert.equal(h.client.hasLoaded(), false); assert.equal(h.scheduled.size, 0); assert.equal(h.calls.length, 2); h.client.destroy();
  const expiry = clientHarness(); const baseline = await expiry.client.load(); expiry.setClock(1300000); assert.throws(() => expiry.client.save(saveInput(baseline)), fixedError('reload_required'));
  const newer = await expiry.client.load(); assert.equal(expiry.client.cancel(baseline.loadToken), false); assert.equal(expiry.client.hasLoaded(), true); assert.equal(expiry.client.cancel(newer.loadToken), true); assert.equal(expiry.client.hasLoaded(), false); expiry.client.destroy();
});

test('09 stop-first, completed, read/control, busy/expiry and ordinary metadata preservation are independent of ownership/model readiness', async () => {
  const h = clientHarness(); const loaded = await h.client.load(); h.current.session.version++;
  h.current.session.permissions.capture = true; h.current.session.title = 'ordinary metadata'; h.client.sync(); assert.equal(h.client.hasLoaded(), true);
  for (const patch of [{ captureBusy: true }, { actionBusy: true }, { managementBusy: true }, { directoryBusy: true }, { contentBusy: true }, { exportBusy: true }, { loginBusy: true }, { phase: 'draining' }]) {
    const prior = h.current; h.current = { ...prior, ...patch }; assert.throws(() => h.client.save(saveInput(loaded)), fixedError('busy')); h.current = prior;
  }
  for (const tracks of [undefined, [{ state: 'created' }], [{ state: 'active' }], [{ state: 'draining' }]]) { h.current.session.tracks = tracks; await assert.rejects(h.client.load(), fixedError('busy')); }
  h.current.session.tracks = []; h.current.session.completed = true; const completed = await h.client.load(); assert.throws(() => h.client.save(saveInput(completed)), fixedError('invalid_request'));
  h.current.session.completed = false; h.current.session.permissions.control = false; h.client.sync(); assert.equal(h.client.hasLoaded(), false); await assert.rejects(h.client.load(), fixedError('permission_required'));
  h.current.session.permissions.control = true; h.current.session.expires_at = 999; await assert.rejects(h.client.load(), fixedError('expired')); h.client.destroy();
});

test('10 real fake-DOM sibling mounts controller outside owner cards, optional root no-op and metadata never fetches or rebases confirmation', async () => {
  const h = clientHarness(), document = new Document(); const root = document.createElement('section'); root.id = 'management-panel'; document.body.append(root);
  const workspace = document.createElement('div'); workspace.id = 'owner-workspace'; document.body.append(workspace);
  const management = new ManagementClient(async () => { throw new Error('No management HTTP expected'); }); management.setContext(h.current);
  const panel = mountManagementPanel({ root, client: management, gateOptions: { client: h.client } }); panel.update(h.current);
  const gateRoot = document.getElementById('capture-gate-panel'); assert.ok(gateRoot); assert.equal(gateRoot.parentNode, root.parentNode); assert.equal(gateRoot.hidden, false);
  assert.equal(gateRoot.textContent.includes('先停止'), true); assert.equal(h.calls.length, 0);
  gateRoot.querySelectorAll('button').find(node => node.dataset.action === 'capture-gate-load').dispatch(); await flush();
  gateRoot.querySelectorAll('button').find(node => node.dataset.action === 'capture-gate-pause').dispatch(); const check = document.getElementById('capture-gate-confirm'); check.checked = true; check.dispatch('change');
  h.current.session.version = 9999; h.current.session.capture_paused = true; h.current.session.permissions.capture = false; panel.update(h.current);
  assert.equal(document.getElementById('capture-gate-confirm'), check); assert.equal(check.checked, true); assert.match(document.getElementById('capture-gate-policy').textContent, /版本 0/); assert.equal(h.calls.length, 1);
  h.current.session.permissions.read = false; panel.update(h.current); assert.equal(gateRoot.hidden, true); assert.equal(check.checked, false); panel.destroy(); management.destroy();
  assert.doesNotThrow(() => { const optional = mountCaptureGatePanel({}); optional.update({}); optional.reset(); optional.destroy(); });
});

test('11 explicit Pause/Resume selection and separate confirmation; conflict freezes selected baseline until Load; Cancel is nonauthority', async () => {
  let posts = 0; const h = panelHarness((_path, options) => options.method === 'POST' ? (++posts === 1 ? streamResponse(null, { status: 409 }) : streamResponse(documentGate(true, 1))) : streamResponse(documentGate()));
  await h.click('load'); assert.equal(h.action('save').disabled, true); h.action('pause').dispatch(); assert.equal(h.confirm.checked, false); assert.equal(h.action('save').disabled, true);
  h.confirm.checked = true; h.confirm.dispatch('change'); assert.equal(h.action('save').disabled, false); await h.click('save');
  assert.equal(h.action('save').disabled, true); assert.equal(h.action('pause').disabled, true); assert.equal(h.confirm.checked, false); assert.match(h.status.textContent, /显式加载/); assert.match(h.root.textContent, /版本 0/);
  await h.click('save'); assert.equal(posts, 1); await h.click('load'); assert.equal(h.confirm.checked, false); h.chooseAndConfirm(); await h.click('cancel');
  assert.equal(h.client.hasLoaded(), false); assert.equal(h.action('save').disabled, true); assert.equal(posts, 1); h.panel.destroy();
});

test('12 successful receipt retains readonly policy/reload requirement even when post-save fresh metadata fails; resume never self-grants capture', async () => {
  let callbacks = 0; const h = panelHarness((_path, options) => streamResponse(options.method === 'POST' ? documentGate(false, 5) : documentGate(true, 4)), async () => { callbacks++; throw new Error('private refresh error'); });
  await h.click('load'); assert.equal(h.action('pause').disabled, true); h.chooseAndConfirm(false); await h.click('save');
  assert.equal(callbacks, 1); assert.equal(h.h.current.session.permissions.capture, false); assert.equal(h.action('save').disabled, true); assert.equal(h.action('resume').disabled, true);
  assert.match(h.root.textContent, /版本 5.*开放/); assert.match(h.status.textContent, /修改已确认.*尚未刷新/); assert.doesNotMatch(h.root.textContent, /private refresh/);
  assert.equal(h.calls.length, 2); h.panel.destroy();
});

test('13 core recordingGate rejects true and present invalid flag before provider/source access while omitted legacy flag remains allowed', () => {
  const base = { user: { id: 'u' }, session: { id: 's1', state: 'idle', permissions: { capture: true } }, capabilities: { ready: true }, secure: true, supported: true };
  assert.equal(core.recordingGate(base).allowed, true); assert.equal(core.recordingGate({ ...base, session: { ...base.session, capture_paused: false } }).allowed, true);
  for (const value of [true, undefined, null, 'false', 0, 1, {}]) {
    let queried = false; const next = { ...base, session: { ...base.session, capture_paused: value }, get capabilities() { queried = true; throw new Error('provider must not be read'); } };
    // Function destructuring reads capability values, but must never inspect readiness/source functions.
    delete next.capabilities; next.capabilities = { get ready() { queried = true; throw new Error('provider must not be queried'); } };
    assert.equal(core.recordingGate(next).allowed, false); assert.equal(queried, false);
  }
});

async function appHarness(respondGate) {
  const source = await readFile(new URL('../../apps/web/src/app.mjs', import.meta.url), 'utf8');
  const html = await readFile(new URL('../../apps/web/src/index.html', import.meta.url), 'utf8'); const document = new Document();
  for (const match of html.matchAll(/<([a-z0-9-]+)[^>]*\bid="([^"]+)"[^>]*>/gi)) { const node = document.createElement(match[1]); node.id = match[2]; document.body.append(node); }
  const calls = [], events = new Map(), timers = new Map(); let serial = 0, micCalls = 0;
  const ordinary = () => ({ ...context().session, capture_paused: false, title: 'fixture', segments: [], capabilities: { ready: true }, permissions: { read: true, control: true, capture: true, owner: false } });
  const fetchImpl = async (path, options) => {
    calls.push({ path, options }); if (path.endsWith('/capture-gate')) return respondGate(path, options);
    let value;
    if (path === '/v1/auth/me') value = { user: { id: 'controller' }, tenant: { id: 'tenant-a' }, csrf: 'fixture-csrf' };
    else if (path === '/v1/workspaces') value = { active_tenant_id: 'tenant-a', workspaces: [{ id: 'tenant-a', role: 'member' }] };
    else if (path === '/v1/sessions') value = { sessions: [ordinary()] };
    else if (path === '/v1/capabilities') value = { ready: true };
    else if (path === '/v1/sessions/s1') value = ordinary();
    else throw new Error('Unexpected mocked route ' + path);
    return { status: 200, ok: true, json: async () => value };
  };
  const sandbox = vm.createContext({ ...core, createApiClient: options => createApiClient({ ...options, fetchImpl }), ApiError, ManagementClient, mountManagementPanel,
    mountTranscriptManager, mountAccountSecurity, SessionEventFeed, partialSegments, translationDrafts, CreationOperation,
    prepareMicrophoneStream() { throw new Error('No audio allowed'); }, document, location: { pathname: '/', origin: 'https://fixture.invalid', hash: '' }, history: { replaceState() {} },
    window: { isSecureContext: true, addEventListener: (type, fn) => events.set(type, fn), confirm: () => true }, navigator: { mediaDevices: { getUserMedia() { micCalls++; throw new Error('No microphone allowed'); } } },
    crypto: { randomUUID: () => 'fixture-uuid' }, URL, URLSearchParams, Blob, AbortController, TextEncoder,
    setTimeout(fn, ms) { const key = ++serial; timers.set(key, { fn, ms }); return key; }, clearTimeout(key) { timers.delete(key); }, queueMicrotask });
  // Gate uses its own injected/mock fetch through actual factory, without changing production transport.
  const mounted = sandbox.mountManagementPanel;
  sandbox.mountManagementPanel = options => mounted({ ...options, gateOptions: { ...options.gateOptions, clientOptions: { ...options.gateOptions.clientOptions, fetchImpl } } });
  vm.runInContext(source.replace(/^import .*;\r?\n/gm, '') + '\nglobalThis.fixture={state,startMicrophone,stopMicrophone,management,pollSnapshot,updateControls};', sandbox, { timeout: 1000 });
  await flush(); return { document, calls, app: sandbox.fixture, micCalls: () => micCalls, events, timers,
    gate(name) { return document.body.querySelectorAll('button').find(node => node.dataset.action === 'capture-gate-' + name); },
    cleanup() { events.get('pagehide')?.(); timers.clear(); } };
}

test('14 application VM locks siblings for gate/network and vice versa, clears on Stop/pagehide before awaits, never auto starts or calls provider', async () => {
  const wait = defer(); let count = 0; const h = await appHarness((_path, options) => ++count === 1 ? wait.promise : streamResponse(documentGate(options.method === 'POST', options.method === 'POST' ? 1 : 0)));
  try {
    assert.equal(h.calls.filter(call => call.path.endsWith('/capture-gate')).length, 0); assert.ok(h.gate('load')); h.gate('load').dispatch(); await flush();
    assert.equal(h.document.getElementById('start-mic').disabled, true); assert.equal(h.document.getElementById('refresh-sessions').disabled, true); assert.equal(h.document.getElementById('logout').disabled, false);
    assert.equal(h.app.management.beginAccountSecurity(), null); assert.equal(h.app.management.beginWorkspaceSwitch(), null);
    wait.resolve(streamResponse(documentGate())); await flush(); assert.equal(h.gate('load').disabled, false);
    h.gate('pause').dispatch(); const check = h.document.getElementById('capture-gate-confirm'); check.checked = true; check.dispatch('change');
    const stopped = defer(); h.app.state.controller = { run: null, stop() { assert.equal(check.checked, false); return stopped.promise; }, releaseImmediately() {} };
    const pendingStop = h.app.stopMicrophone(); assert.equal(check.checked, false); stopped.resolve(); await pendingStop; await flush();
    assert.equal(h.gate('save').disabled, true); h.app.state.controller = null;
    h.app.state.session.capture_paused = true; h.app.updateControls(); const before = h.calls.length; await h.app.startMicrophone(); assert.equal(h.calls.length, before); assert.equal(h.micCalls(), 0);
    const managementWait = defer(); const managementPending = h.app.management.run('fixture-operation', () => true, async () => managementWait.promise);
    assert.equal(h.gate('load').disabled, true); managementWait.resolve(); await managementPending;
    h.events.get('pagehide')(); assert.equal(h.document.getElementById('capture-gate-panel'), null); assert.equal(h.micCalls(), 0);
  } finally { h.cleanup(); }
});
