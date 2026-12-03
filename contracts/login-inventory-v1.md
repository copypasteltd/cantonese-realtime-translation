# Login credential inventory and selected revocation | v1 source contract

> T11 partial source delivery, CODE BUILD ONLY. All six clients have independent explicit entry source. No service/listener, browser, model/audio, native SDK/compiler/App, install, Docker/WSL, real network or device validation was run. Source/mock/Python reference tests do not establish native parser/UI behavior, complete security or product acceptance.

## Credential, not physical device

Each normal cookie or bearer login has an independent random public login_id. It is not a token, a token hash, an authentication capability, a hardware ID or a verified device. No IP/location, browser fingerprint, user-agent, transcript/title, selected tenant, CSRF or credential secret appears in a public record. Newly issued credentials and their metadata are inserted in the same SQLite transaction using the same creation timestamp. Existing legacy credentials receive random IDs on a bounded explicit listing; created_at:null truthfully means unknown. At most1000missing metadata rows per account can be backfilled in one request; overflow returns413and rolls back instead of silently truncating. Foreign-key cascade removes metadata when its auth token is removed. This adds no column to legacy users/auth_tokens layouts.

The account inventory is independent of selected workspace/SID, caption expiry and session owner/read scopes. A normal authenticated cookie/bearer is required; viewer grants are not accepted. Existing exact Origin, cookie CSRF, native/extension origin and home-membership account recovery rules remain. Having access to account security does not restore revoked workspace content.

## Explicit bounded listing

GET /v1/auth/logins accepts only limit=1..50 (canonical integer) and optional after=<opaque ID>. Clients use limit=50. Unknown or repeated query fields and invalid IDs are rejected. Response fields are exactly:

```json
{"logins":[{"login_id":"opaque-random-id","kind":"bearer","created_at":null,"expires_at":2000000000,"is_current":true}],"limit":50,"next_after":null,"scope":"account_credentials","device_identity":"not_attested"}
```

Rows are unique and ordered by opaque ASCII login_id, with at most50per page. Only unexpired normal credentials belonging to the authenticated user are listed. Nullable creation time is finite0..expires_at when known; expiry is finite, positive and at most253402300799Unix seconds. Actual numeric/Boolean types are required. At most one row per page is_current; later pages may contain none. It refers to the presenting login credential, not a physical machine.

The service uses one lookahead row. Non-null next_after equals the last emitted ID; clients with limit50 require a full50row page before accepting a next cursor. Pages replace rather than accumulate. Login additions/deletions between pages can change what is seen: this is not a frozen inventory or total-device count. Explicit Refresh starts again. An opaque after boundary can remain usable after the corresponding credential disappears; it is not authorization to that credential.

No automatic GET runs on login, normal caption/status polling, render or onAppear. UI controls are Load/Refresh, Next, loaded-row selection, a secure current-password field, exact-target confirmation, Revoke and Cancel. Selection changes reset confirmation/password. There is no arbitrary-ID revocation textbox. Legacy time is labelled unknown and the UI explicitly labels credentials as not attested devices.

## Selected revocation

POST /v1/auth/logins/revoke accepts exactly:

```json
{"login_id":"selected-loaded-id","current_password":"literal current password","confirmed":true}
```

The literal current password is1..1024Unicode codepoints, UTF8 at most4096bytes, nonblank, no Cc/Cs; it is never trimmed or normalized. confirmed must be actual Boolean true. Validation errors are redacted, not raw Pydantic/body echoes. Password verification reuses existing off-loop crypto outside the write transaction. The subsequent transaction rechecks the unchanged password hash/account epoch, presenting credential/user/kind/expiry and permitted account scope, then resolves the target ID by the same account. Missing, expired, stale or foreign targets return404login_not_found without a target-existence oracle. Wrong password403invalid_current_password preserves the account. Concurrent account/password changes return409account_security_conflict; expired/removed caller returns401.

The transaction ends only non-ended tracks whose auth_hash matches the selected credential, increments their lease generation, clears pending stream renewals and refreshes affected sessions. It deletes only that auth token and its metadata, then appends a minimal opaque login-ID/actor/time/count audit record. No global account epoch bump occurs. Other credentials, other peoples collectors, viewing invitations/grants, memberships, sessions, transcripts, historical edits and usage remain. Failure before commit rolls back target tracks, metadata, credential and audit together.

After commit the server awaits manager.revoke_credentials((target_hash,)) outside the DB lock, clearing only old target contexts/workers/buffers. Native inference may be nonpreemptible, but old results cannot publish through a revoked credential. This is targeted authorization cleanup, not account deletion, physical erasure, universal cancellation or measured production revocation latency.

Success is exactly:

```json
{"ok":true,"revoked_login_id":"selected-loaded-id","requires_login":false,"revoked_tracks":2,"scope":"selected_credential_only"}
```

requires_login is true only when the selected credential is the presenting login. revoked_tracks counts newly ended target tracks, not all historical tracks. No replacement credential or password is returned. No Cookie deletion header is sent: a delayed self-revoke response must not erase a newer login sharing the Cookie name/path. Existing account-wide password-change/revoke-all semantics remain distinct; their broader invite revocation must never be claimed for this targeted response.

## Client authority and one-shot dispatch

Every client uses a dedicated account operation/baseline rather than caption polling or session-management serials. A loaded row/ID is bound to the captured account/API/backend/credential lifecycle, with actual loaded is_current—not a UI-supplied self hint. A wrong/old token or unloaded ID rejects before it can erase a successor baseline. Once dispatched, the loaded authorization is consumed, including wrong-password/conflict/timeout/uncertain outcomes; explicit Refresh is required. No automatic POST retry, hidden reload, Idempotency-Key or last-write-wins action is added.

At response, the captured credential/account is checked first. Current401 is authoritative before body parsing, operation nonce or local Cancel; stale-account replies cannot clear a successor login. Wrong-password403 is an inline account error, never generic content-permission cleanup.404/409keep the current account and require Refresh. A timeout may have committed; clients do not pretend otherwise or retry.

Successful receipts must match loaded ID, loaded is_current, fixed selected_credential_only scope, actual Boolean ok/requires_login and nonnegative safe-integer track count. A fabricated self hint or mismatching receipt is rejected. For a validated self-success in the same still-current account, identity/private state is cleared BEFORE ordinary operation-cancellation filtering, even if the user cancelled waiting or started another local inventory request. API self-invalidation must not cause canUse/nonce guards to swallow the confirmed teardown. Native producer-clearance/account fences or equivalent actor-validated receipts protect a newer API/login generation. A non-self result preserves the caller account and never calls logout/revoke-all/complete on other sessions.

Local account/security controls interlock capture/start/stop, workspace mutation, content/export and session management; Logout/Stop/Cancel remain escape routes. Account/background/pagehide and Start/Stop clear list, selection, confirmation, password and owned UI requests synchronously before asynchronous cleanup. Stable identity metadata polling does not reload pages or replace user selection. These are coded lifecycle rules, not platform memory-forensics guarantees.

## Secret lifetime and transport bounds

Secure fields are cleared immediately on submission, including local validation rejection, and on cancellation/background/account change. No passwords are retained as observable viewmodel state, retry tickets, load capabilities, error messages, logs, browser storage, preferences or files. Request serialization necessarily creates a temporary encoded transport payload; this is allowed only for that send and is not a claim of GC/native physical zeroization.

Focused source review identified one iOS spec-level issue: a model-owned Task captured the literal password before awaiting cleanup. The minimum fix serializes synchronously before begin/Task creation; the actor accepts bounded encoded bytes and synchronously revalidates exact loaded target/password/confirmation/canonical bytes before allocating an operation. The Task no longer captures the literal password. A dedicated21st iOS source regression checks this ordering. It is a secret-lifetime requirement correction, not a demonstrated exploit or GC-residue claim.

Dedicated fixed account routes use streamed JSON at most256KiB, UTF8 validation, JSON MIME, identity encoding and canonical length checks. Encoded request JSON is bounded to65536bytes before HTTP. Extension deadline is12seconds; native/Web requests15seconds with existing native resource/call limits. Errors use fixed finite codes and do not expose raw response bodies. Model lexical/schema checks are source/mock validated; native JSONDecoder/org.json/.NET behavior remains unexecuted.

## Independent entries and extension envelope

Web owns its account-security child, cookie/CSRF bounded client and separate account credential generation. Chrome extension owns account-only Worker capture, pure validators, memory token and sidepanel. Exact sidepanel-only messages are login.list{clientRequestId,after?},login.revoke{clientRequestId,loadToken,loginId,currentPassword,confirmed:true},login.cancel{clientRequestId,loadToken?}. No manifest permission is added. List returns {clientRequestId,loadToken,expiresAtMs,page}; revoke returns {clientRequestId,loadToken,result}. The memory load token is bounded to300seconds/auth TTL and contains no password; it never survives restart or enters storage/status/offscreen/logs. Cancel acknowledgements are not authority responses.

Extension account calls bypass only content startup reconciliation, still waiting for trusted storage initialization and exact sender restrictions. Capture paths keep reconciliation unchanged. A valid self-response clears current private account state and releases local sources without HTTP logout, revoke-all or remote session completion. Old async cleanup cannot erase a newer account; callers recheck credential generation around awaited storage/state changes.

Windows, macOS, Android and iOS own separate typed models, account-only transport and plain native secure controls, without cross-app private imports. Existing generic creation idempotency, content, management and audio protocols stay separate. All four targets remain not_built, compiled:false and runtime_verified:false; no executable/APK/IPA/DMG is delivered.

## Evidence and residual T11 work

- [24service tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_login_inventory.py>) and [10actual-factory integrations](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_login_inventory_integration.py>) use fake crypto/in-memory or temporary SQLite and deny sockets; they cover issue/backfill, pagination, target-only tracks, epoch/caller races, wrong/foreign IDs, cookie/origin/redaction, rollback and real manager cleanup.
- [Web20](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/web/login-inventory.test.mjs>), [Worker24](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/login-inventory-worker.test.mjs>), [panel24](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/login-inventory-panel.test.mjs>) and [10Worker integrations](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/extension/login-inventory-integration.test.mjs>) use fake DOM/Chrome/fetch only.
- [Windows20](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_windows_logins.py>), [macOS20](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_macos_logins.py>), [Android20](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_android_logins.py>) and [iOS21](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_ios_logins.py>) are source assertions/finite requirements checks, not native execution. [10independent oracle tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_login_inventory_reference.py>) test [the Python reference](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/login_inventory_reference.py>), not client binaries.
- [3wire tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/boundaries/login-inventory-wire.test.mjs>) pass actual synthetic API output from [the fixture](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/boundaries/login_inventory_wire_fixture.py>) through both browser validators; extra secret fields, false self/scope aliases and malformed pages reject.

These206new feature methods do not imply206product requirements or platform acceptances. Focused source reviews are limited, not a full security audit. Invitation acceptance/consent, verified signup/recovery email, password recovery, account/backup deletion, MFA/SSO/SCIM, enterprise account governance, signed audit/retention and physical device attestation remain incomplete. Actual browser/native decoder/editor/background behavior, memory cleanup, network/cookie races, abuse capacity and production revocation timing are unverified. The [T01–T30 objective](<../docs/remediation-status.md>) and product acceptance remain incomplete; accepted requirements remain0.
