# Chrome extension transcript content｜v1 source contract

> CODE BUILD ONLY. T09 source increment: explicit owner history, human CAS drafts and literal search in the extension sidepanel. Evidence uses strict fake DOM/runtime, mock Chrome/storage/fetch and synthetic text; no browser, listener, real network, model, audio, SDK/compiler, install, Docker or WSL was run. Passing tests do not establish Chrome UI/worker/platform or product acceptance.

## Explicit independent controls

The extension owns a [content capability and pure validators](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/src/transcript-content.mjs>), [plain DOM panel](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/src/content-panel.mjs>), exact runtime messages and Worker/sidepanel lifecycle hooks. No private code is imported from another app. Root build copies both new local modules into the independent extension distribution. No manifest permissions, content scripts, external message entry, remote scripts, clipboard or downloads capability was added.

The user selects a safe segment ID or a durable/search-page choice, then explicitly loads history, edits a separate human copy or searches literal text. Login, launch, normal caption polling and selection never automatically load history or save edits. Machine current and revision history are read-only; human history, loaded edit version, source/translation/reason draft and save status are separate labelled native controls. Output uses textContent/value, never HTML or executable markup. The effective baseline uses the latest cumulative human row field if nonnull, otherwise the machine field, matching the server; it does not scan older rows to invent an override.

Capture/start/stop, scope changes and export work are mutually gated with content requests. Completed unexpired owner content remains reviewable; capture/control/model readiness is not a content grant. Logout, global Stop, Clear and pagehide synchronously invalidate local requests and clear private state before awaited cleanup. Normal unchanged-identity status polling preserves drafts and detects known permission loss. Content/export controls do not launch another tab, request media or persist drafts. Web remains the separate entry for roles/terminology/retention administration.

## Exact messages and public projections

Only the extension’s exact sidepanel.html URL with its own sender ID and no tab sender may use these Worker capabilities. Offscreen/content/external senders and arbitrary URLs/fields reject before dispatch. IDs are complete ASCII letters/digits/underscore/hyphen; request/load-token IDs16..128, segment IDs1..128, with no trailing-newline aliases.

| Command | Required fields | Optional fields | Result |
|---|---|---|---|
| content.history | clientRequestId,segmentId | none | clientRequestId,loadToken,sessionId,tenantId,expiresAtMs,history |
| content.search | clientRequestId,query,offset | none | clientRequestId,sessionId,tenantId,page |
| content.save | clientRequestId,loadToken,segmentId,expectedEditVersion | sourceText,translatedText,reason | clientRequestId,loadToken,sessionId,tenantId,result |
| content.cancel | clientRequestId | loadToken | cancelled:boolean |

Save needs at least one supplied text field and an actual integer expectedEditVersion0..2147483646. Unknown fields/coercion, blank or unsafe text, invalid IDs, arbitrary paths and reason-only edits reject. A finite content_* error allowlist replaces HTTP response bodies/exception text. The original generic API/capture/create/export protocols are preserved.

Pure exported validateHistory,validateSearch,validateSave return detached snake_case whitelist projections following the existing server response schema. createEditPatch returns snake_case expected_edit_version plus only actually changed text fields and optional nonempty reason. These helpers do not initialize a service, timer or background task at import. Unknown credential/author/lease metadata is discarded. Current machine id is a string segment ID, while history id is an independent numeric database row ID. Actual Bool final, safe integer versions/times, ordered unique history IDs, contiguous human versions, nullable human fields and scope are validated before any publication.

Search pages validate exact SID/query/limit50/offset, at most50unique segments and consistent human decoration/effective fields. Literal percent, underscore, exclamation, plus and Unicode are encoded data; no normalization, silent trimming, wildcard/regex expansion or client SQL exists. Pages replace rather than concatenate, and a full page does not prove a remaining count or a stable server snapshot. Offset is bounded0..1000000.

## Fresh authorization and bounded transport

The Worker captures the complete backend, bearer identity/generation/expiry, user, active tenant and selected SCOPE session. No LAST fallback or automatic session creation is used. Current host permission, exact credential/selection, no RUN/offscreen and no pending scope mutation are rechecked after awaits. Existing normalized HTTPS and loopback policy is unchanged. Authorized remote HTTPS is product configuration; all tests use mocks and make no real requests.

Fresh workspace reconciliation and same-session snapshot authority run before and after history/search/save. Owner+read and explicit unexpired lifetime are required; Save additionally requires edit. Cached UI roles do not grant authority and a stale cached false does not replace a fresh decision. A normal matching snapshot that already confirms read/owner or active edit loss invalidates the cached load capability before persisting that permission hint.

A dedicated reader streams JSON, including fresh authorization snapshots, under8MiB actual bytes and a12second per-fetch deadline. It validates single JSON UTF8 Content-Type, absent/identity encoding, canonical length when present and fatal incremental UTF8 decoding. Malformed, oversized or incoherent whole responses reject, not partially render. Abort/body-cancel/reader release and temporary text release are best effort; JavaScript strings, Fetch/runtime copies, GC and OS paging cannot be guaranteed erased.

Source/translation edits are at most20000Unicode code points each; reason1000, query1..500. Human text must contain meaningful non-C/Z text, with invalid surrogates and prohibited Cc controls rejected (tabs/CR/LF follow the server contract); visible text may retain Cf. No code-unit maxlength truncation or normalization rewrites a draft. Read human versions can reach2147483647; writable expected versions stop one earlier. JS parses JSON numbers as Number with safe-integer bounds; native/JS lexical numeric distinctions are not independently attested.

The actual serialized human-edit UTF8 JSON must also fit65536bytes, independently of the8MiB response bound. Sidepanel and Worker check that budget before Save network activity. Invalid/oversized local drafts are retained with no POST. A legal character count alone does not imply a legal byte count.

## Private load token, CAS and cancellation

One validated history baseline is held in Worker memory with a random loadToken and a maximum5minute lifetime, further limited by auth/content expiry. The baseline binds complete captured identity, tenant, SID, segment and loaded human edit version. Public responses are detached; mutating the panel’s received object cannot change the Worker baseline. Worker restart/sleep loses the capability; it cannot be reconstructed from storage. Neither transcript, draft, loadToken nor baseline is written to local/session storage, status, offscreen messages, logs or URLs. Existing account bearer storage is unchanged.

Save must match the loaded token, identity/segment and edit version. Supplied unchanged fields are omitted; untouched fields keep following machine values rather than becoming human overrides. One POST uses only changed source/translation and optional reason; no Idempotency-Key, retry or machine mutation is introduced. Before dispatch the baseline is blocked, so success,409or uncertain/malformed replies cannot silently resubmit. A valid201 must have same scope and exact expected+1 human row; only that verified row is reported as success. Panel keeps the loaded baseline/draft copyable and requires explicit Reload, rather than replacing machine text optimistically.

New load/search replaces the previous baseline. Cancel only targets its own current request or idle loaded token; an old request ID/token cannot cancel a newer load/save. Scope, Start/Stop, expiry and export invalidate content ownership. UI requests have independent identity, selection and busy-owner serials; stale successes/errors/finally code cannot restore old text or unlock a successor. A user may cancel and begin a new operation while an old promise settles.

Current401 is handled after full credential comparison but before body/nonce/cancellation. Known403/404/410 also checks the full still-selected credential/tenant/SID before invalidating: cancelling locally does not suppress a subsequently confirmed denial for that same scope. Old identity/session denials return cancellation and cannot clear replacement data. Resource denial preserves a valid global bearer while clearing private resource state. Host authority checks the captured UI identity before ordinary request serial filtering.

A content.cancel acknowledgement is not a fresh authorization request. Its failure is excluded from both content-specific and generic resource-error clearing; a late cancel error cannot erase newly loaded same-scope drafts. This differs from a late denial on the original history/save request, which remains authoritative after Cancel. Both cases have separate regressions.

## UI races and remaining limits

The sidepanel validates complete response envelopes, local token expiry and projected content before mutation.5minute expiry, new account/workspace/session, known permission loss, global Stop and pagehide clear history/drafts.409or an uncertain Save retains a copyable draft and version, blocks Save and asks for explicit Reload; it never performs a hidden recovery GET. Empty or malformed history/search cannot populate partial results. Startup with no selected snapshot is safe. Plain labels, native selects and readonly textareas are part of source implementation, not browser layout/accessibility evidence.

The extension now requests [version-bound 20-row history pages](<transcript-history-pages-v1.md>) with independent latest-human baseline, explicit machine/human previous/next controls and rotated load-token binding. Same-pin navigation preserves drafts and replaces rather than accumulates pages. Only initial legacy responses retain the200-row cap with no page controls. Over8MiB replies still reject. The12second fetch limit is a source bound, not a measured SLO. Actual Chrome installation, worker suspension, messages, keyboard/IME/selection/accessibility, memory and real network/retention interactions remain unverified; native targets remain uncompiled.

## Evidence

[24Worker tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/content-worker.test.mjs>), [22panel tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/content-panel.test.mjs>), [11Worker integration tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/content-integration.test.mjs>) and [8host lifecycle tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/content-host.test.mjs>) provide65new synthetic/mock methods. They cover strict validation/limits, detached scope, nullable override fallback, fresh owner/read/edit,64KiB serialization, whole-response parsing, no retry, old token/cancel isolation, current401and cancelled late resource denial, old identity protection, normal-poll draft preservation and cleanup. The host’s dependency assertion now explicitly allows seven local modules, retaining no HTML/remote script/storage/capture side-effect checks.

T09 history/edit/search entries now have independent source in all six clients. Version-bound paging is now [source-integrated](<transcript-history-pages-v1.md>); [session-owner role/glossary/retention management](<session-management-v1.md>) now has independent source; organization/member administration, tenant glossary writing, directory pagination and actual browser/native/platform acceptance remain unfinished. Passing tests and focused review do not close the [T01–T30 objective](<../docs/remediation-status.md>) or any product acceptance.
