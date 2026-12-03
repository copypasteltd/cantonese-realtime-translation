# Mobile event-triggered change detection | v1 source increment

> T15 PARTIAL follow-up to the [desktop detector contract](<desktop-event-change-detection-v1.md>). Android/iOS now have independent event-change readers and lifecycle-aware two-phase cursor state. This is NOT direct event-to-caption merging, a complete event SDK, native draft UI, SSE/WS fanout or measured performance. CODE BUILD ONLY: no services/listeners, browser, audio/model/provider, native compiler/SDK/App, install, containers/WSL or real network ran. All native targets remain not_built.

## Unchanged protocol, conservative refresh

The unchanged authorized endpoint is GET /v1/sessions/{sid}/events?after=<canonical signed64 decimal string>&limit=100. Server, Web/extension and desktop source are unchanged in this increment. Each mobile implementation validates the entire bounded page, then retains only its cursor/change summary. Event bodies never directly update captions, reviewed text, permissions, gate versions, login lifetime or capture authority.

Automatic event polling uses the existing one-second schedule while the relevant upload/track is ready and live. A quiet valid page can avoid a full snapshot GET. Initial/resync/snapshot pages, durable events, current or previous volatile projection, and15second metadata age require the ordinary actual session GET. Caption publication and capture-authority refresh remain on that existing path. Zero-head cursors still receive initial snapshots, and live partials can continue causing full reads; there is no universal bandwidth/power/latency improvement claim.

Manual refresh, start/preflight, explicit Android WS-final refresh and final drain remain actual GETs. Quiet pages cannot skip those reads. Android/iOS retain separate scheduling and ownership implementations; neither borrows another app module or imports desktop private code.

## Whole-page validation and bounded transport

Cursors are canonical ASCII strings0..9223372036854775807, never doubles. Event IDs equal evt_ plus cursor; session IDs match; event cursors strictly increase beyond requested after with global gaps allowed. A nonempty delta ends at its last cursor; an empty delta preserves after. Initial after0and resync require an embedded snapshot with no events. Only resync with a snapshot may move backward. Partial pages or malformed last rows cannot advance the cursor.

Page limits are100events,64source partials and64draft markers, with actual streamed UTF8 JSON<=8MiB. Closed event types remain asr.final,translation.final,warning,session.state. Actual Boolean/integer/string types, bounded IDs/text/revisions/times, source_revision constraints, warning codes, finite timestamps and state fields are checked. Source partials are replace-only, one per track, without durable event IDs/cursors or translations. Missing partials means empty; invalid present arrays or rows reject. Draft arrays are bounded REFRESH MARKERS ONLY, not complete translation-draft semantic validation or native UI.

Embedded initial/resync snapshots privately pass the existing caption/selected-scope validation. They do not enter a fresh permission/capture cache or render directly; the required ordinary GET still owns publication. Native parsing uses each app-owned JSONObject or typed Swift/transient type checks. Duplicate-key/numeric-spelling lexical parity and framework allocations remain unexecuted;8MiB is a response-admission ceiling, not a measured native heap bound.

Dedicated fixed queries use only validated SID/after and limit100, captured bearer headers, JSON MIME/UTF8/identity encoding/canonical content-length checks and15second requests. Android keeps its20second call limit and iOS its30second resource limit. Generic HTTP/query restrictions, creation idempotency, audio/profile/replay/renewal and server behavior remain unchanged. There is no automatic retry loop, new polling timer, raw page cache, persistent cursor, response-body log, file/preference or credential-bearing URL.

## Authority before ordinary cancellation

The captured credential lifecycle/token/API identity is checked before current401 and before extra resource/cancellation/body guards. A new login is protected from old responses. Current403/404/410 additionally checks matching resource generation, selected tenant and SID before ordinary operation cancellation. A private producer proof records only generations/scope and is consumed once; it survives API self-invalidation without exposing the bearer. Parent NativeAccount/MainActor handling rechecks current account ownership before applying the denial, so Stop-only serial changes cannot hide current loss and a successor account/resource is not cleared.

Event success never refreshes selected metadata observation time, capture freshness barriers, retention/gate versions or content/edit state. An eventual real snapshot can update those through existing authorized checks. Capture-only permission changes and admission-policy changes may not create durable caption events; actual metadata is still read periodically and every Start retains its fresh preflight. No production revocation-latency SLO is inferred.

## Original-cursor commit and volatile clear

A proposal binds the current reset generation, original after, summary and exact operation owner. Prepare alone does not advance the cursor. When refresh is required, commit occurs only after the actual full GET is completely validated, accepted and published in the current account/resource/run. It commits the ORIGINAL event-page cursor, never a later snapshot head. Failure/cancel/replacement does not skip revisions. Quiet commits require current ownership but do not publish captions or metadata age.

Both event-page volatility and the trusted accepted/rendered snapshot partial Boolean are remembered. A partial may first appear after an empty event response; when it disappears, the next empty page must still trigger one actual GET to clear it. Stop filters partials before final publication. Raw event/partial/draft/snapshot arrays are not retained by the detector.

Android automatic non-security read failures clear live/proposal state, keep the original cursor and may try again only on a future existing one-second tick. This is not an immediate HTTP retry or new timer. Explicit forced-snapshot failures retain their stop behavior; verified current authorization denials stop only the owned source. Other APIs and recording protocols remain separate.

## Android serial/IO and Stop race

The existing serial scheduler owns preparation/publication and the existing single IO executor performs reads; no network IO runs under API/NativeAccount monitors. Quiet commit additionally requires current NativeAccount scope, the owned run and captionLive. Changed pages queue actual GETs; applySnapshot must return true before cursor commit. WS asr.final/translation.final request the explicit full-snapshot mode, coalescing an owned pending request rather than allowing a quiet skip.

Stop resets feed/proposals before dropping live captions or awaiting drain. Scoped review found a check-then-prepare race: Stop on another thread could reset the cursor after a serial ownership check, turning an old event page into a false protocol failure. The minimum fix captures a synchronized ReadMark (generation+cursor) before dispatch and checks it atomically in prepareIfCurrent. Stale work returns null safely; current malformed pages still fail normal validation. The21st regression models Stop between the check and prepare, followed by the mandatory final GET. Targeted source reread closed this issue.

stream.ended reserves an exact final owner and queues an actual GET behind existing work on the single IO executor. It rejects superseded scope, strips partials and reports successful finish only when applySnapshot returns true. An old callback cannot release the final slot. The two approved Activity onStart/onPause hooks only reset event/request state; they do not stop or change the existing foreground-service capture behavior. Background operation is not newly certified or claimed stopped.

## iOS actor and final waiter

NativeAPI owns event request scopes and one-use denial proof; App MainActor owns feed proposals, rendering and a single snapshot slot. Automatic reads require an active track and non-stopping run. Manual/preflight/final use the real snapshot path. Scope/Start/Stop/drop-live/background cleanup resets feed before cancellation/await; exact owner release prevents an old defer from unlocking a successor.

A final drain read waits for the outstanding automatic/manual request through one identity-owned continuation. The final slot is reserved before resuming the waiter. The parent retains stopping until the actual final GET settles and reports final captions only after current account/resource/run/ticket acceptance. Cancellation/scope cleanup cancels the waiter; quiet events never update selectedAccessObservedAt, requiresFreshCapture or gate observers. Limited iOS source review reported no definite finding, not full platform assurance.

## Evidence and residual scope

- [Android21](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_android_event_changes.py>) inspect the [feed](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/android/app/src/main/java/local/cantonese/caption/CaptionChangeFeed.kt>), dedicated API and serial/IO integration, including the Stop/reset regression. [iOS20](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_ios_event_changes.py>) inspect the independent [Swift feed](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/ios/Sources/CaptionChangeFeed.swift>), actor API and MainActor integration. These are source/finite-reference tests, NOT native decoder/compiler execution.
- [8mobile lifecycle methods](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_mobile_event_reference.py>) exercise [an independent finite oracle](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/mobile_event_reference.py>): current versus successor identity, quiet no-authority publication, failed snapshot no cursor advance, late partial clear and owned final-slot interleavings.
- [6no-socket mobile bearer methods](<../tests/api/test_mobile_events_contract.py>) exercise unchanged actual ASGI routes: read-only scope, admission-policy metadata distinction, durable final reads, credential expiry, tenant drift and same-cursor volatile clearing.
- [2wire methods](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/boundaries/mobile-event-change-wire.test.mjs>) compare [actual synthetic API pages/final GET](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/boundaries/mobile_event_change_wire_fixture.py>) with the existing JS consumer and finite mobile model, not either native parser.

These57new feature methods are not57accepted product requirements; a ledger guard separately preserves partial scope. Integrated native source/reference total990passes. Seven obsolete mobile source-literal expectations were narrowly upgraded for fixed event reads, helper-owned publication and authority-before-cancellation handling, preserving prior safety checks. Bounded reviews are not whole-app audits or native/runtime proof.

Four native event-change entries now have source. T15 still lacks full native event-to-caption merging/shared SDK, native MT-draft platform acceptance ([snapshot display source](<native-translation-drafts-v1.md>) now exists), stable/gap/usage event families, SSE/WS subscriptions/fanout/fairness, real weak-network/long-history/concurrency/performance/power and native compilation/device acceptance. The [T01–T30 objective](<../docs/remediation-status.md>) remains incomplete; product acceptance stays0.
