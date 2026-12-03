import test from 'node:test';
import assert from 'node:assert/strict';
import { InputDiagnostics, measurePcm16 } from '../src/input-diagnostics.mjs';

// All PCM below is generated numeric fixture data, not live microphone evidence.
const LIMITATIONS = ['post_conversion_only', 'not_speech_detection', 'not_permission_diagnosis'];
const METRIC_KEYS = ['sample_count', 'rms', 'peak', 'zero_samples', 'clipped_samples'];
const SUMMARY_KEYS = [
  'schema_version', 'source', 'state', 'processed_sample_rate', 'input_sample_rate',
  'elapsed_ms', 'window_audio_ms', 'observed_frames', 'observed_samples', 'rms',
  'peak', 'zero_ratio', 'clip_ratio', 'active', 'limitations',
];
const INACTIVE = {
  schema_version: 1, source: null, state: 'inactive', processed_sample_rate: 16000,
  input_sample_rate: null, elapsed_ms: 0, window_audio_ms: 0, observed_frames: 0,
  observed_samples: 0, rms: 0, peak: 0, zero_ratio: 0, clip_ratio: 0, active: false,
  limitations: LIMITATIONS,
};
const metricsError = { name: 'TypeError', message: 'invalid_input_metrics' };
const clockError = { name: 'RangeError', message: 'invalid_input_clock' };

function fixture(options = {}) {
  let timestamp = 0;
  let reads = 0;
  const diagnostics = new InputDiagnostics({
    ...options,
    now: () => { reads++; return timestamp; },
  });
  return {
    diagnostics,
    at(value) { timestamp = value; },
    get reads() { return reads; },
  };
}

function metric(count = 320, rms = 0.25, peak = rms, zero = 0, clipped = 0) {
  return { sample_count: count, rms, peak, zero_samples: zero, clipped_samples: clipped };
}

function close(actual, expected, epsilon = 1e-13) {
  assert.ok(Math.abs(actual - expected) <= epsilon, 'expected numeric agreement');
}

function ready(values) {
  const clock = fixture();
  clock.diagnostics.start({ source: 'mic', inputSampleRate: 48000 });
  for (let i = 0; i < 20; i++) {
    clock.at(i * 200);
    clock.diagnostics.observe(values);
  }
  clock.at(4000);
  return clock;
}

function random(seed) {
  let value = seed >>> 0;
  return () => {
    value = (Math.imul(value, 1664525) + 1013904223) >>> 0;
    return value;
  };
}

test('measurePcm16 normalizes signed samples and returns only exact numeric keys', () => {
  const result = measurePcm16(new Int16Array([0, 16384, -16384, -32768]));
  assert.deepEqual(Object.keys(result), METRIC_KEYS);
  assert.equal(result.sample_count, 4);
  close(result.rms, Math.sqrt(0.375));
  assert.equal(result.peak, 1);
  assert.equal(result.zero_samples, 1);
  assert.equal(result.clipped_samples, 1);
  assert.ok(Object.values(result).every(Number.isFinite));
});

test('measurePcm16 counts actual zeros and the exact positive/negative clipping boundary', () => {
  const pcm = new Int16Array([0, 1, -1, 32759, 32760, 32767, -32759, -32760, -32768]);
  const result = measurePcm16(pcm);
  assert.equal(result.zero_samples, 1);
  assert.equal(result.clipped_samples, 4);
  assert.equal(result.peak, 1);
  assert.deepEqual(measurePcm16(new Int16Array([0])), metric(1, 0, 0, 1));
  assert.deepEqual(measurePcm16(new Int16Array(3200)), metric(3200, 0, 0, 3200));
  assert.equal(measurePcm16(new Int16Array([32767])).peak, 32767 / 32768);
});

test('measurePcm16 rejects wrong types and lengths without changing caller PCM', () => {
  for (const input of [null, undefined, [], [0], new Uint16Array([0]),
    new Float32Array([0]), new Int16Array(), new Int16Array(3201), new ArrayBuffer(2)]) {
    assert.throws(() => measurePcm16(input), { name: 'TypeError', message: 'invalid_input_samples' });
  }
  const pcm = new Int16Array([-32768, 0, 1, 32767]);
  const original = pcm.slice();
  measurePcm16(pcm);
  assert.deepEqual(pcm, original);
});

test('constructor and inactive operations read no clock and create no timers or I/O', (t) => {
  const forbidden = () => { throw new Error('unexpected_side_effect'); };
  const timeout = t.mock.method(globalThis, 'setTimeout', forbidden);
  const interval = t.mock.method(globalThis, 'setInterval', forbidden);
  const fetch = t.mock.method(globalThis, 'fetch', forbidden);
  const clock = fixture();
  assert.deepEqual(clock.diagnostics.snapshot(), INACTIVE);
  assert.equal(clock.diagnostics.observe(metric()), false);
  assert.deepEqual(clock.diagnostics.stop(), INACTIVE);
  assert.deepEqual(clock.diagnostics.reset(), INACTIVE);
  assert.equal(clock.reads, 0);
  assert.equal(timeout.mock.callCount(), 0);
  assert.equal(interval.mock.callCount(), 0);
  assert.equal(fetch.mock.callCount(), 0);
  for (const windowMs of [0, -1, 4000.01, NaN, Infinity, '4000']) {
    assert.throws(() => new InputDiagnostics({ windowMs }), { name: 'RangeError', message: 'invalid_input_options' });
  }
  for (const noFrameMs of [0, -1, NaN, Infinity, '1500']) {
    assert.throws(() => new InputDiagnostics({ noFrameMs }), { name: 'RangeError', message: 'invalid_input_options' });
  }
  assert.throws(() => new InputDiagnostics({ now: 1 }), { name: 'TypeError', message: 'invalid_input_options' });
});

test('start accepts fixed source/rate fields, resets evidence, and rejects invalid inputs atomically', () => {
  const clock = fixture();
  for (const source of ['mic', 'tab', 'system']) {
    for (const inputSampleRate of [null, 8000, 44100, 48000, 384000]) {
      const summary = clock.diagnostics.start({ source, inputSampleRate });
      assert.equal(summary.source, source);
      assert.equal(summary.input_sample_rate, inputSampleRate);
      assert.equal(summary.processed_sample_rate, 16000);
      assert.equal(summary.state, 'warming_up');
      assert.equal(summary.observed_frames, 0);
      clock.diagnostics.observe(metric());
    }
  }
  const baseline = clock.diagnostics.snapshot();
  const reads = clock.reads;
  for (const options of [null, {}, { source: 'device-name', inputSampleRate: 16000 },
    ...[undefined, 0, 7999, 384001, NaN, Infinity, '48000'].map(inputSampleRate => ({ source: 'mic', inputSampleRate }))]) {
    assert.throws(() => clock.diagnostics.start(options), { name: 'TypeError', message: 'invalid_input_start' });
  }
  assert.equal(clock.reads, reads);
  assert.deepEqual(clock.diagnostics.snapshot(), baseline);
});

test('inactive observe validates every metric but returns false for valid summaries', () => {
  const clock = fixture();
  clock.at(NaN);
  assert.equal(clock.diagnostics.observe(metric()), false);
  assert.throws(() => clock.diagnostics.observe({ ...metric(), sample_count: 0 }), metricsError);
  assert.deepEqual(clock.diagnostics.snapshot(), INACTIVE);
  assert.equal(clock.reads, 0);
});

test('no_frames is only active after the injected no-frame deadline', () => {
  const clock = fixture();
  clock.diagnostics.start({ source: 'tab', inputSampleRate: null });
  clock.at(1499.5);
  assert.equal(clock.diagnostics.snapshot().state, 'warming_up');
  clock.at(1500);
  const summary = clock.diagnostics.snapshot();
  assert.equal(summary.state, 'no_frames');
  assert.equal(summary.active, true);
  assert.equal(summary.source, 'tab');
  assert.equal(summary.observed_samples, 0);
  assert.equal(summary.zero_ratio, 0);
  clock.diagnostics.observe(metric());
  assert.equal(clock.diagnostics.snapshot().state, 'warming_up');
  assert.equal(clock.diagnostics.stop().state, 'inactive');
});

test('stalled wins over level states at exactly the frame-gap boundary', () => {
  const clock = ready(metric(3200, 1, 1, 0, 3200));
  assert.equal(clock.diagnostics.snapshot().state, 'clipping');
  clock.at(5299.9);
  assert.equal(clock.diagnostics.snapshot().state, 'clipping');
  clock.at(5300);
  assert.equal(clock.diagnostics.snapshot().state, 'stalled');
  clock.at(10000);
  const expired = clock.diagnostics.snapshot();
  assert.equal(expired.state, 'stalled');
  for (const key of ['observed_frames', 'observed_samples', 'window_audio_ms', 'rms', 'peak', 'zero_ratio', 'clip_ratio']) {
    assert.equal(expired[key], 0);
  }
});

test('warm-up requires elapsed time and real processed samples, not a full window at every poll', () => {
  const clock = fixture();
  clock.diagnostics.start({ source: 'mic', inputSampleRate: 16000 });
  for (let i = 0; i < 200; i++) {
    clock.at(i * 20);
    clock.diagnostics.observe(metric());
  }
  assert.equal(clock.diagnostics.snapshot().state, 'warming_up');
  clock.at(4001);
  const readySummary = clock.diagnostics.snapshot();
  assert.equal(readySummary.window_audio_ms, 3980);
  assert.equal(readySummary.state, 'signal_present');
  clock.at(4250);
  assert.equal(clock.diagnostics.snapshot().state, 'signal_present');

  const sparse = fixture();
  sparse.diagnostics.start({ source: 'mic', inputSampleRate: 16000 });
  sparse.diagnostics.observe(metric());
  sparse.at(4000);
  sparse.diagnostics.observe(metric());
  assert.equal(sparse.diagnostics.snapshot().state, 'warming_up');
  const burst = fixture();
  burst.diagnostics.start({ source: 'mic', inputSampleRate: 16000 });
  for (let i = 0; i < 20; i++) burst.diagnostics.observe(metric(3200));
  assert.equal(burst.diagnostics.snapshot().state, 'warming_up');
});

test('rolling levels use sample-weighted energy and actual sample-count ratios', () => {
  const clock = fixture();
  clock.diagnostics.start({ source: 'system', inputSampleRate: 96000 });
  clock.diagnostics.observe(metric(1, 1, 1, 0, 1));
  clock.diagnostics.observe(metric(3, 0, 0, 3));
  const summary = clock.diagnostics.snapshot();
  assert.equal(summary.observed_frames, 2);
  assert.equal(summary.observed_samples, 4);
  assert.equal(summary.window_audio_ms, 0.25);
  assert.equal(summary.rms, 0.5);
  assert.equal(summary.peak, 1);
  assert.equal(summary.zero_ratio, 0.75);
  assert.equal(summary.clip_ratio, 0.25);
  assert.equal(summary.state, 'warming_up');
});

test('sample budget drops whole oldest frames and never exceeds 64000 samples', () => {
  const clock = fixture();
  clock.diagnostics.start({ source: 'mic', inputSampleRate: 16000 });
  clock.diagnostics.observe(metric(3200, 1, 1, 0, 3200));
  for (let i = 0; i < 20; i++) clock.diagnostics.observe(metric(3200));
  let summary = clock.diagnostics.snapshot();
  assert.equal(summary.observed_samples, 64000);
  assert.equal(summary.observed_frames, 20);
  assert.equal(summary.clip_ratio, 0);
  assert.equal(summary.peak, 0.25);
  clock.diagnostics.observe(metric(1));
  summary = clock.diagnostics.snapshot();
  assert.equal(summary.observed_samples, 60801);
  assert.equal(summary.observed_frames, 20);
  assert.ok(summary.window_audio_ms < 4000);
});

test('frame record cap is 256 even for single-sample frames', () => {
  const clock = fixture();
  clock.diagnostics.start({ source: 'mic', inputSampleRate: null });
  for (let i = 0; i < 300; i++) {
    clock.diagnostics.observe(i < 44 ? metric(1, 1, 1, 0, 1) : metric(1));
    assert.ok(clock.diagnostics.snapshot().observed_frames <= 256);
  }
  const summary = clock.diagnostics.snapshot();
  assert.equal(summary.observed_frames, 256);
  assert.equal(summary.observed_samples, 256);
  assert.equal(summary.peak, 0.25);
  assert.equal(summary.clip_ratio, 0);
});

test('wall-clock age is inclusive at 4000ms and stale fields zero after expiry', () => {
  const clock = fixture();
  clock.diagnostics.start({ source: 'tab', inputSampleRate: 48000 });
  clock.diagnostics.observe(metric());
  clock.at(4000);
  assert.equal(clock.diagnostics.snapshot().observed_samples, 320);
  clock.at(4000.01);
  const expired = clock.diagnostics.snapshot();
  assert.equal(expired.state, 'stalled');
  assert.equal(expired.observed_samples, 0);
  assert.equal(expired.observed_frames, 0);
  assert.equal(expired.rms, 0);
  assert.equal(expired.peak, 0);
  assert.equal(expired.zero_ratio, 0);
  assert.equal(expired.clip_ratio, 0);
});

test('custom shorter windows and no-frame thresholds preserve both hard bounds', () => {
  const clock = fixture({ windowMs: 1000, noFrameMs: 500 });
  clock.diagnostics.start({ source: 'mic', inputSampleRate: 8000 });
  clock.at(500);
  assert.equal(clock.diagnostics.snapshot().state, 'no_frames');
  for (let i = 0; i < 5; i++) clock.diagnostics.observe(metric(3200));
  clock.at(1000);
  clock.diagnostics.observe(metric(1));
  const summary = clock.diagnostics.snapshot();
  assert.equal(summary.state, 'signal_present');
  assert.equal(summary.observed_samples, 12801);
  assert.ok(summary.window_audio_ms <= 1000);
  clock.at(1500);
  assert.equal(clock.diagnostics.snapshot().state, 'stalled');
  const tiny = fixture({ windowMs: 1 });
  tiny.diagnostics.start({ source: 'mic', inputSampleRate: null });
  tiny.diagnostics.observe(metric(3200));
  tiny.at(1);
  const dropped = tiny.diagnostics.snapshot();
  assert.equal(dropped.observed_samples, 0);
  assert.equal(dropped.observed_frames, 0);
  assert.equal(dropped.state, 'warming_up');
});

test('candidate level states use clipping/zero/near/low/signal priority and exact boundaries', () => {
  const cases = [
    [metric(3200, 1, 1, 0, 32), 'clipping'],
    [metric(3200, 0.00001, 1, 0, 32), 'clipping'],
    [metric(3200, 0.25, 1, 0, 31), 'signal_present'],
    [metric(3200, 0, 0, 3200), 'all_zero'],
    [metric(3200, 1 / 32768), 'near_silence'],
    [metric(3200, 0.0001), 'low_level'],
    [metric(3200, 0.004999999), 'low_level'],
    [metric(3200, 0.005), 'signal_present'],
    [metric(3200, 0.8), 'signal_present'],
  ];
  for (const [values, expected] of cases) {
    const clock = ready(values);
    assert.equal(clock.diagnostics.snapshot().state, expected);
  }
  const warming = fixture();
  warming.diagnostics.start({ source: 'mic', inputSampleRate: 16000 });
  warming.diagnostics.observe(metric(3200, 1, 1, 0, 3200));
  assert.equal(warming.diagnostics.snapshot().state, 'warming_up');
});

test('invalid metrics have a fixed error and cannot mutate records, totals, expiry or clock guard', () => {
  const clock = fixture();
  clock.diagnostics.start({ source: 'mic', inputSampleRate: 48000 });
  clock.at(10);
  clock.diagnostics.observe(metric());
  const baseline = clock.diagnostics.snapshot();
  const invalid = [null, undefined, [], 1, 'metrics',
    { ...metric(), extra: 'device/session/token must not survive' },
    { ...metric(), [Symbol('extra')]: true },
    ...[0, -1, 3201, 1.5, NaN, Infinity, '320'].map(sample_count => ({ ...metric(), sample_count })),
    ...[-1, 1.01, NaN, Infinity, -Infinity, '0.2'].map(rms => ({ ...metric(), rms })),
    ...[-1, 1.01, NaN, Infinity, -Infinity, '0.2'].map(peak => ({ ...metric(), peak })),
    ...[-1, 321, 0.5, NaN, Infinity, '0'].map(zero_samples => ({ ...metric(), zero_samples })),
    ...[-1, 321, 0.5, NaN, Infinity, '0'].map(clipped_samples => ({ ...metric(), clipped_samples })),
    metric(320, 0.2, 0.1), metric(320, 0, 0.1), metric(320, 0, 0),
    metric(320, 0.1, 0.1, 320), metric(320, 0.1, 1, 320, 1),
    metric(320, 0.2, 32759 / 32768, 0, 1), metric(320, 0.1, 0.1, 200, 200),
  ];
  const missing = metric();
  delete missing.peak;
  invalid.push(missing, Object.create(metric()));
  let getterReads = 0;
  const accessor = metric();
  Object.defineProperty(accessor, 'rms', { get() { getterReads++; throw new Error('private_content'); } });
  invalid.push(accessor, new Proxy({}, { ownKeys() { throw new Error('private_content'); } }));
  const reads = clock.reads;
  clock.at(100000);
  for (const values of invalid) assert.throws(() => clock.diagnostics.observe(values), metricsError);
  assert.equal(getterReads, 0);
  assert.equal(clock.reads, reads);
  clock.at(10);
  assert.deepEqual(clock.diagnostics.snapshot(), baseline);
});

test('valid metric edge cases include zero, unity, minimum counts and exact clipping peak', () => {
  const clock = fixture();
  clock.diagnostics.start({ source: 'mic', inputSampleRate: 16000 });
  for (const values of [metric(1, 0, 0, 1), metric(3200, 1, 1, 0, 3200),
    metric(1, 32760 / 32768, 32760 / 32768, 0, 1),
    Object.assign(Object.create(null), metric(1, 1 / 32768))]) {
    assert.equal(clock.diagnostics.observe(Object.freeze(values)), true);
  }
  assert.equal(clock.diagnostics.snapshot().observed_frames, 4);
});

test('clock must be finite nonnegative and nondecreasing; all failures are atomic fixed RangeErrors', () => {
  for (const operation of ['start', 'observe', 'snapshot']) {
    for (const badTime of [NaN, Infinity, -Infinity, -1, 99, '100', undefined, null]) {
      const clock = fixture();
      clock.at(100);
      clock.diagnostics.start({ source: 'mic', inputSampleRate: 48000 });
      clock.diagnostics.observe(metric());
      const baseline = clock.diagnostics.snapshot();
      clock.at(badTime);
      assert.throws(() => {
        if (operation === 'start') clock.diagnostics.start({ source: 'tab', inputSampleRate: null });
        else if (operation === 'observe') clock.diagnostics.observe(metric(3200));
        else clock.diagnostics.snapshot();
      }, clockError);
      clock.at(100);
      assert.deepEqual(clock.diagnostics.snapshot(), baseline);
    }
  }
  const invalidInitial = fixture();
  invalidInitial.at(NaN);
  assert.throws(() => invalidInitial.diagnostics.start({ source: 'mic', inputSampleRate: null }), clockError);
  assert.deepEqual(invalidInitial.diagnostics.snapshot(), INACTIVE);
  const throwing = new InputDiagnostics({ now() { throw new Error('never disclose external time/device label'); } });
  assert.throws(() => throwing.start({ source: 'mic', inputSampleRate: null }), clockError);
});

test('stop/reset erase every statistic and source; a restart cannot continue a prior capture', () => {
  for (const method of ['stop', 'reset']) {
    const clock = ready(metric(3200, 1, 1, 0, 3200));
    assert.equal(clock.diagnostics.snapshot().state, 'clipping');
    clock.at(NaN);
    const reads = clock.reads;
    assert.deepEqual(clock.diagnostics[method](), INACTIVE);
    assert.deepEqual(clock.diagnostics.snapshot(), INACTIVE);
    assert.equal(clock.diagnostics.observe(metric()), false);
    assert.equal(clock.reads, reads);
    clock.at(3999);
    assert.throws(() => clock.diagnostics.start({ source: 'tab', inputSampleRate: null }), clockError);
    clock.at(4000);
    const restart = clock.diagnostics.start({ source: 'tab', inputSampleRate: null });
    assert.equal(restart.source, 'tab');
    assert.equal(restart.observed_samples, 0);
    assert.equal(restart.elapsed_ms, 0);
    clock.at(5500);
    assert.equal(clock.diagnostics.snapshot().state, 'no_frames');
  }
});

test('summaries are fresh fixed-shape JSON and caller PCM/metrics/arrays are not referenced', () => {
  const clock = fixture();
  clock.diagnostics.start({ source: 'mic', inputSampleRate: 48000, deviceId: 'discard-this' });
  const pcm = new Int16Array([0, -32768, 1]);
  const values = measurePcm16(pcm);
  const measured = { ...values };
  clock.diagnostics.observe(values);
  const baseline = clock.diagnostics.snapshot();
  pcm.fill(0);
  assert.deepEqual(values, measured);
  Object.assign(values, metric(3200, 0, 0, 3200), { pcm, text: 'not-retained', token: 'not-retained' });
  assert.deepEqual(clock.diagnostics.snapshot(), baseline);
  const first = clock.diagnostics.snapshot();
  assert.deepEqual(Object.keys(first), SUMMARY_KEYS);
  assert.deepEqual(JSON.parse(JSON.stringify(first)), first);
  first.source = 'caller-label';
  first.observed_samples = -100;
  first.limitations.push('caller-mutation');
  const second = clock.diagnostics.snapshot();
  assert.notEqual(first, second);
  assert.notEqual(first.limitations, second.limitations);
  assert.deepEqual(second, baseline);
  assert.deepEqual(second.limitations, LIMITATIONS);
  assert.deepEqual(Reflect.ownKeys(clock.diagnostics), []);
  assert.equal(JSON.stringify(clock.diagnostics), '{}');
});

test('generated PCM chunk partitions preserve weighted levels, counts and ratios without a PBT dependency', () => {
  for (let seed = 1; seed <= 80; seed++) {
    const next = random(seed);
    const pcm = new Int16Array(1 + next() % 3200);
    for (let i = 0; i < pcm.length; i++) {
      pcm[i] = i % 17 === 0 ? 0 : i % 23 === 0 ? -32768 : (next() % 65536) - 32768;
    }
    const expected = measurePcm16(pcm);
    for (let partition = 0; partition < 3; partition++) {
      const clock = fixture();
      clock.diagnostics.start({ source: 'system', inputSampleRate: null });
      let offset = 0;
      while (offset < pcm.length) {
        const size = partition === 0 ? pcm.length : 16 + next() % (partition === 1 ? 99 : 501);
        const end = Math.min(pcm.length, offset + size);
        clock.diagnostics.observe(measurePcm16(pcm.subarray(offset, end)));
        offset = end;
      }
      const actual = clock.diagnostics.snapshot();
      assert.equal(actual.observed_samples, expected.sample_count);
      close(actual.rms, expected.rms);
      assert.equal(actual.peak, expected.peak);
      assert.equal(actual.zero_ratio, expected.zero_samples / expected.sample_count);
      assert.equal(actual.clip_ratio, expected.clipped_samples / expected.sample_count);
    }
  }
});

test('generated rolling traces agree with an independent whole-frame sample/age reference window', () => {
  for (let seed = 1; seed <= 12; seed++) {
    const next = random(seed);
    const clock = fixture();
    clock.diagnostics.start({ source: 'tab', inputSampleRate: 44100 });
    let timestamp = 0;
    let reference = [];
    for (let step = 0; step < 240; step++) {
      timestamp += step % 71 === 70 ? 5000 : next() % 81;
      clock.at(timestamp);
      const pcm = new Int16Array(1 + next() % 3200);
      for (let i = 0; i < pcm.length; i++) {
        pcm[i] = i % 29 === 0 ? 0 : i % 37 === 0 ? 32767 : (next() % 65536) - 32768;
      }
      clock.diagnostics.observe(measurePcm16(pcm));
      reference.push({ timestamp, pcm });
      reference = reference.filter(frame => timestamp - frame.timestamp <= 4000);
      while (reference.length > 256 || reference.reduce((count, frame) => count + frame.pcm.length, 0) > 64000) {
        reference.shift();
      }
      const actual = clock.diagnostics.snapshot();
      const retained = reference.flatMap(frame => [...frame.pcm]);
      let sumSquares = 0;
      let maximum = 0;
      let zeros = 0;
      let clips = 0;
      for (const sample of retained) {
        sumSquares += sample ** 2;
        maximum = Math.max(maximum, Math.abs(sample));
        if (sample === 0) zeros++;
        if (Math.abs(sample) >= 32760) clips++;
      }
      assert.equal(actual.observed_frames, reference.length);
      assert.equal(actual.observed_samples, retained.length);
      assert.equal(actual.window_audio_ms, retained.length / 16);
      close(actual.rms, Math.sqrt(sumSquares / retained.length) / 32768);
      assert.equal(actual.peak, maximum / 32768);
      assert.equal(actual.zero_ratio, zeros / retained.length);
      assert.equal(actual.clip_ratio, clips / retained.length);
      assert.ok(actual.observed_frames <= 256);
      assert.ok(actual.observed_samples <= 64000);
    }
  }
});
