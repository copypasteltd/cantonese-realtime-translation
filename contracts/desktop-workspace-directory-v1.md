# Desktop workspace and existing-session selection｜v1 source contract

> CODE BUILD ONLY. Windows and macOS now have independent source implementations for explicit workspace and existing-session selection. Neither app was compiled, launched, signed or exercised against a live service/device. Python source/reference checks do not execute C#, Swift, WPF, Foundation or SwiftUI. Android/iOS now also have separate [mobile directory source](<mobile-workspace-directory-v1.md>), likewise uncompiled and unverified.

## Existing REST boundary

No new endpoint or authentication scheme is introduced. The desktop adapters use the same fixed-origin, nonredirecting, no-cookie memory-bearer transport:

| Explicit action | Request | Relevant fields |
|---|---|---|
| Refresh workspaces | GET /v1/workspaces | workspaces[{id,name,role,version}], active_tenant_id |
| Select workspace | POST /v1/workspaces/{id}/select {} | acknowledgment only; must reconcile with GET /v1/workspaces |
| Refresh sessions | GET /v1/sessions | sessions[] projected snapshots; desktop caches metadata only |
| Select session | GET /v1/sessions/{id} | current authorized snapshot, matching ID, permissions, optional tenant/expiry |

The server remains authoritative for membership and per-session read/capture/control rights. Organization admin does not imply permission to read another person’s session. Non-owner projections may omit owner/tenant identifiers and billing/client metadata; rights are never inferred from their absence or from list position.

The current server sessions endpoint still transports full authorized snapshots. Desktop **directory caches** deliberately retain only summary metadata, not the snapshots’ captions/live projection/history. This is not a new compact server directory API or a measured network-performance improvement.

## Independent bounded directory models

Windows [WorkspaceDirectory.cs](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/windows/Native/WorkspaceDirectory.cs>) and macOS [WorkspaceDirectory.swift](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/macos/Sources/WorkspaceDirectory.swift>) each own their parser/types. No cross-app private source import is used. They validate the entire directory before publication:

- At most200workspaces and200session summaries, unique bounded ASCII IDs, positive version values through2^53−1. Lists larger than the client cap reject rather than silently claiming complete coverage; pagination is not implemented here.
- Workspace names≤100Unicode codepoints and session titles≤160, nonblank and without control/format/surrogate text. Workspace roles are org_admin or member. The reported active workspace must occur in the returned active memberships.
- Session summaries keep id/title/state/completed/version and actual-boolean server permissions. Read is required. Capture/control/edit/export are separate flags, never deduced from organization role or a label. Optional tenant IDs must match the selected scope when present. Unknown metadata is not displayed as a raw JSON dump.
- A directory row is only a selection hint. A selected-session GET validates the snapshot and its caption projection before adopting its ID, permissions and expiry. A read-only or draining session can be displayed without being allowed to capture. Capture is restricted to fresh authorized idle/live, not completed/expired, with positive capture permission.

The two native parsers are not claimed byte-for-byte equivalent: native JSON numeric-token/duplicate-key/Unicode behavior is unexecuted in this phase. Missing/null expiry compatibility differs from a universally pinned schema; current server responses include the field, while native missing-field compatibility must not be represented as independent proof of unlimited retention. Server admission still checks actual policy.

## Ready versus uncertain scope

A newly created/logged-in API instance does not assume a selected workspace from a cached label. The user explicitly refreshes workspaces before listing sessions, creating resources or uploading. Login/launch does not fetch directories or open audio automatically. Device listing and local-only Windows diagnostics remain separate explicit actions.

Starting a workspace change synchronously clears old captions, selected session, directory/session labels and pending creation operations and invalidates old request generations **before** awaited cleanup or POST. It requests owned physical sources stop before awaiting source/transport drain. Credentials stay in memory; the switch is not a logout. Windows uses its stop/drain path, while macOS immediately gates/aborts owned stream scope and flushes release state; neither path claims a cross-platform lossless switch or silently completes another person’s session.

The workspace POST is attempted once with no creation Idempotency-Key and no automatic retry. Its response is not trusted as proof that the requested ID became active. Success, a known non-401 denial or an ambiguous transport/parse failure all require a GET reconciliation before the API/UI returns to known scope. The GET’s actual active tenant wins even if it differs from the requested target.

If reconciliation fails, the adapter remains uncertain: no selected session/caption/private list and no session creation/track admission until an explicit allowed refresh succeeds. A new login or superseding scope invalidates an old switch’s success, failure and release callbacks. Reconciliation is a point-in-time read, not an exactly-once/linearizable distributed mutation receipt; delayed external changes can still require another explicit refresh.

Recovery detail: after removal from a selected team, GET /v1/workspaces may report the home workspace through the server recovery rule without modifying the token’s stored active_tenant_id. The user must be able to explicitly POST Select(home) even when that same ID is already displayed. Clients do not silently perform that POST or assume the read itself repaired the credential; a subsequent membership denial clears scope and asks for explicit selection.

## Session selection and request ownership

Both apps provide explicit refresh/pick/select controls. List completion does not automatically choose a first session or replace a user’s selected snapshot. Every selection performs a new authorized GET. Workspace/session changes drop old pending creation keys; creation idempotency remains the separate [bounded creation contract](<creation-idempotency-v1.md>), not directory retry/recovery.

- Windows API state uses generation, directory serial and a confirmed workspace; UI uses API reference, UI identity, tenant/session and request ownership. Busy release is ticketed so an old operation cannot unlock a newer identity. A late login after Stop/drain cannot reinstall itself after logout or replacement.
- macOS API is MainActor-owned with generation/bearer fences and an explicit ready/uncertain directory. UI directory/list/selection serials and captured owner/identity/tenant are checked after awaits. Background list results do not write selectedSessionID or snapshot. Old stop, poll or selection callbacks cannot borrow a later API instance.

Start upload first refreshes the selected snapshot, rechecks current scope and capture authorization after the await, then obtains the source-specific track grant. The public server independently repeats capture/tenant/credential/retention admission. A list’s capture flag or cached UI state does not authorize a new track. macOS Complete checks control on a fresh current snapshot; a collector/read-only selection is not silently treated as an owner. Windows adds no automatic session completion.

Current authenticated401 remains API-confirmed identity revocation and is handled before display-serial filtering in the same current identity. It clears all private directories/captions/selections, pending operations and owned sources; old-identity401 cannot clear a replacement login. Resource403/404/410 clears the affected session/directory state as appropriate but retains a still-valid bearer. Generic HTTP transport does not treat403 as a global logout; resource cleanup lives in the selected-scope/UI layer.

A new successful current snapshot that removes capture permission, completes, expires or puts the session into a noncapturable state must stop an already running source. Windows now checks CaptureAllowed after its current GET and synchronously invokes both-source stop before awaiting drain, removing live partials while keeping still-authorized durable source. macOS applies the corresponding active-session gate. This is source evidence for local cut-off, not proof of measured OS release or a server authorization bypass.

## Whole server-directory authorization after awaits

The server [sessions directory](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/services/api/app.py>) previously authorized each row immediately after its own snapshot await. During a later row’s await, an earlier row could be revoked, expire or lose capture scope; its already projected data could remain in the response. The new [in-process race suite](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_directory_scope.py>) reproduced those cases.

Before returning, the server now enters a short synchronous transaction with no await and:

1. Revalidates the presenting credential, expiry, selected workspace and active membership. A same-credential workspace change fails403 workspace_changed; credential revocation fails401.
2. Reauthorizes every collected session again. Newly unreadable/deleted/expired rows are omitted, without retaining their private titles/body.
3. Recomputes permissions and the latest volatile partial projection from current scope before projecting each row. Capture permission changes are reflected rather than returning a prior flag.

The transaction does not cover model/network waits or promise authorization remains valid after bytes reach a client. Normal response delivery and client cleanup remain separate. No new account/tenant metadata is exposed to non-owners.

## Evidence and unfinished scope

- [Windows18 source/reference tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_windows_directory.py>) and [macOS18 source/reference tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_macos_directory.py>) cover bounded models, explicit endpoints, generation/serial/reconciliation gates, no automatic capture and preserved legacy contracts. They do not execute native JSON decoders or UI.
- [8 independent Python reference tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_directory_reference.py>) and [finite reference model](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/directory_reference.py>) cover uncertain-state blocking, server-active reconciliation, generated ABA account races, list detachment and no background selection. This oracle is not a port execution.
- [7 server directory races](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_directory_scope.py>) run temporary-memory SQLite and ASGI on the no-socket loop: earlier-role revocation/expiry, permission reprojection, membership removal, credential deletion, same-token workspace change and home recovery. No listener/lifespan/model is started.
- Existing caption, creation-idempotency and current-auth401 source assertions remain unchanged. The [implementation report](<../docs/implementation-status.md>) separates source coverage from product acceptance.

Native SDK compilation, native decoder execution, real UI/accessibility, audio/permission/cut-off timing, directory scaling/pagination, real multi-device/network races and signed releases remain unverified. Mobile directories are now source-implemented separately; desktop/mobile [session-owner management](<session-management-v1.md>), content and export now have independent source implementations (all native targets uncompiled). Organization/member administration, tenant glossary writing, complete directory pagination, enterprise onboarding/SSO and full product acceptance remain unfinished. No original prototype code or credential store was imported.
