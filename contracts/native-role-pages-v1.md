# Four native session-role pages | v1 source increment

> T10 PARTIAL. Windows/macOS/Android/iOS now use the existing [version-bound roles endpoint](<management-directory-pages-v1.md>) through independent app-owned fixed-query models and explicit Previous/Next controls. Together with Web and extension, six-client session-role paging has source. This is not organization-member paging, complete governance or platform acceptance. CODE BUILD ONLY: no native compiler/SDK/App, browser, service/listener, real network/audio/model/provider, install, containers or WSL ran. All four native targets remain not_built.

## Unchanged endpoint and strict page model

Actual role-card Load now requests GET /v1/sessions/{safeSID}/roles?page_size=20&after=0. Continuations carry the advertised after and directory_version; Previous0still retains the pin. No server route or mutation CAS changed in this increment. Legacy200row parsing helpers remain for source compatibility where needed, but actual role-page UI does not fall back to an unpaged response or silently truncate.

Every app owns an immutable RolePages value. The complete document must validate before baseline/UI publication: at most20roles; exact nine-field directory_page; kind:roles; exact current tenant/SID/requested pin/after; page_size actual integer20; mandatory explicit-null-or-cursor next/previous; one aligned positive safe-decimal row cursor per row. Row cursors strictly increase beyond after. next requires a full page and equals its last cursor. previous is null for initial after0and smaller for noninitial pages, including the valid string0edge.

Role rows use safe ASCII user IDs, closed viewer/collector/controller roles, actual GET integer revoked0/1and positive actual safe versions, with unique user+role keys. POST Boolean revoked stays a separate receipt rule. Unknown private row fields are not retained; malformed late rows reject the entire response. Pins are syntax-checked consistency metadata, never authorization or target-row CAS versions. Swift typed/dynamic-key checks, Kotlin actual-value checks and C# JSON-kind checks have source coverage, not framework execution or universal duplicate/numeric-spelling lexical certification.

Each app adds only a narrow fixed role-page GET query to its management adapter. Generic transport and query-bearing POST remain restricted. Existing streamed1MiB JSON/15second request and platform resource/call limits, UTF8/MIME/identity/length checks and64KiB serialized mutation budgets remain in force. No arbitrary URL, body logging, persistent cursor, additional network timer, audio/provider call or host permission is introduced.

## Current baseline before begin

Explicit continuation must supply the current app-owned loaded page object/token, correct card/resource identity, unconsumed and unexpired baseline, and an advertised nonnull Previous/Next edge. These checks occur BEFORE rotating an operation nonce, cancelling another owner, clearing a baseline or issuing HTTP. A wrong-card, stale/replaced object/token or arbitrary cursor cannot consume a successor.

Accepted attempts consume/block only the predecessor roles baseline. The existing fresh owner/read authorization runs before the actual role GET and again after complete page decoding. Current operation/resource identity is checked before publication. A409returns without an after-GET, automatic retry or hidden reload. Failed/cancelled/ambiguous accepted transitions leave the old display copyable but unusable for Save/navigation until explicit Reload. Old catch/finally cleanup is fenced by current scope/nonce and exact predecessor, so it cannot clear a newer baseline or release a successor busy slot.

Existing current-credential401 handling precedes ordinary cancellation/nonce and extra resource checks; current403/404/410 additionally checks the complete current selected resource. New account/selection responses remain protected. No permission is inferred from the page digest or saved role receipt. Existing Stop/background/account/workspace/session/expired-content cleanup still releases private management state before asynchronous cancellation.

## Original lifetime, honest auth information

Success rotates the loaded object/token and replaces one20row page; it does not reset the original maximum300second baseline lifetime. Known content expiry may only shorten that deadline. Windows carries original Stopwatch LoadedAt in API and UI and separately retains minimum known content expiry. Android carries the original monotonic ManagementLoaded.deadline, converting known content expiry into remaining monotonic time. macOS retains the minimum original/content deadline and its already-known bearer expiry. iOS adds a role-baseline deadline, carries it into receipts and checks it in actor and UI actions.

Windows, Android and iOS did not previously store the bearer lifetime used by this path. This increment does not invent such a field or claim a locally known auth-TTL cap for them. Server credential expiry/current401 remains authoritative. Native clocks, cancellation and platform timing are unexecuted; source/reference tests do not establish a real-time or suspension guarantee. No unbounded visited-page cache, token history or persistent capability is added.

## UI preserves drafts, rebinds CAS

All four role cards expose plain Previous roles/Next roles controls using their existing styles/labels and idle/interlock rules. Initial Load/Reload may keep its explicitly labelled draft-replacement behavior; page transitions do NOT invoke that clearing path. Rendering, status/caption polling, selection and form typing do not automatically load policy pages.

A page transition retains exact typed user ID, selected role and grant/revoke action plus other-card drafts. On accepted publication it rebinds the selected role to the SAME key in the NEW current page, or the explicit new/off-page target with expected_version0. No old row object/version is reused. An existing off-page tuple may correctly conflict;0is not proof of absence. Only successful new-page publication resets confirmation, requiring a fresh explicit action confirmation.

Save uses the current-page target row's version, not the directory hash or session/caption version. Verified Save receipt, conflict and uncertain result keep existing reload-required protection; page navigation is also unavailable until Reload. Page failure retains prior validated rows and copyable fields but freezes Save/navigation. Old generation/owner callbacks cannot publish into a new resource or unlock its operation. UI source checks do not certify real WPF/SwiftUI/Android keyboard, focus, accessibility, layout, lifecycle or device behavior.

## Per-app source boundaries

- Windows: [RolePages](<../apps/windows/Native/RolePages.cs>), optional page on SessionRoles, management-only API query/baseline methods and [role-panel navigation](<../apps/windows/SessionManagementPanel.cs>). MainWindow/capture code unchanged.
- macOS: [RolePages](<../apps/macos/Sources/RolePages.swift>), optional SessionRoleDocument page, management-only NativeAPI path/capability, model page action and buttons in the existing roles view. WorkspaceModel/capture code unchanged.
- Android: [RolePages](<../apps/android/app/src/main/java/local/cantonese/caption/RolePages.kt>), optional ManagementRoles page, trailing operation/direction defaults and management/NativeAccount wrappers, panel single-IO page transition. MainActivity/NativeStream unchanged.
- iOS: [RolePages](<../apps/ios/Sources/RolePages.swift>), optional page/receipt identity/deadline, management actor enum route and model/roles-view actions. App/NativeTrack unchanged.

Server, Web, extension, model/DSP/stream/replay/renewal, glossary, retention policy semantics, transcript and export behavior were not changed. Source-compatibility helpers and trailing defaults do not certify native compilation.

## Evidence and remaining scope

[Windows20](<../tests/native/test_windows_role_pages.py>), [macOS20](<../tests/native/test_macos_role_pages.py>), [Android20](<../tests/native/test_android_role_pages.py>) and [iOS20](<../tests/native/test_ios_role_pages.py>) inspect source and finite examples. [8independent methods](<../tests/boundaries/test_native_role_page_reference.py>) exercise [a Python protocol/capability oracle](<../tests/boundaries/native_role_page_reference.py>) for whole-page atomicity, canonical bounds, original deadline, Previous0, stale-object prechecks, failures, scope replacement and tuple rebind. Neither group executes native decoders, compilers or UI.

[2wire methods](<../tests/boundaries/native-role-pages-wire.test.mjs>) use [actual no-socket ASGI role pages](<../tests/boundaries/native_role_pages_wire_fixture.py>) with the existing Web pure helper and finite native oracle. Real IDs/cursors are not renamed. Synthetic roles include205extra users, sparse/deleted/foreign anchors and compound grants; actual page-read DB/SQL checks and CAS/conflict/authorization responses are distinguished from copied malformed consumer variants and modeled lifecycle interleavings. No model/provider or ASGI service lifespan is run.

These90new feature methods are not90accepted requirements; one ledger guard separately retains partial scope. Integrated native source/reference total1159passes. Two existing Android source methods were narrowly upgraded for role-only readable prevalidation and trailing paging arguments, preserving retention-metadata reads and owned dispatch. Bounded desktop/mobile source reviews reported no open finding after final actual UI reads; this is not an all-app security/runtime audit.

T10 remains partial: extension/native organization-member administration, tenant glossary editing, consent/invitations, workspace/session full directory paging, deletion governance and real large-data/platform acceptance remain unfinished or unverified. Server pins still cost O(n) per page within100000row/32MiBscan and1MiBresponse admission bounds, not a performance SLO. All native targets remain unbuilt; product acceptance stays0 and [T01–T30](<../docs/remediation-status.md>) stays active/incomplete.

## 0.36 bounded consistency correction

A current-file, independently refuted source comparison confirmed that Android/macOS could validate the original local role baseline before a fresh owner GET, then dispatch the role POST after that baseline expired during the GET. Current server credentials, owner rights and row CAS were still enforced; this is a local-cap lifetime gap, NOT a server authorization bypass. Both now carry the minimum original/known-content cap through freshness and recheck it immediately before the role-only POST transport dispatch. Android retains that minimum in the blocked read-only receipt, rather than suggesting another300seconds. macOS also captures cached earlier content expiry before fresh reads can overwrite it; a later response cannot erase that smaller cap.

The common deadline rule limits dispatch under the loaded baseline; it is not a rollback promise or universal receipt-expiry rule. A validly dispatched POST may commit and return later. Android/macOS/Windows may retain its validated read-only receipt with Reload still required; this does not restore a usable Save/page baseline. iOS may apply its already-stronger post-fresh expiry rejection and report uncertainty. No auto retry or hidden reconciliation is added, and no client can undo a server commit merely by cancelling or expiring local state.

Six Android and six macOS new source/explicit-clock finite regressions cover the crossing boundary, no POST/retry after expiry, cached/content/bearer clamp, retained current-denial precedence and late legitimate read-only receipts. A targeted independent reread closed the specified source paths; it did not execute Kotlin/Swift or certify atomic scheduling/platform behavior. One older macOS literal expectation was precisely upgraded from direct old expiry to its stricter pre-fresh captured minimum. The separate [evidence-bound handoff](<remediation-handoff-v1.md>) preserves all remaining tasks and does not mark overall acceptance.
