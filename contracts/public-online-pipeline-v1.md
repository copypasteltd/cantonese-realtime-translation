# Public online tracks and volatile partial projection｜v1 code contract

> CODE BUILD ONLY. The public-track → private HTTP → worker-session code is connected and tested in-process with fake recognizers. **No listener, actual model, browser, sound device or native app was started.** No Cantonese online model has been selected/approved/evaluated; true quality, delay, CPU capacity and device acceptance are not claimed.

## Explicit mode and truthful capability

`CAV_ASR_MODE=phrase|online` selects the public API pipeline; default is phrase. Online mode does not select/download a model or bypass [pinned operator approval](<model-asset-policy-v1.md>). The private worker must independently select `sherpa-onnx-online-transducer`, match profile `canto-online-transducer-cpu4-hymt2-stream-terms-v1` and be approved/ready. Public online readiness requires private top-level ready, matching profile, streaming_asr:true, partial_captions:true and phrase_asr:false. The cache is finite and invalidated on processing failure; it is not a continuous uptime guarantee.

Only explicit online mode with positive online health advertises public streaming_asr:true / partial_captions:true. The phase is online-pilot-not-quality-validated. Missing or incompatible health stays not_ready and cannot start new tracks. Phrase mode refuses online-only readiness and has no fallback. The existing local supervisor/preflight still configure Nano phrase mode and now explicitly pin CAV_ASR_MODE=phrase, rather than accidentally inheriting an online environment override. A future online deployment workflow remains unfinished and unauthorized in this phase.

## Public authorization and private lease lifecycle

Existing owner/member collector authorization, exact Origin/credential binding, track epoch, lease generation, retention, concurrency and duration limits remain authoritative. The same public WebSocket authentication and CAV1 ingress are used. Public auth credentials and stream tokens are never forwarded to the private worker; it receives only the fixed service key and its private stream lease.

After public authentication, the API validates active identity/generation before waiting for the ASR slot and again before opening the private stream. The private handle is assigned before the post-await authorization check, so even an identity revoked during open can cancel the returned handle. Only then can stream.ready be sent and capture begin. A failed open never falls back to Nano or invents readiness.

Private transport uses a validated loopback origin, trust_env:false, redirects disabled, fixed paths and key/lease headers, strict UTF-8/JSON, bounded65536-byte responses and a whole-response deadline capped at30s. Known leases are deleted best-effort within2s on failure/cancel. There are no automatic audio or creation retries. If a creation response is lost before its lease is received, the unknown private context can only become unusable by expiry and be swept by subsequent calls/shutdown; no token recovery is invented.

The API cleanup clears the current handle before awaiting DELETE, making overlapping cleanup idempotent. The private manager retains its native capacity until actual work returns even when HTTP cancellation completes earlier. A failed DELETE does not prove that native work stopped; it leaves private bounded expiry/quarantine semantics in effect.

## Frames, admission and recovery limits

Public ingress still commits frame checksum, continuous seq/PTS and unique accepted sample usage atomically, then sends audio.ack with durability volatile-realtime-buffer. It maintains≤2000ms queued audio and grants flow.credit only after the queued frame was processed/removed. The private transport rebuilds an exact CAV1 header from the validated Frame and checks private ACK counters/scope before accepting events.

Public audio.ack means **ingress accepted**, not ASR complete, durable audio or successful translation. Private ACK means the native operation returned and its bounded events validated. These ACK boundaries remain distinct. No raw audio is persisted by this pipeline.

Online streams cannot resume a nonzero public seq/PTS using a fresh private recognizer: authentication rejects online_resume_unavailable before replacing the old connection. Disconnect normally drains already accepted audio, but reconnect does not recreate the lost recognizer state. The client must explicitly start a new track according to the product workflow. This is not disconnect audio-window replay or cross-process exactly-once delivery. Optional [same-connection/lease gap repair](<same-lease-audio-replay-v1.md>) can reuse the still-live context but does not recover a disconnected recognizer. Unconnected track-creation idempotency remains a separate [24hour receipt contract](<creation-idempotency-v1.md>).

## Volatile partial versus durable final

[Online orchestration](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/online_pipeline.py>) accepts only transport-validated events bound to the exact private/public session, track, epoch and profile. It maps native segment IDs to deterministic track/epoch-scoped public IDs. Within a segment, revisions must increase, start time is fixed and end time cannot move backwards. A closed final ID cannot be reused; a next segment cannot overlap the prior final end. Public per-track final count is bounded to10000.

- **asr.partial** replaces one in-memory source row for that live connection. It has no durable cursor/event ID and translated_text:null. It does not insert segments, transcript_history, session_events, human_edits or usage rows.
- **asr.final** is inserted as immutable machine source using the actual source revision, committed before sending the final event or queuing translation. Any active partial is removed. Existing SQLite history/events capture only this durable final and later translation state.
- Terminology is fixed when the public segment first produces text; subsequent edits do not rewrite its queued context. If no text arrives until final, that final fixes the terminology. This is not a claim of exact native segment-start terminology timing.
- Durable final MT uses the independent global MT slot and per-track queue≤3. The default remains final-only. An optional explicit [volatile draft strategy](<draft-translation-v1.md>) can translate repeated-prefix/max-wait candidates, without claiming model-confirmed stability or changing the source-partial schema. A full queue preserves source and records skipped_backpressure; translation failure preserves source and records failed. Successful translation increments overall revision after the source revision, not a fixed2, and cannot overwrite another source revision.

A malformed/failed online operation stops admission, removes the partial, cleans the private lease and emits a fixed terminal error. Already committed final source remains available; a late private result after authorization loss cannot be persisted or returned.

## Snapshot/events projection and browser clients

Authorized session snapshots and every /events response include independent `partial_segments:[...]`: current latest authorized partial per live track, globally bounded by the API track limit and hard projection cap64. It is a **replace-only projection**, not a new durable event type or replayable history. It may change while durable cursor stays unchanged. Empty/missing projection clears prior live rows; scope changes clear both text domains.

Projection rows contain only bounded source identity/text/timing/revision/profile fields and optional asr.partial type; no private lease, auth hash, owner/client metadata or billing. Viewer/member projections retain the same read authorization and are rechecked after awaits. Revoking a viewer invitation prevents its next snapshot/events read; it does not stop another authorized collector.

The shared [event feed](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/session-state/src/event-feed.mjs>) validates a whole envelope before moving cursor/value; it keeps durable segments separate from partial_segments and does not charge partials against the10000durable history limit. At most64unique track projections are accepted. Known finals suppress stale partials. A separate local projection serial prevents an older metadata request restoring partial text after a newer same-cursor poll cleared it.

Web stores separate partialSegments and combines rows only for rendering. Owner WebSocket partials replace per track, enforce same-key monotonic revision and cannot overwrite a known durable final. Viewer remains on authorized polling. The extension combines a cloned render/status projection while its underlying feed remains durable-only. No extra polling timer/HTTP cadence was introduced. Four native clients now have independent snapshot partial display and scoped cleanup source implementations, detailed in [native projection contract](<native-caption-projection-v1.md>); they remain uncompiled and runtime/device unverified.

Partial source never enters durable history, search, human editing or TXT/JSON/SRT/VTT transcript exports. The legacy JSON session export explicitly removes partial_segments and translation_drafts; this was caught and fixed by an integration test. Polling provides latest partial only; intermediate hypotheses can be missed and are not reconstructed. Ordinary network failures can retain the last successfully rendered state with an error indication until another accepted response or reset; no continuous delivery claim is made.

## Revocation, normal end and late results

Security revocation sets superseded/generation invalidation and clears partial/queues before awaiting cleanup, cancels worker/MT tasks and deletes the private lease. The ASR and MT call sites recheck authorization after acquiring their stage semaphore and after awaited results. Content sends recheck under the send lock. Account-wide revocation, membership/role loss, workspace changes, retention expiry, stale lease and shutdown retain these current-writer guards.

Normal end/complete/disconnect instead drains accepted frames, calls private finish once, commits its actual final, completes queued final-only translations and signals stream.ended. Drain deadline, private operation deadline and model approval expiry can still terminate the process without inventing output. Model threads are not safely force-killed by cancelling Python tasks.

## Code evidence and unimplemented scope

- [Transport tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_online_transport.py>):20 MockTransport cases, no real sockets.
- [Pipeline tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_online_pipeline.py>):9 temporary-DB cases for volatile partial, durable source/revisions, scoped viewer polling, exports, backpressure, decreasing time and revocation.
- [Public/private integration](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_online_worker_integration.py>):6 actual ASGI/WS coroutine interfaces with fake native recognizer, including auth-before-open, end/disconnect, revoke-during-open and explicit no-resume.
- [Shared feed tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/session-state/test/event-feed.test.mjs>), [Web workbench](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/web/workbench-integration.test.mjs>) and [extension projection](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/caption-feed.test.mjs>):scope, empty replacement, final suppression, metadata races and render-only state.

No actual model weights or client microphone were used. Actual Cantonese online model selection/licence approval, endpoint quality, model-confirmed stable semantics/fast-quality model tiers and native draft platform acceptance ([snapshot display source](<native-translation-drafts-v1.md>) now joins optional browser candidates), P95 and corpus evaluation, native compilation/partial-UI device acceptance, production HTTP/WSS/TLS, long-running throughput/fairness, source-region governance and disconnect/cross-process audio recovery remain unfinished (same-lease repair is separately source-implemented). Passing fixture tests is not product acceptance.
