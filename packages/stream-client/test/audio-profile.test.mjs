import test from 'node:test';
import assert from 'node:assert/strict';
import {AudioStreamClient} from '../src/stream-client.mjs';
import {AUDIO_PROFILE_ID, audioProfileDescriptor} from '../src/audio-profile.mjs';
import {decodeAudioFrame} from '../../protocol/src/protocol.mjs';

// Local source/mock evidence only. No WebSocket, listener, capture, or browser runtime.
const SCOPE = {track_id: 'profile-fixture', epoch: 7, lease_generation: 9};
const CAP = {protocol: 'same-lease-v1', max_frames: 100, max_samples: 32000, timeout_ms: 2000, max_attempts: 3};
const ready = (overrides = {}) => ({type: 'stream.ready', ...SCOPE, sample_rate: 16000, credit_ms: 40, max_batch_ms: 100,
  expires_in: 300, next_seq: '0', accepted_pts_end: '0', ...overrides});
const controls = socket => socket.sent.filter(value => typeof value === 'string').map(JSON.parse);
const binary = socket => socket.sent.filter(value => value instanceof ArrayBuffer);

function environment(t) {
  const timers = new Map(), created = [], instances = [], clients = [];
  let serial = 0;
  const add = (kind, fn, delay) => {
    const id = ++serial; timers.set(id, {kind, fn, delay}); created.push({kind, delay}); return id;
  };
  t.mock.method(globalThis, 'setTimeout', (fn, ms) => add('timeout', fn, ms));
  t.mock.method(globalThis, 'setInterval', (fn, ms) => add('interval', fn, ms));
  t.mock.method(globalThis, 'clearTimeout', id => timers.delete(id));
  t.mock.method(globalThis, 'clearInterval', id => timers.delete(id));
  class FakeSocket {
    constructor(url) {this.url = url; this.readyState = 0; this.bufferedAmount = 0; this.sent = []; instances.push(this);}
    open() {this.readyState = 1; this.onopen?.();}
    send(value) {assert.equal(this.readyState, 1); this.sent.push(value);}
    emit(event) {this.onmessage?.({data: JSON.stringify(event)});}
    close(code = 1000) {assert(code === 1000 || code >= 3000 && code <= 4999); this.closeCode = code; this.readyState = 3; this.onclose?.();}
  }
  t.after(() => clients.forEach(client => client.close()));
  function create(options = {}) {
    const errors = [], states = [], events = [];
    const client = new AudioStreamClient({url: 'ws://localhost:18930/v1/streams', token: 'fixture-secret', epoch: 7,
      WebSocketClass: FakeSocket, onError: value => errors.push(value), onState: value => states.push(value), onEvent: value => events.push(value), ...options});
    clients.push(client);
    return {client, errors, states, events};
  }
  function start(options = {}, queue = false) {
    const rig = create(options);
    if (queue) rig.client.sendSamples(Int16Array.from({length: 320}, (_, i) => i * 17 - 2000));
    rig.connected = rig.client.connect(); rig.socket = rig.client.socket; rig.socket.open();
    return rig;
  }
  return {timers, created, instances, create, start};
}

function failed(rig, env) {
  assert.equal(rig.client.failure?.code, 'audio_profile_mismatch');
  assert.equal(rig.client.failure?.message, 'audio_profile_mismatch');
  assert.equal(rig.client.ready, false);
  assert.equal(rig.client.trackId, undefined);
  assert.equal(rig.client.epoch, 7);
  assert.equal(rig.client.replayNegotiated, false);
  assert.equal(rig.client.leaseGeneration, undefined);
  assert.equal(rig.client.credit, 0);
  assert.equal(rig.client.highestSent, -1n);
  assert.equal(rig.client.pending.length, 0);
  assert.equal(rig.client.unacked.size, 0);
  assert.equal(rig.client.totalBufferedSamples, 0);
  assert.equal(rig.client.expiresAt, undefined);
  assert.equal(rig.client.heartbeat, undefined);
  assert.equal(rig.client.pumpTimer, undefined);
  assert.equal(rig.client.expiryTimer, undefined);
  assert.equal(rig.client.renewSchedule, undefined);
  assert.equal(rig.errors.length, 1);
  assert.equal(rig.socket.closeCode, 4000);
  assert.equal(binary(rig.socket).length, 0);
  assert.deepEqual(controls(rig.socket).map(value => value.type), ['authenticate']);
  assert.deepEqual(rig.states.map(value => value.state), ['connecting', 'error']);
  assert.equal(rig.events.length, 0);
  assert.equal(env.timers.size, 0);
}

test('unknown constructor profile values reject synchronously before socket, timers, URL coercion, or callbacks', t => {
  const env = environment(t);
  let sideEffects = 0;
  const hostileUrl = {toString() {sideEffects++; throw new Error('URL evaluated');}};
  for (const audioProfile of ['', true, false, 1, {}, [], new String(AUDIO_PROFILE_ID), AUDIO_PROFILE_ID + '\n', 'secret-' + 'x'.repeat(1000)]) {
    assert.throws(() => env.create({audioProfile, url: hostileUrl, onState() {sideEffects++;}}), error => {
      assert.equal(error.code, 'audio_profile_mismatch'); assert.equal(error.message, 'audio_profile_mismatch'); return true;
    });
  }
  assert.equal(sideEffects, 0);
  assert.equal(env.instances.length, 0);
  assert.equal(env.created.length, 0);
});

test('default and explicit null optout retain exact legacy authentication and ACK/drain behavior', async t => {
  const env = environment(t);
  for (const options of [{}, {audioProfile: null}]) {
    const rig = env.start(options, true);
    assert.deepEqual(controls(rig.socket), [{type: 'authenticate', token: 'fixture-secret', protocol: 1}]);
    assert.equal(binary(rig.socket).length, 0);
    rig.socket.emit(ready()); await rig.connected;
    assert.equal(rig.client.audioProfile, null); assert.equal(rig.client.ready, true);
    assert.equal(binary(rig.socket).length, 1);
    const ended = rig.client.end();
    assert(!controls(rig.socket).some(value => value.type === 'end'));
    rig.socket.emit({type: 'audio.ack', ...SCOPE, highest_contiguous_seq: '0', credit_ms: 40});
    assert.equal(controls(rig.socket).at(-1).type, 'end');
    rig.socket.emit({type: 'stream.ended', ...SCOPE}); await ended; rig.client.close();
  }
  assert.equal(env.timers.size, 0);
});

test('profile optin includes only the exact field and unlocks prequeued PCM after successful validation', async t => {
  const env = environment(t), rig = env.start({audioProfile: AUDIO_PROFILE_ID}, true);
  assert.deepEqual(controls(rig.socket), [{type: 'authenticate', token: 'fixture-secret', protocol: 1, audio_profile: AUDIO_PROFILE_ID}]);
  assert.equal(rig.client.token, null); assert(!rig.socket.url.includes('fixture-secret'));
  assert.equal(binary(rig.socket).length, 0); assert.equal(rig.client.ready, false);
  const event = ready({audio_profile: audioProfileDescriptor()}); rig.socket.emit(event); await rig.connected;
  assert.equal(rig.client.ready, true); assert.equal(rig.client.trackId, SCOPE.track_id);
  assert.equal(rig.client.replayNegotiated, false);
  const frame = decodeAudioFrame(binary(rig.socket)[0]);
  assert.equal(frame.seq, 0n); assert.equal(frame.ptsSamples, 0n); assert.equal(frame.samples.length, 320);
  assert.equal(rig.states.filter(value => value.state === 'connected').length, 1);
  assert.equal(rig.events.length, 1); assert.equal(rig.events[0].max_batch_ms, 100);
  assert.deepEqual(env.created.map(({kind, delay}) => [kind, delay]), [['timeout', 10000], ['timeout', 300000], ['interval', 5000], ['interval', 50]]);
});

test('missing required profile fails closed before prequeued PCM, ready callbacks, lease state, and ready timers', async t => {
  const env = environment(t);
  let renewCalls = 0;
  const rig = env.start({audioProfile: AUDIO_PROFILE_ID, renewToken() {renewCalls++;}}, true);
  const failedConnection = assert.rejects(rig.connected, {code: 'audio_profile_mismatch'});
  rig.socket.emit(ready({epoch: 99})); await failedConnection;
  failed(rig, env); assert.equal(renewCalls, 0);
  assert.deepEqual(env.created, [{kind: 'timeout', delay: 10000}]);
  assert.throws(() => rig.client.sendSamples(new Int16Array(320)), {code: 'audio_profile_mismatch'});
});

test('malformed required descriptor values and key sets each fail with a fixed non-echoing error before pump', async t => {
  const env = environment(t);
  const badProfiles = [null, false, 'secret-server-value', [], {...audioProfileDescriptor(), id: 'secret-server-value'},
    {...audioProfileDescriptor(), sample_rate: '16000'}, {...audioProfileDescriptor(), channels: true},
    {...audioProfileDescriptor(), schema_version: 1.5}, {...audioProfileDescriptor(), max_frame_samples: 3201},
    {...audioProfileDescriptor(), sample_format: 'float32'}, {...audioProfileDescriptor(), scope: 'capture_attested'},
    {...audioProfileDescriptor(), notes: 'secret-note'}];
  const missing = audioProfileDescriptor(); delete missing.sample_rate; badProfiles.push(missing);
  for (const audio_profile of badProfiles) {
    const rig = env.start({audioProfile: AUDIO_PROFILE_ID}, true), rejection = assert.rejects(rig.connected, {code: 'audio_profile_mismatch'});
    rig.socket.emit(ready({audio_profile})); await rejection; failed(rig, env);
  }
  assert(env.created.every(value => value.kind === 'timeout' && value.delay === 10000));
});

test('unsolicited descriptor is not learned in legacy optout and cannot release prequeued samples', async t => {
  const env = environment(t), rig = env.start({}, true), rejection = assert.rejects(rig.connected, {code: 'audio_profile_mismatch'});
  rig.socket.emit(ready({audio_profile: audioProfileDescriptor()})); await rejection;
  failed(rig, env); assert.equal(rig.client.audioProfile, null);
});

test('legacy replay-only and profile-plus-replay compose independently without changing cached replay bytes or PTS', async t => {
  const env = environment(t);
  for (const audioProfile of [null, AUDIO_PROFILE_ID]) {
    const rig = env.start({audioProfile, enableGapReplay: true});
    assert.deepEqual(controls(rig.socket)[0], {type: 'authenticate', token: 'fixture-secret', protocol: 1,
      audio_replay: 'same-lease-v1', ...(audioProfile ? {audio_profile: AUDIO_PROFILE_ID} : {})});
    rig.socket.emit(ready({audio_replay: CAP, credit_ms: 2000, ...(audioProfile ? {audio_profile: audioProfileDescriptor()} : {})})); await rig.connected;
    assert.equal(rig.client.replayNegotiated, true); assert.equal(rig.client.leaseGeneration, 9);
    for (let i = 0; i < 2; i++) rig.client.sendSamples(Int16Array.from({length: 320}, (_, j) => i * 7 + j));
    const originals = binary(rig.socket).slice();
    rig.socket.emit({type: 'audio.replay_request', ...SCOPE, repair_id: 'repair-fixture', expected_seq: '0', expected_pts: '0',
      observed_seq: '1', observed_pts: '320', credit_ms: 2000, max_frames: 100, max_samples: 32000, timeout_ms: 2000, attempt: 1});
    assert.equal(rig.client.failure, null); assert.equal(binary(rig.socket).length, 4);
    assert.equal(binary(rig.socket)[2], originals[0]); assert.equal(binary(rig.socket)[3], originals[1]);
    assert.equal(decodeAudioFrame(binary(rig.socket)[3]).ptsSamples, 320n);
    rig.socket.emit({type: 'audio.ack', ...SCOPE, highest_contiguous_seq: '1', credit_ms: 2000});
    rig.socket.emit({type: 'audio.replay_complete', ...SCOPE, repair_id: 'repair-fixture', next_seq: '2', accepted_pts_end: '640'});
    assert.equal(rig.client.repair, null); assert.equal(rig.client.failure, null); assert.equal(rig.client.totalBufferedSamples, 0);
    rig.client.close();
  }
  assert.equal(env.timers.size, 0);
});

test('invalid profile wins before replay negotiation, track assignment, and any acceptance timers', async t => {
  const env = environment(t);
  for (const audio_replay of [CAP, {...CAP, max_frames: 99}]) {
    const rig = env.start({audioProfile: AUDIO_PROFILE_ID, enableGapReplay: true}, true);
    let replayCalls = 0; t.mock.method(rig.client, 'negotiateReplay', () => {replayCalls++; throw new Error('replay must remain untouched');});
    const rejection = assert.rejects(rig.connected, {code: 'audio_profile_mismatch'});
    rig.socket.emit(ready({audio_replay, audio_profile: {...audioProfileDescriptor(), channels: false}})); await rejection;
    failed(rig, env); assert.equal(replayCalls, 0);
  }
});

test('failed negotiation cannot reconnect, downgrade to a late ready, or emit any new PCM/control work', async t => {
  const env = environment(t), rig = env.start({audioProfile: AUDIO_PROFILE_ID, enableGapReplay: true}, true);
  const rejection = assert.rejects(rig.connected, {code: 'audio_profile_mismatch'});
  rig.socket.emit(ready({audio_replay: CAP})); await rejection; failed(rig, env);
  const sent = rig.socket.sent.length, states = rig.states.length;
  rig.socket.emit(ready({audio_profile: audioProfileDescriptor(), audio_replay: CAP}));
  rig.socket.emit({type: 'flow.credit', credit_ms: 2000}); rig.socket.open(); rig.client.pump();
  await assert.rejects(rig.client.connect(), /Stream cannot be reused/);
  assert.equal(rig.socket.sent.length, sent); assert.equal(rig.states.length, states);
  assert.equal(env.instances.length, 1); assert.equal(env.timers.size, 0); assert.equal(rig.client.ready, false);
});

test('successful profile never becomes reauth input and missing reauth descriptor preserves existing renewal and epoch', async t => {
  const env = environment(t);
  let renewCalls = 0;
  const rig = env.start({audioProfile: AUDIO_PROFILE_ID, renewToken: async () => {
    renewCalls++; return {stream_token: 'renew-fixture-secret', track_id: SCOPE.track_id, expires_in: 200};
  }});
  rig.socket.emit(ready({audio_profile: audioProfileDescriptor()})); await rig.connected;
  rig.client.sendSamples(new Int16Array(320));
  const cached = binary(rig.socket)[0]; await rig.client.renew();
  assert.equal(renewCalls, 1);
  assert.deepEqual(controls(rig.socket).at(-1), {type: 'reauthenticate', token: 'renew-fixture-secret'});
  rig.socket.emit({type: 'stream.reauthenticated', ...SCOPE, expires_in: 200});
  assert.equal(rig.client.failure, null); assert.equal(rig.client.ready, true); assert.equal(rig.client.epoch, 7);
  assert.equal(rig.client.audioProfile, AUDIO_PROFILE_ID); assert.equal(rig.client.renewing, false);
  assert.equal(rig.client.seq, 1n); assert.equal(rig.client.pts, 320n); assert.equal(rig.client.unacked.get(0n).buffer, cached);
  rig.socket.emit({type: 'audio.ack', ...SCOPE, highest_contiguous_seq: '0', credit_ms: 40});
  const ended = rig.client.end(); rig.socket.emit({type: 'stream.ended', ...SCOPE}); await ended;
  assert.equal(rig.client.ended, true); assert.equal(env.timers.size, 0);
});
