# Account password changes and global credential revocation｜v1 code contract

> CODE BUILD ONLY. These are implemented source interfaces and in-process/mock tests, not a live deployment, browser/native-device acceptance or complete identity compliance certification. No service, model, browser, audio device or native application was run.

## Routes and identity

Authenticated `POST /v1/auth/password` accepts exactly `{current_password,new_password}`. Authenticated `POST /v1/auth/revoke-all` accepts exactly `{current_password}`. Both operate on the current authenticated user only, not a user/tenant ID supplied by a form. Cookie mutations require normal exact Origin + X-CSRF-Token; trusted native/extension bearer rules remain unchanged. Viewer grants cannot use these endpoints.

A user whose currently selected team membership was removed may still secure their own account via the existing home-workspace recovery identity rule; that is not permission to access the removed team content.

Current password:1..1024Unicode codepoints, UTF-8≤4096bytes, not all whitespace, no Cc/control or Cs/unpaired-surrogate characters. New password:12..1024codepoints with the same byte/character bounds, and must differ exactly from the current password. Passwords are not trimmed or normalized. Unknown fields/invalid types and validation errors are redacted rather than echoing input. Independent Web confirmations are UX requirements, not server-side authorization.

The shared account-security IP/category limiter allows at most5requests/minute before password crypto. This is a local-pilot abuse bound, not distributed rate limiting, full account lockout, MFA or verified public signup.

## Atomic account-wide mutation

Password verification and new scrypt work run off-loop outside a SQLite write transaction. The service captures user identity, password_hash and auth epoch before the first crypto await. At commit, `BEGIN IMMEDIATE` rechecks the presenting auth token’s user/kind/expiry and the unchanged password hash/epoch. A conflicting mutation returns409 `account_security_conflict`; an expired/revoked credential returns401.

Epochs live in additive `account_auth_epochs(user_id,epoch)`, preserving the legacy users table. Every successful password change or revoke-all increments the epoch atomically. Password change updates the encoded password; revoke-all leaves it unchanged. Both then:

1. Remove every existing cookie/bearer auth token belonging to that user, across all workspaces.
2. Revoke every viewer invitation on sessions owned by that user, across all workspaces; remove redeemed viewer grants for those invitations.
3. End tracks bound to the removed user credential hashes, increment lease_generation, clear pending stream tokens and refresh affected session state. Other people’s collectors in the same meeting are not stopped.
4. Append a count-only account-security audit entry: random audit ID, actor ID, timestamp, fixed action and revoked credential/invite counts. No plaintext passwords, password hashes, bearer values, CSRF, IP, title, transcript, audio or arbitrary request body. This metadata is not an immutable/tamperproof SIEM audit.

Password/epoch, tokens, invitations, track invalidation and audit write commit or roll back together. Memberships, sessions, transcripts, historical edits, creation receipts and pseudonymous aggregate usage remain intact; this is **not account deletion or content erasure**.

After commit, `manager.revoke_credentials(tuple_of_old_hashes)` hard-clears only those old contexts’ buffers/workers/sockets without incrementing track generations again. A newer login credential issued after the commit is not in that tuple. Existing native inference work may not be cancellable; its private worker retains the slot until actual completion, while old results cannot be persisted or returned on the revoked connection.

## In-flight login fencing

Login snapshots the password hash and auth epoch before password verification. The token issuer rechecks both in the same write lock as auth-token insertion. A verification begun before a password change/revoke-all cannot issue a new old-epoch credential if the mutation committed during that await. A new login begun/verified after revocation may succeed using the current password; no automatic login occurs.

This is server credential fencing, not a universal cross-tab ordering protocol for all possible login responses. Requests already delivered, external caches and platform cookie semantics remain separate runtime concerns.

## Response and browser Cookie ordering

Success is `{ok:true,requires_login:true,revoked_credentials:<nonnegative integer>,revoked_viewing_invites:<nonnegative integer>}`. No replacement bearer/CSRF/password is returned. The current UI immediately clears identity, audio, captions, operation keys and sensitive forms, and requires explicit login. Wrong current password returns403 `invalid_current_password` and must not globally log out the still-valid account. Unchanged/invalid new password returns422.

**Password change, revoke-all and ordinary logout send no Cookie deletion header.** SQL has already revoked the presented credential(s). A delayed `Set-Cookie: ... Max-Age=0` could delete a later successful login in another tab sharing the same cookie name/path. Keeping the now-invalid opaque old cookie until its normal expiry or the next login is intentional; it grants no server access. A new login overwrites it normally. The UI’s scope guards cannot intercept the browser applying response headers, so the server must not send a stale deletion instruction.

Tests use a shared in-memory HTTP cookie jar to reproduce all three stale-deletion variants, not merely checking the auth-token database row. This is mock/in-process evidence, not a real-browser concurrency experiment.

## Web and native cleanup

The [Web panel](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/web/src/account-security.mjs>) is authenticated-account-only and available without a session. Separate current/new/confirmation fields and independent confirmations prevent accidental global revocation. The root has visible labels, autocomplete hints, inline status and existing44px/focus styles.

Sensitive operations use dedicated scope-bound slots and an account-security lock so a pending security POST cannot race local recording/workspace switching. Ordinary logout remains available. Any submitted success/failure clears captured password fields; reset/destroy also wipe detached controls and remove handlers. Same-scope polling does not overwrite ongoing input. Wrong-current403 stays inline. Late old callbacks and lock release cannot clear or unlock a newer identity.

Four independent native adapters invalidate in-memory bearer/session/pending creations on current authenticated HTTP401, only after generation and captured-bearer recheck. A stale401 cannot clear a newer login; anonymous login401 and resource403 do not trigger global invalidation. No automatic login/retry or native password-change UI is added. These adapters remain not_built, validated by source/reference assertions only. Extension already clears current revoked bearer state via its scoped SW path.

## Login credentials: separate targeted controls

All six clients now have explicit [login inventory and selected revocation source](<login-inventory-v1.md>) independent of content/workspace selection. This shows random credential IDs, not attested devices. A targeted current-password-confirmed revoke preserves other logins and invitations; it must not display the broader revoke-all message. The same account-first response fencing, no Cookie deletion and secret-lifetime rules apply. Native targets remain uncompiled.

## Evidence and remaining work

- [Account service unit tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_account_security.py>): strict fields/redaction, CSRF/Origin/viewer, all-workspace scope, hash/epoch/credential rechecks, concurrent CAS and rollback.
- [Actual factory integration](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_account_security_integration.py>): password change/revoke-all, other collectors/data, in-flight login fence, newer credentials and three shared-cookie response races.
- [Web form tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/web/account-security.test.mjs>) and [workbench fixtures](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/web/workbench-integration.test.mjs>): confirmation, error handling, secrets cleanup, scope/lock isolation.
- [Native cleanup assertions](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_auth_revocation_cleanup.py>): current/stale/anonymous401 and403 reference cases, without SDK execution.

Password-reset email, verified signup, MFA, SSO/SCIM, attested physical devices, account deletion, content/backup erasure, organization-wide administrator controls, signed audit storage and production security testing remain incomplete. Successful code tests do not establish complete compliance or deployed security.
