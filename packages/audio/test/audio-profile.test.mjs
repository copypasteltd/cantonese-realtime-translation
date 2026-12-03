import test from 'node:test';
import assert from 'node:assert/strict';
import * as profileApi from '../src/audio-profile.mjs';
import * as shim from '../../stream-client/src/audio-profile.mjs';

const {AUDIO_PROFILE_ID, audioProfileDescriptor, validateReadyAudioProfile, describeCaptureProcessing} = profileApi;
const EXPECTED = {
  id: 'cav1-pcm16le-mono16k-v1', schema_version: 1, sample_rate: 16000, channels: 1,
  sample_format: 's16le', max_frame_samples: 3200, scope: 'output_format_only_not_capture_attestation',
};
const reject = operation => assert.throws(operation, error => {
  assert.equal(error.code, 'audio_profile_mismatch');
  assert.equal(error.message, 'audio_profile_mismatch');
  return true;
});
const validate = profile => validateReadyAudioProfile({audio_profile: profile}, AUDIO_PROFILE_ID);

test('exports and reexport shim expose only the four frozen APIs and seven exact descriptor fields', () => {
  assert.deepEqual(Object.keys(profileApi).sort(), ['AUDIO_PROFILE_ID', 'audioProfileDescriptor', 'describeCaptureProcessing', 'validateReadyAudioProfile']);
  for (const name of Object.keys(profileApi)) assert.equal(shim[name], profileApi[name]);
  assert.equal(AUDIO_PROFILE_ID, EXPECTED.id);
  const descriptor = audioProfileDescriptor();
  assert.deepEqual(descriptor, EXPECTED);
  assert.equal(Reflect.ownKeys(descriptor).length, 7);
  for (const key of ['schema_version', 'sample_rate', 'channels', 'max_frame_samples']) {
    assert.equal(typeof descriptor[key], 'number');
    assert(Number.isInteger(descriptor[key]));
  }
});

test('declarations and validated results are fresh detached snapshots, including null-prototype inputs', () => {
  const first = audioProfileDescriptor(), second = audioProfileDescriptor();
  assert.notEqual(first, second);
  first.sample_rate = 8000;
  first.notes = 'untrusted';
  assert.deepEqual(second, EXPECTED);
  const input = Object.assign(Object.create(null), EXPECTED), result = validate(input);
  assert.deepEqual(result, EXPECTED);
  assert.notEqual(result, input);
  input.channels = 2;
  result.id = 'mutated';
  assert.deepEqual(audioProfileDescriptor(), EXPECTED);
  assert.deepEqual(validate(audioProfileDescriptor()), EXPECTED);
});

test('legacy optout accepts only an absent profile and never learns an unsolicited one', () => {
  assert.equal(validateReadyAudioProfile({type: 'stream.ready'}), null);
  assert.equal(validateReadyAudioProfile({}, null), null);
  for (const audio_profile of [audioProfileDescriptor(), null, undefined, false, '', 1, []]) {
    reject(() => validateReadyAudioProfile({audio_profile}));
  }
  for (const ready of [null, undefined, false, 0, 'ready', []]) reject(() => validateReadyAudioProfile(ready));
});

test('unknown requested ids reject without coercion or arbitrary identifier echo', () => {
  let coercions = 0;
  for (const requested of ['', 'cav1-pcm16le-mono16k-v2', AUDIO_PROFILE_ID + '\n', 'SECRET-' + 'x'.repeat(1000), true, 1,
    {toString() {coercions++; return AUDIO_PROFILE_ID;}}]) {
    reject(() => validateReadyAudioProfile({audio_profile: audioProfileDescriptor()}, requested));
  }
  assert.equal(coercions, 0);
});

test('required profile rejects missing, malformed, array, inherited, and non-record descriptor shapes', () => {
  reject(() => validateReadyAudioProfile({}, AUDIO_PROFILE_ID));
  for (const descriptor of [null, undefined, true, 1, 'cav1-pcm16le-mono16k-v1', [], new Date(0), Object.create(EXPECTED)]) {
    reject(() => validate(descriptor));
  }
  const inherited = Object.create({audio_profile: audioProfileDescriptor()});
  reject(() => validateReadyAudioProfile(inherited, AUDIO_PROFILE_ID));
  reject(() => validateReadyAudioProfile(inherited));
});

test('closed descriptor keys reject every omission plus aliases and enumerable, hidden, or symbol extras', () => {
  for (const key of Object.keys(EXPECTED)) {
    const descriptor = audioProfileDescriptor(); delete descriptor[key]; reject(() => validate(descriptor));
  }
  for (const extra of ['notes', 'sampleRate', '__proto__']) {
    const descriptor = audioProfileDescriptor(); Object.defineProperty(descriptor, extra, {value: 'extra', enumerable: true}); reject(() => validate(descriptor));
  }
  const hidden = audioProfileDescriptor(); Object.defineProperty(hidden, 'hidden', {value: 1}); reject(() => validate(hidden));
  const symbol = audioProfileDescriptor(); symbol[Symbol('hidden')] = 1; reject(() => validate(symbol));
});

test('exact primitive equality rejects boolean, fractional, string-numeric and boxed/coercible fields', () => {
  let coercions = 0;
  for (const [key, expected] of Object.entries(EXPECTED)) {
    const invalid = typeof expected === 'number'
      ? [true, false, String(expected), expected + 0.5, expected + 1, NaN, Infinity, new Number(expected), {valueOf() {coercions++; return expected;}}]
      : [true, null, new String(expected), expected + '\n', expected.toUpperCase(), 'x'.repeat(500)];
    for (const value of invalid) reject(() => validate({...EXPECTED, [key]: value}));
  }
  assert.equal(coercions, 0);
});

test('own accessors and hostile reflection reject safely without invoking body getters', () => {
  let reads = 0;
  const ready = {}; Object.defineProperty(ready, 'audio_profile', {get() {reads++; return EXPECTED;}});
  reject(() => validateReadyAudioProfile(ready, AUDIO_PROFILE_ID));
  for (const key of Object.keys(EXPECTED)) {
    const descriptor = audioProfileDescriptor(); Object.defineProperty(descriptor, key, {get() {reads++; return EXPECTED[key];}});
    reject(() => validate(descriptor));
  }
  const inherited = Object.create({get audio_profile() {reads++; return EXPECTED;}});
  reject(() => validateReadyAudioProfile(inherited));
  reject(() => validate(new Proxy({}, {ownKeys() {throw new Error('private reflection detail');}})));
  reject(() => validateReadyAudioProfile(new Proxy({}, {getOwnPropertyDescriptor() {throw new Error('private ready detail');}}), AUDIO_PROFILE_ID));
  assert.equal(reads, 0);
});

test('readonly eight-key summaries disclose the actual browser chain without hardware or quality claims', () => {
  const expected = {
    output_profile_id: AUDIO_PROFILE_ID, processing_revision: 'browser-weighted-area-v1', source: 'mic',
    conversion: 'weighted_area_no_calibrated_antialias_guarantee', channel_mix: 'arithmetic_mean',
    enhancement: 'browser_aec_ns_requested_agc_disabled_unverified', evidence: 'source_only_not_runtime_verified', speech_detection: false,
  };
  assert.deepEqual(describeCaptureProcessing(), expected);
  for (const source of ['mic', 'tab', 'system']) {
    const result = describeCaptureProcessing(source);
    assert.deepEqual(result, {...expected, source, enhancement: source === 'mic' ? expected.enhancement : 'browser_source_processing_unspecified'});
    assert.equal(Reflect.ownKeys(result).length, 8);
    assert(Object.isFrozen(result));
    assert.throws(() => {result.source = 'mutated';}, TypeError);
    assert(Object.values(result).every(value => typeof value === 'string' || value === false));
  }
  for (const source of [null, true, '', 'microphone', 'systembrowser', {toString() {throw new Error('must not coerce');}}]) {
    assert.throws(() => describeCaptureProcessing(source), {message: 'invalid_capture_source'});
  }
});

test('descriptor, validation, and capture disclosure perform no timer, clock, storage, or network work', t => {
  const forbidden = () => {throw new Error('pure profile API attempted external work');};
  for (const name of ['setTimeout', 'setInterval', 'fetch']) t.mock.method(globalThis, name, forbidden);
  t.mock.method(Date, 'now', forbidden);
  t.mock.method(globalThis.performance, 'now', forbidden);
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', {configurable: true, get: forbidden});
  t.after(() => {if (previous) Object.defineProperty(globalThis, 'localStorage', previous); else delete globalThis.localStorage;});
  for (const source of ['mic', 'tab', 'system']) {
    assert.deepEqual(validate(audioProfileDescriptor()), EXPECTED);
    assert.equal(describeCaptureProcessing(source).source, source);
  }
});
