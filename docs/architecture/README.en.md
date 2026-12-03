# Architecture: independent clients, server authority, durable finals and volatile projections

[简体中文](<README.md>) · [Documentation hub](<../README.en.md>) · [Implementation status](<../implementation-status.md>)

> This describes **actual 0.36.0 source/contracts**, not a deployed system, performance promise or six-client acceptance. All four native targets remain not_built; models default disabled. The current NON-MODEL page demo changes none of these facts. All T01–T30 items remain; product acceptance is still 0 of 98 requirements.

## 1. Ownership and deployment boundaries

| Layer | Independent ownership | What it does not establish |
| --- | --- | --- |
| Six apps | Own entry points, permissions, capture, configuration, build and output | Building one app does not build another; shared vectors do not prove native compilation |
| Shared packages | CAV1, audio primitives, stream-client/state; root build publishes separately to Web/extension | Apps may not import another app's private source, permissions or dist |
| API | Identity/current tenant, session/track authority, SQLite content, metering and bounded orchestration | Single-process local pilot, not full SaaS, distributed HA or the complete PRD state machine |
| Private inference worker | Independent ASR/MT adapters, pinned asset/purpose approval, capacity limits | No sound devices, automatic downloads/guessed model paths/model copying or mock fallback |
| Selected MT upstream | Explicit service admitted by the existing local asset policy | Worker does not start it; remote attestation and production governance are unfinished |

Source on main: [six apps](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/apps>), [packages](<https://github.com/copypasteltd/cantonese-realtime-translation/tree/main/packages>), [API](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/app.py>), [inference worker](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/README.md>), [root builder](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tooling/build.mjs>).

## 2. Source data flow

~~~mermaid
flowchart TB
  subgraph Clients[Visitor clients: explicit permission and Start]
    W[Web: mic / separate read-only viewer]
    E[Chrome MV3: tab and separate mic]
    N[Windows: selected WASAPI mic / render]
    M[macOS: AVAudioEngine / ScreenCaptureKit]
    A[Android: AudioRecord mic / foreground service]
    I[iOS: AVAudioEngine mic]
  end
  S[Shared protocol / audio / stream-client / state]
  S -. separately published at build .-> W
  S -. separately published at build .-> E
  W --> G
  E --> G
  N --> G
  M --> G
  A --> G
  I --> G
  G[API: identity + current tenant + session rights + short track grant]
  G --> F[CAV1 / WSS: authority, format, seq/PTS and credit]
  F --> P[Phrase or explicitly approved online ASR]
  P --> D[(SQLite: finals / history / human edits / bounded events / usage)]
  P -. online partial: memory only .-> V[Replace-only volatile projection]
  D --> T[Independent MT stage: final translation]
  T --> D
  V -. default-off candidate MT .-> Q[Separate revisable translation_drafts]
  D --> R[Authorized snapshots / events / history / search / controlled export]
  V --> R
  Q --> R
  R --> Clients
~~~

ASR/MT nodes show source paths, not loaded or running models. Servers process authorized visitor uploads only; they never open/enumerate sound devices. The Web viewer bypasses capture. Windows render-loopback is not meeting-process isolation, and mobile clients are not universal call/cross-app recorders.

## 3. Audio and short-lived grants

From the [CAV1 implementation](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/protocol/src/protocol.mjs>) and [API contract](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/api-v1.md>):

| Item | Source constraint |
| --- | --- |
| Output | Signed PCM16 little-endian, mono, 16000 Hz |
| Header | Exactly 40 bytes, network big-endian; CAV1, v1, flags0, epoch u32, seq u64, pts_samples u64, sample_count, payload_length, reserved0 |
| Complete binary message | 1..3200 samples, at most 200 ms/6440 bytes; ready.max_batch_ms remains 100 and normal app frames may be shorter |
| Timeline | Initial seq=0/PTS=0, strict continuity; JSON seq/PTS are decimal strings, not floating-point numbers |
| Output profile | Six clients request cav1-pcm16le-mono16k-v1 and validate the exact seven-field descriptor before ready/upload; not device/hardware-rate/acoustic attestation |
| Grant | Actual remaining creation/renewal lifetime is positive and at most 300 seconds; accept 299, not only exactly 300 |
| Handshake | Exact Host/Origin and initial authenticate; track bound to original credential hash, user, tenant and original Origin; no token URL/log/localStorage |
| Flow | Initial 2-second credit is an absolute remaining budget at the ACK watermark, not additive tokens; bounded buffers and duplicate-frame checks |
| ACK | volatile-realtime-buffer acceptance, not model completion, durable audio storage or crash recovery |

Renewal first obtains a pending token by REST under the original credential/Origin, then sends reauthenticate on the **same WSS** and waits for confirmation. REST issuance alone does not extend the live stream. It cannot resurrect expired/revoked grants; in-band renewal changes neither epoch nor lease generation. Remote audio requires WSS; loopback WS is a specifically permitted local-development exception, not verified production TLS.

[Current upload authority](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/streaming.py>) repeatedly checks credential validity, active_tenant, membership/capture, content expiry and lease. Creation-time permission never substitutes for current permission. Workspace change invalidates that credential's old writers, not another person's collector. Normal Stop releases the source before bounded flush/ACK/end/drain. Security revocation instead invalidates generation, cancels queued work and suppresses late private results; it does not use ordinary drain to return revoked content.

## 4. Phrase, online and default-off options

- **Default phrase:** Nano offline phrase adapter; energy-based API segmentation is not neural VAD/continuous decoding. ASR final commits before independent MT; MT failure preserves source.
- **Explicit online:** CAV_ASR_MODE=online plus matching approved profile/positive worker readiness is required for streaming_asr/partial_captions. No automatic Nano fallback; no actual approved/validated Cantonese online model, quality or P95 result is claimed.
- **Optional drafts:** CAV_ONLINE_DRAFT_TRANSLATION defaults 0 and requires online. Repeated-prefix/max-wait candidates are heuristics, not model-confirmed stable semantics. At most four attempts/segment, at least one second apart, in a separate volatile collection. Finals take priority; already running provider work need not be preemptible.
- **Optional replay:** CAV_AUDIO_GAP_REPLAY defaults 0. Browser repair requires positive two-way same-lease negotiation: same socket/track/epoch/lease and recognizer context, at most 100 frames/32000 samples/2 seconds, three repairs/connection. Not disconnect, cross-process, 30-second-window, native or lossless recovery.

Both worker providers default disabled. Missing key/approval/dependency/real readiness yields not_ready, never fabricated captions. Each private stage has one actual work slot. HTTP timeout/cancellation does not prove a native model thread stopped; its slot remains held until actual completion. See [worker configuration](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/inference-worker/inference_worker/config.py>), [public online](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/public-online-pipeline-v1.md>), [drafts](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/draft-translation-v1.md>), [replay](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/same-lease-audio-replay-v1.md>).

## 5. Data domains: temporary text is not history

| Domain | Storage/version | Promise boundary |
| --- | --- | --- |
| Machine finals | SQLite and append-only machine history; source and later translation revisions are distinct | ASR commits first; MT cannot overwrite newer source; exportable content, not verified recognition quality |
| Human edits | Separate human_edit_version, changed-only CAS, append-only history | Never overwrite machine text; 409 retains copyable drafts and requires explicit Reload, no auto-overwrite |
| partial_segments | Per-track memory, replace-only current projection | Missing/empty clears, known finals win; no history/search/human editing/export/durable cursor/billing |
| translation_drafts | Separate volatile collection bound to current source revision/time/literal prefix | Fixed machine-translation/draft/revisable label; rewrite/final/Stop/revocation clears; no durable content |
| Event cursor | Authorized bounded polling, 60-second/1000-event window | Explicit snapshot resync outside the window; not SSE/WS fanout or audio recovery; transient failures may have no durable event |
| Unique accepted-sample usage | Receipts plus pseudonymous UTC-day aggregate ledger | No duplicate-frame billing; not successful recognition, invoices or complete payments/compensation; aggregates survive session deletion |

Web/extension consume bounded deltas. Native clients use events as triggers for actual snapshots; quiet pages do not refresh capture authority. Identity/workspace/session changes clear private projections and invalidate old callbacks. Client cancellation does not undo server-committed mutations or recall downloaded copies.

### History, literal search, export and retention

All six clients have explicit content-entry source: machine/human histories use separate 20-row keyset pages with a same-segment history pin and independent cursors. A changed pin returns 409, preserving drafts and requiring explicit Reload, not mixed pages. Owner literal search is not regex/semantic full-text search. TXT/JSON/SRT/VTT × machine/reviewed exports use a consistent snapshot and X-Result-Version; unsaved human drafts, partials and candidate MT are excluded. Subtitle timestamps are segment boundaries, not word alignment.

Non-Web clients have controlled download/explicit-save source with actual-byte/format/hash/current-authority/scope checks. Native saving/providers and real Chrome download behavior remain unvalidated. Default 30-day retention is a pilot candidate; zero days means completion plus a 60-second TTL, not RAM-only/zero-disk. Deletion receipts cover local_sqlite_content logical deletion, not physical WAL, backups, downloaded copies, model assets or cloud-region governance.

References: [content contract](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/content-workspaces-v1.md>), [history pages](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/transcript-history-pages-v1.md>), [native drafts](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/native-translation-drafts-v1.md>).

## 6. Roles, selected tenant and management forms

| Role/credential | Authority | Exclusions |
| --- | --- | --- |
| Session owner, still requiring active membership/current tenant | Read/capture/control, role/glossary/content edit/export/delete under route constraints | No bypass of expiry, state, versions, capacity or model readiness |
| Member viewer | Session read | No capture/control/edit/export |
| Member collector | Read + capture on own credential-bound track | Not owner; stopping own capture does not complete another person's meeting |
| Member controller | Read + control | Control does not grant upload/edit/export |
| org_admin | Workspace member management/tenant glossary writes | No implicit access to member meeting content or owner rights |
| Invitation viewer grant | Independently restricted session snapshots/events | No workspace directory, track, renewal, export or mutations |

[Access code](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/access.py>) and current server authority are the boundary, not visible buttons. Web uses HttpOnly/SameSite cookies and memory CSRF; extension bearer stays in Worker/TRUSTED_CONTEXTS session; native bearer stays in memory. Exact Origin/Host, selected tenant and per-operation reauthorization remain distinct. A login credential ID is not an attested physical device. SSO/verified signup/password recovery/account deletion are unfinished.

### Role pages and original deadlines, 0.33–0.36

1. Web member/role cards and extension/four-native session-role cards explicitly Load/Previous/Next. Keep only the current **20 rows**, no polling/typing-triggered directory reads or accumulated page cache. Member governance is not complete across six clients.
2. after is a canonical safe-decimal string; directory_version is a consistency pin. Previous0 still carries the pin. Whole-page scope/row/cursor checks precede replacement; a directory change yields 409/explicit Reload, never mixed pages. O(n) hashing with 100000-row/32 MiB scan/1 MiB response admission is not a performance SLO.
3. Row CAS is not a directory pin. Save uses the **current-page same user+role row** version. Explicit new/off-page targets use expected_version=0; **0 does not prove absence**. Locate/load the target; an existing off-page tuple can correctly conflict.
4. Paging preserves typed user/role/action and other-card drafts; accepted pages rebind current rows and reset confirmation. Failure/conflict/successful or uncertain Save blocks further Save/navigation as contracted until explicit Reload. No hidden GET, automatic POST retry or optimistic permission change.
5. Extension/native loaded capabilities preserve the **original maximum 300 seconds** and earlier known content expiry; rotating a page token/object is not renewal. Extension also clamps auth expiry. macOS uses its existing bearer-expiry information; other native clients invent no local auth TTL. Current server 401 remains authoritative.
6. In 0.36 Android/macOS recheck that original cap after fresh authority GET and immediately before role-POST transport dispatch, retaining earlier known expiry. A validly dispatched POST can still commit/return late. Valid read-only receipts may remain while Reload is required: **no server rollback promise**, and receipt-expiry policies are not identical across clients.

References: [management pages](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/management-directory-pages-v1.md>), [extension pages](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/extension-role-pages-v1.md>), [native pages](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/contracts/native-role-pages-v1.md>), [0.36 implementation notes](<../implementation-status.md>).

## 7. Runtime permission, safe defaults and remaining work

[API Settings](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/settings.py>) enforce loopback binds and exact origins/hosts. Inference, online drafts, gap replay and native no-Origin admission default off. The [example environment](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/.env.example>) contains no real keys. CANTO_RUNTIME_AUTHORIZED=1 in the [entry point](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/__main__.py>) is an accidental-start guard, not audio/model/demo permission. Models additionally require independently pinned manifests/approval, purpose/profile, bound assets and unexpired approval. Those technical checks do not establish commercial legal clearance.

Missing or unverified work includes full organization governance/consent, stable semantics/model tiers/real Cantonese quality, native builds/devices/signing/stores, real meeting/acoustic/weak-network/long-run behavior, complete state machines/SDK/fanout/disconnect/cross-process recovery, payments/reconciliation, backup/account erasure, production TLS/KMS/alerting/HA and full SBOM/CVE/license review. Continue item by item from [T01–T30](<../remediation-status.md>) and the [98-requirement ledger](<../implementation-ledger.md>); never bulk-upgrade status or attribute all unfinished code to runtime restrictions.

This page contains Markdown/Mermaid source only. Authoring it required no browser/render export, service, audio capture, model read or native toolchain execution.
