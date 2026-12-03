const PROCESSED_SAMPLE_RATE = 16000;
const MAX_FRAME_SAMPLES = 3200;
const MAX_RECORDS = 256;
const MAX_WINDOW_MS = 4000;
const CLIPPED_LEVEL = 32760 / 32768;
const METRIC_KEYS = ['sample_count', 'rms', 'peak', 'zero_samples', 'clipped_samples'];
const LIMITATIONS = ['post_conversion_only', 'not_speech_detection', 'not_permission_diagnosis'];

/**
 * Transiently measure one post-conversion PCM16 frame. No input array, view,
 * buffer, text, or device/capture identity is retained in the numeric result.
 */
export function measurePcm16(samples) {
  if (!(samples instanceof Int16Array) || samples.length < 1 || samples.length > MAX_FRAME_SAMPLES) {
    throw new TypeError('invalid_input_samples');
  }
  const sampleCount = samples.length;
  let squares = 0;
  let peak = 0;
  let zeroSamples = 0;
  let clippedSamples = 0;
  for (let i = 0; i < sampleCount; i++) {
    const sample = samples[i];
    const absolute = Math.abs(sample);
    squares += sample * sample;
    if (absolute > peak) peak = absolute;
    if (sample === 0) zeroSamples++;
    if (absolute >= 32760) clippedSamples++;
  }
  return {
    sample_count: sampleCount,
    rms: Math.sqrt(squares / sampleCount) / 32768,
    peak: peak / 32768,
    zero_samples: zeroSamples,
    clipped_samples: clippedSamples,
  };
}

// Read only own data descriptors: accessors, extra keys (including symbols),
// arrays, and inconsistent metrics are rejected before any diagnostics mutation.
function copyMetrics(metrics) {
  let values;
  try {
    if (metrics === null || typeof metrics !== 'object') throw new TypeError();
    const descriptors = Object.getOwnPropertyDescriptors(metrics);
    const keys = Reflect.ownKeys(descriptors);
    if (keys.length !== METRIC_KEYS.length) throw new TypeError();
    values = {};
    for (const key of METRIC_KEYS) {
      const descriptor = descriptors[key];
      if (!descriptor || !Object.hasOwn(descriptor, 'value')) throw new TypeError();
      values[key] = descriptor.value;
    }
  } catch {
    throw new TypeError('invalid_input_metrics');
  }
  const { sample_count: count, rms, peak, zero_samples: zero, clipped_samples: clipped } = values;
  if (!Number.isInteger(count) || count < 1 || count > MAX_FRAME_SAMPLES
      || !Number.isFinite(rms) || !Number.isFinite(peak)
      || rms < 0 || rms > peak || peak > 1
      || !Number.isInteger(zero) || zero < 0 || zero > count
      || !Number.isInteger(clipped) || clipped < 0 || clipped > count
      || zero + clipped > count
      || ((rms === 0 || peak === 0) && zero !== count)
      || (zero === count && (rms !== 0 || peak !== 0))
      || (clipped > 0 && peak < CLIPPED_LEVEL)) {
    throw new TypeError('invalid_input_metrics');
  }
  return values;
}

/**
 * Bounded numeric-only diagnostics of already-converted 16 kHz PCM.
 *
 * The caller owns permission checks, explicit capture start, and any polling.
 * Construction performs no I/O, clock read, or timer setup. This class cannot
 * determine speech, permission status, physical-device health, or the right
 * device. inputSampleRate describes the caller's conversion context only.
 *
 * The rolling window retains at most 256 scalar frame records, at most
 * floor(windowMs * 16) processed samples (never more than 64,000), and frames
 * aged at most windowMs (never more than 4,000 ms). Trimming drops whole oldest
 * frames, never invents a partial frame; a frame larger than a custom window's
 * sample budget is also dropped. Thus window_audio_ms may be below the target.
 *
 * Warm-up needs both windowMs elapsed and windowMs of actually processed audio
 * since start. This cumulative scalar prevents ordinary between-frame polling
 * and whole-frame expiry from restarting warm-up forever. Window counts and
 * levels still report retained evidence only; old/expired evidence is zeroed.
 * Threshold states are candidates, not speech/device/permission guarantees.
 */
export class InputDiagnostics {
  #now;
  #windowMs;
  #noFrameMs;
  #sampleBudget;
  #lastClock = null;
  #active = false;
  #source = null;
  #inputSampleRate = null;
  #startedAt = null;
  #lastFrameAt = null;
  #processedSamples = 0;
  #records = [];
  #windowSamples = 0;

  constructor({ now = () => performance.now(), windowMs = 4000, noFrameMs = 1500 } = {}) {
    if (typeof now !== 'function') throw new TypeError('invalid_input_options');
    if (!Number.isFinite(windowMs) || windowMs <= 0 || windowMs > MAX_WINDOW_MS
        || !Number.isFinite(noFrameMs) || noFrameMs <= 0) {
      throw new RangeError('invalid_input_options');
    }
    this.#now = now;
    this.#windowMs = windowMs;
    this.#noFrameMs = noFrameMs;
    this.#sampleBudget = Math.floor(windowMs * PROCESSED_SAMPLE_RATE / 1000);
  }

  start(options) {
    let source;
    let inputSampleRate;
    try {
      source = options.source;
      inputSampleRate = options.inputSampleRate;
      if (!['mic', 'tab', 'system'].includes(source)
          || (inputSampleRate !== null && (!Number.isFinite(inputSampleRate)
            || inputSampleRate < 8000 || inputSampleRate > 384000))) {
        throw new TypeError();
      }
    } catch {
      throw new TypeError('invalid_input_start');
    }
    const timestamp = this.#readClock();
    this.#clear();
    this.#lastClock = timestamp;
    this.#active = true;
    this.#source = source;
    this.#inputSampleRate = inputSampleRate;
    this.#startedAt = timestamp;
    return this.#summary(timestamp);
  }

  observe(metrics) {
    // Inactive callers get a no-op false; there is no clock read or storage.
    // Metrics are nevertheless always validated, including on this path.
    const copied = copyMetrics(metrics);
    if (!this.#active) return false;
    const timestamp = this.#readClock();
    this.#lastClock = timestamp;
    this.#trimAge(timestamp);
    this.#processedSamples = Math.min(
      this.#windowMs * PROCESSED_SAMPLE_RATE / 1000,
      this.#processedSamples + copied.sample_count,
    );
    this.#lastFrameAt = timestamp;
    if (copied.sample_count <= this.#sampleBudget) {
      while (this.#records.length >= MAX_RECORDS
          || this.#windowSamples + copied.sample_count > this.#sampleBudget) {
        this.#dropOldest();
      }
      this.#records.push({ ...copied, timestamp });
      this.#windowSamples += copied.sample_count;
    }
    return true;
  }

  snapshot() {
    if (!this.#active) return this.#summary(null);
    const timestamp = this.#readClock();
    this.#lastClock = timestamp;
    this.#trimAge(timestamp);
    return this.#summary(timestamp);
  }

  stop() {
    this.#clear();
    return this.#summary(null);
  }

  reset() {
    this.#clear();
    return this.#summary(null);
  }

  #readClock() {
    let timestamp;
    try {
      timestamp = this.#now();
    } catch {
      throw new RangeError('invalid_input_clock');
    }
    if (!Number.isFinite(timestamp) || timestamp < 0
        || (this.#lastClock !== null && timestamp < this.#lastClock)) {
      throw new RangeError('invalid_input_clock');
    }
    return timestamp;
  }

  #clear() {
    this.#active = false;
    this.#source = null;
    this.#inputSampleRate = null;
    this.#startedAt = null;
    this.#lastFrameAt = null;
    this.#processedSamples = 0;
    this.#records = [];
    this.#windowSamples = 0;
  }

  #dropOldest() {
    const oldest = this.#records.shift();
    this.#windowSamples -= oldest.sample_count;
  }

  #trimAge(timestamp) {
    while (this.#records.length && timestamp - this.#records[0].timestamp > this.#windowMs) {
      this.#dropOldest();
    }
  }

  #summary(timestamp) {
    const elapsed = this.#active ? timestamp - this.#startedAt : 0;
    let energy = 0;
    let peak = 0;
    let zero = 0;
    let clipped = 0;
    for (const record of this.#records) {
      energy += record.rms * record.rms * record.sample_count;
      peak = Math.max(peak, record.peak);
      zero += record.zero_samples;
      clipped += record.clipped_samples;
    }
    const samples = this.#windowSamples;
    // Clamp only arithmetic roundoff; validation itself never repairs metrics.
    const rms = samples ? Math.min(peak, Math.sqrt(energy / samples)) : 0;
    const zeroRatio = samples ? zero / samples : 0;
    const clipRatio = samples ? clipped / samples : 0;
    let state = 'inactive';
    if (this.#active) {
      if (this.#lastFrameAt === null) {
        state = elapsed >= this.#noFrameMs ? 'no_frames' : 'warming_up';
      } else if (timestamp - this.#lastFrameAt >= this.#noFrameMs) {
        state = 'stalled';
      } else if (elapsed < this.#windowMs
          || this.#processedSamples < this.#windowMs * PROCESSED_SAMPLE_RATE / 1000
          || samples === 0) {
        state = 'warming_up';
      } else if (clipRatio >= 0.01) {
        state = 'clipping';
      } else if (zeroRatio === 1) {
        state = 'all_zero';
      } else if (rms < 0.0001) {
        state = 'near_silence';
      } else if (rms < 0.005) {
        state = 'low_level';
      } else {
        state = 'signal_present';
      }
    }
    return {
      schema_version: 1,
      source: this.#source,
      state,
      processed_sample_rate: PROCESSED_SAMPLE_RATE,
      input_sample_rate: this.#inputSampleRate,
      elapsed_ms: elapsed,
      window_audio_ms: samples * 1000 / PROCESSED_SAMPLE_RATE,
      observed_frames: this.#records.length,
      observed_samples: samples,
      rms,
      peak,
      zero_ratio: zeroRatio,
      clip_ratio: clipRatio,
      active: this.#active,
      limitations: [...LIMITATIONS],
    };
  }
}
