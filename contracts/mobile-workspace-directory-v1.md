# Mobile workspace and existing-session selection｜v1 source contract

> CODE BUILD ONLY. Android and iOS directory/selection source is implemented, but neither app was compiled, launched or device-tested. No Kotlin/Swift compiler, Gradle/Xcode/native SDK, browser, audio source, model, container or content service was run. Source assertions and independent Python oracles do not execute org.json, Foundation, SwiftUI or an Android Activity.

## Explicit directory operations

The two apps independently implement the existing authenticated REST contracts; no new public endpoint, credential persistence or capture permission is introduced:

| User action | Request | Rule |
|---|---|---|
| Refresh workspaces | GET /v1/workspaces | Confirms current server-reported active tenant; never auto-selects a session |
| Select workspace | POST /v1/workspaces/{id}/select {} then GET /v1/workspaces | One POST, no automatic retry or creation key; GET reconciles success and ambiguous non-401 failure |
| Refresh sessions | GET /v1/sessions | Metadata-only client directory; list completion cannot adopt the first row |
| Select session | GET /v1/sessions/{id} | Validates matching ID, scope, full caption projection and current authority before adoption |

Login and app launch do not fetch directories or open a source automatically. Explicit refresh/pick/select controls expose READY versus UNCERTAIN status. Both adapters clear session selection, private projection, directory state and pending creation operations before scope-changing awaits. Unknown scope blocks session/track admission until a current GET confirms it. A failed GET never assumes the requested workspace became active.

The server’s actual active tenant wins over the requested ID. A late result cannot reconcile a new account with an old account’s response or issue a follow-up GET using its replacement bearer. Same-ID selection deliberately still POSTs: a recovery GET can report home after team removal without modifying the token’s stored selected tenant. There is no silent repair POST or exactly-once selection receipt.

## Independent bounded metadata

Android [WorkspaceDirectory.kt](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/android/app/src/main/java/local/cantonese/caption/WorkspaceDirectory.kt>) and iOS [WorkspaceDirectory.swift](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/ios/Sources/WorkspaceDirectory.swift>) are app-owned implementations, not cross-app imports. Each validates entire lists before publication:

- At most200workspace rows and200session summaries; unique bounded ASCII IDs; positive integer version values through2^53−1. Oversized lists reject rather than silently claiming complete pagination.
- Workspace names≤100 and session titles≤160Unicode codepoints/scalars, nonblank, without control/format/surrogate text. Workspace roles are org_admin/member and the active ID must appear in the returned membership list.
- Session summaries contain only metadata and six actual-Boolean permissions (read/capture/control/owner/export/edit). List captions/history/live source are not cached in summary objects. The server still transports full authorized snapshots for GET /v1/sessions; this is not a new bandwidth-optimized endpoint.
- Optional tenant identifiers must match the confirmed selected tenant when present; non-owner snapshots may omit them. A selected GET validates actual read/capture authority, state/completed/version, explicit finite/null expiry and the independent [caption projection](<native-caption-projection-v1.md>). Legacy snapshot metadata omissions remain display-compatible where supported but cannot grant capture.

Permission flags are not inferred from organization role, ownership hints or list position. Read-only/draining sessions may be displayed but cannot be used for capture. Native decoder numeric-token/duplicate-key/Unicode behavior is unexecuted; source tests are not proof that all native parsers are byte-equivalent to the Python reference.

## Stop-first mobile lifecycle

Scope controls are not a second capture mode. Android requires no active account run, no active service and confirmed sourceIdle before changing directory scope. It invalidates pending microphone/notification/service Start tickets synchronously before directory work, so a later permission response cannot start in a different workspace. The foreground service sets sourceIdle false before opening the recorder and only confirms release through the existing source callback.

iOS disables directory changes while active, stopping, busy or another directory request is pending. UI identity/generation, caption requests and private directory/selection state are invalidated synchronously before actor/network awaits. Its explicit local-only diagnostic remains separate from workspace upload authority and does not allocate a network track. These are source lifecycle gates, not measured OS-release guarantees.

Neither app automatically starts capture after workspace/session selection. Existing no-background-auto-start and user-initiated microphone boundaries remain. OS termination, permission revocation or network failure do not imply lossless drain or a safe automatic restart.

## Fresh upload authorization

A directory row is only a hint. Before track allocation/source start, the current selected snapshot is fetched again and rechecked for matching account/tenant/session, actual read and capture permission, idle/live state, completed:false, unexpired explicit retention metadata and positive provider readiness.

- Android [NativeStream.prepareUpload](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/android/app/src/main/java/local/cantonese/caption/NativeStream.kt>) runs the fresh GET on the service’s existing I/O executor before createTrack. Account run/snapshot tickets and NativeStartGate are rechecked after the await and before the source can open. [MicrophoneService](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/android/app/src/main/java/local/cantonese/caption/MicrophoneService.kt>) binds callbacks to that run owner.
- iOS [App.swift](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/ios/Sources/App.swift>) performs freshSelectedSnapshot and current scope checks before requesting microphone permission or allocating the track/source. [NativeAPI](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/ios/Sources/NativeAPI.swift>) independently gates createTrack on its confirmed selection.

A current successful polling snapshot removing capture rights or reporting completed/expired state stops only the owned source and drops live partials while retaining still-readable durable source. The public server independently rechecks credentials, tenant/capture scope and retention at track admission and frame/result boundaries; a client UI flag never replaces server authorization.

## Identity, request order and failure authority

Android [NativeAccount](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/android/app/src/main/java/local/cantonese/caption/NativeApi.kt>) publishes directory results through account epoch, API generation, request serial and run-owner checks under its monitor. No network I/O is held under that monitor. Dialog choices and asynchronous UI releases are checked against the current directory epoch; old callbacks cannot publish titles or unlock another identity. Creation-error handling uses the captured creation label plus opaque request-generation/session evidence, not an exposed bearer or a blanket acceptance of any adjacent epoch.

iOS keeps API state actor-owned and uses captured UI owner/identity plus directory request tickets for result publication and busy release. Ordinary success and resource errors remain render-ticket/cancellation scoped. A newer list does not silently steal explicit session selection. Login/logout/scope replacement clears all old private projection and pending requests.

Current authenticated401 must be processed as credential authority, not merely a render-order event. Source review reproduced a cancellation ordering issue: an already returned same-identity401 could be converted to CancellationError before API cleanup, so the UI’s authority-first handler never received it. The [API response boundary](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/apps/ios/Sources/NativeAPI.swift#L92-L105>) now checks generation/session/bearer first, processes current401 next, and applies Task cancellation only afterward to non-authoritative results. Old identities remain rejected before cleanup. UI authority handling likewise precedes display-serial filtering. This source-level fix does not claim that a transport which returns only a cancellation error has somehow received an HTTP status.

Current401 clears credentials/directories/selection/private text and stops owned capture. Resource403 marks workspace uncertain without globally discarding a still-valid bearer;404/410 clear the affected session. Ordinary malformed/network failures remove live hypotheses and show a fixed unavailable indication. No server body/credential is displayed, no automatic login occurs and no pending creation key is silently retried as a new operation.

## Credential-isolated server workspace switching

The existing server switch binds to the presenting auth-token hash. [Six new in-process tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_workspace_switch_isolation.py>) verify that it ends that credential’s active writers and created reservations, clears its volatile state, and leaves another token for the same user or another person’s collector running. Existing transcripts, usage and owned viewing invitations are not account-deleted by a workspace switch.

A failed unknown/nonmember selection does not switch the credential or cut its source. A committed switch whose response is discarded can be reconciled by GET without retrying POST. If another selection occurs during cleanup, the post-await response and reconciliation reflect the current server identity rather than blindly asserting the first requested tenant. If the credential is revoked during cleanup, no current identity is returned. These are memory-SQLite/ASGI/no-socket fixture observations, not live mobile/multi-device evidence or a distributed atomicity claim.

## Evidence and remaining work

- [Android18 source/reference tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_android_directory.py>) and [iOS19 source/reference tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_ios_directory.py>) cover explicit endpoints, caps, summary validation, scope transitions, permissions, no implicit selection and the current401 ordering regression. They do not execute native JSON libraries or UI.
- [Mobile Python oracle](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/mobile_directory_reference.py>) and [8 generated/reference tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/native/test_mobile_directory_reference.py>) cover pending permission cancellation, Stop/release gating, new-workspace dispatch rejection, fresh-read authority and new-identity preservation. They model intended requirements, not a Kotlin/Swift port.
- [6 server isolation tests](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_workspace_switch_isolation.py>) use temporary-memory SQLite and the no-socket event loop, no listener/lifespan/model. Existing [7 directory authorization races](<https://github.com/copypasteltd/cantonese-realtime-translation/blob/main/tests/api/test_directory_scope.py>) and native idempotency/current401/partial contracts remain in place.

All four native capability declarations remain not_built, compiled:false and runtime/device unverified. Actual compilation, Foundation/org.json behavior, accessibility/layout, service/background/permission timing, physical release, TLS/WSS/weak-network behavior, model quality/latency and signed-store acceptance remain unverified. Native clients now have separate [session-owner management source](<session-management-v1.md>) as well as content/export entry implementations. Organization/member administration, tenant glossary writing, complete directory pagination, enterprise onboarding and product acceptance remain unfinished.
