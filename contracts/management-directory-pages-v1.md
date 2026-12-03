# Opt-in management directory pages | v1 source increment

> T10 PARTIAL: bounded version-bound member/session-role reads and explicit Web navigation, not six-client paging or complete organization governance. CODE BUILD ONLY: no listener/service, browser, network, audio/provider/model, native SDK/compiler/App, install, Docker/WSL or containers ran. The four native clients now have separate [strict role-page source](<native-role-pages-v1.md>), still uncompiled/runtime-unverified; the extension now has separate [role-page source](<extension-role-pages-v1.md>) with fixed-lifetime Worker capabilities. All retain their runtime limitations.

## Two explicit opt-in reads

GET /v1/workspaces/{tenant_id}/members remains workspace-admin only; GET /v1/sessions/{session_id}/roles remains selected-tenant session-owner and content-lifetime only. A workspace administrator does not thereby gain content/role-owner authority. No-query legacy response fields, ordering and mutation routes are unchanged. Legacy responses are not newly bounded by this contract.

Pagination is opt-in with page_size=1..20, after=<canonical decimal string>, directory_version=<64lowercasehex>. Web explicitly requests20. after defaults0; after>0requires a version pin, and Previous may use after0WITH the same pin. Only these three query names are accepted, each once. Empty, sign/float/exponent/Unicode/leading-zero cursor/size, duplicate/unknown query and noncanonical pin reject422. Raw nonempty separators that decode to no fields reject, not legacy fallback. No-query is the only legacy branch.

Authorization precedes query/pin validation and digest scans. No token, CSRF, password, auth hash or credential is put in a cursor/query. after is a nonnegative safe integer0..9007199254740991encoded as an exact ASCII decimal STRING, not a floating timestamp. It is an internal scoped SQLite rowid anchor, not authorization or a physical/account device identifier. A nonzero anchor must exist in that kind/scope; an unrelated directory anchor cannot read foreign content. The SHA pin is consistency metadata, not an authenticated/signed capability.

## Exact page document

The original public members or roles array remains, bounded to page_size. Each response adds directory_page with exactly:

- kind: members or roles.
- tenant_id and session_id: exact requested authorized tenant; session_id:null for members, exact SID for roles.
- version:64lowercasehex content pin.
- page_size: actual integer1..20; after: exact requested canonical string.
- next and previous: canonical cursor strings or null.
- row_cursors: one positive safe-decimal string per returned public row.

Rows/cursors are strictly increasing beyond after. A next cursor is the last row cursor only when more rows exist; it requires a full nonempty page. Initial previous is null; noninitial previous is smaller than after, including0. Previous anchors derive from the actual preceding scoped keys, so sparse IDs and creation-time ties do not cause offset gaps. Current rowid ordering is deliberate for opt-in pages; legacy created ordering is preserved.

Member rows retain user_id,role,status,version,display_name. Role rows retain user_id,role,revoked,version, keyed by user_id+role. GET revoked is actual integer0/1, while existing POST receipts use Boolean. Positive actual safe versions, closed roles/status, bounded safe ASCII IDs and valid display names are checked before admission. Internal rowids are exposed only through row_cursors, not copied as arbitrary row fields. No email/password/auth/audit/source text is added. Successful page responses have Cache-Control:no-store and do not create cookies.

## One read snapshot, no writes

Each opt-in handler holds the existing Store lock and a deferred BEGIN read snapshot while checking current identity/authority, parsing options, calculating the pin and reading anchors/rows. There is no await in the protected section and the read snapshot is rolled back/released in finally. No additional DB connection, schema migration, page-session state, background timer, model call, audit insertion or mutation is introduced. Fixed SQL statements select the two known tables; external values are bound parameters.

The pin covers a domain marker, kind/tenant/SID and every ordered public row plus internal rowid. Canonical UTF8 JSON with sorted keys/compact separators is framed by LF. Rows stream through the hash rather than materializing the whole directory; one selected page plus lookahead is retained. Any insert/delete/role/status/version/display-name change in that directory invalidates its pin, even off-page. Unrelated transcript updates do not. Authorized stale pins return409directory_version_conflict without page rows; no mixed directory snapshot is constructed.

The digest scan is still O(n) per page. Its admission limits are100000rows and32MiB canonical scan bytes; actual encoded response is limited to1MiB. These are bounded source checks, not a production load/latency/heap SLO or concurrency certification. Exceeding limits rejects413directory_too_large, not silent truncation. A future large-directory generation/index strategy is not claimed here.

### Read-only retention distinction

Existing general content authorization may prepare missing retention fields or block expired live sessions with a write. The paged roles branch must not call those mutation-capable helpers. It instead verifies owner/current tenant and derives effective expiry in memory: stored expiry is authoritative; missing positive-day expiry derives from original creation; completed0day with known completion timestamp derives the existing grace. Blocked/expired returns410 without updating the row.

A completed0day row with BOTH unknown expiry and completion timestamp cannot receive a rolling now+grace on every page read. It fails closed409directory_retention_unresolved. An established retention operation outside this page path must resolve it; repeated Load is not a promised repair. Unfinished0day content remains governed by existing lifetime rules. Legacy reads/mutations retain their prior retention behavior. This is a conservative opt-in read boundary, not lifetime extension or a new deletion guarantee.

## Web explicit navigation and drafts

The [pure page helper](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/src/management-directory-pages.mjs>) constructs only the two fixed relative endpoint queries and validates the whole response before producing detached public rows/page metadata. It checks scope, requested pin/after, row count/types, compound uniqueness, aligned canonical cursors and navigation ordering. Missing page metadata fails; there is no unpaged fallback. No I/O, storage, credentials, timer or generic query builder lives in this helper.

The [Web management panel](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/src/management-panel.mjs>) adds explicit Previous/Next next to Load for members and roles. Login, caption polling, rendering, stable-scope updates and form typing do not fetch directories. One current page of at most20rows is retained; there is no unbounded visited-page cache or history stack. Navigating replaces only that page and preserves typed user IDs, selected roles/revoked values and other card drafts. Status and buttons retain plain text, busy/disabled and keyboard semantics; no browser appearance/accessibility acceptance was run.

Existing management operation generation/selection ownership gates publication and finally cleanup. An old response cannot replace a new account/resource page or unlock its pending operation. Reset/account/workspace/session teardown clears pages and private form state through the existing lifecycle. Scope-limited buttons are not substitutes for server authorization.

## Row CAS is separate from directory pin

Save requires a successfully loaded usable page. The target row supplies its own loaded membership version or user+role version; unknown/off-page keys use expected_version0and may legitimately conflict if a matching row exists elsewhere. The UI tells users to locate/load the intended page rather than pretending an off-page row is absent. Directory hashes never become row versions or permissions. Existing last-admin, owner-role implicit, per-role mutation and stream revocation rules are untouched.

After an exact verified POST receipt, the page pin/navigation and loaded row baselines become unusable until EXPLICIT Load. At most one read-only receipt per card is retained; no new row is optimistically appended, permission changed or implicit GET issued. Receipt identity/action/version+1and route-specific types are checked before success publication.

409, uncertain POST outcome and page-read failure keep copyable user fields/prior validated display where appropriate, but block further Save/navigation until explicit Load. A malformed late row never partially replaces the previous page. No automatic POST retry, hidden conflict GET, offset fallback, accumulated baseline or last-write-wins overwrite is added. Source code/strict mock DOM tests do not prove real browser cancellation, focus behavior or weak-network usability.

## Evidence and residual scope

New tests exercise pure parsing/navigation, strict mocked panel actions, minimal actual router and actual factory no-socket ASGI authorization, independent finite keyset/lifecycle properties and actual wire compatibility. Socket operations are denied or absent, providers are forbidden/stubbed, no ASGI service/lifespan runs. Private output/DB write checks do not imply comprehensive security, secret or production performance audits. Exact counts and final unified result are recorded in [implementation status](<../docs/implementation-status.md>) and [code-check summary](<../artifacts/code-check/summary.json>).

T10 remains partial: native role-page platform validation and extension/native member administration (all six role-page entries now have source), organization-level non-Web administration, tenant-term editing, consent/invitations, workspace/session directory paging, full deletion governance and real large-data/platform acceptance remain unfinished or unverified. All six clients now have session-role page source; this does not add six-client member/workspace/session directory paging or platform acceptance. Product acceptance remains0; [T01–T30](<../docs/remediation-status.md>) remains incomplete.
