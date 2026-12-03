# Four native revisable translation drafts | v1 source increment

> T03/T15 PARTIAL. Windows, macOS, Android and iOS now read the existing authorized full-snapshot translation_drafts into independent render-only collections. Together with Web/extension this supplies six-client display source, not real model quality, stable semantic spans, latency/fairness or platform acceptance. CODE BUILD ONLY: no services/listeners, browser, audio/model/provider, native compiler/SDK/App, install, containers/WSL or real network ran. Native remains not_built.

## Existing disabled-by-default producer

The [optional draft producer](<draft-translation-v1.md>) is unchanged: online ASR plus an explicit default-off draft flag, approved runtime/profile and readiness would be required in a future authorized run. This increment does not set that flag, load weights, call translation, add a model tier, alter scheduling/limits/terms or request native draft WS events. Native candidate text comes only from an already-authorized full snapshot. Observed-prefix and max-wait are heuristics, not proof of meaningful stability, a complete word or translation faithfulness.

Source partials remain source-only and translated_text:null. Candidate drafts are not stored in segments, machine/human history, exports, search, billing, durable cursor or usage. Existing metadata/HTTP identity fences still govern atomic snapshot publication. No new permission, audio buffer/playback, timer, route, provider or diagnostic telemetry is added.

## Strict independent draft row

Snapshot translation_drafts is optional: missing means an empty replacement collection; present null/non-array/over64rows rejects the whole snapshot. A row has exactly13required fields: session_id,track_id,segment_id,source_revision,revision,start_ms,end_ms,source_text,translated_text,is_final,kind,source_basis,model_profile_version. The only optional field is type with literal translation.partial. No id alias, event_id/cursor/epoch, human-edit/owner/tenant metadata or arbitrary keys are copied. Duplicate-key lexical behavior still depends on the unexecuted native parser; no universal raw JSON lexical parity is claimed.

IDs are bounded safe ASCII1..128. is_final must be actual Boolean false; kind exactly translation-draft; source_basis observed-prefix or max-wait. Both revisions are independently positive actual safe integers. Draft revision is a publication counter, NOT required to equal or be below source_revision. Times are actual integers0..7200000with end>=start. Text fields are actual valid-Unicode strings1..2000codepoints, nonblank, preserved literally without trimming/normalization/HTML. C# canonical integer/duplicate/raw-surrogate checks and Swift/Kotlin typed/value guards are present, but tests do not execute those native frameworks.

Native whitespace uses an explicit Unicode White_Space set: U+0009..000D,0020,0085,00A0,1680,2000..200A,2028,2029,202F,205F,3000. Other Cc controls and all Cf/Cs reject; U+001C..001F are excluded despite Python isspace classifying them as whitespace. Nonblank means at least one scalar outside that set. Browser/server edge-character policies are unchanged and may differ; ordinary shared-wire fixtures do not certify full Unicode lexical equivalence. No general text/parser behavior is rewritten.

## Validate all, then bind and suppress

Every candidate row is validated before any stale/final/state filtering, including known current snapshot track and at most one draft per track. A malformed late row rejects the entire next projection rather than publishing a valid prefix. Current tracks are drawn from the whole validated snapshot, not a stale old inventory.

A valid candidate is shown only when the SAME current source partial has exact session/track/segment identity, source_revision, start/end time and a literal source-text prefix matching the candidate source_text. The full source may be longer than the observed prefix. Swift compares UTF8 bytes to avoid canonical-equivalence prefix matching; C# uses ordinal semantics and Kotlin literal valid-scalar strings. NFD versus NFC lookalikes are not interchangeable. Detached, stale revision/time or nonprefix rows are omitted only AFTER their structural validation.

Any durable final of the same track/segment wins, even against a larger draft revision. The final set covers ALL10000accepted durable rows, not merely the displayed last200. Completed or present non-idle/live state suppresses candidates after complete validation, without changing prior durable/source-partial behavior. Missing optional status remains source-fixture compatible.

No draft merging across snapshots occurs. Omitted/empty projections, a newer source revision, new source text/times, finalization, account/workspace/session changes and rejection remove the old candidate. Existing clearLive/DropPartials/withoutPartials/removingPartials/reset paths clear BOTH source partials and draft candidates before asynchronous work, preserving durable rows where prior rules require it.

## Separate plaintext presentation

The candidate appears separately under the fixed label **机器快译 · 草稿 · 可修订**, with fixed observed-prefix/max-wait basis and a non-stable/non-quality warning. Source partials retain the untranslated label. Candidates do not become final translated rows, editable human fields or machine source/translation history. Native controls render plaintext/selectable text, not markup. No credentials, arbitrary server state or private draft JSON is logged or persisted.

Each app owns its typed value and snapshot projection. Windows has a separate readonly CaptionView.Drafts; macOS exposes a separate draft collection/ForEach; Android/iOS render their independent draft collections separately from existing durable/live models. Constructor trailing defaults preserve prior source callers. The shared event parsers continue to use bounded draft arrays only as change markers, not direct draft-render events or full native draft-event semantic validation.

## Stop/drain and quiet-event clearing

The trusted accepted-snapshot volatility Boolean now includes partials OR drafts in all four apps. This preserves event-change detector behavior if a candidate first appears in the real GET after an empty event response: a later quiet empty page still triggers the GET needed to clear it. These edits change only existing Boolean seams, not cursor, metadata age, account authority or poll cadence.

Limited desktop review found a Windows local-drain issue: a manual CURRENT snapshot could arrive after Stop cleared live text while the transport StopTask was still pending and the server still reported live. It could redisplay a matching candidate despite correct identity checks. The minimum fix first validates the whole snapshot with Accept, then checks local pending StopTask, clears both live collections and renders the actual cleared projection. Durable rows remain, malformed candidates still reject before suppression, and volatility is recorded from the cleared result. The21st Windows regression and final targeted reread closed the issue. This is a local display lifecycle correction, not a server authorization bypass or native runtime proof.

## Evidence and remaining work

- [Windows21](<../tests/native/test_windows_translation_drafts.py>), [macOS20](<../tests/native/test_macos_translation_drafts.py>), [Android20](<../tests/native/test_android_translation_drafts.py>) and [iOS20](<../tests/native/test_ios_translation_drafts.py>) inspect source and finite reference behavior, NOT C#/Swift/Kotlin parsing or UI execution.
- [8independent methods](<../tests/native/test_translation_draft_reference.py>) exercise [the Python oracle](<../tests/native/translation_draft_reference.py>): strict fields/types/scalars, all-row atomicity, literal prefix, source revision/time, all-final precedence, omission/Stop/stale identity, status and generated binding cases.
- [6no-socket contract methods](<../tests/api/test_native_translation_draft_contract.py>) inspect unchanged actual authorized snapshot/event/export/history/search behavior using directly seeded synthetic volatile context and denied sockets, without translating. They show separate partial source, independent revisions, current binding, current credential/invite loss, unchanged usage/history/cursor and drain clearing.
- [2wire methods](<../tests/boundaries/native-translation-draft-wire.test.mjs>) compare [actual synthetic snapshots](<../tests/boundaries/native_translation_draft_wire_fixture.py>) with the existing JS helper and finite native oracle. Actual final precedence uses an explicitly synthetic same-key SQL insert, not a model/final-pipeline claim. Malformed consumer copies are labelled copies, not server observations.

These97new feature methods are not97accepted product requirements; one ledger guard separately preserves partial scope. Integrated native source/reference total1079passes. Five obsolete source assumptions were precisely updated for optional draft constructor arguments and partials-or-drafts volatility, retaining atomic publication, legacy defaults, source-only partial rules and existing authorization/Stop checks. Bounded mobile review reported no finding; desktop review closed its single local-drain item by targeted source reread. No full-app security/runtime audit or native execution is implied.

T03/T15 remain incomplete: meaningful stable semantic spans, independent fast/quality model tiers, real timing/faithfulness/numbers-negation/long-run throughput/fairness, complete event-to-caption reducers/SDK, stable/gap/usage families, SSE/WS fanout, native compilation/accessibility/keyboard/background/device/permission/memory cleanup and platform acceptance remain unverified or unfinished. Already-running draft work remains nonpreemptible and may delay a final task until completion. Product acceptance stays0 and the [T01–T30 objective](<../docs/remediation-status.md>) remains active/incomplete.
