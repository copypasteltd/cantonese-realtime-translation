# Chrome extension session-role pages | v1 source increment

> T10 PARTIAL. Extension Worker/sidepanel now opt into the existing [version-bound role directory](<management-directory-pages-v1.md>). This adds session-role paging, not extension member administration, six-client paging or complete organization governance. CODE BUILD ONLY: no Chrome/browser, listeners/services, real network/audio/model/provider, native SDK/compiler/App, installs, containers or WSL ran.

## Additive explicit message shape

Existing manage.roles.load without page fields remains the legacy bounded-to200-row reader for old callers. The new sidepanel explicitly sends pageSize:20 and after:"0" on Load/Reload. Page metadata is mandatory for this new path; malformed or missing metadata does not fall back to legacy.

A continuation additionally requires current loadToken and directoryVersion, together with pageSize:20 and canonical after. Previous to first page still carries token and pin even though after is"0". Its clientRequestId must differ from the currently loaded page request ID. Own undefined/null, extra/wrong-card fields, malformed IDs/cursors or partial continuation shapes reject before IO. The exact management request validator is shared by the normal extension message fence and direct capability entry; regex end-of-input is checked literally, including terminal LF/CR rejection.

No new dispatch message type, host grant, manifest permission, runtime storage key or generic query/API facility is added. Role Save fields and existing row CAS are unchanged. The message fence continues to accept only the proper extension sender. A directory pin is neither authorization nor a row version.

## App-local strict page model

The independent [role page helper](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/src/role-pages.mjs>) constructs only /v1/sessions/{safeSID}/roles?page_size=20&after=... with an optional validated pin. It imports no Web private module and starts no IO/timer/DOM/storage work.

The whole response is validated before returning a detached frozen document: at most20roles; exact nine-field directory_page; exact kind/tenant/SID/requested after/pin; positive aligned increasing safe-decimal row cursors; next equal to the last cursor only for a full page; previous null on initial after0or smaller than nonzero after. Previous0is valid. Roles are keyed by user_id+role with duplicate rejection, safe ASCII IDs, closed viewer/collector/controller role, actual GET revoked integer0/1and positive safe versions. Private extra row fields are not copied. POST Boolean revoked remains separately checked.

## Worker continuation capability

The [existing management capability](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/src/session-management.mjs>) retains one in-memory loaded card. New initial role-page reads use its existing selected workspace, current owner/read and content-expiry checks. Every successful normal read has fresh actual authorization before AND after its page result. These explicit security preflights are not automatic background reload or permission inference from page metadata.

Before accepting a continuation, the Worker checks that the current baseline is an unblocked, unexpired paged roles card; its opaque token and directory pin match; and after is exactly one advertised nonnull Next/Previous edge. Wrong/old token, wrong card or arbitrary cursor rejects locally without IO or clearing a successor baseline. Accepted attempts block the old baseline during the read.

Only the one page path generated for that operation is added to the dedicated read allowlist. Arbitrary queries and all query-bearing POSTs remain forbidden. Existing streamed1MiB response, fatal UTF8/MIME/identity/canonical-length checks,12second request deadline and64KiB serialized Save budget remain in force. No body logging, provider work or credential URL is introduced.

A verified, current, fully authorized page rotates the random load token and request owner, replacing—not appending—the single20-row baseline. Token expiry is the minimum of the ORIGINAL page-cap deadline, current auth lifetime and content expiry. Paging never renews the original maximum300seconds. A captured old timer or cancel cannot erase a rotated successor. Paged loaded-baseline cancellation requires the explicit matching token; active initial requests can still be cancelled by their owned request ID. No unbounded token/request history is retained or global replay-uniqueness claim made.

Current401 still checks the captured credential lifecycle independently of ordinary cancellation or additional SID scope. Current403/404/410 still requires the matching full selected resource scope before nonce/cancellation. New credentials/selections are protected from old responses. Existing Stop/logout/scope/content/export interactions continue to invalidate management before asynchronous work. No audio, creation, stream, lease or diagnostic behavior is changed.

Page failure/cancel/409 after an accepted attempt consumes or blocks only the owned baseline.409does not trigger an after-GET or hidden retry. Save uses the matching current-page user+role version, or0for an explicit off-page/new key; an existing off-page row may correctly conflict. It never substitutes the directory pin. Successful/uncertain Save retains existing reload-required behavior, without optimistic permission changes or automatic POST resubmission.

## Sidepanel navigation and input preservation

The [sidepanel](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/chrome-extension/src/management-panel.mjs>) adds explicitly labelled Previous/Next buttons to its role card. Rendering, status polling, typing and initial construction do not fetch pages. Load/Reload can continue their existing clearly labelled clearing behavior; page navigation does NOT reset or blank the form.

A page transition preserves typed user, role and grant/revoke choice, then reconciles the selector against that same key in the new current page or the explicit new/off-page target. It never reuses an off-page row's version. Only an accepted page resets the action confirmation, requiring a new explicit confirmation before Save. Ordinary polling preserves the form and loaded version.

Envelope identity/request ID, rotated token, deadline no later than the previous/original deadline, and the complete scoped page model validate before UI publication. The owned timer is replaced with a ticket bound to the actual loaded receipt. At most one page and one management card are retained, without a visited-page cache, stack, accumulated baselines, persistent cursor or file.

A malformed/failed/conflicting page retains the last valid display and copyable typed fields, but freezes Next/Previous/Save until explicit Load. Current authority loss still clears current private state before ordinary operation nonce checks; old-account responses cannot clear a successor. Cancel, background, pagehide, Stop and identity teardown keep the existing synchronous clear-before-cancel behavior. Save also disables navigation until Reload. Controls remain plaintext/native DOM with explicit labels and disabled states; real Chrome visual/keyboard/accessibility/weak-network behavior is unverified.

## Evidence and remaining scope

Tests cover the app-local model, direct Worker and normal message fence, strict fake DOM and host integration, finite original-expiry/token/reference properties, and actual no-socket ASGI page compatibility. Real server rows/cursors are not renamed; malformed consumer copies are labelled copies, and mocked fetch is not live HTTP. Existing server/Web pagination behavior is unchanged. Counts and the final unified result are recorded in [implementation status](<../docs/implementation-status.md>) and [summary](<../artifacts/code-check/summary.json>).

Four [native role-page entries](<native-role-pages-v1.md>) now have independent source. T10 remains partial: native platform validation, extension/native organization members, tenant glossary editing, consent/invitations, workspace/session full directory paging, deletion governance and real large-data/platform acceptance are unfinished or unverified. The server directory digest remains O(n) per page with100000row/32MiBscan and1MiBresponse admission bounds, not a production SLO. Product acceptance stays0; [T01–T30](<../docs/remediation-status.md>) remains active/incomplete.
