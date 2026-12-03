import test from 'node:test';
import assert from 'node:assert/strict';
import { mergeSegments, providerIsReady, recordingGate, sessionDeletionGate, CaptureController } from '../../apps/web/src/core.mjs';
const row = (extra = {}) => ({ id: 'a', track_id: 'mic', start_ms: 0, end_ms: 500, source_text: '原文', source_revision: 1, revision: 1, ...extra });
test('source appears before translation and newer translation merges without duplicate', () => {
  let rows = mergeSegments([], [row()]);
  assert.equal(rows[0].source_text, '原文'); assert.equal(rows[0].translated_text, '');
  rows = mergeSegments(rows, [row({ translated_text: '译文', revision: 2 })]);
  assert.equal(rows.length, 1); assert.equal(rows[0].translated_text, '译文');
  assert.deepEqual(mergeSegments(rows, [row({ translated_text: '旧译文' })]), rows);
});
test('new source revision clears obsolete translation; stale translations cannot overwrite it', () => {
  let rows = mergeSegments([], [row({ translated_text: '旧译文', revision: 2 })]);
  rows = mergeSegments(rows, [row({ source_text: '新原文', source_revision: 2, revision: 3 })]);
  assert.equal(rows[0].translated_text, '');
  rows = mergeSegments(rows, [row({ translated_text: '过期', revision: 9 })]);
  assert.equal(rows[0].source_text, '新原文'); assert.equal(rows[0].translated_text, '');
});
test('track identity, chronological ordering, literal untrusted text and no legacy caption aliases', () => {
  const rows = mergeSegments([], [row({ track_id: 'two', start_ms: 800 }), row({ source_text: '<img src=x onerror=alert(1)>' }), { id: 'legacy', text: 'not a caption', translation: 'not translated' }]);
  assert.equal(rows.length, 3); assert.equal(rows.find(r => r.segment_id === 'legacy').source_text, '');
  assert.equal(rows.find(r => r.track_id === 'mic').source_text, '<img src=x onerror=alert(1)>');
  assert.equal(rows.at(-1).track_id, 'two');
});
test('recording fails closed on missing/not-ready providers, viewers, insecure contexts and completed sessions', () => {
  const valid = { user: { id: 'u' }, session: { id: 's', state: 'idle' }, capabilities: { ready: true }, secure: true, supported: true };
  assert.equal(recordingGate(valid).allowed, true);
  for (const change of [{ viewer: true }, { user: null }, { session: null }, { capabilities: null }, { capabilities: { ready: false, provider_ready: true } }, { secure: false }, { supported: false }, { phase: 'draining' }, ...['complete', 'completed', 'draining', 'deleted', 'failed'].map(state => ({ session: { state } })), { session: { state: 'idle', completed: true } }]) assert.equal(recordingGate({ ...valid, ...change }).allowed, false);
  assert.equal(providerIsReady({ streaming_asr: true }), false);
});
test('session deletion is owner-only and strictly idle, never viewer/live/draining', () => {
  const valid = { user: { id: 'usr_owner' }, session: { id: 'ses_idle', owner_id: 'usr_owner', state: 'idle', tracks: [] } };
  assert.equal(sessionDeletionGate(valid).allowed, true);
  assert.equal(sessionDeletionGate({ ...valid, session: { ...valid.session, tracks: [{ state: 'ended' }] } }).allowed, true);
  assert.equal(sessionDeletionGate({ ...valid, session: { ...valid.session, completed: true } }).allowed, true); // API allows completed sessions once idle.
  for (const change of [{ viewer: true }, { user: null }, { busy: true }, { session: null }, { user: { id: 'usr_other' } },
    ...['live', 'active', 'recording', 'draining', 'complete', 'completed', 'deleted', 'failed'].map(state => ({ session: { ...valid.session, state } })),
    { session: { ...valid.session, tracks: [{ state: 'created' }] } }]) {
    assert.equal(sessionDeletionGate({ ...valid, ...change }).allowed, false);
  }
});
test('stop releases native microphone synchronously then awaits final PCM flush before end/drain/close', async () => {
  const calls = []; let flush, samples;
  const flushed = new Promise(resolve => { flush = resolve; });
  const controller = new CaptureController({ captureMicrophone: async options => { samples = options.onSamples; return { stop() { calls.push('native-stop'); return flushed.then(() => { samples(new Int16Array([2])); calls.push('flush'); }); } }; }, prepareStream: async () => ({ async connect() { calls.push('connect'); }, sendSamples(data) { calls.push('samples:' + data[0]); }, async end() { calls.push('end'); }, close() { calls.push('close'); } }) });
  await controller.start(); samples(new Int16Array([1])); const stopping = controller.stop();
  assert.equal(calls.at(-1), 'native-stop'); assert.equal(calls.includes('end'), false);
  flush(); await stopping;
  assert.deepEqual(calls, ['connect', 'samples:1', 'native-stop', 'samples:2', 'flush', 'end', 'close']);
  samples(new Int16Array([3])); assert.equal(calls.includes('samples:3'), false);
});
test('stop while permission is pending releases late grant without creating a stream', async () => {
  let grant, stopped = 0, prepared = 0;
  const permission = new Promise(resolve => { grant = resolve; });
  const controller = new CaptureController({ captureMicrophone: () => permission, prepareStream: async () => { prepared++; } });
  const starting = controller.start(); await controller.stop(); grant({ stop() { stopped++; } }); await starting;
  assert.equal(stopped, 1); assert.equal(prepared, 0); assert.equal(controller.run, null);
});
test('preflight samples are buffered up to two seconds, flushed only after stream ready, then drained', async () => {
  const calls = []; let captureOptions; let resolvePrepare; let resolveConnect;
  const prepared = new Promise(resolve => { resolvePrepare = resolve; });
  const stream = { connect: () => new Promise(resolve => { resolveConnect = resolve; }), sendSamples(data) { calls.push(['sample', data.length]); }, async end() { calls.push(['end']); }, close() { calls.push(['close']); } };
  const controller = new CaptureController({ captureMicrophone: async options => { captureOptions = options; return { stop() { calls.push(['native-stop']); } }; }, prepareStream: () => prepared });
  const starting = controller.start();
  await Promise.resolve(); await Promise.resolve();
  captureOptions.onSamples(new Int16Array(320));
  assert.equal(calls.length, 0); assert.equal(controller.run.pendingSamples, 320); assert.equal(controller.phase, 'connecting');
  resolvePrepare(stream); await Promise.resolve();
  assert.equal(typeof resolveConnect, 'function'); resolveConnect();
  assert.equal(await starting, true);
  assert.deepEqual(calls, [['sample', 320]]);
  await controller.stop(); assert.deepEqual(calls, [['sample', 320], ['native-stop'], ['end'], ['close']]);
});
test('preflight overflow fails closed instead of silently dropping the over-limit sample', async () => {
  const calls = []; let captureOptions; let resolvePrepare; const errors = [];
  const prepared = new Promise(resolve => { resolvePrepare = resolve; });
  const stream = { async connect() {}, sendSamples(data) { calls.push(data.length); }, async end() { calls.push('end'); }, close() { calls.push('close'); } };
  const controller = new CaptureController({ captureMicrophone: async options => { captureOptions = options; return { stop() { calls.push('native-stop'); } }; }, prepareStream: () => prepared, onError: error => errors.push(error) });
  const starting = controller.start(); await Promise.resolve(); await Promise.resolve();
  for (let index = 0; index < 100; index++) captureOptions.onSamples(new Int16Array(320));
  captureOptions.onSamples(new Int16Array(320));
  assert.equal(errors.some(error => error.code === 'preflight_overflow'), true); assert.equal(controller.run.pendingSamples, 32000);
  resolvePrepare(stream); assert.equal(await starting, false); await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls.filter(value => value === 320).length, 100); assert.equal(calls.includes('end'), true); assert.equal(calls.includes('close'), true);
});
test('native source interruption automatically stops, drains and closes the stream', async () => {
  const calls = []; let captureOptions;
  const controller = new CaptureController({ captureMicrophone: async options => { captureOptions = options; return { stop() { calls.push('native-stop'); } }; }, prepareStream: async () => ({ async connect() {}, sendSamples() {}, async end() { calls.push('end'); }, close() { calls.push('close'); } }), onError: error => calls.push(error.code) });
  assert.equal(await controller.start(), true); captureOptions.onState({ state: 'interrupted', error: Object.assign(new Error('track ended'), { code: 'track_ended' }) });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls, ['track_ended', 'native-stop', 'end', 'close']); assert.equal(controller.run, null);
});
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; };
const nextTurn = () => new Promise(resolve => setImmediate(resolve));
const testStream = (calls, prefix) => ({ async connect() { calls.push(prefix + ':connect'); }, sendSamples() { calls.push(prefix + ':samples'); }, async end() { calls.push(prefix + ':end'); }, close() { calls.push(prefix + ':close'); } });
test('recording logout hard release synchronously clears busy and a login can start again', async () => {
  const calls = [], captures = []; let serial = 0;
  const controller = new CaptureController({ captureMicrophone: async options => { const id = ++serial; captures.push(options); return { stop() { calls.push(id + ':stop'); } }; }, prepareStream: async () => testStream(calls, String(serial)) });
  assert.equal(await controller.start(), true); const oldRun = controller.run;
  controller.releaseImmediately();
  assert.equal(controller.run, null); assert.equal(oldRun.invalidated, true); assert.equal(controller.phase, 'released');
  assert.deepEqual(calls, ['1:connect', '1:stop', '1:close']);
  assert.equal(await controller.start(), true); const newRun = controller.run;
  captures[0].onSamples(new Int16Array([1])); captures[0].onState({ state: 'revoked' });
  assert.equal(controller.run, newRun); assert.equal(controller.phase, 'recording'); assert.equal(calls.includes('1:samples'), false);
  await controller.stop();
  assert.deepEqual(calls, ['1:connect', '1:stop', '1:close', '2:connect', '2:stop', '2:end', '2:close']);
});
test('pending permission hard release stops a late grant without preparing or changing the new run', async () => {
  const permission = deferred(), calls = [], states = []; let count = 0, prepared = 0, oldOptions;
  const controller = new CaptureController({ captureMicrophone: options => { if (++count === 1) { oldOptions = options; return permission.promise; } return Promise.resolve({ stop() { calls.push('new:stop'); } }); }, prepareStream: async () => { prepared++; return testStream(calls, 'new'); }, onState: phase => states.push(phase) });
  const oldStart = controller.start(); controller.releaseImmediately();
  assert.equal(controller.run, null); assert.equal(await controller.start(), true); const newRun = controller.run, countStates = states.length;
  oldOptions.onState({ state: 'granted' }); oldOptions.onSamples(new Int16Array([1]));
  permission.resolve({ stop() { calls.push('late:stop'); } }); assert.equal(await oldStart, false);
  assert.equal(calls.filter(value => value === 'late:stop').length, 1); assert.equal(prepared, 1);
  assert.equal(controller.run, newRun); assert.equal(controller.phase, 'recording'); assert.equal(states.length, countStates);
  await controller.stop();
});
test('pending prepare hard release closes a late stream without connecting it', async () => {
  const prepared = deferred(), entered = deferred(), calls = []; let prepares = 0;
  const controller = new CaptureController({ captureMicrophone: async () => ({ stop() { calls.push('native-stop'); } }), prepareStream: () => { if (++prepares === 1) { entered.resolve(); return prepared.promise; } return Promise.resolve(testStream(calls, 'new')); } });
  const oldStart = controller.start(); await entered.promise; const oldRun = controller.run;
  controller.releaseImmediately(); assert.equal(controller.run, null); assert.equal(oldRun.pendingSamples, 0);
  assert.equal(await controller.start(), true); const newRun = controller.run;
  prepared.resolve(testStream(calls, 'late')); assert.equal(await oldStart, false);
  assert.equal(calls.filter(value => value === 'late:close').length, 1); assert.equal(calls.includes('late:connect'), false); assert.equal(calls.includes('late:end'), false);
  assert.equal(controller.run, newRun); assert.equal(controller.phase, 'recording'); await controller.stop();
});
test('old connect completion/catch/finally cannot overwrite a newer run phase', async t => {
  for (const outcome of ['resolve', 'reject']) await t.test(outcome, async () => {
    const connected = deferred(), entered = deferred(), newPermission = deferred(), calls = [], errors = [], states = []; let captures = 0;
    const controller = new CaptureController({ captureMicrophone: () => ++captures === 1 ? Promise.resolve({ stop() { calls.push('old:stop'); } }) : newPermission.promise, prepareStream: async () => ({ ...testStream(calls, 'old'), connect() { entered.resolve(); return connected.promise; } }), onState: phase => states.push(phase), onError: error => errors.push(error) });
    const oldStart = controller.start(); await entered.promise; controller.releaseImmediately();
    const newStart = controller.start(), newRun = controller.run, stateCount = states.length;
    assert.equal(controller.phase, 'requesting');
    if (outcome === 'resolve') connected.resolve(); else connected.reject(new Error('retired transport'));
    assert.equal(await oldStart, false); await nextTurn();
    assert.equal(controller.run, newRun); assert.equal(controller.phase, 'requesting'); assert.equal(states.length, stateCount); assert.deepEqual(errors, []);
    assert.equal(calls.filter(value => value === 'old:close').length, 1); assert.equal(calls.includes('old:end'), false);
    controller.releaseImmediately(); newPermission.resolve({ stop() { calls.push('new:stop'); } }); assert.equal(await newStart, false);
  });
});
test('old stop catch/finally cannot report a retired drain failure into the new run', async () => {
  const draining = deferred(), entered = deferred(), calls = [], errors = [], states = []; let prepares = 0;
  const controller = new CaptureController({ captureMicrophone: async () => ({ stop() { calls.push('stop'); } }), prepareStream: async () => ++prepares === 1 ? { ...testStream(calls, 'old'), end() { entered.resolve(); return draining.promise; } } : testStream(calls, 'new'), onState: phase => states.push(phase), onError: error => errors.push(error) });
  await controller.start(); const stopping = controller.stop(); await entered.promise;
  const settledStop = assert.rejects(stopping, /retired drain/); controller.releaseImmediately(); await controller.start();
  const newRun = controller.run, countStates = states.length; draining.reject(new Error('retired drain')); await settledStop;
  assert.equal(controller.run, newRun); assert.equal(controller.phase, 'recording'); assert.equal(states.length, countStates); assert.deepEqual(errors, []);
  assert.equal(calls.filter(value => value === 'old:close').length, 1); await controller.stop();
});
