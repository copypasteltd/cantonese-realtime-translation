export const AUDIO_PROFILE_ID = 'cav1-pcm16le-mono16k-v1';

const PROFILE = Object.freeze({
  id: AUDIO_PROFILE_ID,
  schema_version: 1,
  sample_rate: 16000,
  channels: 1,
  sample_format: 's16le',
  max_frame_samples: 3200,
  scope: 'output_format_only_not_capture_attestation',
});
const PROFILE_KEYS = Object.keys(PROFILE);
const mismatch = () => Object.assign(new TypeError('audio_profile_mismatch'), {code: 'audio_profile_mismatch'});

/** Fresh output-format declaration; never an assertion about capture or quality. */
export function audioProfileDescriptor() {
  return {...PROFILE};
}

/** Read only own data descriptors, without coercion or invoking body accessors. */
export function validateReadyAudioProfile(ready, requestedId = null) {
  try {
    if (requestedId !== null && requestedId !== AUDIO_PROFILE_ID) throw mismatch();
    if (ready === null || typeof ready !== 'object' || Array.isArray(ready)) throw mismatch();
    const field = Object.getOwnPropertyDescriptor(ready, 'audio_profile');
    if (!field) {
      if (requestedId === null && !('audio_profile' in ready)) return null;
      throw mismatch();
    }
    if (requestedId === null || !Object.hasOwn(field, 'value')) throw mismatch();
    const profile = field.value;
    if (profile === null || typeof profile !== 'object' || Array.isArray(profile)) throw mismatch();
    const descriptors = Object.getOwnPropertyDescriptors(profile);
    if (Reflect.ownKeys(descriptors).length !== PROFILE_KEYS.length) throw mismatch();
    for (const key of PROFILE_KEYS) {
      const descriptor = descriptors[key];
      if (!descriptor || !Object.hasOwn(descriptor, 'value') || descriptor.value !== PROFILE[key]
          || (typeof PROFILE[key] === 'number' && !Number.isInteger(descriptor.value))) throw mismatch();
    }
  } catch {
    throw mismatch();
  }
  return audioProfileDescriptor();
}

/** Static source-only disclosure. No clocks, I/O, settings, devices, or PCM. */
export function describeCaptureProcessing(source = 'mic') {
  if (source !== 'mic' && source !== 'tab' && source !== 'system') throw new TypeError('invalid_capture_source');
  return Object.freeze({
    output_profile_id: AUDIO_PROFILE_ID,
    processing_revision: 'browser-weighted-area-v1',
    source,
    conversion: 'weighted_area_no_calibrated_antialias_guarantee',
    channel_mix: 'arithmetic_mean',
    enhancement: source === 'mic' ? 'browser_aec_ns_requested_agc_disabled_unverified' : 'browser_source_processing_unspecified',
    evidence: 'source_only_not_runtime_verified',
    speech_detection: false,
  });
}
