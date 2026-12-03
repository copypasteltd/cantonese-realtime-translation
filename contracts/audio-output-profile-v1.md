# Versioned audio output profile | v1 source contract

> T05 partial source delivery, CODE BUILD ONLY. This is output-format negotiation plus readonly local processing-chain disclosure, NOT a calibrated capture/DSP preset or full layered diagnosis. No listener, real provider/model, microphone/system audio, browser, native SDK/compiler/App, install, container/WSL or real network was run. Four native targets remain not_built.

## Output format, not capture attestation

The frozen ID is `cav1-pcm16le-mono16k-v1`. It names existing CAV1 payload semantics only: PCM16 little-endian, one channel,16000Hz output and at most3200samples per complete admitted frame. A server acknowledgement cannot prove the client truly captured that format, the intended source, actual hardware rate, enhancement settings, useful speech or audio/model quality.

The3200sample/200ms descriptor value is the protocol admission ceiling. Existing ready.max_batch_ms remains100and existing client framing stays unchanged: browser20ms, Windows/Android/iOS bounded100ms and macOS20ms. Short final flushes remain possible. This slice does not change PCM bytes, mix/resampler algorithms, VAD, frame accounting, seq/PTS, checksum/dedup, renewal, replay or billing. In particular there is no new gain/noise filter, neural VAD, low-frequency analysis, raw-audio recording or playback.

## Authenticate and ready

Initial authenticate may add `audio_profile:"cav1-pcm16le-mono16k-v1"`. Its allowed key sets are exactly legacy type/protocol/token, plus replay, plus profile, or plus both. Explicit null/Boolean/object/empty/malformed/unbounded/non-ASCII IDs reject with fixed authentication_required. A well-formed unsupported ID returns fixed audio_profile_unsupported only after normal token/origin/current authorization. Neither error reflects arbitrary supplied content.

Shape validation precedes mutations. Supported-ID validation precedes server start/reap, prior-connection superseding, lease updates, provider opening and worker creation. Reaping can expire or revoke the initially read row, so the server rereads that same token/state and rechecks authorization AFTER reap and BEFORE touching prior connections. Invalid-profile attempts cannot supersede a valid stream or admit queued binary audio. No metadata is persisted to tracks/history/exports/usage. Connection-only profile state is retired on disconnect.

Requested known profiles receive exactly this detached descriptor within stream.ready:

```json
{"id":"cav1-pcm16le-mono16k-v1","schema_version":1,"sample_rate":16000,"channels":1,"sample_format":"s16le","max_frame_samples":3200,"scope":"output_format_only_not_capture_attestation"}
```

The descriptor has exactly7fields. Strings are exact, numeric values must have the required actual type/value, and missing/extra/coerced/Boolean values reject in the declared source validators. Copies are detached constants, not retained untrusted metadata. Existing native JSON parser duplicate-key/number-spelling normalization is explicitly unexecuted and is not certified by Python tests. Windows additionally checks raw integer lexemes/duplicate fields; Swift/Kotlin existing parser lexical limitations remain noted in source. JS JSON parsing likewise is not a raw duplicate-key forensic validator.

GET /v1/capabilities adds audio_profile_negotiation:true and audio_profiles:[descriptor]. Format support is independent of provider readiness: it does not turn ready/provider_ready/streaming_asr true or authorize capture/inference. Reauthentication cannot change/renegotiate the profile. No automatic fallback, reconnect or new epoch is introduced.

## Compatibility and fail-closed client gate

Old clients that omit audio_profile keep the exact legacy ready shape with NO descriptor. Generic AudioStreamClient defaults audioProfile:null for explicit legacy use; invalid constructor IDs reject before URL/socket/timer activity. The six product clients opt into the frozen ID. A requested-but-missing descriptor is an incompatibility, not a reason to pretend legacy support. An unsolicited descriptor for an opt-out JS client also fails closed.

New clients validate BEFORE marking transport ready, accepting/pumping PCM, resolving successful connection, installing ready-phase heartbeat/renew timers or dispatching native capture callbacks. Missing/wrong/extra/type-mismatched descriptor produces fixed audio_profile_mismatch (or the existing protocol failure path) and full terminal queue/timer/socket cleanup. Already queued JS PCM cannot upload before success; it is discarded on failure. Existing transport-specific UI mappings may show generic stream errors rather than new profile-specific wording.

Do not infer that every physical source always starts after ready. Native upload starts are already downstream of awaited connect; the extension may hold an authorized prepared stream, and Web existing permission/preflight capture and bounded buffering can occur before the socket is ready. Those permission/preflight paths were NOT changed. The common guarantee here is no profile-negotiated transport readiness/PCM upload before successful validation, not a global ban on authorized preparation/capture. Existing source authorization, stop/revoke and failure cleanup remain authoritative.

Profile and optional same-lease repair are independent: legacy/profile/replay/both combinations are tested. Repair still requires its separate server flag/handshake and retains all prior limits; profile support neither enables repair nor claims disconnect/lossless recovery.

## Readonly local processing disclosure

All six clients show fixed pre-Start text, not a settings editor, dynamic capability probe or remote attestation. No device ID/label, account/track identity, PCM or transcript is placed in the profile. The pure JS describeCaptureProcessing returns8fixed fields: output_profile_id,processing_revision,source,conversion,channel_mix,enhancement,evidence,speech_detection:false. It performs no I/O, clock, permission, timer or storage action.

| Client | Existing source chain disclosed, not runtime verified |
|---|---|
| Web/extension | Browser channel arithmetic mean and continuous weighted-area resampling (`browser-weighted-area-v1`), with no calibrated anti-alias guarantee. Mic AEC/NS are REQUESTED and AGC requested off, not confirmed applied. Tab/system platform processing is unspecified. No application speech detection. |
| Windows | Selected WASAPI shared mic/render-loopback endpoint; arithmetic mean, radius16 windowed-sinc converter and explicit PCM16LE16k output. Platform enhancement unspecified; no explicit app AEC/NS/AGC/VAD/denoise. |
| macOS | Arithmetic mean into AVAudioConverter normal-prime,16k output and explicit LE encoding; AVAudioEngine/ScreenCaptureKit source paths remain separate. Platform enhancement unspecified; no app VAD/denoise. |
| Android | AudioRecord MIC requests mono16k PCM16, direct explicit LE output. No app resampler or explicit AEC/NS/AGC/VAD. Platform processing unspecified; request format is not hardware sampling-rate proof. |
| iOS | AVAudioSession.record/.measurement prefers16k but does not prove hardware rate; AVAudioConverter downmix=true,prime.none into mono16k Int16/explicit LE. No app neural VAD/denoise guarantee. Existing local-only diagnostic mode still discards PCM without upload. |

Static labels do not imply the underlying OS applied all requested settings, SDK ABI compatibility, anti-alias quality, intelligibility or speech/permission readiness. Unknown facts remain unknown. No platform audio/browser setting is changed.

The existing [numeric diagnostics](<numeric-input-diagnostics-v1.md>) are still post-conversion browser-only scalar observations with their own4000ms/64000sample/256record bounds. Their report schema/lifecycle is unchanged. This slice adds no native rolling observer, network/ASR/MT diagnostic telemetry, diagnosis endpoint, signal-based auto-switch/restart, rehearsal session or three-stage audio replay. Displaying a profile does not make numeric levels proof of speech.

## Independent publication

The shared [pure profile module](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/audio/src/audio-profile.mjs>) is published beside the shared stream client in both isolated static clients. [Root build](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/build.mjs>) copies real modules to each dist/shared; thin src/shared and stream-client shims resolve the same packaged public implementation for source tests. Apps do not import another app or its build. The extension sharedRequired whitelist explicitly includes this module, with no new manifest permissions. Four native models remain independent implementations.

## Evidence and remaining T05 work

- [24server methods](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_audio_profiles.py>) use memory SQLite, queued mock WebSockets and denied bind/listen/connect calls. They cover detached descriptors, exact auth sets, unknown/malformed rejection before side effects, provider-not-ready, replay combinations, renewal/no renegotiation, auth revocation, post-reap row expiry/revocation and zero admitted PCM.
- [Pure JS](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/audio/test/audio-profile.test.mjs>) plus [stream-client mocks](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/stream-client/test/audio-profile.test.mjs>) total20new methods; all89shared methods pass. They test no I/O, exact types/keys/accessors, constructor opt-out, fail-before-queued-PCM/ready/timers, compatibility and cleanup.
- [Web7](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/web/audio-profile.test.mjs>) and [extension7](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/audio-profile.test.mjs>) verify actual constructor opt-in with fake sockets, labels/viewer/privacy and source release; the full browser suites total600methods.
- Four sets of20[Windows](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_windows_audio_profile.py>)/[macOS](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_macos_audio_profile.py>)/[Android](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_android_audio_profile.py>)/[iOS](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_ios_audio_profile.py>) methods inspect source and an independent [Python oracle](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/audio_profile_reference.py>), not native parsers. [10oracle tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_audio_profile_reference.py>) include generated malformed profiles and prequeued order/terminal properties.
- [2cross-wire tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/boundaries/audio-profile-wire.test.mjs>) send actual JS authenticate controls through [the no-socket Python manager fixture](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/boundaries/audio_profile_wire_fixture.py>) and feed ready responses back into JS. No PCM is admitted into the server/provider; only synthetic client queued buffers are observed.

These150new feature methods are not150accepted product requirements; an additional ledger guard preserves incomplete work. Limited source review reported no open finding. Owner review added post-reap reauthorization to preserve prior lease safety. No runtime acoustic, permission, DSP, device, network or model evidence is inferred. Source-specific configurable denoise/gain/frequency profiles, neural VAD, low/weak-speech fallback, useful-speech and low-frequency/interference diagnosis, native equal-feature diagnostics, isolated rehearsal, consent/TTL-governed three-stage short replay and real quality/performance/platform acceptance remain unfinished. T05 and the [T01–T30 objective](<../docs/remediation-status.md>) remain partial; product acceptance remains0.
