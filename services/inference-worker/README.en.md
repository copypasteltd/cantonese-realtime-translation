# Inference Worker · Private ASR & Translation Adapters

**CPU phrase / explicit online foundation · Loopback only · 0.36.1**

[简体中文](<README.md>) | **English** · [Project](<../../README.en.md>) · [API](<../api/README.en.md>) · [Private online contract](<../../contracts/private-online-asr-v1.md>)

```mermaid
flowchart LR
    API[Product API] --> Worker[Private worker · 127.0.0.1:18931]
    Worker --> ASR[ASR · default disabled]
    Worker --> MT[MT · default disabled]
```

*Source structure diagram, not an inference screenshot or deployment proof. ASR/MT default to `disabled` and return `ready:false`/`not_ready`; there is no production mock provider.*

> The 0.36.1 [Release is public](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>) with 6 assets; the current source check records **3098** assertions. Model quality and real-time performance remain unaccepted, four native clients are **NOT BUILT**, and product acceptance is **0/98**. Default **CODE BUILD ONLY**: worker/MT operation, audio, real-weight reading/loading, native Apps and SDK installation/compilation need explicit authorization. A non-model Web demo grants none of these permissions. Docker/WSL/virtualization are forbidden.

## Narrow responsibility

The [application](<inference_worker/app.py>) receives visitor PCM/text already authorized by the API and assembles a [bounded runtime](<inference_worker/runtime.py>) with separate providers. It never opens/enumerates sound devices, records a server microphone, accepts ToDesk audio or reads audio files. It logs no audio/transcript/key and imports no prototype/private App code.

Models are referenced read-only through explicit configuration; no weights are downloaded, copied or written. Importing the application does not import sherpa/OpenCC or load models. Enabled providers load only after independent asset/purpose admission. **This worker never starts the MT server** or automatically deploys online mode.

## Source checks & future entry point

Project documentation/checks target **Python ≥3.12**; full-repository builds also need **Node.js ≥22**. Use an already provisioned compatible environment, without automatic dependency installation. Exact evidence is the [inference lock](<../../requirements-inference.lock>), [base lock](<../../requirements.lock>) and [service declarations](<requirements.txt>). Fixed versions do not certify ABI, vulnerabilities or model licensing.

```text
# Complete project root: no listener/downloads, fake adapters only
python -B -m unittest discover -s tests/inference -p "test_*.py" -v

# Read-only exact plan by default, no venv/pip
python -B tooling/bootstrap_environment.py --profile inference
```

Real installation needs separate authorization, operator-reviewed local wheels, independent manifest SHA-256 and exact locks; see the [offline-install contract](<../../contracts/offline-install-plan-v1.md>). There is no ordinary `pip install` shortcut; templates intentionally remain pending. Installation capability is not model/product runtime permission.

The real entry below requires **explicit authorization and complete configuration**:

```text
# Operator first sets CANTO_RUNTIME_AUTHORIZED=1 in the separate process environment
python -B services/inference-worker/run.py
```

The [entry](<run.py>) exits before creating a model service without that exact flag. It uses one Uvicorn process, no reload/multiple workers/public bind, and disables access/HTTP-client logging. The flag is an accidental-start guard and provider names are configuration: **neither is human permission, purpose approval or verified real-asset admission**. No dotenv is discovered automatically.

## Configuration: fail closed by default

[Settings](<inference_worker/config.py>) is authoritative. Keys belong only in the separate process environment, not command arguments, URLs, committed files or browser storage.

| Environment | Default / boundary |
| --- | --- |
| `CANTO_INFERENCE_KEY` | Private service-to-service key in `X-Inference-Key`; missing means not_ready; health never echoes it |
| `CANTO_ASR_PROVIDER` | `disabled`; explicitly `sherpa-onnx-funasr-nano` for phrase mode or `sherpa-onnx-online-transducer` for the online foundation |
| `CANTO_ASR_MODEL_DIR` | Empty; explicit absolute read-only directory, no prototype-path fallback |
| `CANTO_MT_PROVIDER` | `disabled`; explicitly `openai-compatible` |
| `CANTO_MT_BASE_URL` | Empty; explicit existing loopback MT service, optionally `/v1`; no credentials/query/fragment |
| `CANTO_MT_KEY` | Empty; MT Bearer key, missing means unavailable |
| `CANTO_ASR_TIMEOUT_SECONDS` | `60`, range 0.01..300 seconds |
| `CANTO_MT_TIMEOUT_SECONDS` | `30`, range 0.01..120 seconds |
| `CANTO_LOAD_TIMEOUT_SECONDS` | `120`, per-provider startup budget 0.01..600 seconds |
| `CANTO_BODY_TIMEOUT_SECONDS` | `5`, range 0.01..30 seconds |
| `CANTO_POLICY_TIMEOUT_SECONDS` | `120`, range 0.01..600 seconds; separate from provider loading |
| `CANTO_MODEL_MANIFEST` / `CANTO_MODEL_MANIFEST_SHA256` | Explicit absolute local asset-manifest path and independent pinned digest |
| `CANTO_MODEL_APPROVAL` / `CANTO_MODEL_APPROVAL_SHA256` | Separate absolute local approval-document path and independent pinned digest |
| `CANTO_MODEL_PURPOSE` | `local-evaluation`; must match approved purpose, never assume commercial-service |
| `CANTO_MT_MODEL_PATH` / `CANTO_MT_RUNTIME_PATH` | Explicit local read-only MT weight/runtime bindings, not remote-service attestation |

The low-level HTTP adapter supports HTTPS, but current local policy admits **loopback MT only**: local hashes cannot attest remote provider assets. Ambient proxies are ignored and redirects are not followed. MT startup makes a Bearer-authenticated `GET /health` probe bounded to 3 seconds without starting the upstream model. Initial success is not continuous availability; later failures return 502/504.

## Two-document, read-only asset gate

The [policy contract](<../../contracts/model-asset-policy-v1.md>) and [verifier](<inference_worker/model_policy.py>) require:

1. **Independent pins for both documents**: SHA-256 over exact UTF-8 bytes, strict schema/size/duplicate/nonfinite checks and safe local paths/reparse handling. An approval referencing an otherwise unpinned manifest is insufficient.
2. Exact profile, manifest digest, purpose, approval dates/lifetime and license records. Every asset declared in a bound role is size/hash checked before loaders. Pending decisions, zero hashes and empty attribution in templates are not approval.
3. UTC and monotonic expiry checks after body reading, before actual thread dispatch and after completion. Expired results are suppressed without pretending native computation was killed. Hashing, loading and HTTP have separate finite budgets.
4. Absolute local read-only configuration only, without path guessing, downloads or approval writers. Point-in-time checking does not lock later loader bytes or authenticate who approved a policy/legal interpretation. Operators need protected immutable assets and actual legal review.

The [asset example](<../../config/model-assets.example.json>), [approval example](<../../config/model-approval.example.json>) and [online example](<../../config/model-assets-online.example.json>) are unapproved templates, not real grants. **Model-weight licensing cannot be inferred from sherpa or another code-package license; the project license is also undecided.** Commercial/distribution purpose, attribution and exact artifacts need separate review.

### ASR assets and profiles

| Mode | Explicitly bound required assets | Actual boundary |
| --- | --- | --- |
| Nano phrase | `encoder_adaptor.int8.onnx`, `llm.int8.onnx`, `embedding.int8.onnx` and tokenizer.json, tokenizer_config.json, vocab.json, merges.txt under `Qwen3-0.6B/`; preserve required external-data companions | `canto-funasr-nano-int8-cpu4-hymt2-phrase-terms-v2`; offline CPU phrase mode, not streaming |
| Online transducer | `encoder.onnx`, `decoder.onnx`, `joiner.onnx`, `tokens.txt` | `canto-online-transducer-cpu4-hymt2-stream-terms-v1`; an adapter contract name, not proof of Cantonese support/quality |

Nano calls `OfflineRecognizer.from_funasr_nano` with CPU / 4 threads / max_new_tokens 160 / ITN and a fixed transcription prompt. A missing interface safely yields `load_failed`, never model substitution. Online needs its own profile/approval; Nano approval is not reusable. Strong filesystem read-only enforcement requires operator OS permissions, not a Python flag. Existing local preflight/supervisor is still Nano phrase-only, not an online deployment.

## Private HTTP contract

Inference requires one valid `X-Inference-Key`. Browser Origins are rejected and there is no CORS. The API must enforce tenant/session/track authority first; this service key is not user authorization. Responses are no-store and errors use fixed `{error:{code,message,retryable}}` without provider exceptions, paths, text or secrets.

| Route | Input / output / limits |
| --- | --- |
| `GET /health` | Unauthenticated loopback metadata. Top-level `ready` needs private key + both providers + valid policy; each ready engine may serve separately. Inside `capabilities`, streaming_asr/partial_captions are true only for a loaded approved online engine, phrase_asr reports mode separately, and online_sessions exposes counts only |
| `POST /v1/transcribe?start_ms=0&end_ms=100` | Raw PCM16LE / mono / 16k, `application/octet-stream` or matching audio/pcm parameters. Nonempty even bytes, at most **15 seconds / 480000 bytes**; timestamps match samples within 1ms rounding. Returns source_text/asr_ms/model_profile_version |
| `POST /v1/translate` | JSON source_text with optional bounded terminology; at most **2000 source characters / 32768 body bytes**, no extra keys/query. Returns translated_text/translation_ms/model_profile_version plus terminology version/hash where applicable |
| `POST /v1/asr-streams` | Create private online context, with additional hash-only `X-Stream-Lease`, not a browser stream token |
| `POST /v1/asr-streams/{id}/audio` | Private continuous CAV1 frames, strict epoch/seq/PTS and exact replay checks |
| `POST /v1/asr-streams/{id}/finish` / `DELETE /v1/asr-streams/{id}` | Idempotent finish / cancel; see the [private online contract](<../../contracts/private-online-asr-v1.md>) |

WAV/MP3/container uploads are not supported. Raw PCM is not self-describing; the caller must actually produce the declared format. Returned `*_ms` is worker-call wall time, excluding upload, not end-to-end subtitle latency. Typical statuses: 401 missing/invalid key, 403 browser Origin, 408 body timeout, 413 limit, 415 format, 422 timestamps/PCM/text/JSON, 429 `worker_busy` with Retry-After:1 (**no queue**), 503 `not_ready`, 504 time budget and 502 sanitized provider failure.

## Capacity & online behavior

**Separate ASR and MT blocking threads: one admission slot each, capacity two total, no waiting queue.** Slow MT does not occupy ASR, and blocking models do not run on the ASGI loop. Same-stage competitors reject immediately. Health busy means either slot is occupied, not both unavailable. HTTP timeout/disconnection **does not release a native slot early**: it stays held until true completion, preventing unbounded executor backlog. If native code hangs permanently, the slot remains busy and a future operator-controlled restart of the owned worker is required. Do not stop unrelated processes or claim Python threads are safely force-killable.

The [online adapter](<inference_worker/online_provider.py>) and [bounded context manager](<inference_worker/online_sessions.py>) use actual changed recognizer text, endpoint finals and revisioned segments. Decoder-only finish tails are excluded from accepted samples. At most eight contexts include tombstones/quarantine, with one global ASR operation and no waiting queue. Timeout/cancel suppresses output but holds native capacity until real completion/safe close. Idle 15-second and wall/audio 7200-second bounds are checked on calls/reap/stats, without a background timer; idle processes may retain bounded objects until the next sweep.

The [public pipeline](<../../contracts/public-online-pipeline-v1.md>) connects only with explicit `CAV_ASR_MODE=online` and matching positive health. Default phrase mode does not claim streaming. Source partials are volatile, finals commit before MT, and there are no fake partials, Nano fallback or fresh-recognizer continuation of nonzero timelines. No real Cantonese online model has been selected/approved/measured. Public [short-gap replay](<../../contracts/same-lease-audio-replay-v1.md>) is separate, off by default and same-lease/same-connection only, 2 seconds/100 frames; this worker does not supply disconnect recovery.

## Translation, terminology & draft boundaries

The [MT adapter](<inference_worker/providers.py>) uses the `cantonese-translator` alias, fixed no-thinking instruction and `enable_thinking:false`, temperature 0.1, top_p 0.8 and non-streaming completions. Reasoning tags are stripped/rejected, not published. OpenCC t2s converts output to Simplified Chinese. The worker neither starts its upstream nor supplies a separately quality-validated fast model.

[Structured terminology](<inference_worker/terminology.py>) is `terminology:{version,entries,content_hash}`: at most 50 pairs, 1..80 characters/field and≤4000 combined, within existing source/body budgets. Invalid context/hash rejects before providers. Terms are quoted user data and cannot replace fixed system rules. Segment context is fixed; real terminology quality remains unevaluated.

[Optional drafts](<../../contracts/draft-translation-v1.md>) are public-API repeated-prefix/max-wait candidates, not a worker stable-span guarantee. Disabled by default, they cannot preempt an already running provider, so a final can wait for an existing draft. Source partials/drafts never enter DB history/search/human edits/exports/billing and clear on Stop/final/rewrite/revoke. Four native clients have independent projection source only, uncompiled and without runtime screenshots.

## Evidence & unfinished work

Tests use unittest, httpx ASGITransport, temporary tiny assets/synthetic PCM, fake adapters and injected clocks. They exercise disabled/auth/format/budget/two-document admission, expiry/concurrency/cancellation and sanitized errors. **No listener, real weights, downloads or real audio source is used; these are not model-runtime or legal-review evidence.**

The current [retained check summary](<../../artifacts/code-check/summary.json>) records **3098** assertions (Node 903 + Python 2179 + Windows source 9 + macOS source 7) at **2026-12-03T02:43:31.299Z (UTC)**; tests were not rerun for these documentation edits. [Publication verification](<../../docs/releases/v0.36.1-verification.json>) records the public 0.36.1 Release and downloaded hashes of 6 assets. Native source/reference oracles do not prove C#/Swift/Kotlin compilation. See [implementation status](<../../docs/implementation-status.md>), [remediation ledger](<../../docs/remediation-status.md>) and [changelog](<../../CHANGELOG.en.md>).

Real asset/purpose/commercial approval, actual online models/human-corpus quality, end-to-end P95, CPU/GPU capacity, TLS/certificates, native compilation/devices, durable recovery, HA/operations and formal distribution are not accepted. Offline evaluation only analyzes explicit JSON and never automatically passes product/release gates. Product acceptance remains **0/98**; a narrow technical gate is not whole-system compliance or quality certification.
