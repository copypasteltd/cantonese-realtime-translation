# Chrome extension transcript export｜v1 source contract

> CODE BUILD ONLY. This closes the missing extension export **source entry** within T08; it is not Chrome, file-picker/provider, download-preference, filesystem, store or production acceptance. Tests use mock Chrome/storage/runtime/fetch, synthetic byte streams and fake DOM/file writers. No browser, service, model, audio source, native SDK, dependency install, Docker or WSL was started. The existing manifest permissions are unchanged.

## Explicit user workflow

The side panel now offers format TXT/JSON/SRT/VTT, edition machine/reviewed, Prepare export, Save copy and Cancel. Login, page startup, caption polling, capture authorization and session selection never automatically fetch or save an export. Format/edition are closed options, not arbitrary paths/URLs. Current selected session is required; export does not fall back to LAST, auto-create a session, complete a session or capture any audio.

The worker rejects a pending mutation/start/stop, RUN, creating/offscreen document or non-idle capture context. The panel blocks start/scope actions during export work but keeps logout, global Stop and Cancel as escape routes. Export is separate from normal caption rendering, original ASR partials, tentative MT drafts and user-edited title/scenario state. A completed unexpired owner session may export; capture/control/provider readiness is not a download grant or a prerequisite.

[Worker capability](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/src/transcript-export.mjs>) and [sidepanel save controller](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/src/export-panel.mjs>) are independent local modules shipped with the extension, not imports from another app or remote code. No chrome.downloads API or downloads/clipboard/debugger/content-script/external message permission was added.

## Exact message capabilities

[Messages](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/src/messages.mjs>) allow only the following added worker commands and listed fields. Existing service-worker routing allows these commands only from this extension’s exact sidepanel.html URL with no tab sender. An offscreen page, content script, external extension, different URL/query or arbitrary API request cannot use the capability. track.renew remains a separate exact-offscreen command.

| Command | Required fields | Optional fields | Result |
|---|---|---|---|
| export.prepare | clientRequestId,format,edition | none | Metadata receipt only |
| export.authorize | clientRequestId,receiptId | none | receiptId,permitId,authorizedUntilMs |
| export.chunk | clientRequestId,receiptId,permitId,offset | none | Bounded ordered base64 block |
| export.commit | clientRequestId,receiptId,permitId | none | Final fresh authorization metadata; consumes receipt |
| export.cancel | clientRequestId | receiptId | cancelled:true/false for matching operation only |

clientRequestId/receiptId/permitId are16..128ASCII letters/digits/underscore/hyphen, no terminal-newline aliases. Format and edition are the fixed eight combinations. Chunk offset is an actual integer0..8MiB and must equal the next unread offset. Extra/unknown fields, body/auth/URL injection and invalid message types reject before dispatch. Error output is a fixed export_* allowlist, never the HTTP response body, token, user text or exception string.

Prepare metadata is exactly the selected receipt’s allowlisted identity/format/digests:

```text
{receiptId,clientRequestId,sessionId,tenantId,format,edition,mime,filename,
 bytes,payloadSha256,resultVersion,expiresAtMs}
```

It has no raw transcript preview, bearer, server title/path or arbitrary Content-Disposition. Filename is locally derived transcript-{safeSID}-{edition}.{format}; MIME is exactly text/plain,application/json,application/x-subrip or text/vtt. ResultVersion is the single lowercase64hex X-Result-Version canonical snapshot identity. payloadSha256 independently commits the downloaded format bytes; they are not expected to be equal.

Chunk result is {receiptId,permitId,offset,nextOffset,totalBytes,base64,done}, at most32768decoded bytes (bounded base64 JSON). Zero-byte exports still require a single empty offset0/done block. Holes, duplicates, reordering, cross-receipt/client/permit use, zero-progress nonempty blocks and commit before all bytes have been read reject. A permit can be rotated by a new authorize step, resetting readOffset; prior permits then fail. There is no cursor/history/replay or resumable persisted export.

## Identity, permission and resource binding

The [worker integration](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/src/worker-core.mjs>) captures complete backend origin, credential identity/generation, user, selected workspace and selected session before network work. Host grant, current auth TTL, SCOPE binding, no RUN/offscreen and no pending mutation are rechecked after awaits and before each block. A local port is part of the full backend binding even though Chrome host patterns cannot narrow by port.

A dedicated bounded reader—not the generic JSON API path—performs fresh workspace reconciliation and matching owner snapshot reads. It requires explicit current read:true AND export:true, matching snapshot id/tenant_id and an explicit finite/null expires_at. Cached UI roles/permissions cannot grant export; stale cached denial also does not replace the fresh server decision. Organization admin has no implicit content right.

Fresh authority is checked before export GET, after the payload, at authorize, and at final commit after all blocks. Standard GET /v1/sessions/{sid}/transcript/export with fixed format/edition supplies the payload. No Idempotency-Key, mutation, audio/model call or automatic HTTP retry is used. If a matching normal snapshot refresh **already observes** read/export loss, it immediately invalidates existing export bytes/permits before persisting the new hint; another chunk fails without a per-chunk server fetch. Unobserved remote revocation is checked at the next fresh authorize/commit, not claimed instantaneous for each cached block.

Current HTTP401 is examined after the fetch resolves but before body/JSON/header parsing and before ordinary export-cancel nonce filtering. It clears only still-matching complete current credentials/scope; an old credential’s401 cannot remove a replacement login. The fact that an older export request was cancelled does not negate confirmed loss of the same credential used by its successor. Resource403/404/410 instead tombstones the matched selection’s permissions without globally logging out a valid bearer. Ordinary failed/stale requests do not surface private response text.

The panel immediately clears private captions/drafts/export/auth scope on the producer-confirmed current export_login_required, guarded by the original UI identity/read ticket. Scope/auth/base/session replacement and global Stop invalidate old work before asynchronous follow-up. A response from another identity must not restore metadata or unlock a new busy owner.

## Byte, time and memory limits

Each response/payload is incrementally read with an actual8MiB limit and12second request deadline. Content-Type must match selected MIME with optional UTF-8 charset only. Content-Encoding is absent/identity, Content-Length is a valid canonical nonnegative integer when present, and actual bytes must agree with it. X-Result-Version is one strict lowercase64hex value, rejecting folded duplicates and line breaks. TextDecoder(fatal:true) validates actual UTF-8, including sequences split over reader frames. Body reader cancel, abort and buffer scrub are attempted on errors, cancellation, timeout and identity changes. The authorization snapshots also use this reader boundary.

Only one current receipt is held by the worker, in process memory, with a60second lifetime. The timer invalidates bytes and permits; worker sleep/restart loses the capability rather than restoring content from storage. There is no export body/receipt/permit in storage.local, storage.session, status, logs, URL, offscreen messages or persisted job state. Existing account bearer storage.session behavior remains separate and is not expanded to transcript data. Runtime/Fetch/decoder/GC copies or OS paging cannot be guaranteed wiped.

Each fresh authorize mints a one-shot permit lasting at most5seconds and no longer than receipt, auth or content expiry. Chunks are serialized and guard-checked, without a fetch per32KiB block. Commit requires every byte read, repeats fresh authority, returns a short authorizedUntilMs and invalidates/wipes worker receipt+permit. The panel must still be current and before that deadline when writing/handoff occurs.

The5second transfer window may be too short for a slow machine/provider or maximum-size export; such a transfer fails and requires an explicit new prepare, not hidden extension or automatic restart. It is an intentional conservative code bound, not a measured performance guarantee. Full workflow time includes separate requests and an arbitrary user dialog wait; there is no claimed single end-to-end deadline. JS timestamps/timers use the current runtime clock, not independently trusted remote clock attestation.

## Sidepanel reconstruction and explicit save

The panel receives metadata first, never a transcript preview. After explicit Save it obtains authorize, requests blocks sequentially, strictly validates canonical RFC4648 base64/length/offsets/IDs, assembles at most8MiB and verifies local SHA-256 before requesting commit. Every commit field must match Prepare’s session/tenant/format/edition/MIME/fixed name/bytes/hash/result-version. Responses with alternate paths/body markup or malformed IDs never become a filename or DOM HTML.

The save controller binds identity/UI generation, request serial, selected options, receipt and permit. Checks occur after every awaited picker/message/digest/createWritable/write/close step. Scope loss, timeout, Cancel or a changed option wipes the owned byte buffer, cancels only its matching worker request and best-effort aborts an open file writer. A late catch/finally cannot clear a newer receipt/busy state. Normal unchanged-identity status polls preserve the receipt while still detecting external scope changes. A sidepanel pagehide/close/destroy invalidates its local work and revokes retained BlobURLs; it does not automatically stop a separately running capture.

### File System Access path

If showSaveFilePicker is available, its invocation occurs **synchronously in the explicit Save click stack**, before awaited authorization, to preserve user activation. The selected handle receives no bytes until reconstruction, digest and final fresh commit pass. The panel rechecks its short authorization deadline after createWritable/write and immediately before close, attempting abort on failure. The dialog—not the server filename—controls selected destination and explicit overwrite confirmation. This is not a guaranteed local-only or exclusive-new-file API.

Provider calls may block and may already have copied bytes; asynchronous abort or a post-close stale check cannot atomically recall a provider copy. A user-confirmed handle can target a remote/synced provider. No real browser permission/dialog/provider behavior, atomicity, durability, failure cleanup or overwrite interaction has been validated.

### Browser download fallback

Without showSaveFilePicker, explicit Save constructs one BlobURL and a fixed-name anchor download only after complete authorization/digest checks. It is not an automatic download or a chrome.downloads capability. A short delayed revoke releases the URL; Cancel/pagehide/destroy also revoke, and a new operation cannot accumulate old URLs. The browser decides default folder, prompt and possible duplicate/overwrite naming. A programmatic anchor.click after asynchronous work may be blocked or treated differently by browser policy; code cannot claim the file was saved merely because handoff was attempted.

Saved/downloaded/provider copies are outside server retention/SQLite deletion receipts. Logout or later revocation cannot recall bytes already handed to a browser/provider. There is no audio recording, diagnostic cache, clipboard export or filesystem path traversal capability introduced.

## Evidence and remaining work

New tests: [24worker](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/export-worker.test.mjs>), [21panel](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/export-panel.test.mjs>) and [9cross-module integration](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/export-integration.test.mjs>) methods—54synthetic/mock cases. They cover eight combinations, exact sender/message schema,8MiB/32KiB/60s/5s bounds, UTF-8/headers/hash independence, permissions/expiry/host/scope changes, status-first401, old cancellation/restart, no body storage, ordered frames, final reauthorization, fake FSA/Blob cleanup and unchanged manifest permissions. The original sidepanel fixed import count was updated to an exact six-local-module allowlist because the new module is intentional; the no remote scripts/HTML/storage/capture side-effect checks remain.

T08 now has independent source entries for extension and both mobile apps in addition to existing Web and desktop export. It is **source-complete for the scoped entry feature**, not product-accepted: actual Chrome installation/worker sleep, memory/timeout behavior, browser preference/user-activation/fallback blocking, file handles/provider overwrite/abort/durability, accessibility/visual layout, native compilation/device flows, store disclosures/signing and real network/retention races remain unverified. Extension now has [history/edit/search source](<extension-transcript-content-v1.md>); [version-bound history paging](<transcript-history-pages-v1.md>) now has six-client source; actual platform acceptance and extension/native role/term/retention management remain unfinished. The [T01–T30 objective](<../docs/remediation-status.md>) remains incomplete.
