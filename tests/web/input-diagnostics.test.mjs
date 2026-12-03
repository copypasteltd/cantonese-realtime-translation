/** Numeric fixtures + isolated application VM only. No browser, services, devices, or real audio. */
import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFile } from 'node:fs/promises';
import * as core from '../../apps/web/src/core.mjs';

const appSource = await readFile(new URL('../../apps/web/src/app.mjs', import.meta.url), 'utf8');
const html = await readFile(new URL('../../apps/web/src/index.html', import.meta.url), 'utf8');
const idle = '未采集；仅在明确授权并开始后观察处理后PCM，不回听、不保存原音。';
const limitations = ['post_conversion_only', 'not_speech_detection', 'not_permission_diagnosis'];
const report = (extra = {}) => ({ schema_version: 1, source: 'mic', state: 'signal_present', active: true,
  input_sample_rate: 48000, processed_sample_rate: 16000, elapsed_ms: 1250, window_audio_ms: 1000,
  observed_frames: 50, observed_samples: 16000, rms: 0.1, peak: 0.25, zero_ratio: 0.02, clip_ratio: 0,
  limitations: [...limitations], ...extra });
const inactive = () => report({ state: 'inactive', active: false, source: null, input_sample_rate: null,
  elapsed_ms: 0, window_audio_ms: 0, observed_frames: 0, observed_samples: 0, rms: 0, peak: 0, zero_ratio: 0, clip_ratio: 0 });
const defer = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; };
const flush = async () => { for (let index = 0; index < 8; index++) await Promise.resolve(); };
const stream = (extra = {}) => ({ async connect() {}, sendSamples() {}, async end() {}, close() {}, ...extra });

// Deliberately small tree, but IDs are nested so owner removal also removes diagnostics.
class Element {
  constructor(tag = 'div') {
    this.tagName = tag.toUpperCase(); this.id = ''; this.children = []; this.parentNode = null;
    this.textContent = ''; this.value = ''; this.hidden = false; this.disabled = false; this.dataset = {}; this.events = new Map();
    const classes = new Set(); this.classList = { add: (...values) => values.forEach(value => classes.add(value)),
      toggle: (value, enabled) => { const on = enabled ?? !classes.has(value); if (on) classes.add(value); else classes.delete(value); }, contains: value => classes.has(value) };
  }
  append(...children) { for (const child of children) { if (child.tagName === '#FRAGMENT') { this.append(...child.children); continue; } child.remove(); child.parentNode = this; this.children.push(child); } }
  remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(child => child !== this); this.parentNode = null; }
  replaceChildren(...children) { for (const child of this.children) child.parentNode = null; this.children = []; this.textContent = ''; this.append(...children); }
  querySelectorAll(selector) { return this.children.flatMap(child => [child, ...child.querySelectorAll('*')]).filter(child => selector === '*' || child.tagName === selector.toUpperCase()); }
  addEventListener(type, callback) { this.events.set(type, [...(this.events.get(type) ?? []), callback]); }
  dispatch(type = 'click') { for (const callback of this.events.get(type) ?? []) callback({ target: this, preventDefault() {} }); }
  setAttribute() {}
  focus() {}
  set innerHTML(_) { throw new Error('HTML injection forbidden'); }
  set outerHTML(_) { throw new Error('HTML injection forbidden'); }
}
function documentFixture() {
  const body = new Element('body'), stack = [body];
  for (const match of html.slice(html.indexOf('<body>') + 6).matchAll(/<(\/?)(([a-z0-9-]+))([^>]*)>/gi)) {
    const closing = match[1], tag = match[3].toLowerCase();
    if (closing) { const index = stack.findLastIndex(node => node.tagName === tag.toUpperCase()); if (index > 0) stack.length = index; continue; }
    const node = new Element(tag), attributes = match[4]; node.id = /\bid="([^"]+)"/.exec(attributes)?.[1] ?? '';
    node.hidden = /\bhidden\b/.test(attributes); node.disabled = /\bdisabled\b/.test(attributes);
    stack.at(-1).append(node); if (!['input', 'br', 'hr', 'img', 'link', 'meta'].includes(tag)) stack.push(node);
  }
  const document = { body, getElementById: id => [body, ...body.querySelectorAll('*')].find(node => node.id === id) ?? null,
    createElement: tag => new Element(tag), createDocumentFragment: () => new Element('#fragment') };
  document.getElementById('input-diagnostics').textContent = idle;
  return document;
}
function appFixture({ viewer = false, capture, prepared = stream(), request } = {}) {
  const document = documentFixture(), calls = [], captures = [], timers = new Map(), events = new Map(); let serial = 0;
  class ApiError extends Error {}
  class ManagementClient { reset() {} setContext() {} destroy() {} isOwner(context) { return context.user?.id === context.session?.owner_id; } }
  class CreationOperation { reset() {} begin() { return { key: 'fixture-key' }; } }
  class SessionEventFeed {
    constructor(options) { this.options = options; }
    reset(options = {}) { Object.assign(this, options); }
    destroy() {}
    async refreshSnapshot() {} // No live fetching; teardown tests need only the boundary.
  }
  const api = async (path, options = {}) => { calls.push({ path, options }); return request?.(path, options) ?? {}; };
  const context = vm.createContext({ ...core, document, ApiError, createApiClient: () => api, ManagementClient, CreationOperation, SessionEventFeed,
    partialSegments: () => [], mountManagementPanel: () => ({}), mountTranscriptManager: () => ({}), mountAccountSecurity: () => ({}),
    prepareMicrophoneStream: async () => prepared,
    modules: [{ captureMicrophone: options => { captures.push(options); return capture?.(options) ?? Promise.resolve({ stop() {} }); } }, {}],
    location: { pathname: viewer ? '/view' : '/', origin: 'https://fixture.invalid', hash: '' }, history: { replaceState() {} },
    window: { isSecureContext: true, addEventListener: (type, callback) => events.set(type, callback), confirm: () => true },
    navigator: { mediaDevices: { getUserMedia() { throw new Error('No real microphone permitted'); } } },
    crypto: { randomUUID: () => 'fixture-instance' }, URL, URLSearchParams,
    setTimeout: (fn, ms) => { timers.set(++serial, { fn, ms }); return serial; }, clearTimeout: id => timers.delete(id), queueMicrotask });
  let source = appSource.replace(/^import .*;\r?\n/gm, '');
  const boot = 'void (state.viewer ? bootViewer() : bootOwner()).catch(report);'; assert.ok(source.includes(boot)); source = source.replace(boot, '');
  vm.runInContext(source + '\nsharedPromise = Promise.resolve(modules); globalThis.fixture = { state, inputDiagnosticsLabel, renderInputDiagnostics, receiveInputDiagnostics, clearInputDiagnostics, clearSelectedContent, expireIdentity, acceptIdentity, selectSession, ensureController, stopMicrophone, bindOwner, bootViewer, applySnapshot };', context);
  const app = context.fixture;
  if (!viewer) Object.assign(app.state, { user: { id: 'fixture-owner' }, tenant: { id: 'fixture-tenant' }, sessionId: 'fixture-session', session: { id: 'fixture-session', owner_id: 'fixture-owner', state: 'idle' }, capabilities: { ready: true } });
  return { app, captures, calls, timers, events, document, byId: id => document.getElementById(id),
    cleanup() { app.state.controller?.releaseImmediately(); timers.clear(); } };
}

// Controller lifecycle: fake sources stand for already-authorized native capture.
test('controller forwards diagnostics from authorized requesting/preflight through recording only', async () => {
  const permission = defer(), preparing = defer(), entered = defer(), reports = []; let options;
  const controller = new core.CaptureController({ captureMicrophone: value => { options = value; options.onDiagnostics(report({ state: 'warming_up' })); return permission.promise; },
    prepareStream: () => { entered.resolve(); return preparing.promise; }, onDiagnostics: value => reports.push(value) });
  const starting = controller.start(); assert.equal(typeof options.onDiagnostics, 'function'); assert.equal(reports.length, 1);
  permission.resolve({ stop() {} }); await entered.promise; assert.equal(controller.phase, 'connecting');
  options.onDiagnostics(report({ state: 'no_frames' })); preparing.resolve(stream()); assert.equal(await starting, true);
  options.onDiagnostics(report()); assert.deepEqual(reports.map(value => value.state), ['warming_up', 'no_frames', 'signal_present']);
  controller.setPhase('error', controller.run); options.onDiagnostics(report()); assert.equal(reports.length, 3); await controller.stop();
});

test('controller onDiagnostics defaults to a no-op and does not affect capture readiness', async () => {
  let options;
  const controller = new core.CaptureController({ captureMicrophone: async value => { options = value; value.onDiagnostics(report()); return { stop() {} }; }, prepareStream: async () => stream() });
  assert.equal(await controller.start(), true); assert.doesNotThrow(() => options.onDiagnostics(report())); await controller.stop();
});

test('stop suppresses synchronous stop and async drain diagnostics while preserving final PCM flush', async () => {
  const release = defer(), draining = defer(), ended = defer(), reports = [], samples = []; let options;
  const controller = new core.CaptureController({ captureMicrophone: async value => { options = value; return { stop() { options.onDiagnostics(report({ state: 'stalled' })); return release.promise.then(() => { options.onDiagnostics(inactive()); options.onSamples(new Int16Array([9])); }); } }; },
    prepareStream: async () => stream({ sendSamples: data => samples.push(data[0]), end() { ended.resolve(); return draining.promise; } }), onDiagnostics: value => reports.push(value) });
  await controller.start(); options.onDiagnostics(report()); const stopping = controller.stop();
  assert.equal(controller.phase, 'draining'); assert.equal(reports.length, 1); options.onDiagnostics(report()); release.resolve(); await ended.promise;
  options.onDiagnostics(report()); draining.resolve(); await stopping; options.onDiagnostics(report());
  assert.deepEqual(samples, [9]); assert.equal(reports.length, 1); assert.equal(controller.run, null);
});

test('stop during a pending start suppresses late diagnostics and never prepares a stream', async () => {
  const permission = defer(), reports = []; let options, prepared = 0, stopped = 0;
  const controller = new core.CaptureController({ captureMicrophone: value => { options = value; return permission.promise; }, prepareStream: async () => { prepared++; return stream(); }, onDiagnostics: value => reports.push(value) });
  const starting = controller.start(); await controller.stop(); options.onDiagnostics(report());
  permission.resolve({ stop() { stopped++; options.onDiagnostics(report()); } }); assert.equal(await starting, false);
  assert.equal(stopped, 1); assert.equal(prepared, 0); assert.equal(reports.length, 0);
});

test('hard release and superseding start isolate old diagnostic callbacks and late grants', async () => {
  const oldPermission = defer(), options = [], reports = []; let attempts = 0;
  const controller = new core.CaptureController({ captureMicrophone: value => { options.push(value); return ++attempts === 1 ? oldPermission.promise : Promise.resolve({ stop() {} }); }, prepareStream: async () => stream(), onDiagnostics: value => reports.push(value) });
  const oldStart = controller.start(); controller.releaseImmediately(); assert.equal(await controller.start(), true);
  const current = controller.run; options[0].onDiagnostics(report({ state: 'all_zero' })); options[1].onDiagnostics(report());
  oldPermission.resolve({ stop() { options[0].onDiagnostics(report({ state: 'clipping' })); } }); assert.equal(await oldStart, false);
  assert.equal(controller.run, current); assert.equal(reports.length, 1); assert.equal(reports[0].state, 'signal_present'); await controller.stop();
});

test('failed preflight changes to error and clears observers before asynchronous release or drain', async () => {
  const connected = defer(), entered = defer(), released = defer(), phases = [], reports = []; let options;
  const controller = new core.CaptureController({ captureMicrophone: async value => { options = value; return { stop() { options.onDiagnostics(report()); return released.promise; } }; },
    prepareStream: async () => stream({ connect() { entered.resolve(); return connected.promise; } }), onState: value => phases.push(value), onDiagnostics: value => reports.push(value) });
  const starting = controller.start(); await entered.promise; options.onDiagnostics(report()); connected.reject(new Error('fixture failed preflight')); await flush();
  assert.equal(controller.phase, 'error'); assert.equal(phases.at(-1), 'error'); options.onDiagnostics(report()); assert.equal(reports.length, 1);
  released.resolve(); assert.equal(await starting, false); assert.equal(controller.run, null);
});

test('fixed formatter covers every state and labels context rate/window and numeric levels honestly', () => {
  const h = appFixture();
  const states = { warming_up: '正在观察处理后PCM', no_frames: '尚未收到处理后PCM', stalled: '处理后PCM暂未到达；请核对来源/音频上下文，不自动重启',
    clipping: '观察到接近满幅样本（候选阈值）', all_zero: '收到全零数据；不能据此确定权限或设备故障',
    near_silence: '处理后电平接近静音（候选阈值）', low_level: '处理后电平较低（候选阈值）', signal_present: '存在电平，不代表有效语音' };
  for (const [state, expected] of Object.entries(states)) {
    const label = h.app.inputDiagnosticsLabel(report({ state })); assert.ok(label.startsWith(expected));
    assert.match(label, /音频上下文率 48000 Hz → 16000 Hz/); assert.match(label, /窗口 1000 毫秒 \/ 50 帧 \/ 16000 样本/);
    assert.match(label, /RMS 0\.1000 \/ 峰值 0\.2500/); assert.match(label, /全零 2\.0% \/ 近满幅 0\.0%/);
  }
  assert.equal(h.app.inputDiagnosticsLabel(inactive()), idle);
  assert.match(h.app.inputDiagnosticsLabel(report({ input_sample_rate: null })), /音频上下文率 未知 → 16000 Hz/);
  for (const state of ['warming_up', 'no_frames', 'stalled']) assert.ok(h.app.inputDiagnosticsLabel({ ...inactive(), state, active: true, source: 'mic', elapsed_ms: 1500 }));
  h.cleanup();
});

test('formatter rejects malformed states, wrong sources, numeric coercion and non-finite/range errors', () => {
  const h = appFixture(), invalid = [null, [], 'fixture', {}, report({ schema_version: 2 }), report({ state: '__proto__' }), report({ state: '<img onerror=fixture>' }),
    report({ active: false }), report({ source: 'tab' }), report({ input_sample_rate: '48000' }), report({ input_sample_rate: 0 }), report({ processed_sample_rate: 48000 }),
    report({ limitations: ['post_conversion_only'] }), report({ limitations: [...limitations].reverse() }), report({ observed_frames: 0.5 }), report({ observed_samples: 1.5 }),
    report({ state: 'inactive' }), { ...inactive(), rms: 0.5 }, report({ window_audio_ms: 4001 }), report({ observed_frames: 257 }), report({ observed_samples: 64001 }),
    report({ input_sample_rate: 7999 }), report({ input_sample_rate: 384001 }), report({ rms: 0.5, peak: 0.1 }), report({ zero_ratio: 0.8, clip_ratio: 0.3 }),
    report({ observed_samples: 0 }), report({ observed_frames: 0 }), report({ window_audio_ms: 999 }), Object.defineProperty({}, 'state', { get() { throw new Error('untrusted getter'); } })];
  for (const key of ['elapsed_ms', 'window_audio_ms', 'observed_frames', 'observed_samples', 'rms', 'peak', 'zero_ratio', 'clip_ratio']) {
    for (const value of [NaN, Infinity, -1, '1', undefined, Number.MAX_VALUE]) invalid.push(report({ [key]: value }));
  }
  for (const key of ['rms', 'peak', 'zero_ratio', 'clip_ratio']) invalid.push(report({ [key]: 1.1 }));
  for (const value of invalid) assert.equal(h.app.inputDiagnosticsLabel(value), null);
  h.cleanup();
});

test('only derived fixed text is retained; metadata/device labels and serialization hooks are never read', () => {
  const h = appFixture(), value = report(); let metadataReads = 0;
  for (const key of ['label', 'deviceId', 'metadata', 'error', 'toJSON']) Object.defineProperty(value, key, { get() { metadataReads++; throw new Error('private fixture metadata'); } });
  Object.assign(h.app.state, { phase: 'recording', controller: { run: { active: true } } });
  h.app.receiveInputDiagnostics(value); const rendered = h.byId('input-diagnostics').textContent;
  assert.equal(typeof h.app.state.diagnostics, 'string'); assert.equal(h.app.state.diagnostics, rendered); assert.equal(metadataReads, 0);
  value.rms = 0.9; assert.equal(h.byId('input-diagnostics').textContent, rendered);
  assert.doesNotMatch(rendered, /deviceId|metadata|signal_present|schema_version|[{}<>]/);
  h.app.receiveInputDiagnostics(report({ state: 'invalid fixture' })); assert.equal(h.app.state.diagnostics, null); assert.equal(h.byId('input-diagnostics').textContent, idle);
});

test('viewer removes owner diagnostics and rejects reports and snapshot diagnostic metadata without reading', async () => {
  const h = appFixture({ viewer: true }); let reads = 0;
  const value = new Proxy({}, { get() { reads++; throw new Error('viewer must not read diagnostics'); } });
  await h.app.bootViewer(); assert.equal(h.byId('owner-workspace'), null); assert.equal(h.byId('input-diagnostics'), null);
  h.app.receiveInputDiagnostics(value);
  h.app.applySnapshot({ id: '', segments: [], get input_diagnostics() { reads++; return value; } });
  assert.equal(reads, 0); assert.equal(h.app.state.diagnostics, null); assert.equal(h.calls.length, 0); h.cleanup();
});

test('actual application callback accepts authorized preflight reports without extra HTTP or timers', async () => {
  const connected = defer(), h = appFixture({ prepared: stream({ connect: () => connected.promise }), capture: options => {
    options.onDiagnostics(report({ state: 'warming_up' })); options.onSamples(new Int16Array(320)); return Promise.resolve({ stop() {} });
  } });
  await h.app.ensureController(); const starting = h.app.state.controller.start();
  assert.match(h.byId('input-diagnostics').textContent, /正在观察处理后PCM/); // Repeated requesting/preflight state must not erase it.
  await flush(); assert.equal(h.app.state.phase, 'connecting'); h.captures[0].onDiagnostics(report());
  assert.match(h.byId('input-diagnostics').textContent, /存在电平，不代表有效语音/);
  connected.resolve(); assert.equal(await starting, true); assert.equal(h.calls.length, 0); assert.equal(h.timers.size, 0); h.cleanup();
});

test('new requesting, draining, released and error phases clear last diagnostics and reject inactive-phase callbacks', async () => {
  const h = appFixture(); await h.app.ensureController(); await h.app.state.controller.start(); const controller = h.app.state.controller, options = h.captures[0];
  for (const phase of ['requesting', 'draining', 'released', 'error']) {
    controller.setPhase('recording', controller.run); options.onDiagnostics(report()); assert.ok(h.app.state.diagnostics);
    controller.setPhase(phase, controller.run); assert.equal(h.app.state.diagnostics, null); assert.equal(h.byId('input-diagnostics').textContent, idle);
    if (phase !== 'requesting') { options.onDiagnostics(report()); assert.equal(h.app.state.diagnostics, null); }
  }
  h.cleanup();
});

test('content, identity, session selection and pagehide boundaries clear transient diagnostics synchronously', async () => {
  for (const boundary of ['clearSelectedContent', 'expireIdentity', 'selectSession', 'acceptIdentity', 'pagehide']) {
    const h = appFixture(); h.app.state.diagnostics = 'private old numeric fixture'; h.app.renderInputDiagnostics();
    let releases = 0; h.app.state.controller = { run: null, releaseImmediately() { releases++; assert.equal(h.app.state.diagnostics, null, boundary); assert.equal(h.byId('input-diagnostics').textContent, idle, boundary); } };
    if (boundary === 'pagehide') h.events.get('pagehide')();
    else if (boundary === 'selectSession') await h.app.selectSession('fixture-next');
    else if (boundary === 'acceptIdentity') h.app.acceptIdentity({ user: { id: 'successor' }, tenant: { id: 'next-tenant' }, csrf: 'next-csrf' });
    else h.app[boundary]();
    assert.equal(h.app.state.diagnostics, null, boundary); assert.equal(h.byId('input-diagnostics').textContent, idle, boundary);
    if (boundary !== 'selectSession') assert.equal(releases, 1, boundary);
  }
});

test('application stop clears before a native stop/drain promise and cannot read late reports', async () => {
  const stopped = defer(), h = appFixture(); h.app.state.phase = 'recording'; h.app.state.diagnostics = 'private stop fixture'; h.app.renderInputDiagnostics();
  h.app.state.controller = { run: { active: true }, stop() { assert.equal(h.app.state.diagnostics, null); assert.equal(h.byId('input-diagnostics').textContent, idle); this.run.active = false; return stopped.promise; } };
  const stopping = h.app.stopMicrophone(); assert.equal(h.app.state.diagnostics, null);
  h.app.receiveInputDiagnostics(new Proxy({}, { get() { throw new Error('late callback must not be inspected'); } }));
  stopped.resolve(); await stopping; assert.equal(h.app.state.diagnostics, null);
});

test('signout clears before its HTTP request and a later identity does not inherit old numeric text', async () => {
  const pending = defer(); let h;
  h = appFixture({ request: path => { if (path === '/v1/auth/logout') { assert.equal(h.app.state.diagnostics, null); assert.equal(h.byId('input-diagnostics').textContent, idle); return pending.promise; } } });
  h.app.bindOwner(); h.app.state.diagnostics = 'private signout fixture'; h.app.renderInputDiagnostics(); h.byId('logout').dispatch();
  assert.equal(h.app.state.user, null); assert.equal(h.app.state.diagnostics, null);
  h.app.acceptIdentity({ user: { id: 'later-user' }, tenant: { id: 'later-tenant' }, csrf: 'later-csrf' }); pending.reject(new Error('old logout failure')); await flush();
  assert.equal(h.app.state.user.id, 'later-user'); assert.equal(h.app.state.diagnostics, null); assert.equal(h.byId('input-diagnostics').textContent, idle); h.cleanup();
});

test('dedicated owner status is accessible and the local renderer adds no controls, capture, storage or scheduling', () => {
  const ownerStart = html.indexOf('id="owner-workspace"'), status = html.indexOf('id="input-diagnostics"'), ownerEnd = html.indexOf('id="transcript-panel"');
  assert.ok(ownerStart < status && status < ownerEnd); assert.match(html, /<p id="input-diagnostics" role="status" aria-live="polite" aria-atomic="true" aria-describedby="input-diagnostics-help">/);
  assert.match(html, /音频上下文率不是硬件实际采样率证明/); assert.match(html, /这不是语音检测或权限诊断/);
  assert.doesNotMatch(html.slice(html.indexOf('id="input-diagnostics-heading"'), html.indexOf('id="recording-reason"')), /<(?:button|input|select|audio)\b/i);
  const helpers = appSource.slice(appSource.indexOf('function inputDiagnosticsLabel'), appSource.indexOf('const api ='));
  assert.doesNotMatch(helpers, /innerHTML|outerHTML|JSON\.stringify|fetch\(|api\(|setInterval|setTimeout|localStorage|sessionStorage|indexedDB|getUserMedia|enumerateDevices|AudioContext|\.stop\(|\.start\(/);
  assert.doesNotMatch(appSource.split('\n').filter(line => line.startsWith('import ')).join('\n'), /diagnostic/i);
});
