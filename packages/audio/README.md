# Client audio and numeric input observations

This package contains visitor-side capture lifecycle, PCM16conversion/worklet and an opt-in numeric observer. Importing it does not start capture. Sources still require the application’s explicit permission/Start flow; no server microphone, automatic source fallback or diagnostic playback is introduced.

- [Output profile](<src/audio-profile.mjs>) supplies a detached seven-field format descriptor, strict ready negotiation and fixed readonly browser processing-chain disclosure. No I/O or DSP/settings change; [format is not capture attestation](<../../contracts/audio-output-profile-v1.md>).
- [Audio conversion](<src/audio-core.mjs>) is tested with synthetic samples and partition invariants.
- [Capture lifecycle](<src/audio.mjs>) synchronously stops tracks, bounds flush and isolates late callbacks; no diagnostic callback means no diagnostic timer.
- [InputDiagnostics / measurePcm16](<src/input-diagnostics.mjs>) retain bounded scalar frame summaries, not PCM. Defaults:4s/64000samples/256records,1.5s no-frame threshold. They observe post-conversion level only—not speech, permission or hardware health.
- [Worklet](<src/capture-processor.mjs>) transfers the existing processed PCM frame plus numeric metrics; output remains silent for microphone monitoring. Existing explicit tab playback is a separate application path.

See [numeric diagnostics contract](<../../contracts/numeric-input-diagnostics-v1.md>) for exact schema, candidate thresholds, lifecycle, privacy limits and unfinished replay/diagnostic features.

Tests can run through the product’s code-only check or `node --test packages/audio/test/*.test.mjs`. Synthetic/fake object tests are not evidence of real audio, browser scheduling, quality, permissions or model performance. Current phase does not permit starting sources, services, browsers, models, native SDKs or containers.
