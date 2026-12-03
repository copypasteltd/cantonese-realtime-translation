# Private online ASR worker foundation｜v1 code contract

> CODE BUILD ONLY. No service, model, browser, audio device or native application was started to validate this code. This specifies the private incremental-recognizer layer; the [public track integration](<public-online-pipeline-v1.md>) is now code-connected, but not accepted as a real Cantonese streaming product. No actual online model has been selected, approved, loaded or evaluated.

## Independent provider and model approval

The existing `sherpa-onnx-funasr-nano` provider remains an offline phrase recognizer. A separately selected `sherpa-onnx-online-transducer` uses profile `canto-online-transducer-cpu4-hymt2-stream-terms-v1`. The profile name is a versioned adapter contract, not a claim that a particular model supports Cantonese. There is no automatic fallback between providers, download, language guess or fake partial output. Both providers still default to disabled.

Before any future online loader call, the [asset/operator-approval gate](<model-asset-policy-v1.md>) must verify independently pinned manifest and approval documents with the exact online profile/purpose and all declared bound assets. Online ASR requires explicit absolute read-only CANTO_ASR_MODEL_DIR containing encoder.onnx, decoder.onnx, joiner.onnx and tokens.txt. These are interface filenames, not shipped weights. An offline Nano approval cannot authorize this different profile. MT/runtime bindings, when selected, remain independently declared and hashed.

The adapter imports Sherpa/OpenCC only inside explicit load. Installed OnlineRecognizer method signatures were inspected as text; optional real native modules were never executed in this phase. Configuration is CPU,4threads,16kHz,80-dimensional features, greedy search and actual endpoint detection, with trailing-silence rules2.4s/1.2s and maximum-utterance rule12s. Compatibility, accepted language, endpoint behavior, performance and model licences remain unverified for real assets.

The existing local supervisor and preflight tool still target the approved-configuration shape for **Nano phrase mode only**. They do not configure or start online mode. Do not pass an online model to that old configuration expecting an automatic provider switch. Runtime permission and a future explicit online deployment/configuration integration are separate unfinished work.

## Private HTTP boundary

All mutations require exactly one X-Inference-Key matching the private worker key. Browser Origin is rejected, no CORS is enabled, credentials cannot be supplied as query parameters, and responses are no-store. This is an internal service-to-service boundary, not user/tenant authorization. The public API must independently authorize session/track/user/Origin before it can ever forward audio. Public online forwarding is now explicitly gated by CAV_ASR_MODE=online and the [public authorization/cleanup contract](<public-online-pipeline-v1.md>); phrase mode remains default.

| Method and path | Request | Result |
|---|---|---|
| POST /v1/asr-streams | application/json, exact `{session_id,track_id,epoch}` |201: `{stream_id,lease_token,epoch,sample_rate:16000,next_seq:"0",accepted_pts_end:"0",idle_timeout_seconds,model_profile_version}` |
| POST /v1/asr-streams/{id}/audio | X-Stream-Lease plus one CAV1 binary frame | `{events,next_seq,accepted_pts_end,duplicate}` |
| POST /v1/asr-streams/{id}/finish | X-Stream-Lease plus JSON `{}` | preceding ACK fields plus `ended:true` |
| DELETE /v1/asr-streams/{id} | X-Stream-Lease, empty body | `{cancelled:true}` or generic404 if no longer available |

Control JSON is strict UTF-8,≤2048bytes, exact keys, duplicate keys/NaN/unknown fields rejected. IDs use ASCII `[A-Za-z0-9_-]{1,128}`; epoch is an actual integer0..2^32−1, not bool/string. A stream ID is opaque; its43-character URL-safe random lease is returned only at creation and kept hash-only in memory. A lease from another stream, malformed/missing/duplicate lease header or unavailable context returns generic404. No tokens in URLs, error messages or health.

Open is not a replayable creation receipt: a duplicate session/track pair is409 stream_exists while live, ended or quarantined. A lost creation response has no recovery token; the context must expire or be explicitly cancelled if the caller retained the lease. Do not blindly create replacement streams or claim exactly-once recovery.

## Frames, exact replay and ACK meaning

A frame uses the existing40-byte network-order `!4sBBHIQQIII` CAV1 header: magic/version1/flags0/header40/epoch:u32/seq:u64/pts_samples:u64/sample_count:u32/payload_length:u32/reserved0. PCM is16-bit little-endian, mono16kHz; sample_count1..3200, binary body≤6440bytes. No container audio, gaps, changed epoch, PTS overlap or integer overflow is accepted. First seq/PTS are0; each new frame exactly continues the prior samples and seq.

Only the most recent successful frame ACK is cached, with a SHA-256 fingerprint of the complete frame. Exact replay returns a deep copy with duplicate:true and does not decode or advance samples again. Same seq with changed bytes is409 replay_conflict; older uncached seq, gaps and PTS mismatch reject. JSON seq/PTS fields are decimal strings.

The private ACK commits after the native feed returns and bounded events are validated, unlike the public audio.ack which denotes volatile ingress acceptance. They are different boundaries and must not be substituted. No public usage billing or durable transcript write is performed by this private manager.

## Actual partial/final results

[The adapter](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/inference_worker/online_provider.py>) forwards PCM to a real OnlineStream interface. A changed nonblank actual recognizer string produces asr.partial. Actual endpoint detection emits asr.final, resets the recognizer stream and starts a new segment. A final increments the segment revision even if its text equals the last partial. Empty output produces no caption; no stable prefix or fabricated progress is inferred. Text is bounded to2000characters and normalized with OpenCC t2s, not translated to written Chinese here.

Events have exact fields `{type,segment_id,revision,source_revision,start_ms,end_ms,source_text,is_final,model_profile_version}`. The manager validates shape/types/time range/text/profile and adds its bound session_id, track_id and epoch. Feed normally emits at most2events and finish at most1; the manager has a hard ceiling of4events per operation. Segment IDs/revision generation are adapter-owned; the manager validates bounded shape but is not a durable cross-operation revision ledger.

Times derive from real accepted samples, not receipt wall time. Explicit finish calls input_finished and may append one500ms zero tail only to flush decoder state. That tail is not accepted visitor audio, not billed samples and not added to caption timestamps. Feed/finish decode loops have at most128steps and a cooperative min(2s, configured ASR budget) deadline. These bounds cannot interrupt a single blocked native call. Successful finish closes the native session; repeat finish returns a copied cached result without decoding again. Feeding an ended context rejects409.

## Capacity, expiry and cancellation

[OnlineSessionManager](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/inference_worker/online_sessions.py>) defaults to at most8contexts **including** ended-result tombstones and quarantine. The shared ASR worker admits one blocking operation globally, no waiting queue; each context also rejects concurrent operations. MT retains its separate slot. Busy rejects429 rather than building an executor backlog.

Idle timeout is15s; real audio and wall time are each bounded to7200s. Expiry is checked on open/feed/finish/cancel/reap/stats and shutdown. There is deliberately no background timer: with no further calls, an expired idle object can remain resident until the next sweep or process shutdown, bounded by the context cap. It cannot be reused after expiry. Replayed ACKs may touch idle activity but cannot extend the fixed wall limit. Ended-result tombstones occupy bounded capacity until their idle expiry or explicit cancellation.

Model-policy readiness is checked before actual thread work and after completion. Expired approval, cancellation, request cancellation, timeout or provider failure retires the logical context and suppresses late output. Native creation/feed/finish can outlive its HTTP waiter: a cancellation Event and holder keep the native object and quarantine capacity until actual completion, then close it without racing an in-flight call. A timeout never means native computation was killed or capacity was freed early.

No raw PCM file, audio log, database row or background capture is created. Stream state and latest ACK/tombstone contain bounded in-memory caption text. Process restart loses all streams, leases and cached results; no audio replay/reconstruction is claimed.

## Health and public-capability isolation

Private health includes dynamic profile and engine readiness. Its streaming_asr/partial_captions are true only for a loaded, approved online provider; phrase_asr is separate. Counts are sanitized `{active,ended,quarantined,inflight,total,max_streams}`; neither lease nor session text is exposed. Top-level ready still requires both ASR and MT, but ASR-only readiness can serve private ASR endpoints. In online mode the phrase /v1/transcribe endpoint returns503 rather than calling a nonexistent offline method. Translation reports the selected profile.

The public API defaults to phrase with streaming/partial false. Explicit CAV_ASR_MODE=online may advertise those features only after matching positive online health; public transport, volatile partial projection and final-only MT are now code-connected as [specified separately](<public-online-pipeline-v1.md>). This does not establish actual Cantonese model support or runtime acceptance.

## Evidence and next integration boundary

- [27 adapter tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/inference/test_online_provider.py>): fake native recognizer, explicit lazy-load kwargs, PCM normalization, changed partial/endpoint/final, zero tail, budgets and redacted errors.
- [23 manager tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/inference/test_online_sessions.py>): real bounded Python thread with fake native object, generated frames, exact replay, leases, capacity, cancel/timeout/create/finish quarantine and approval expiry.
- [8 private route tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/inference/test_online_routes.py>): in-process ASGI auth, bounded JSON/CAV1, wrong leases, finish/replay and upload-expiry cancellation.
- [4 selection/isolation tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/inference/test_online_runtime.py>): policy-before-online-loader, no Nano fallback, distinct readiness and public phrase isolation.

All tests use synthetic data or fake native interfaces. No actual Sherpa/OpenCC inference or online weights were executed/read. Public per-track transport/revocation, persistent final/ephemeral partial and final-only MT are now covered by separate mock integration tests. Recovery/gap handling, actual Cantonese model selection/licence approval, authorised corpus, P95/CPU capacity, endpoint quality, native partial compilation/device validation and runtime acceptance remain unfinished.
