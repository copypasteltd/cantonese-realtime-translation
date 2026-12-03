# Native caption snapshots and volatile partial display｜v1 source contract

> CODE BUILD ONLY. Four app-owned implementations are written, but Windows/macOS/Android/iOS remain **not_built, runtime/device unverified**. No .NET/Swift/Kotlin compiler, native SDK, app, service, model, browser, microphone or container was executed for this batch. Python reference checks are not execution of the native implementations.

## Independent implementations

| App | Projection implementation | UI/request owner |
|---|---|---|
| Windows | [CaptionProjection.cs](<../apps/windows/Native/CaptionProjection.cs>) | [MainWindow.cs](<../apps/windows/MainWindow.cs>) and [ApiClient.cs](<../apps/windows/Native/ApiClient.cs>) |
| macOS | [CaptionProjection.swift](<../apps/macos/Sources/CaptionProjection.swift>) | [WorkspaceModel.swift](<../apps/macos/Sources/WorkspaceModel.swift>), [NativeAPI.swift](<../apps/macos/Sources/NativeAPI.swift>) and [App.swift](<../apps/macos/Sources/App.swift>) |
| Android | [CaptionProjection.kt](<../apps/android/app/src/main/java/local/cantonese/caption/CaptionProjection.kt>) | [NativeApi.kt](<../apps/android/app/src/main/java/local/cantonese/caption/NativeApi.kt>), [MainActivity.kt](<../apps/android/app/src/main/java/local/cantonese/caption/MainActivity.kt>), [NativeStream.kt](<../apps/android/app/src/main/java/local/cantonese/caption/NativeStream.kt>) and [MicrophoneService.kt](<../apps/android/app/src/main/java/local/cantonese/caption/MicrophoneService.kt>) |
| iOS | [CaptionProjection.swift](<../apps/ios/Sources/CaptionProjection.swift>) | [NativeAPI.swift](<../apps/ios/Sources/NativeAPI.swift>) and [App.swift](<../apps/ios/Sources/App.swift>) |

There are no cross-app private imports. Each language uses its own types and transport lifecycle. The existing SDK-style Windows source inclusion, SwiftPM Sources and iOS Sources directory configuration include the new files without another application/server. This source inclusion is not compilation evidence.

## Full-snapshot projection

The native adapters continue to use authenticated full session snapshots, not the shared JavaScript event cursor consumer. Expected session ID is captured from the current API/session owner before the request. Parsed snapshot ID, rows and known track IDs must match that scope.

Durable machine rows stay in segments. Latest live source stays in a separate partial_segments collection. A missing field is a legacy empty projection; explicit null/wrong type rejects. Each successful snapshot replaces the bounded live projection rather than accumulating hypotheses as history. Rendered output includes the latest200durable rows plus current live rows labelled **识别中／临时／未翻译** (or equivalent visible temporary-source label). The caption display is not an export/editor and adds no transcript persistence. Four independent [revisable native translation-draft projections](<native-translation-drafts-v1.md>) now render separately from these source partials: source partials remain untranslated, candidates bind literal current source revision/times/prefix, final wins, and Stop/omission clears them. That addition does not change the durable/partial row contract below.

Current source bounds:

- At most100tracks,10000durable segments and64partial rows. Duplicate track IDs or duplicate durable track/segment keys reject. At most one partial per track.
- IDs use bounded ASCII letters/digits/underscore/hyphen. Matching optional id/segment_id aliases and supplied session_id must agree. A live partial requires its bound session. Unknown metadata is not rendered as a secret-bearing arbitrary JSON dump.
- Revisions are positive bounded integer values through2^53−1. Durable source_revision cannot exceed overall revision; a partial has equal source/overall revision. Times are nonnegative bounded integer values with end≥start. Boolean/string coercion is not allowed. Native JSON libraries may differ in accepting a numeric token such as1.0 as an integer value; lexical numeric-token equivalence has not been tested on Swift/Foundation.
- Durable is_final is true; partial is_final is false. A partial is untranslated (missing/null translated_text) and cannot carry a durable cursor/event ID. A known durable track/segment key suppresses even a higher-revision matching partial, after validating the complete input.
- Source≤2000Unicode codepoints, translation≤4000. Source must not be blank. Text rejects control, format and surrogate categories; source is not trimmed or rewritten into a fabricated transcript. The platform code counts Unicode scalars/codepoints, not UTF-16 units or user-visible grapheme clusters.

Each parser validates the full relevant projection before publishing replacement state. The small Python oracle and fixtures express intended boundaries independently; they cannot prove that C#, Kotlin or Foundation implements every malformed-input edge identically. Native parser allocation/HTTP-body limits, duplicate-JSON-key handling, decoding of every Unicode escape and native display performance still require native testing and further hardening where appropriate. No universal cross-platform parser-equivalence claim is made.

## Request ownership and stale callbacks

Every snapshot response is scoped to the captured API instance, UI/account identity, selected session and a display-request serial (plus the API generation where available). A successful old response cannot populate a new login/session, a closed view, or a stopped live projection. Manual/automatic reads use the same scoped publication boundary; platform details remain independent:

- Windows uses a single in-flight read gate and minimum1second spacing. Its existing meter timer requests snapshots only while an upload is active, never on launch, login, session creation or local-only diagnostics; manual refresh uses the same path.
- macOS uses one1second polling task after explicit session creation, plus a single in-flight gate shared with manual refresh. Identity generation is separate from capture generation. Stop captures the old owner/session before awaits; old stop or stream callbacks cannot mutate a later identity.
- Android uses an account epoch, API generation, request serial and explicit run owner under its monitor. Network I/O remains outside that monitor. Activity refresh, track polling/final refresh and service callbacks apply state only through their captured account/run ticket.
- iOS uses the actor API identity checks plus UI owner/identity/SID and one shared request serial allocated at actual request start. Manual and polling reads may overlap, but only the current result can render. Interruption/end/background clear live rows and invalidate old rendering tickets.

No native consumer is converted into SSE/WS fanout, an events-cursor SDK or an audio-replay client in this batch. Existing capture permission and explicit Start boundaries are retained. No new source is created by caption parsing.

## Revocation is not an ordinary rendering race

Current authenticated HTTP401 invalidates the native API bearer/session/pending creation state only after its captured API-generation/bearer guard. The UI must then clear both durable and live captions, clear selection and stop owned capture; it must not wait for another successful network round trip. A delayed old identity response cannot affect a replacement login.

A source-only review found a family of **Stop/new-read × confirmed401** races: Stop or a newer read advanced the display serial, while the API had already cleared the current bearer. A serial-first UI error guard could ignore that confirmed credential loss and retain durable captions indefinitely. Fixes separate the two decisions:

1. Confirm the original owner/UI identity/session still belongs to this UI scope.
2. For API/actor-confirmed current credential loss, clear identity/captions before display serial or task-cancellation filtering. Windows additionally matches the exact API cleared-generation.
3. Keep latest serial and cancellation filtering for successful render and ordinary/resource errors as implemented per platform. Android sensitive cleanup separately checks captured epoch/API generation so a stop-only display change cannot revive authorization.

This is not permission for an arbitrary stale401 to clear a newer account: owner/identity checks remain mandatory. Source and reference regressions cover both same-identity revocation and new-identity preservation.

Current403/404/410 snapshot denial clears the selected resource/captions and stops that scope’s capture, but does not globally discard a still-valid bearer. Ordinary network/validation failures remove live hypotheses and show a fixed unavailable/stale notice; validated durable captions may remain until a successful read, scope reset or authorization failure. This is not offline authorization or a continuous server-revocation-delivery guarantee.

Login, logout, session creation/replacement and close/background paths clear old private projection before awaited identity work. Stopping/interruption/end removes live hypotheses without inventing a final or discarding already validated durable source unnecessarily. Graceful audio drain remains separate from caption freshness and from physical device release confirmation.

## Evidence and limits

- [Synthetic vectors](<../tests/native/caption-vectors.json>):29JSON cases with accepted/rejected expectations. These are synthetic captions only.
- [Python oracle](<../tests/native/caption_reference.py>) and [11 reference tests](<../tests/native/test_caption_reference.py>):generated replacement/scope/ABA races, final precedence, detachment, Unicode/numeric boundaries and confirmed revocation. They do **not execute native code**.
- App-specific source/reference suites: [Windows17](<../tests/native/test_windows_partials.py>), [macOS18](<../tests/native/test_macos_partials.py>), [Android16](<../tests/native/test_android_partials.py>), [iOS17](<../tests/native/test_ios_partials.py>). Existing native/audio/idempotency/revocation assertions remain in place. Counts are test methods, not product requirements or native behavior measurements.
- [Narrow literal scan](<../tooling/native_literal_check.py>) and [6 fixture tests](<../tests/boundaries/test_native_literal_check.py>) detect ordinary quoted literals accidentally spanning physical lines/EOF. It is not a C#/Swift/Kotlin parser/type checker and does not interpret all interpolation/raw-string constructs. It is integrated in [structured source checking](<../tooling/validate_code.py>) with an explicit non-compilation label.

All four capability declarations retain not_built and runtime/device unverified. Actual compilation, Foundation/Kotlin/.NET execution, source permission/audio behavior, real caption recognition, UI accessibility/readers/line wrapping, native cancellation timing, model quality, performance and store/signing acceptance remain unfinished. Workspace/session selection now has separate [desktop](<desktop-workspace-directory-v1.md>) and [mobile](<mobile-workspace-directory-v1.md>) source contracts; Windows/macOS now also have independent [explicit export/save-copy source](<desktop-transcript-export-v1.md>); extension has separate [bounded export source](<extension-transcript-export-v1.md>) and Android/iOS have [provider-copy export source](<mobile-transcript-export-v1.md>), all runtime-unverified; Windows/macOS now have separate [history/human-CAS/literal-search source](<desktop-transcript-content-v1.md>); Android/iOS now have [mobile content source](<mobile-transcript-content-v1.md>); extension has [content source](<extension-transcript-content-v1.md>); [version-bound history paging](<transcript-history-pages-v1.md>) now has six-client source; non-Web [session-owner roles/terminology/retention controls](<session-management-v1.md>) now have independent source; two desktops now also have [event-triggered change detection](<desktop-event-change-detection-v1.md>) that still publishes real snapshots rather than merging events into captions; Android/iOS now have [mobile event-change source](<mobile-event-change-detection-v1.md>) too; complete native event reducers/SDK and real paging/platform acceptance, organization administration, tenant glossary editing and complete directory paging remain unfinished.
