# Windows / macOS transcript content｜v1 source contract

> CODE BUILD ONLY. T09 desktop source increment: owner history, separate human CAS drafts and literal search. No .NET/Swift compiler, native decoder, WPF/AppKit application, browser, listener, model, audio, SDK/install, Docker or WSL was run. Both native targets retain not_built, compiled:false and runtime_verified:false. Source assertions, independent Python models and in-process ASGI fixtures are not native execution or product acceptance.

## Explicit content workflow

Windows [content models](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/windows/Native/TranscriptContent.cs>) and [API adapter](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/windows/Native/ApiClient.cs>) are owned by its WPF [window](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/windows/MainWindow.cs>). macOS has independent [typed models](<../apps/macos/Sources/TranscriptContent.swift>), [API adapter](<../apps/macos/Sources/NativeAPI.swift>) and [MainActor content model](<../apps/macos/Sources/TranscriptContentModel.swift>) integrated through its workspace model and plain AppKit/SwiftUI controls. There are no cross-app imports, WebViews, HTML execution or transcript disk caches.

Login, snapshot polling and session selection do not automatically fetch history, search or save an edit. The user selects a durable segment ID, explicitly loads its history, edits separate human fields and explicitly saves. Explicit Reload replaces the selected baseline/draft. Search and previous/next replace a bounded result page; Clear stops owned content work and clears private text without an HTTP mutation. Content controls are blocked while local acquisition/start/stop or conflicting scope work is active. Starting/stopping sources and replacing account/workspace/session clear content requests and drafts before awaits.

Machine current text and machine revision history remain read-only. Human edit history and editable human source/translation/reason are separately labelled. The currently effective baseline uses the latest nonnull human field, otherwise the machine field. An untouched machine-following field is not copied into a new artificial human override. The existing export operation remains a separate capability.

## Existing API contract, no new endpoint

| Operation | Fixed resource | Authority and result |
|---|---|---|
| History | GET /v1/sessions/{sid}/segments/{seg}/history | Owner; current machine, immutable machine revisions and append-only human edits |
| Literal search | GET /v1/sessions/{sid}/search?q={encoded}&limit=50&offset={integer} | Owner; exact echoed query/session/page, at most50rows |
| Human edit | POST /v1/sessions/{sid}/segments/{seg}/edits | Owner/read/edit; expected_edit_version plus only changed source/translation and optional reason |

The fresh selected-session snapshot must match the current tenant/session, explicitly authorize owner+read (and edit for Save), and carry known unexpired content lifetime. Capture/control/model readiness is not an editing grant or a prerequisite; completed unexpired content may be reviewed. Viewer/collector/controller or organization role alone does not grant owner content history/search/edit access. All checks remain server-enforced.

Dedicated content transport pins current credential identity/generation, tenant, selected session and content-request nonce. It builds only the fixed paths and whitelisted query parameters. Search text is URL-encoded exactly; %, _, !, plus signs, composed/decomposed Unicode and URL-like text are literal data, not a regex or SQL fragment. No arbitrary URL/header, automatic retry, creation idempotency key, raw HTTP error body or user-content logging is introduced.

Each request, including the fresh authorization snapshot, is streamed under an actual8MiB limit and15second request bound. macOS retains its existing20second URLSession resource timeout. MIME/UTF-8 and typed response bounds are checked before publication; errors are fixed messages. These source bounds have not been measured against actual native transports or clocks. A large legal server response can be rejected by the smaller client budget.

## Typed scope, numeric and Unicode bounds

Current machine segment ID is a safe ASCII identifier1..128characters. Machine history row id is an independent numeric database row ID; segment_id binds it to the selected segment. Human row IDs and edit versions also remain separate. No numeric ID is coerced to a string segment ID. All response collections and known row identities are validated before replacing published state. Unknown credentials/leases/author metadata/raw JSON are not retained in the typed model.

Both desktop clients now request [version-bound 20-row history pages](<transcript-history-pages-v1.md>) with separate current machine/latest-human baselines and independent previous/next controls. Same-pin navigation replaces pages and preserves human drafts. Initial legacy replies remain bounded to200rows per collection and provide no page controls. Search remains50rows/page with bounded offset; no total-count or frozen-snapshot claim is made. Continuous revisions cause an explicit history conflict and require Reload; actual large-history/platform behavior is unverified.

Source/translation edits are nonblank strings of at most20000Unicode code points; optional reason is at most1000. Empty reason is omitted; a typed whitespace-only reason is rejected. Invalid UTF-8/surrogates and prohibited Cc controls reject; tabs/CR/LF and format characters alongside meaningful text follow the server edit contract. No trimming, normalization or transliteration silently rewrites submitted text. Search accepts1..500code points with a nonblank query. Windows applies ordinal equality; macOS compares UTF-8 bytes where exact literal equality is required rather than relying on Swift canonical-equivalent String equality.

Machine source_revision/revision must be consistent, final flag is an actual Bool true, timestamps are bounded0..359999999ms and IDs/scope must match. Read edit versions can reach2147483647; a new expected_edit_version is at most2147483646, so the final legal increment to2147483647 can be decoded but no further Save is allowed. Other native integer parsing is implemented with typed decoders and bounds. Native framework behavior for lexical JSON tokens such as1.0versus1, duplicate keys and Unicode details has not been executed or certified here.

## CAS, conflict and uncertain saves

Save sends one request containing the loaded human edit version and only changed text fields. Reason alone is not an edit. It never overwrites machine source/translation or pretends to create a model revision. A successful reply must contain a valid same-session/segment human row and edit_version exactly expected+1; UI publication is based on that verified server row, not an optimistic copy of the request.

HTTP409 preserves the copyable draft and loaded baseline, marks conflict and requires explicit Reload before another Save. No hidden GET, key rotation, retry loop or last-write-wins fallback resolves it. Ambiguous network/validation failures do not imply that the server did not commit; copy/reload is the recovery instruction, and there is no cross-restart mutation receipt. Successful Windows Save installs the verified server human row atop the loaded machine baseline; Reload is explicit to refresh machine history. macOS retains the confirmed reply separately and requires explicit Reload before another edit. Normal caption polling never replaces the human text being edited.

## Identity, cancellation and known permission loss

A new account/workspace/session/segment selection invalidates old request ownership and clears prior history/baseline/draft. Old success/error/finally handlers cannot repopulate a new selection or release its busy owner. Captured identity/API owner and session/workspace/generation checks precede ordinary display serial filtering. Current credential401 is handled before body parsing, content nonce and cancellation, while a replacement identity is protected first. A cancellation serial cannot hide confirmed loss of the same credential.

Resource403/404/410 does not revoke an unrelated valid bearer globally. Current resource denial clears the matching selection and private content; known permission loss discovered by normal polling also clears content before awaited cleanup. Ordinary network failure and409keep drafts for recovery.

Two review findings were corrected: macOS content preflight now uses the same incremental8MiB reader as history/search/edit rather than buffering a generic snapshot first; Windows fresh permission denial clears the API baseline and returns a typed authority error. Since clearing that API baseline cancels the operation token, Windows UI authority cleanup uses a cancellation-independent complete identity/selection/serial/tenant/SID/API-generation fence. Successful results still require an uncancelled token. This prevents its own cleanup cancellation from swallowing a known denial or allowing an old identity to clear a new one.

## Evidence and remaining T09 work

- [20Windows tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_windows_content.py>) and [20macOS tests](<../tests/native/test_macos_content.py>): source/independent reference assertions, not C#/Swift parser execution. Existing native regressions and platform source checks remain in the unified run.
- [10independent lifecycle/reference tests](<../tests/native/test_transcript_content_reference.py>) exercise [the finite Python oracle](<../tests/native/transcript_content_reference.py>): changed-only fields, conflict/no-retry, generated identity replacements, draft preservation and bounded literal pages. This oracle describes required behavior; it does not run native implementations.
- [8no-socket API tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_desktop_content_contract.py>) use memory SQLite and synthetic text for owner isolation, numeric history IDs, partial overrides, concurrent CAS, literal %,_,! search, completed/expired/revoked scope and unchanged machine/billing state.

T09 is **partially source-remediated**: desktop entries are delivered, and Android/iOS now have separate [mobile content source](<mobile-transcript-content-v1.md>); extension now has [content source](<extension-transcript-content-v1.md>); version-bound paging now has [six-client source](<transcript-history-pages-v1.md>); native [session-owner management](<session-management-v1.md>) now has independent source; organization/member administration, tenant glossary writing, directory pagination and actual paging/platform acceptance remain unfinished. Native compilation, Foundation/System.Text.Json behavior, WPF/AppKit editor focus/selection/keyboard/accessibility/layout, actual cancellation/network ordering, real-world large histories and device/platform acceptance remain unverified. No validated EXE/DMG/APK/IPA is delivered. The [T01–T30 objective](<../docs/remediation-status.md>) remains incomplete and product acceptance remains0.
