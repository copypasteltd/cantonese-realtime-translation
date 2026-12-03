# Numeric input diagnostics｜v1 code contract

> CODE BUILD ONLY. This describes implemented browser-client source and synthetic/mock tests. No service, browser, microphone, system audio, actual model, native SDK/application or container was started. It is not evidence of real-device sound, permissions, speech, recognition quality or timing.

## Observation boundary, not another capture mode

The diagnostic observer receives numeric summaries of the **already converted PCM16LE mono16kHz** used by the existing explicit capture/upload path. It does not request permission, select a device, start a new source, play sound, save audio, call an inference provider or add a server endpoint. A viewer cannot activate or read this local capture state through session snapshots.

The new module retains no PCM arrays/buffers, device labels/IDs, account/session/track identifiers, transcripts, credentials or arbitrary error payloads. It retains bounded scalar frame summaries only. The existing upload pipeline still has its own separately bounded PCM buffers and server usage semantics; adding diagnostics does not remove or extend those existing buffers. “No diagnostic PCM retention” must not be read as “no audio anywhere in the capture pipeline.”

The input_sample_rate field is the caller’s AudioContext/conversion-context rate, **not proof of hardware sampling rate**. All level measurements are post-conversion. They cannot compare raw versus processed signal, diagnose low-frequency interference, prove a physical device is muted, infer permission failure, detect speech, or identify whether the intended meeting source was selected.

## Pure numeric module

[InputDiagnostics and measurePcm16](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/audio/src/input-diagnostics.mjs>) have no I/O, timer, permission, storage or network dependency. Construction does not even sample the clock. Public exports are exactly:

```text
measurePcm16(Int16Array) -> {sample_count,rms,peak,zero_samples,clipped_samples}
new InputDiagnostics({now,windowMs=4000,noFrameMs=1500})
start({source:"mic"|"tab"|"system",inputSampleRate:null|8000..384000})
observe(metrics) -> boolean
snapshot() -> fixed report
stop() / reset() -> cleared inactive report
```

A frame must contain1..3200Int16samples. measurePcm16 temporarily computes RMS as sqrt(mean(sample²))/32768, peak as max(abs(sample))/32768, exact zero count and near-full-scale count abs(sample)≥32760. It neither changes nor retains its input. The threshold is a diagnostic candidate, not calibrated analogue clipping detection.

observe accepts exactly those five own data properties; accessors, unknown/symbol keys, coercible strings, nonfinite or inconsistent values reject before any mutation. Count bounds,0≤rms≤peak≤1, zero/clipped count consistency and clipping peak are validated. Invalid metrics throw only fixed TypeError invalid_input_metrics; invalid PCM throws invalid_input_samples. A valid observe while inactive returns false without clock/storage changes.

The injected clock must produce finite nonnegative nondecreasing values. Clock failure throws fixed RangeError invalid_input_clock before changing retained evidence. start resets prior state only after valid configuration/time. stop/reset clear source, timing, accumulated warm-up scalar and all retained records without consulting the clock.

## Bounded window and candidate state

The default window retains at most256whole-frame scalar records,64000processed samples and frames no older than4000ms. Custom windowMs may be smaller but not larger; its sample budget is floor(windowMs×16). Trimming drops whole oldest frames, so observed audio can be shorter than the nominal window. A frame larger than a custom window’s entire sample budget is not retained. No partial-frame estimate is invented.

RMS is sample-weighted across retained summaries; peak is their maximum, ratios use retained sample counts. observed_frames and observed_samples describe the current retained window, **not lifetime totals**. When records age out, their numeric fields are zeroed. Warm-up separately uses elapsed time and a saturating cumulative processed-sample scalar; this avoids remaining perpetually in warm-up merely because a between-frame poll trimmed an old frame.

Default candidate-state priority:

| State | Observation, not diagnosis |
|---|---|
| inactive | No active observer; source/statistics cleared |
| warming_up | Not yet4000ms elapsed and4000ms processed audio, or no retained samples |
| no_frames | Active observer has never received a frame for at least1500ms |
| stalled | A frame was previously observed but none arrived for at least1500ms |
| clipping | After warm-up, retained abs(sample)≥32760 ratio≥0.01 |
| all_zero | After warm-up, every retained sample equals zero |
| near_silence | After warm-up, retained RMS<0.0001 |
| low_level | After warm-up, retained RMS<0.005 |
| signal_present | Remaining retained level; does not establish useful speech |

No-frame/stalled checks take priority over level classification. Background browser throttling, suspended contexts, stopped sources, transport/CPU delays or actual silence may require different investigation; these states do not automatically identify their cause or restart anything. The warm-up and thresholds are candidate defaults, not a validated four-second speech-readiness test.

## Fixed report and privacy

```text
{schema_version:1,active,source,state,input_sample_rate,processed_sample_rate:16000,
 elapsed_ms,window_audio_ms,observed_frames,observed_samples,
 rms,peak,zero_ratio,clip_ratio,
 limitations:["post_conversion_only","not_speech_detection","not_permission_diagnosis"]}
```

Reports are fresh detached JSON-safe values. Inactive reports have source:null, input_sample_rate:null, zero counters/levels/time and processed_sample_rate16000. The observer accepts only fixed source names, never caller-supplied free text. It does not serialize stored PCM or expose the internal records. Numeric-only reports can still describe activity and should not be treated as anonymous telemetry; no remote telemetry or persistence was added here.

## Capture/worklet lifecycle

The [worklet](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/audio/src/capture-processor.mjs>) computes each emitted processed-frame summary before transferring its existing PCM buffer. The shared [capture lifecycle](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/audio/src/audio.mjs>) accepts the numeric metrics (with a transient compatibility measurement for legacy sample messages), verifies the frame count and updates the observer only while capture is active.

With an explicit onDiagnostics callback, observation starts only after worklet loading and AudioContext resume succeed. One250ms timer emits numeric snapshots so no-frame/stalled can be observed without new samples; the pure module itself owns no timer. Without the callback there is no diagnostic timer. Timers and observer state are synchronously cleared on stop, source failure or diagnostic failure. A startup first/second clock read failure cannot install an empty interval or stop otherwise valid authorized capture.

Diagnostic validation/clock failures retire only the optional observer and return inactive state; audio upload remains governed by the existing capture/transport guards. Observer callback exceptions are contained. stop reserves its promise before callbacks, making reentrant stop return the same cleanup operation. It stops physical tracks before awaits, clears diagnostics immediately, allows the existing final PCM flush, and suppresses samples after the worklet’s stopped acknowledgment or flush timeout. No diagnostic timer survives that terminal boundary.

A source ending while initialization awaits cannot establish new active diagnosis. Scoped application callbacks reject late reports from stopped/superseded runs. Stop/reset does not claim a native/browser source has completed teardown merely because a numerical observer is inactive.

## Web and extension integration

Web uses an owner-container status with visible fixed Chinese interpretation, numeric levels/window and an explicitly labelled audio-context rate (or unknown). It stores only derived transient display text, not the original report. Current CaptureController callbacks are limited to authorized requesting/preflight/connecting/recording phases; scope changes, stop, logout, errors, drain, release and pagehide clear the text synchronously. Viewer routes remove the owner container. No extra HTTP request or diagnostic permission/control was introduced.

Extension keeps one latest report per current mic/tab slot, never a report history. Offscreen callbacks reconstruct a strict primitive whitelist pinned to the actual slot source; malformed/inactive reports clear an old report rather than preserving stale signal. Stop clears before awaiting drain. The service worker independently sanitizes source reports and binds them to the current authentication/workspace/session/track context. It does not spread arbitrary offscreen metadata or store diagnostic reports in session/local storage. The sidepanel revalidates and renders fixed text with textContent; no new message proxy, upload endpoint or refresh timer was added.

Extension/client whitelists enforce the4000ms/256frames/64000samples bounds and rate/level/count consistency. They do not establish that an isolated producer truly measured a physical source. A stopped or mismatched run cannot be relabelled into a later authentication context. Numeric diagnostics are not included in caption-history events or server transcript exports.

## Separate output-format profile

Six clients now opt into a [versioned output-format descriptor](<audio-output-profile-v1.md>) and readonly source-specific processing-chain disclosure. That handshake does not change this numeric observer/report, add a configurable DSP profile or certify hardware/settings/speech. Existing browser permission preparation/preflight may precede ready; the new gate prevents transport readiness/upload before a matched descriptor. Native equal-feature diagnostics and full layered analysis remain unfinished.

## Evidence and unfinished requirements

- [22 module tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/audio/test/input-diagnostics.test.mjs>):strict numeric validation, thresholds, bounds, expiry, clock behavior, detachment, generated partitions and rolling reference traces.
- [12 lifecycle/worklet tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/audio/test/diagnostic-lifecycle.test.mjs>):fake AudioContext/worklet, no diagnostics before resume, flush/stop, reentrant callbacks, initialization/live clock failure, no late revival.
- [16 Web tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/web/input-diagnostics.test.mjs>):pure controller and full-script VM/strict DOM fixtures, scope/phase clear, bounded formatter, viewer isolation and no new network/timer side effects.
- [17 extension tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/input-diagnostics.test.mjs>):mock source slots, whitelist/status binding, stop/logout/workspace/session races, invalid/late reports and sidepanel text.

These67test methods use synthetic PCM, fake clocks and browser objects. They are not real audio, permission, worklet scheduling, UI accessibility/appearance, long-running performance or acoustic quality evidence.

Source-specific neural VAD, useful-speech detection, low-frequency/interference analysis, independently configurable processing profiles, native equal-feature diagnostics, network/ASR/MT full-layer diagnosis, explicit diagnostic consent/recording policy, raw/processed/server three-stage short replay with TTL and owner permissions, and actual authorised input validation remain unfinished. CAP-009 replay remains unimplemented; this numeric observer does not silently implement it by retaining or playing audio.
