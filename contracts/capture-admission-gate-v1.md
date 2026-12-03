# Stop-first new-track admission gate | v1 source contract

> T07 partial source increment, CODE BUILD ONLY. This policy pauses NEW TRACK admission only after all tracks have ended. It is NOT live pause, forced collector shutdown, resumable audio, recognizer reuse, handoff or a complete new session state machine. No listener, browser, real audio/model/provider, native compiler/SDK/App, install, container/WSL or real network was used. Native targets remain not_built.

## Separate policy, unchanged recording-state enum

Existing sessions keep idle/live/draining and completed. A separate FK-cascading session_capture_gates table stores paused plus an independent version. Missing row means paused:false/version:0; GET does not create a row. The policy survives process reopen; normal startup invalidation of old streams does not erase it. Gate changes do not update sessions.state, sessions.version, started_at, retention, track rows, tokens, usage or creation receipts. No server source/worker cancellation is triggered by this policy.

Pause requires an explicitly stopped and settled meeting: state idle, completed false and EVERY track ended. A created, active or draining track blocks the mutation, even if its collector is a different person. The endpoint does not force-stop that collector. Resume has the same stop-first conditions and only opens new-track admission. Users must explicitly start a NEW track afterward; no old frame cache, stream key/epoch or recognizer is reused. Resume cannot extend original session-duration or retention deadlines.

## Owner or controller, not organization-admin authority

GET/POST /v1/sessions/{sid}/capture-gate require a current normal account credential, selected tenant membership and BOTH read and control on that session. The owner qualifies; an explicitly granted session controller also qualifies without becoming owner. A collector, viewer, invite viewer, foreign account or nonowner organization admin alone cannot read or change the gate. Cookie CSRF/Origin and configured native/extension bearer rules remain. Model readiness is not a prerequisite and gate commands do not invoke provider health or inference.

The service rechecks presenting credential/tenant/member/control and content availability inside its short write transaction. Pure expiry evaluation does not call retention live-drain/preparation logic or mutate unrelated session metadata. GET can show completed, unexpired policy read-only; POST rejects completed/expired/blocked or duration-exceeded sessions. Full exported content, invitations, human edits and other governance remain separate.

## Exact wire and independent version

Response contains exactly6fields:

```json
{"session_id":"selected-session","paused":false,"version":0,"scope":"new_tracks_only","requires_explicit_start":true,"applies_after_all_tracks_ended":true}
```

IDs are bounded ASCII1..128. paused is an actual Boolean. version is an actual safe integer0..9007199254740991. Both fixed boundary flags must be true and scope exactly new_tracks_only. The document promises admission policy, not that a microphone has stopped or that the caller has capture permission. Gate generation is NOT sessions.version and normal metadata polling must not silently replace the loaded gate version.

POST accepts exactly {expected_version,paused,confirmed:true}. All fields are required; expected_version is an actual integer0..MAX_SAFE-1 and confirmed actual Boolean true. Unknown fields, string/Boolean numeric coercion and invalid bodies return fixed422invalid_capture_gate_request, without echoing arbitrary body content. Query parameters are not supported.

The atomic transaction validates authorization, idle/all-ended/incomplete state, duration, loaded gate version, and an actual requested change. Stale version returns409capture_gate_version_conflict; same state with correct version returns409capture_gate_already_set; live/created/draining tracks return409capture_gate_stop_required. Valid change increments gate version exactly once, upserts policy and appends a minimal session/actor/pause/version/time audit. A failed audit rolls back the policy. No Idempotency-Key or automatic retry is added. An ambiguous response may have committed: explicit Load/Refresh is required rather than assuming nothing changed.

## Admission and final projection race fences

All new-track creation paths, including creation-idempotency replay, check the paused gate after normal capture authorization/content availability and BEFORE provider readiness awaiting. The final insertion transaction repeats the same credential/tenant/access/content/admission checks AFTER the await and BEFORE new token/track allocation. A pause that wins while creation waits for health therefore prevents insertion even if the readiness result is true; late authorization/gate loss also takes precedence over a false-ready response. Neither a reused creation key nor a provider-ready hint bypasses paused admission. Existing frame dedup/output profile/renewal/billing behavior is unchanged.

All authorized projected snapshots and directory rows reread the gate at final projection after their awaits. They add capture_paused as an actual Boolean and force permissions.capture false while paused. Read, control, ownership, edit and export permissions otherwise remain unchanged. Nonowner snapshots can omit tenant_id as before; they expose only the public paused flag, not private audit or gate version. Paused admission is not a new state string.

A resumed gate document alone does NOT grant capture. Web/extension clear or keep capture:false until ordinary authorized session metadata confirms current capture permission. They neither automatically start sources nor infer capture:true from paused:false. Native selected-session capture predicates independently deny capturePaused even when a malformed producer claims permissions.capture:true. The server remains authoritative if any stale/legacy client ignores the hint.

## Browser controls and operation ownership

Web and extension provide explicit Load/Refresh, action selection (pause new tracks or resume admission), independent confirmation, Save and Cancel. The panel is available to read+control users, outside owner-only management cards. No gate request is issued by login, ordinary polling, mount or onAppear. Completed policy can be loaded read-only. Mutations require local idle and fresh-enough selected-session hints: unexpired, incomplete, server idle/all-ended and no concurrent capture/start/stop/directory/content/export/management/login operation. These hints never replace server authorization. Logout/Stop/Cancel remain escape routes.

A loaded document/object/token binds backend, credential lifecycle/user, selected tenant/SID and gate generation. Its memory lifetime is at most300seconds and applicable auth/content TTL. Caption serials and sessions.version are not gate authority. Wrong/old token or generation rejects before it can erase a successor baseline. Once POST is dispatched the baseline is consumed; conflict, uncertainty or successful mutation all require explicit Reload before another write. Same-scope metadata updates preserve the loaded gate generation and pending user confirmation; identity/resource/control/read loss clears private gate state.

Dedicated fixed-path transport streams at most128KiB JSON, validates UTF8/MIME/identity encoding/canonical length and bounds encoded POST to4096bytes before HTTP. Web deadline is15seconds, extension12seconds. Only the small policy is loaded; there is no whole-transcript preflight or model operation. Current401 checks the credential lifecycle before ordinary cancel/nonce/body processing, protecting a newer account. Current403/404/410 uses the full resource scope before operation cancellation, so a confirmed denial is not swallowed by API self-invalidation. Cancel acknowledgements are NOT authority responses. Fixed errors do not display arbitrary server bodies. Late old results/finally cannot repopulate private state or unlock a newer request.

Extension exact sidepanel-only messages are captureGate.load{clientRequestId},captureGate.save{clientRequestId,loadToken,paused,expectedVersion,confirmed:true},captureGate.cancel{clientRequestId,loadToken?}. List/load envelope is {clientRequestId,loadToken,sessionId,tenantId,expiresAtMs,document}; Save retains identity fields and verified document. No manifest permissions or startup reconciliation bypass is added. Gate document/token/history is closure-only, not stored in status/local/session storage; a sanitized capture_paused Boolean may accompany existing selected-session metadata.

Focused review found a client validation gap: extension projection previously dropped a PRESENT mismatching tenant_id before checking its selected-tenant scope. The minimal fix validates raw snapshots before projection/save/list publication: omission remains valid for a redacted controller snapshot, but present null/invalid/mismatch rejects. A dedicated17th Worker regression covers all three entrances and preserves the old selection/no source requests. This was a client schema validation gap, NOT a demonstrated server authorization bypass. Final targeted reread closed it; no other confirmed finding remained in the bounded reviews.

## Four independent native read/start guards

Windows and Android directory/selected models append a default-last capturePaused:false field; present wire values require an actual Boolean. Swift directory decoders likewise use contains plus decode(Bool), not decodeIfPresent: missing is legacy false, present null/string/number rejects. Whole models validate before publication. Existing3state enums and constructor call compatibility remain.

The actual selected paths are also connected, not only list rows: Windows SelectedSessionAccess.CanCapture; Android DirectoryMetadata.selected/SelectedSessionAccess.mayCapture; macOS NativeSnapshot, sanitized private SelectedAccess, createTrack and fresh pre-prepare/final-start guards; iOS SessionSnapshot to SessionAccess.captureAllowed. The original0.28slice added read/start guards only; independent [native gate HTTP and explicit controls](<native-capture-gate-controls-v1.md>) are now source-implemented in0.29, all uncompiled/runtime-unverified.

**Android limitation:** its existing permissionThenStart flow can ask OS microphone/notification permission BEFORE the fresh selected-session read. This batch rejects paused/invalid admission before track creation and AudioRecordWorker/physical recording, not before all permission popups. iOS fresh snapshot/access checks precede microphone permission in the source path. No runtime permission timing is claimed on either platform. Native compiler/JSONDecoder/org.json/.NET execution, UI/device cancellation and physical source behavior remain unverified.

## Evidence and unfinished T07 work

- [24API methods](<../tests/api/test_capture_gate.py>) use temporary SQLite, denied sockets, ASGI and fake readiness; they cover owner/controller separation, strict bodies/expiry/duration/CAS/audit rollback, pause-versus-health creation races, stale idempotency replay, final projection races, process reopen and unchanged profile/frame protocol. Existing241relevant API regressions also pass. No real provider is invoked.
- [Web14](<../tests/web/capture-gate.test.mjs>), [Worker17](<../tests/extension/capture-gate-worker.test.mjs>) and [panel14](<../tests/extension/capture-gate-panel.test.mjs>) use fake DOM/Chrome/fetch and actual host modules; Web226and extension419whole suites pass. Explicit local import white lists retain the prior unsafe-script/storage assertions.
- [Desktop12](<../tests/native/test_desktop_capture_gate.py>), [mobile12](<../tests/native/test_mobile_capture_gate.py>) and [8oracle methods](<../tests/native/test_capture_gate_reference.py>) inspect source/finite requirements in [the independent model](<../tests/native/capture_gate_reference.py>), not native runtime. The integrated source/reference suite totals800methods.
- [2wire methods](<../tests/boundaries/capture-gate-wire.test.mjs>) feed actual synthetic gate/controller/collector/viewer projection results from [the fixture](<../tests/boundaries/capture_gate_wire_fixture.py>) into both browser validators and the Web recording guard. The fixture distinguishes ordinary snapshot readiness calls from policy/paused-create calls; gate commands and blocked paused creation do not call fake provider health.

These103new feature methods are not103product requirements or runtime acceptance. An additional ledger guard preserves partial scope. Full live-pause/drain/continue semantics, controller handoff, native control platform validation, complete CAS/shared SDK/event control-state rules, clock/continuity policy,30second/cross-process recovery, real multi-device/permission/network races and product/platform acceptance remain unfinished. The [T01–T30 objective](<../docs/remediation-status.md>) remains incomplete; accepted requirements remain0.
