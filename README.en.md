# API · Sessions, Authorization & Caption Content

**Independent loopback workspace pilot · 0.36.1 · Inference disabled by default**

[简体中文](<README.md>) | **English** · [Project](<README.en.md>) · [Worker](<services/inference-worker/README.en.md>) · [API contract](<contracts/api-v1.md>)

![Actual Web administration page](<docs/media/screenshots/admin-role-page-1.png>)

*An actual service-driven Web administration page from a NON-MODEL demo. It is not a standalone API GUI or evidence of production operation.*

> **Single-process SQLite workspace pilot** with captions and administration in one Web workbench. The 0.36.1 [Release is public](<https://github.com/copypasteltd/cantonese-realtime-translation/releases/tag/v0.36.1>) with 6 assets; the current source check records **3098 assertions**. Product acceptance is **0/98**, four native clients remain **NOT BUILT**, and production SaaS, enterprise SSO and HA are unfinished.

## Responsibility & boundary

The [application factory](<services/api/app.py>) assembles account/tenant membership, session scopes, tracks, viewer invitations, terminology, retention, content history/human edits, search/exports and event polling. Importing it starts no listener. A test provider is explicitly injected by tests; production has no MockProvider configuration switch.

**Audio comes from an authorized visitor client.** The server never opens/enumerates sound devices, records a server microphone, or substitutes ToDesk/remote-desktop audio for visitor audio. It imports no prototype or private App code. The private inference worker and MT service are separate and are not started by default.

The default is **CODE BUILD ONLY**. Persistent API/worker operation, audio, models/real providers, native Apps, SDK installation and compilation require explicit authorization. Docker/WSL/virtualization are forbidden. Non-model page demos are limited to temporary loopback services, in-memory databases and page media; they grant no capture or inference permission.

## Source checks & future entry point

Use an already provisioned **Python ≥3.12** from the complete project root; repository frontend/check tooling also needs **Node.js ≥22**. Reading this document must not trigger dependency installation. The [base lock](<requirements.lock>), [service declarations](<services/api/requirements.txt>) and [offline-install contract](<contracts/offline-install-plan-v1.md>) require separate consent and exact reviewed local wheel artifacts/independent digests for real installation. Templates are not approval; no ordinary `pip install` shortcut is promised.

```text
# No listening socket, temporary SQLite, explicit fixture providers; no models
python -B -m unittest discover -s tests/api -p "test_*.py" -v

# Complete main tree only: unified static build and no-service checks
node tooling/code-check.mjs
```

The actual entry below requires **explicit runtime authorization**:

```text
# Operator first sets CANTO_RUNTIME_AUTHORIZED=1 in the process environment
# Inference is off by default; explicitly retaining CANTO_API_INFERENCE_ENABLED=0 is possible
python -B -m services.api
```

The [module entry](<services/api/__main__.py>) exits unless `CANTO_RUNTIME_AUTHORIZED=1` exactly. It uses one Uvicorn worker, defaults to **127.0.0.1:18930**, and rejects non-loopback binds. That flag only prevents accidental startup: it is not human permission, an ASR mode or model-asset approval. `CAV_WEBDIST` optionally mounts an already built Web distribution; `/view` shares the shell, not another production admin app.

<details>
<summary>Non-model page demo tool and media provenance</summary>

The [dedicated demo tool](<tooling/demo_site.py>) uses an in-memory DB, hard-disables providers and rejects capture admission; the normal API uses persistent SQLite. It requires explicit demo authorization and existing Web/extension static builds: set `CANTO_DEMO_AUTHORIZED=1` in the process environment, then run `python -X utf8 -B -m tooling.demo_site --authorized-demo --host 127.0.0.1 --port 18780` from the project root. The tool does not build Apps. Seeded text is synthetic, not recognition/translation output; commands are not recorded-media evidence. See the [media index](<docs/media/README.en.md>).

</details>

## Environment configuration

The [frozen Settings](<services/api/settings.py>) is authoritative. There is no automatic dotenv discovery or public-deployment mode.

| Environment | Default / boundary |
| --- | --- |
| `CAV_API_DB` | `services/api/data/pilot.sqlite3`; normal API uses persistent SQLite, not RAM-only storage |
| `CAV_API_HOST` / `CAV_API_PORT` | `127.0.0.1` / `18930`; loopback only |
| `CAV_API_ALLOWED_HOSTS` | Exact bind authority, including port, by default; comma-separated exact values, no wildcard/suffix match |
| `CAV_WEB_ORIGINS` | `http://127.0.0.1:18930`; exact serialized origins |
| `CAV_CLIENT_ORIGINS` | Empty; explicit exact extension/other-client origins |
| `CAV_ALLOW_NATIVE_CLIENTS` | `0`; explicit `1` permits no-Origin bearer clients, never no-Origin cookies |
| `CAV_COOKIE_SECURE` | `0` for local HTTP only; future HTTPS needs `1`, without automatically configuring TLS |
| `CAV_LOCAL_PILOT_REGISTRATION` | `1`; local personal-tenant registration, not verified public signup |
| `CAV_MAX_CONCURRENT_TRACKS` | `8`, range 1..64; created/active/draining all occupy capacity |
| `CAV_MAX_OWNER_TRACKS` | `2`, range 1..16; uploader-wide across workspaces/sessions; each session still permits at most 2 tracks |
| `CAV_MAX_SESSION_SECONDS` | `7200`, range 1..7200; first-track wall time and each track timeline |
| `CAV_READINESS_CACHE_SECONDS` | `2`, greater than zero and at most 5 seconds |
| `CANTO_API_INFERENCE_ENABLED` | `0`; legacy alias `CAV_INFERENCE_ENABLED` is accepted |
| `CAV_INFERENCE_URL` | `http://127.0.0.1:18931`; exact loopback origin, no credentials/query/fragment |
| `CAV_INFERENCE_KEY` | Required for enabled inference; private service header only, never echoed/logged |
| `CAV_ASR_MODE` | `phrase`; `online` needs an explicitly matching approved, positively ready online worker |
| `CAV_ONLINE_DRAFT_TRANSLATION` | `0`; separate online candidate-draft option, not a semantic/quality gate |
| `CAV_AUDIO_GAP_REPLAY` | `0`; repair requires both this flag and positive client negotiation |
| `CAV_WEBDIST` | Unset; optional built Web root |

Fixed Settings defaults: 12-hour cookie, 1-hour client bearer, 15-minute viewer, 300-second stream token, 5-second HTTP-body read and 180-second terminal drain. Tests can shorten some Settings TTLs; these are not extra environment variables. Queues, semaphores and readiness are process-local, not distributed-capacity guarantees.

## Readiness: reachable does not mean transcribable

- `GET /health` returns `ok`, `status` and `provider_ready`; `ok:true` means the route responds. Defaults must remain `status:"not_ready"` / `provider_ready:false`.
- `GET /v1/capabilities` reports actual provider/profile, mode and limits. A disabled provider never becomes ready; track creation returns **503 `inference_not_ready`**, without fabricated captions.
- The [finite cache](<services/api/providers.py>) is single-flight: misses await real health, failures replace readiness with false, and an observed ASR failure invalidates ready. There is no stale-while-error behavior. A successful observation can be as old as the configured TTL, not a guarantee for the next inference call.
- ASR forwards PCM16LE/16k/mono to private `/v1/transcribe`; MT forwards source JSON to `/v1/translate`, using private `X-Inference-Key`. The HTTP client uses `trust_env=False` rather than ambient proxies. Source/fixture checks are not real provider calls.
- Enabled workers additionally need [two independently pinned policy documents and purpose approval](<contracts/model-asset-policy-v1.md>), exact asset hashes/profile and unexpired approval. Technical validation is not legal/commercial certification. Missing/invalid admission remains not_ready.

## Identity, workspaces & roles

[Authorization](<services/api/access.py>) rechecks the current credential, **selected tenant + active membership**, and session scope on every read/write. Organization admin status does not imply member-session content access. Non-owner projections omit usage, client_instance, owner/tenant IDs and raw human-edit author metadata.

| Session role | Permission boundary |
| --- | --- |
| owner | Implicit owner authority for roles/content/exports/deletion; not granted through the role table |
| viewer | Read; cannot upload, edit, export, renew or control |
| collector | Read + capture; upload/renew only tracks bound to the original credential/Origin |
| controller | Read + control; completion/new-track admission controls, **not capture** |
| Invite viewer | Independent session-limited grant; no account/management authority |

Passwords use salted scrypt N=16384/r=8/p=1 with a 12-character minimum. Cookies are HttpOnly/SameSite=Strict; cookie mutations require the exact Web Origin and `X-CSRF-Token`. Bearer writes need a configured client Origin or explicit no-Origin native mode. Tokens are hashed in SQLite, never query URLs, logs or localStorage.

**Revocation scopes differ.** Ordinary logout revokes the presenting login only, but stops all that user’s created/active owned tracks without stopping peer collectors; other independent logins remain valid. Selected-login revocation stops tracks bound only to that credential and preserves other logins/invitations; its inventory is not physical-device attestation. Password/revoke-all operations require the current password and revoke that user’s credentials/tracks and owned-session viewer invitations across workspaces, preserving peers/content. Security responses send no late Cookie-deletion header that could erase a successor login. See [account security](<contracts/account-security-v1.md>) and [login inventory](<contracts/login-inventory-v1.md>).

HTTP/WS Host must be singular/exact with a port; Origin is exact too. localhost and 127.0.0.1 are not implicit aliases. CORS cannot bypass Host. JSON bodies have a **65536-byte** cap, finite reading, UTF-8/identity encoding and depth≤32; duplicate keys, NaN/Infinity, extra fields and type coercion reject. Errors are fixed `{error:{code,message,retryable}}`, without submitted values, exceptions or secrets. [Security middleware](<services/api/security.py>) sets no-store, nosniff, no-referrer, DENY and self-only CSP without unsafe-inline/unsafe-eval. Actual browser compatibility still needs authorized validation.

## Track transport & stopping

See the [protocol contract](<contracts/api-v1.md>) and [stream manager](<services/api/streaming.py>).

1. Explicitly create a session/track and obtain a short grant; first in-connection authenticate is limited to 5 seconds. Production WSS/certificates are not deployed/accepted; local WS is not TLS proof. CAV1 has a **40-byte header**, PCM16LE/mono/16k, 1..3200 samples, **6440-byte** maximum complete message and a separate **2048 UTF-8-byte** control cap. seq/PTS are strings; epoch, continuity, uint64 overflow and byte-identical replay are checked.
2. Credit is an **absolute remaining budget of at most 32000 samples / 2 seconds** below the ACK watermark, not additive tokens. ACK durability is `volatile-realtime-buffer`, not completed ASR or restart recovery. Unique accepted samples and receipts commit in the same transaction; duplicate frames do not double meter.
3. Default token TTL is **300 seconds**; shared clients renew at 80% of actual TTL, about **240 seconds** for a full grant. `POST .../tracks/{tid}/renew {}` requires the original credential hash/Origin, current lease and authorization. A pending replacement alone does not extend a connection. Original-WS `reauthenticate` followed by `stream.reauthenticated` makes it effective, without changing epoch/generation or reviving expired authority. A new reconnect lease is not recognizer-context recovery.
4. Stop halts the local source before end/drain. Ordinary expiry may finish accepted work within a bound; security revocation invalidates generation, clears/cancels queues and suppresses late results rather than draining private output to revoked connections. Native model threads may retain a worker slot until true completion; do not claim the computation was killed.
5. Sessions use idle/live/draining + completed, not the entire future state machine. Defaults are 8 global, 2 per owner and 2 per session. Created reservations/draining consume capacity. Admission is atomic, duration is at most 7200 seconds and no-heartbeat reclaim is≤15 seconds.

[Default-off replay](<contracts/same-lease-audio-replay-v1.md>) uses original cached bytes only after positive same-connection/lease/epoch negotiation: at most **2 seconds / 100 frames / 32000 samples**, three attempts/connection. It is not disconnect, 30-second, cross-process/cross-epoch or lossless recovery. Four native clients do not implement this repair.

The [stop-first admission gate](<services/api/capture_gate.py>) has independent CAS for read+control users. It pauses/resumes **new tracks** only after all tracks end in an idle/incomplete session. It does not force-stop peers, extend retention/duration or change session state. Resuming still needs a new Start and actual authorization read. Six clients have source; native clients are uncompiled. It is not live pause/handoff.

## Phrase mode, online mode & drafts

Default `phrase`: 10ms RMS windows, at least 200ms speech, endpoint after 700ms silence or 12 seconds. This is **not neural VAD/streaming decoding**. Phrase/MT queues each hold 3; each track has one worker per stage, with one global ASR and one MT semaphore so stages can overlap. Backpressure is bounded; MT saturation preserves source with skipped_backpressure. Source finals commit first; MT failure never erases them.

Explicit `online` uses separate [transport](<services/api/online_transport.py>)/[pipeline](<services/api/online_pipeline.py>) and an approved private online worker, with no automatic Nano fallback/retry. Partials are volatile per-track projections, not durable cursor/history/search/human-edit/export/billing writes. Finals commit their actual source_revision before MT. Nonzero seq/PTS cannot resume in a fresh recognizer. Existing local supervisor/preflight remains Nano phrase-only; no automatic online deployment or selected/approved/tested real Cantonese online model is claimed.

[Draft candidates](<services/api/draft_candidates.py>)/[scheduler](<services/api/draft_translation.py>) need explicit online plus a separate flag. Repeated-prefix/max-wait candidates permit at most four attempts/segment, at least one second apart, using only idle MT with final waiters prioritized. **Already running calls cannot be preempted**, so finals can still wait. Drafts bind source revision/prefix, use the fixed revisable-machine-draft label, clear on rewrite/final/Stop/revoke and never enter history/export/usage. Unnegotiated native WS connections receive no added control; four clients have independent snapshot-only draft-display source, still uncompiled. This is not stable-span, fast/quality-tier or quality/P95 acceptance.

## Content & management contracts

- [Content](<services/api/content.py>): owner machine/human history, append-only human CAS, literal search; machine/reviewed TXT/JSON/SRT/VTT exports share one snapshot, at most 10000 segments, with `X-Result-Version`. Legacy TXT/JSON remains compatible. Timecodes are not word alignment.
- [History pages](<services/api/history_pages.py>): 1..20 machine/human rows per page, history_version + canonical keysets and independent latest_human_edit baseline. Changes return **409**, not mixed pages. Six clients have source, not large-history/continuous-revision acceptance.
- [Directory pages](<services/api/management_pages.py>): opt-in 1..20 members/roles, explicit Web Previous/Next and 20-row role UIs across six clients. Directory pins are not row CAS/permissions. Success/conflict/uncertainty/page failure requires explicit Reload, without hidden rereads/retries. Paging preserves input/original deadlines; 0.36 checks Android/macOS deadlines immediately before role POST. O(n) pins have 100000-row/32MiB scan and 1MiB response admission budgets, not an SLO.
- [Terminology](<services/api/glossary.py>): tenant/session versions, inheritance/empty override, 50 entries/4000 characters. Context freezes at enqueue and reaches MT as untrusted user JSON, not system instructions. Saves affect future segments only.
- [Events](<services/api/events.py>): authorized polling, 60-second/1000-event window,≤100 events/page and snapshot resync after window loss. Web/extension poll once/second with 15-second metadata refresh. Native clients use change-triggered actual snapshots, not full incremental merging. This is not SSE/WS fanout. Whole-directory final reauthorization prevents early rows revoked during later awaits from exposing old content.
- [Creation idempotency](<services/api/idempotency.py>): 24-hour user/tenant/route/body binding with hash-only receipts/deletion tombstones. Only an original unconnected created track recovers the same token/remaining TTL. Fixed in-memory keys, no auto retry; not all-time exactly-once, payment or cross-restart client recovery.

Web management stays inside the workbench. Extension and four native clients have owner session-role/terminology/retention source controls. Non-Web member administration, tenant-term writing, full workspace/session directory paging, invitation consent and complete deletion governance remain incomplete. Native clients are **NOT BUILT**; harnesses do not establish real Chrome MV3, permissions, saving or editor acceptance.

## Retention, deletion & metering

[Retention](<services/api/retention.py>) defaults to a candidate 30 days, configurable 0..365. **Zero days means 60 seconds after completion, not RAM-only, zero SQLite or immediate physical erasure.** Expiry denies content/events/history/search/export/terminology/audio admission. Owner-only limited retention metadata remains readable after expiry, not content authority. Shortening an old session can expire it immediately: a successful receipt clears content rather than falsely reporting failed saving.

Deletion cascades local content/history/invitations/session roles/terms. Hash-only creation-idempotency tombstones remain for their 24-hour window and cannot recreate content. Deletion receipts cover `local_sqlite_content` only, not WAL/free pages, backups, downloaded files, object storage or provider copies. Original audio is not persisted by default. The separate [Store](<services/api/store.py>) usage ledger retains an owner+tenant-derived hash, UTC day and aggregate unique sample count, without title/text/audio. Session deletion does not delete it. It is pseudonymous, not anonymous or a payment invoice; account/aggregate erasure, retention policies and financial reconciliation remain incomplete.

## Evidence & operational gaps

The current [retained check report](<artifacts/code-check/summary.json>) records **3098** assertions (Node 903 + Python 2179 + Windows source 9 + macOS source 7) at **2026-12-03T02:43:31.299Z (UTC)**. No-listener ASGI, temporary SQLite, mock WS/providers and source assertions verify contracts only; tests were not rerun for these documentation edits. [Publication verification](<docs/releases/v0.36.1-verification.json>) records the public 0.36.1 Release and downloaded hashes of 6 assets. Existing Starlette/httpx deprecation warnings are not hidden by installing packages.

Production HTTPS/WSS/certificates, verified signup/password recovery/SSO, complete organization policies, region/backup erasure, durable audio recovery, distributed workers/HA, tamper-resistant audit, real CPU/GPU capacity, Cantonese quality and P95 certification are unfinished. The project license is undecided; model licenses do not inherit package licenses. See [implementation status](<docs/implementation-status.md>), [T01–T30](<docs/remediation-status.md>) and [changelog](<CHANGELOG.en.md>). Product acceptance remains **0/98**.


<details>
<summary>Branch maintenance and targeted checks</summary>

> Publication branch: **server**. Canonical monorepo paths are retained; other apps/services are omitted. This is code-build-only, not a running/signed/accepted release. Root npm test, npm run build and check:all refer to the full main checkout and are NOT projection-wide validation commands. Use only targeted commands below; shared support/tests may still reference main-only targets.

```text
python -B -m unittest discover -s tests/api -p test_*.py
```

</details>
