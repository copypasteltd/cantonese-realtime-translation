# Android / iOS transcript content｜v1 source contract

> CODE BUILD ONLY. T09 mobile source increment: owner history, separate human CAS drafts and literal search. No Kotlin/Swift compiler, Gradle/Xcode/SDK, org.json/JSONDecoder runtime, app/device, browser, listener, model, audio, installation, Docker or WSL was run. Both mobile targets retain not_built, compiled:false and runtime_verified:false. Source assertions, independent Python models and in-process ASGI fixtures do not establish native execution or product acceptance.

## Independent explicit workflow

Android owns its [typed content model](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/android/app/src/main/java/local/cantonese/caption/TranscriptContent.kt>), [plain native panel](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/android/app/src/main/java/local/cantonese/caption/TranscriptContentPanel.kt>) and dedicated API/account ticket integration. iOS owns its [typed values](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/ios/Sources/TranscriptContent.swift>), [MainActor model and plain UIKit controls](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/ios/Sources/TranscriptContentModel.swift>), NativeAPI actor and Workspace integration. There are no cross-app private imports or runtime downloads.

The user explicitly selects a durable segment, loads/reloads history, edits a human copy, saves changed text, or searches literal text. Login, scope selection, normal caption polling and view creation never automatically load content history/search or save a draft. Machine current text and machine revision history remain read-only; human history, effective baseline, edit version and editable human fields are separate. Changing segment clears old detail before another request. Normal unchanged-scope polling does not replace typed drafts.

Content controls require idle local capture/start/stop and no conflicting scope action. Start, Stop, account/workspace/session replacement and background/disappearance synchronously clear private history/baseline/draft and cut off request ownership before asynchronous cleanup. Android onStop clears its panel and account content operation; its Logout/Stop/Cancel escape routes remain explicit. iOS scene changes/onDisappear clear content through the parent Workspace and release its selection. Activity/scene recreation does not restore private drafts from preferences/files or saved instance state. Platform keyboard, undo, selection, OS snapshots, paging and process memory are not certified erased by this source implementation.

## Fixed API and permissions

The clients consume existing owner routes, without adding a public endpoint:

| Operation | Resource | Required current scope |
|---|---|---|
| History | GET /v1/sessions/{sid}/segments/{seg}/history | Owner + read, explicit unexpired content lifetime |
| Search | GET /v1/sessions/{sid}/search?q={literal}&limit=50&offset={integer} | Owner + read, same session/workspace |
| Human edit | POST /v1/sessions/{sid}/segments/{seg}/edits | Owner + read + edit, loaded CAS baseline |

A completed, unexpired owner session remains reviewable; capture/control/provider readiness is not a content grant or prerequisite. Viewer/collector/controller or organization role alone does not grant owner history/search/edit access. Fresh authoritative snapshots before and after content operations validate matching SID/tenant, permissions and expiry. History/search do not require edit; Save passes the additional edit gate explicitly. Ordinary caption polling does not cancel read-only content merely because edit is false.

The dedicated content reader also streams fresh authorization snapshots under the same actual8MiB response bound. Android retains OkHttp read/connect/write15seconds and call20seconds; iOS retains request15/resource30seconds. Body/MIME/encoding/length/strictUTF8 and typed collection bounds are validated before publishing values. HTTP errors use fixed statuses/messages without private response-body logging. There is no arbitrary origin/path/header capability, automatic network retry or creation Idempotency-Key on human edits.

## Separate identity and request ownership

A content operation binds backend API instance, account epoch/generation and bearer, selected workspace/SID, content operation nonce and selection/busy owner. It is independent of the normal caption polling serial. Android allocates its account/API operation ticket before enqueueing dedicated IO work and checks it immediately before dispatch. iOS chains ticket-specific actor invalidation, checks current parent task ownership before entering the actor, and rejects a cancelled delayed task before allocating a new nonce. An old cancellation cannot erase a newer actor operation, and old completion/finally code cannot unlock its controls.

At a received response, old credential identity is excluded first. A current401 then invalidates that credential before body decoding, ordinary nonce/cancel filtering or display serial handling. A new login is protected; cancellation of an earlier request is not permission to ignore confirmed loss of the same credential. Resource403/404/410 clear only the current matched resource/directory and private state, preserving a valid bearer for explicit recovery.

Resource cleanup can itself change API generation or cancel the operation. UI authority handling therefore uses the complete parent account/API/workspace/SID and selection fence independently of its own cancelled token or newly false canUse hint. Successful content still requires current uncancelled operation ownership. Android records the exact authority-cleared generation and owned failure ticket; iOS propagates current actor authority through the original parent-context closure. An unrelated old identity/selection error cannot clear replacement content. A normal matching snapshot that already confirms owner/read/active-edit loss clears private state before more work.

## Loaded baseline and changed-only CAS

An effective baseline uses the latest nonnull human override for each field; untouched fields follow current machine values. Save includes expected_edit_version and only changed source_text/translated_text, plus a nonempty meaningful optional reason. Reason alone is not an edit. Empty reason is omitted; whitespace-only or invisible-only supplied reason rejects. No machine field is copied into a permanent human override just because it appeared in the editor.

Android binds the actual loaded ContentHistory object to captured identity/tenant/SID/segment; iOS returns an opaque load token whose actor-owned baseline has that full binding. Forged or old loaded models cannot be used in a new account/session. A received201 must contain a typed matching human row, exact session/segment and version expected+1. Publication uses that validated server row rather than assuming that the outbound patch was committed.

HTTP409 and uncertain saves retain copyable draft text and loaded baseline, block further saves and require explicit Reload; there is no hidden GET, retry, overwrite, key rotation or optimistic success. A cancelled/disconnected POST may already have committed remotely. Reload is the recovery path; no persisted mutation receipt or cross-restart retry guarantee is introduced. Android can install the confirmed human row atop the loaded machine baseline after reauthorization; iOS keeps the confirmed reply separately and requires explicit Reload before another save.

## Unicode and two independent byte budgets

Fields use at most20000Unicode code points for source/translation and1000for reason, not UTF16 code units or Swift grapheme counts. The clients preserve literal whitespace and composed/decomposed Unicode; visible text may contain Cf, while invalid surrogates/UTF8 and prohibited Cc controls reject (tabs/CR/LF follow the server contract). Exact comparisons use Kotlin string code-unit equality or Swift UTF8 byte equality rather than canonical-equivalent matching.

**The whole encoded human-edit JSON must additionally fit65536bytes.** This is the existing server request-body cap, distinct from the8MiB response limit. Actual serialized UTF8 bytes, including keys, reason, escapes and both changed text fields, are checked before any Save network request; an oversized local draft is retained with a fixed validation notice and no POST. A20000code-point field containing astral characters can exceed64KiB despite passing its character limit. No server body limit was widened to mask this difference.

Search accepts a nonblank1..500code-point query and encodes it as data through whitelisted query parameters. Literal plus signs are escaped rather than decoded as spaces. Percent/underscore/exclamation marks do not become wildcard syntax; no normalization or trimming changes the query. Results must echo the exact query, SID,50limit and requested offset, and the whole page is validated before replacement.

## Typed models and bounded history

Each current machine ID is a safe ASCII segment identifier1..128characters. History row id is a numeric database row ID and is separate from segment_id; human row ID is also not an edit version. Current/previous machine and human rows must belong to the selected scope with coherent source_revision/revision, typed final flags, ordered unique row IDs and legal times. Unknown raw/credential/author metadata is not retained in the typed content models.

Read human versions include0..2147483647; writable expected versions stop at2147483646, allowing the final legal increment to2147483647 to be decoded while prohibiting another Save. Android checks actual org.json integer/boolean types and strict text; Swift uses typed bounded decoders. Native framework lexical behavior for1.0versus1, duplicate JSON keys and other parser details has not been executed or certified here.

Mobile clients now request [version-bound 20-row history pages](<transcript-history-pages-v1.md>) with latest-human baseline independent of visible rows. Same-pin navigation replaces the current collections and preserves drafts. Initial legacy replies retain200rows-per-collection bounds with no page controls or HTTP-error fallback. Search remains50rows/page and bounded offset. Continuous revisions cause an explicit conflict requiring Reload; actual device memory, large histories and concurrent editing experience remain unverified.

## Validation and known gaps

- [20Android tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_android_content.py>) and [20iOS tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_ios_content.py>) exercise source invariants and finite independent Python examples, not Kotlin/Swift or native parsers. Existing directory/export/caption/lifecycle regressions remain in the unified suite.
- [7no-socket API tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_mobile_content_contract.py>) use memory SQLite and synthetic text to verify the last legal version, strict expected-version types, literal plus/NFC/NFD queries, astral scalar handling, explicit reason validation, credential/member rejection and exact65536request-byte boundaries. The independent [content lifecycle reference](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/transcript_content_reference.py>) is a requirements oracle, not native execution.
- Focused source review corrected read/edit gate coupling and Android constructor-member scope; the final bounded review has no open confirmed finding. Neither that review nor passing assertions establishes compilation or runtime security of every path.

T09 now has content entry source in all four native clients plus Web. The extension now has separate [history/edit/search source](<extension-transcript-content-v1.md>); version-bound paging now has [six-client source](<transcript-history-pages-v1.md>); native [session-owner role/glossary/retention management](<session-management-v1.md>) now has source, while actual paging/platform acceptance, organization administration, tenant glossary writing and complete directory paging remain incomplete. Compilation, platform text-editing/keyboard/selection/accessibility, lifecycle/real network ordering, true memory cleanup, device behavior, signing/store and product acceptance remain unverified. No APK/IPA/native executable is delivered. The [T01–T30 objective](<../docs/remediation-status.md>) remains incomplete.
