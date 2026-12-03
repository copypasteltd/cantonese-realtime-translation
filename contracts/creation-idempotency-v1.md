# Session and track creation idempotency｜v1 code contract

> CODE BUILD ONLY. Implemented code and mock/in-process evidence only; no listener, model, browser, device or native application was started. This is bounded resource-creation recovery, not a transaction/payment exactly-once guarantee or audio replay.

## Supported operations and key format

Optional single HTTP header `Idempotency-Key: <key>` is supported on authenticated `POST /v1/sessions` and `POST /v1/sessions/{sid}/tracks` only. Key matches ASCII `[A-Za-z0-9_-]{16,128}`; duplicate/malformed headers return400 `invalid_idempotency_key`. Omission preserves legacy non-idempotent creation. Other endpoints do not gain idempotency just because a key is supplied; clients refuse to attach this header to login, renew, complete, reads or unrelated mutations.

Use a random operation UUID, not a username, bearer, audio, title or hash of a secret. The header is not authorization; normal cookie-CSRF/exact Origin or trusted-client bearer, active membership and resource scope checks still apply on every attempt. Do not log operation keys as a substitute for a protected audit policy.

## Identity, body and route binding

A receipt is identified by SHA256-derived `(tenant,user)` scope + operation namespace + SHA256(key). Payload fingerprint is UTF-8 compact sorted-key JSON, including validated server defaults. Track namespace includes SHA256(session ID), so reusing a key in a different session cannot recover another session’s track. Same key and changed request body returns409 `idempotency_conflict`; no second resource is inserted.

Lookup, resource insert, usage row and receipt insertion use the same caller-owned SQLite `BEGIN IMMEDIATE` transaction. Concurrent identical attempts return one resource ID. Receipt write/capacity failure rolls back the resource. A receipt stores only scope/key/request digests, operation namespace, nullable resource IDs, optional auth digest, creation and expiry timestamps. No raw key, request body/title, raw bearer or stream token is stored. Digests and surviving receipt metadata remain pseudonymous, not proven anonymous.

## Session replay

Both original and replay return201 `{session:<current authorized snapshot>}` plus `Idempotency-Replayed:false|true`. This is not a byte-for-byte cached response: current version/title/completion/permissions are re-read after authorization, including after awaits. Retries do not reset content expiry or create a fresh usage record. If the session content has expired or access was revoked, replay fails under current authorization; an old key cannot restore access.

## Unconnected track replay

A track response may be recovered only while the original reservation is still `created`, lease_generation0, seq/PTS0, unexpired and not reaped/renewing, with a noncompleted/nondraining authorized parent session. Only the same original login credential and exact Origin may recover it. Being the same account with a different login credential is insufficient.

The stream token is reconstructed using HMAC-SHA256 keyed by the presented original login credential over a fixed track-create domain + receipt key digest + original track ID/epoch. Only its usual digest is in the track row. The recovered token/ID/epoch are unchanged; the response reports actual remaining TTL `0 < expires_in <=300`, never extends the original token/lease.

Active, ended, expired, reaped, already-promoted or pending-renewal tracks return409 `idempotency_result_unavailable`, not a fresh track or rotated token. Scope mismatch returns403 `stream_scope_mismatch`. Capacity limits and current auth checks remain enforced. No server-microphone or inference work is involved in creating/replaying a reservation.

## Deletion and finite retention

Receipts last24hours from first creation, not from last replay. Each user/tenant scope permits at most1000live receipts across supported operations; overflow returns429 `idempotency_limit` and rolls back creation. Each new receipt removes at most100expired entries, avoiding unbounded synchronous cleanup. Session/track deletion uses FK `ON DELETE SET NULL`, retaining a hash-only tombstone until receipt expiry. A matching current user/tenant/route/key/body gets410 `idempotency_resource_deleted`; foreign identities or unknown keys do not learn the tombstone. No deleted content or resource is recreated within that window.

After24hours, server deduplication is no longer guaranteed: an expired key may be treated as a new operation. Clients use monotonic elapsed-time deadlines and fail locally instead of silently rotating/reusing an ambiguous expired operation. Users must first inspect existing resources and then explicitly choose a new action or sign in again. There is no durable all-time exactly-once claim. Receipt metadata TTL is independent of local transcript deletion; backups/physical SQLite erasure/aggregate usage policies remain separate unfinished contracts.

## Client behavior and limits

- Web: one pending session operation and one microphone-track operation in page memory; fixed client_instance/body per attempt. On HTTP/network/timeout failure keep the key; another explicit user action with the same scope/body reuses it. Valid success clears only that exact pending operation. Account/workspace/session changes discard old scope.
- Extension: production SW imports packaged CreationOperation; session1 and track-per-source≤2 pending slots remain in worker memory. Before an uncertain track POST, persist only a RUN uncertainty marker, not the key/body/token. Stop never completes an uncertain owned meeting; only a same-source explicit retry can recover with the original in-memory key. A worker restart loses that key and fails `creation_recovery_required` rather than creating a replacement. There is no crash-durable session-create replay guarantee.
- Windows/macOS: independently implemented bounded pending session/source operations, fixed body/client_instance, generation + pending identity checks and monotonic24h deadlines.
- Android/iOS: independently implemented session1/mic-track1 pending operations, immutable wire body, identity/token/session generation recheck after IO/await, monotonic24h deadline, strict lease validation before clearing pending.
- None performs automatic/background HTTP retries, fresh-key fallback on409, credential persistence or retry-triggered recording. A cancelled network call cannot undo a server commit. Closing/restarting a client loses in-memory keys; inspect server resources before repeating intent.

## Evidence

[Receipt unit tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_idempotency_store.py>), [ASGI creation replay tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_creation_replay.py>), [browser operation helper](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/packages/protocol/test/creation-key.test.mjs>), [Web tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/web/creation-idempotency.test.mjs>) and [extension tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/workspaces.test.mjs>) cover hashes, header grammar, conflicts, expiry, scope, concurrent replay, tombstones, token reconstruction and uncertain cleanup. [Desktop](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_desktop_idempotency.py>) and [mobile](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_mobile_idempotency.py>) tests are source/reference checks only: four native targets remain not_built, not proof of C#/Swift/Kotlin compilation, native HTTP or device behavior.
