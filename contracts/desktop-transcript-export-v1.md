# Desktop transcript export and explicit save-copy｜v1 source contract

> CODE BUILD ONLY. Windows and macOS now have independent export/download/save-copy **source**, not compiled or runtime-tested native features. No .NET/Swift compiler, SDK/restore, App/dialog/file-save execution, browser, audio, model, service, Docker or WSL was used. Python reference/source checks and in-process ASGI fixtures are not execution of C#, Swift, native HTTP or filesystem APIs.

## Explicit editions and formats

Both desktop apps reuse the owner-authorized endpoint:

```text
GET /v1/sessions/{sid}/transcript/export?format=txt|json|srt|vtt&edition=machine|reviewed
```

The four formats and two editions are closed enums, yielding eight explicit combinations. No arbitrary query, URL, filename, redirect, POST or creation-idempotency header is accepted for export. Generic account/session request builders remain query-free. Login, directory refresh, capture, polling and snapshot display do not start export or save automatically. Export controls require no active/starting/stopping source and current selected identity/workspace/session. macOS additionally requires native release not pending.

Windows [API](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/windows/Native/ApiClient.cs>), [export module](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/windows/Native/TranscriptExport.cs>) and [WPF entry](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/windows/MainWindow.cs>) are app-owned. macOS [API](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/macos/Sources/NativeAPI.swift>), [export module](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/macos/Sources/TranscriptExport.swift>), [model](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/macos/Sources/WorkspaceModel.swift>) and [SwiftUI entry](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/macos/Sources/App.swift>) are independent; neither imports another app’s private code.

Windows uses an explicit Export/save-copy action: authorized download, user SaveFileDialog, final reauthorization, new-file commit. macOS separates Export (memory-only receipt) from Save copy (explicit NSSavePanel). Neither shows raw downloaded content or trusts server title/Content-Disposition as a path. Default basename is derived only from fixed prefix, validated session ID, enum edition and format. Format/edition selected at operation start stays attached to the receipt even if later controls change.

## Read does not imply download authority

Before the export GET, a fresh selected-session snapshot must match captured account/API generation, workspace and session and positively authorize **read AND export**. Snapshot expiry must be explicitly present (finite epoch or explicit null), not inferred as unlimited from a missing legacy field. Completed sessions may still export while authorized/unexpired: capture, control, active provider or incomplete state is not required.

List hints, owner-like organization roles and ordinary readable captions are not export grants. Viewer, collector and controller fixtures can read but do not download. Server owner authorization and retention checks independently apply on every export request. There is no modification of machine history or automatic completion of a session.

After the user chooses a destination, both UIs perform another fresh permission/expiry/scope GET and verify current operation ownership before writing. macOS also rechecks snapshot authority after downloading before publishing its memory receipt; Windows revalidates before and after the modal dialog. A new permission GET does not prove downloaded text is the latest server revision, nor guarantee that authorization cannot change remotely immediately afterward. Existing immutable content/version semantics and server response delivery limits remain.

## Bounded response contract

| Format | Required media type |
|---|---|
| txt | text/plain |
| json | application/json |
| srt | application/x-subrip |
| vtt | text/vtt |

Content-Type is checked against the selected format; when charset is present it must be UTF-8. X-Result-Version must be one64-character lowercase hexadecimal value, not an arbitrary/multi-value string. Declared Content-Length, when present, must be valid and≤8MiB; successful complete body length must agree. Actual UTF-8 is validated strictly. The server’s standard no-store/nosniff headers are exercised by ASGI fixtures; redirects/cookies/persistent response caches remain disabled in desktop transports.

Export payloads are read incrementally with≤8MiB actual bytes. Windows uses ResponseHeadersRead plus32KiB chunks and scoped15second request/body cancellation; macOS uses URLSession.AsyncBytes with the existing ephemeral request/resource timeouts. This is per-request bounding, not a single deadline for the entire multi-request/dialog operation. A server export larger than8MiB is refused even though the server segment cap is10000. Windows’s newly added authorization-snapshot reader is also incrementally capped; macOS reuses its existing snapshot adapter, whose size check follows URLSession materialization. Do not infer that every preexisting native JSON response has a streaming allocation cap.

Receipts retain a single in-memory payload plus bounded metadata: selected session/tenant, format/edition, server result version, local payload SHA-256 and byte count. Windows owns a private byte clone; macOS exposes metadata while keeping Data inside the API adapter. There is no disk cache, transcript preview, clipboard transfer, credential persistence or automatic export upload. Windows best-effort wipes owned buffers; macOS releases Data/receipt references. Runtime/OS copies, paging, crash dumps or guaranteed memory zeroization are not validated.

**X-Result-Version and payload SHA-256 are different digests.** The server result version commits a canonical content snapshot, shared across formats for the same edition/revision. TXT/JSON/SRT/VTT bytes differ; local SHA commits downloaded bytes, not server identity, legal authenticity or another format’s content. JSON contains its own result_version. The client does not pretend the two hashes are equal or that an authenticated response is a signed document.

## Cancellation and failure ownership

API generation/bearer/session/workspace and a separate export-operation nonce are captured before await. The nonce changes on Cancel, receipt discard, new export or private-scope invalidation. Every asynchronous body/result publication rechecks it; old same-identity success cannot resurrect a cancelled receipt, and an old catch/finally cannot erase a newer receipt or release a newer busy slot. Login/logout/close, workspace/session changes and capture Start clear/cancel old export state synchronously before their asynchronous work.

Header authority is ordered deliberately: first reject a replaced identity, then process an already received **current authenticated401**, then apply export-serial/cancellation filtering to ordinary results. Cancelled rendering must not swallow an authoritative current401. An old identity’s401 must not clear a newer login. Transport cancellation that produces no HTTP status is still a cancellation, not invented proof of revocation.

Current401 clears private caption/directory/export/credential scope and stops owned capture through the existing cleanup. Current403 invalidates workspace scope without discarding an otherwise valid bearer;404/410 clear the affected session. Ordinary malformed/network/cancel errors do not create files or display raw response bodies/credentials. Fixed unavailable notices remain distinct from successful save. No automatic GET retry or export-resume protocol is added.

UI request/busy tickets are independent from render counters. Modal/panel waits can allow other callbacks, so scope and operation are checked again after each wait. A programmatic stale completion cannot write another account’s transcript to a destination chosen for an earlier export. Physical clickability, cancellation timing, panel dismissal and framework callback behavior are not established by source tests.

## Explicit new local file only

Save requires a user-selected destination, never an automatic filename/path from the server. Existing targets are refused; overwriting, directory creation, temporary autosave and background saving are not supported. The extension must match the receipt format.

Windows path preflight requires a drive-qualified absolute local path, normal components, matching extension, existing parent, no UNC/device/ADS/reserved aliases/control paths and no reparse/link ancestors. The final synchronous FileMode.CreateNew/FileShare.None write refuses an existing target. Only a successfully opened new file is eligible for cleanup after write failure; an overwrite refusal cannot delete the existing file. Partial-new-file cleanup may itself fail and is subject to native filesystem races.

macOS requires a file URL with a matching extension, no remote authority/traversal/device-like/control path, existing non-alias/non-symlink directory ancestors and **volumeIsLocal==true**. file:// alone does not establish local storage: a normal-looking /Volumes path can be a remote SMB mount. This case was found during source review and fixed. The target must not exist; Data.write(withoutOverwriting) makes the final exclusive new-file attempt. A failure may leave an incomplete new file; it does not overwrite an existing file.

The [macOS entitlements](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/macos/permissions.entitlements>) add only com.apple.security.files.user-selected.read-write alongside existing sandbox/audio-input/network-client declarations. No full-disk/download-folder access or persistent security bookmark is introduced. The existing packaging script copies/signs those declarations when later built; no native signature/build was executed here.

Final authority checks and bounded write are synchronous on the UI/MainActor path (Windows also holds API state lock), with no intervening await that permits identity replacement. This is not an immutable filesystem snapshot: ancestor replacement/hard links/privileged OS changes, filesystem locality metadata, antivirus/backup behavior and write crash durability remain unverified. A user-chosen local folder may be synced by separate software; the app cannot prove that no later external copy occurs. Saved copies are intentionally outside server retention/deletion receipts and cannot be recalled on later logout or server deletion.

## Evidence and limitations

- [Windows18source/reference tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_windows_export.py>) and [macOS21source/reference/configuration tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_macos_export.py>): enums/endpoint/type/version/UTF8/budgets, same-scope401 order, op nonce, fresh authorization, explicit panel/new-file-only commit, local paths and least-privilege sandbox declaration. They do not execute C#/Swift, HTTPClient/URLSession, AppKit/WPF or filesystem APIs.
- [8 independent Python reference cases](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_export_reference.py>) and [finite oracle](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/export_reference.py>):generated account/session replacement, stale busy release, cancel/401 precedence, read-versus-export, expiry and explicit new-file commit rules. These model requirements, not a port or native implementation run.
- [6 in-process native bearer export tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_native_export_contract.py>):all8format/edition combinations, MIME/no-store/nosniff/version, read-only roles, expiry/credential/workspace rejection, reviewed source/history immutability, payload-vs-result digest distinction, completed sessions and exclusion of volatile partials. Memory SQLite/no-socket ASGI only, no lifespan/model/device.

Both desktop capability files remain not_built, compiled:false/runtime_verified:false. Actual native compilation, sandbox/panel permissions, UTF-8/header framework behavior, local-volume/filesystem races, save cancellation/failure cleanup, signing/notarization, accessibility/layout and real network retention races remain unverified. Extension now has [bounded export source](<extension-transcript-export-v1.md>) and Android/iOS have [provider-copy export source](<mobile-transcript-export-v1.md>), still runtime-unverified. Windows/macOS also have [history/human-CAS/literal-search source](<desktop-transcript-content-v1.md>); Android/iOS have [mobile content source](<mobile-transcript-content-v1.md>); extension has [content source](<extension-transcript-content-v1.md>); [version-bound history paging](<transcript-history-pages-v1.md>) now has source across six clients; native retention/role/glossary management and product acceptance are unfinished. No claim that all remaining work is blocked only by runtime restrictions.
