"""Twenty-one iOS gate source + independent finite-reference checks, never native execution.
No Swift/Foundation, compiler/SDK/App, services/listeners, browser/audio/model or real HTTP.
Source assertions cannot establish JSONDecoder/UI/cancellation/device correctness on iOS.
"""
from copy import deepcopy
from pathlib import Path
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from capture_gate_reference import CaptureGateReference, MAX_SAFE, document, can_capture, capture_paused
from native_gate_reference import NativeGateLifecycle

ROOT = HERE.parents[1]
SRC = ROOT / "apps/ios/Sources"
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")
VALUES = (SRC / "CaptureGate.swift").read_text(encoding="utf-8")
MODEL = (SRC / "CaptureGateModel.swift").read_text(encoding="utf-8")
DIRECTORY = (SRC / "WorkspaceDirectory.swift").read_text(encoding="utf-8")


def masked(text):
    return re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"',
                  lambda match: re.sub(r"[^\n]", " ", match.group()), text, flags=re.S)

def block(text, marker):
    code = masked(text)
    start = code.index("{", text.index(marker))
    depth = 1
    for end in range(start + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            return text[start + 1:end]
    raise AssertionError("Bounded source check, not a Swift parser: " + marker)


def policy(**changes):
    return dict(session_id="session", paused=False, version=0, scope="new_tracks_only",
                requires_explicit_start=True, applies_after_all_tracks_ended=True, **changes)


def loaded(payload=None):
    ref = NativeGateLifecycle(); ref.select()
    ticket = ref.begin(); assert ref.accept(ticket, payload or policy())
    ref.finish(ticket)
    return ref


class IOSCaptureGateSourceReferenceTests(unittest.TestCase):
    def ordered(self, text, *parts):
        offset = 0
        for part in parts:
            found = text.find(part, offset)
            self.assertGreaterEqual(found, 0, part)
            offset = found + len(part)

    def test_01_ios_owned_sendable_policy_and_plain_memory_model(self):
        self.assertIn("sources: [Sources]", (SRC.parent / "project.yml").read_text(encoding="utf-8"))
        for text in ("struct CaptureGateDocument: Decodable, Sendable", "struct CaptureGatePatch: Encodable, Sendable", "final class CaptureGateLoad: Sendable"):
            self.assertIn(text, VALUES)
        self.assertIn("@MainActor final class CaptureGateModel", MODEL)
        for forbidden in ("UserDefaults.", "Keychain.", "FileManager", "UIPasteboard", "NSLog(", "print(", "WKWebView", "URLSession", "SecureField", "UITextField"):
            self.assertNotIn(forbidden, VALUES + MODEL)
        self.assertNotRegex(API + APP + VALUES + MODEL, r"apps/(?:windows|macos|android)|import.*Desktop")
        self.assertIn("let captureGate = CaptureGateModel()", APP)

    def test_02_read_control_not_owner_provider_and_redacted_tenant_scope(self):
        permits = block(VALUES, "static func permits(")
        self.assertIn("access.permissions?.read == true", permits)
        self.assertIn("access.permissions?.control == true", permits)
        for forbidden in ("owner", "providerReady", "captureAllowed", "permissions?.capture"):
            self.assertNotIn(forbidden, masked(permits))
        self.assertIn("access.expiryKnown", permits)
        self.assertIn('access.completed == false && access.state == "idle"', permits)
        self.ordered(block(DIRECTORY, "static func tenant<"), "guard c.contains(key)", "c.decode(String.self", "try identifier(value)")
        self.assertIn("if let tenant, tenant != selected", block(DIRECTORY, "static func scope("))
        self.assertIn("value.validateSelection(id: id, tenant: tenant)", block(API, "func selectSession("))
        self.assertIn("value.validateSelection(id: id, tenant: tenant)", block(API, "func snapshot()"))
        ref = loaded(); ref.confirmed = True
        self.assertIsNotNone(ref.submit(ref.loaded, True, read=True, control=True))  # No owner precondition.
        for denied in ({"read": False}, {"control": False}):
            ref = loaded(); ref.confirmed = True
            with self.assertRaises(ValueError): ref.submit(ref.loaded, True, **denied)

    def test_03_exact_six_document_actual_types_flags_and_sid(self):
        value = block(VALUES, "struct CaptureGateDocument:")
        self.assertIn("Set(keys.allKeys.map { $0.stringValue }) == names", value)
        for field in ("paused", "requiresExplicitStart", "appliesAfterAllTracksEnded"):
            self.assertIn("c.decode(Bool.self, forKey: ." + field, value)
        self.assertIn("c.decode(Int64.self, forKey: .version)", value)
        self.assertEqual(document(policy(), "session")["version"], 0)
        invalid = [dict(policy(), paused=1), dict(policy(), paused="false"), dict(policy(), version=True),
                   dict(policy(), version=0.0), dict(policy(), version="0"), dict(policy(), scope="live_pause"),
                   dict(policy(), requires_explicit_start=1), dict(policy(), applies_after_all_tracks_ended=None),
                   dict(policy(), session_id="other"), dict(policy(), token="private")]
        missing = policy(); missing.pop("paused"); invalid.append(missing)
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError): document(value, "session")
        for sid in ("", "../session", "session?x", "é", "a" * 129):
            with self.assertRaises(ValueError): document(dict(policy(), session_id=sid), sid)

    def test_04_zero_safe_max_and_writable_max_minus_one(self):
        self.assertIn("maximumVersion: Int64 = 9_007_199_254_740_991", VALUES)
        self.assertIn("maximumExpectedVersion: Int64 = 9_007_199_254_740_990", VALUES)
        self.assertIn("(0...(writing ? maximumExpectedVersion : maximumVersion))", VALUES)
        for version in (0, MAX_SAFE - 1, MAX_SAFE):
            self.assertEqual(document(dict(policy(), version=version), "session")["version"], version)
        for version in (-1, MAX_SAFE + 1):
            with self.assertRaises(ValueError): document(dict(policy(), version=version), "session")
        ref = loaded(dict(policy(), version=MAX_SAFE)); ref.confirmed = True
        with self.assertRaises(ValueError): ref.submit(ref.loaded, True)
        self.assertEqual(ref.posts, [])
        ref = CaptureGateReference(); ref.version = MAX_SAFE - 1; ref.load(); ref.confirmed = True
        self.assertEqual(ref.submit(True)["version"], MAX_SAFE)

    def test_05_fixed_gate_only_route_and_no_owner_caption_preflight(self):
        route = block(API, "private func gateURL(")
        for text in ('"/v1/sessions/" + sid + "/capture-gate"', "url.scheme == origin.scheme", "url.host == origin.host", "url.port == origin.port", "c.query == nil", "c.fragment == nil"):
            self.assertIn(text, route)
        dedicated = API[API.index("private func revokeGate()"):API.index("// Dedicated account paths")]
        self.assertNotRegex(masked(dedicated), r"\bsnapshot\(|\brequest\(|managementSnapshot|contentSnapshot|provider|Idempotency")
        self.assertNotIn("queryItems", route)
        # Keep immutable old account-route source slice free of resource-gate code.
        account = API[API.index("private enum LoginInventoryRoute"):API.index("func currentSessionID()")]
        self.assertNotRegex(masked(account), r"Gate|selectedAccess|requireWorkspace")

    def test_06_dedicated_stream_cap_request_and_resource_timeouts(self):
        request = block(API, "private func gateRequest(")
        self.assertIn("maximumBytes = 131_072", VALUES)
        self.assertIn("request.timeoutInterval = 15", request)
        self.assertIn("c.timeoutIntervalForRequest = 15; c.timeoutIntervalForResource = 30", API)
        self.assertIn("gateTransport = ephemeralTransport(delegate: redirects)", request)
        self.assertNotIn(".data(for:", request)
        self.ordered(request, "body.count <= CaptureGateValidation.maximumBodyBytes", "await gateTransport!.bytes(for: request)", "for try await byte in stream", "bytes.count < CaptureGateValidation.maximumBytes", "bytes.append(byte)", "length == bytes.count", "CaptureGateValidation.decode(bytes")
        self.assertIn('request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")', request)
        self.assertIn("request.httpShouldHandleCookies = false", request)

    def test_07_mime_identity_utf8_canonical_length_and_existing_lexical_guard(self):
        headers = block(VALUES, "static func headers(")
        for text in ("fields.count <= 1", '!value.contains(",")', r'!value.contains("\r")', r'!value.contains("\n")',
                     'parts.first == "application/json"', 'encoding.lowercased() != "identity"',
                     'raw == "0" || raw.utf8.first != 48', "raw.utf8.allSatisfy", "count <= maximumBytes"):
            self.assertIn(text, headers)
        self.ordered(block(VALUES, "static func decode("), "bytes.count <= maximumBytes", "SessionManagementJSON.validate(bytes)", "JSONDecoder().decode(CaptureGateDocument.self", "value.sessionID == session")
        lexical = (SRC / "SessionManagement.swift").read_text(encoding="utf-8")
        for text in ("SnapshotJSON.validateUnicode(data)", '"version"', "raw.allSatisfy", "raw.count == 1 || raw.first != 48"):
            self.assertIn(text, block(lexical, "enum SessionManagementJSON"))
        self.assertNotIn("JSONSerialization.jsonObject", VALUES)

    def test_08_actual_utf8_body_before_http_exact_patch_and_confirm_noop(self):
        patch = block(VALUES, "struct CaptureGatePatch:")
        fields = re.findall(r"let (\w+):", patch)
        self.assertEqual(fields, ["expected_version", "paused", "confirmed"])
        self.assertIn("guard confirmed, expected == loaded.version, paused != loaded.paused", patch)
        self.assertIn("self.confirmed = true", patch)
        self.assertIn("maximumBodyBytes = 4_096", VALUES)
        self.ordered(block(VALUES, "static func body("), "encoder.encode(patch)", "bytes.count <= maximumBodyBytes")
        save = block(API, "func saveCaptureGate(")
        self.ordered(save, "loadedGate(loaded", "CaptureGatePatch(loaded: baseline.loaded.document", "CaptureGateValidation.body(patch)", "beginGate(", "gateBaseline?.consumed = true", "await gateRequest(")
        ref = loaded(); ref.confirmed = True
        with self.assertRaises(ValueError): ref.submit(ref.loaded, False)
        self.assertEqual(ref.posts, [])
        ref.confirmed = False
        with self.assertRaises(ValueError): ref.submit(ref.loaded, True)

    def test_09_opaque_object_full_scope_and_three_hundred_second_deadline(self):
        baseline = block(API, "private struct GateBaseline")
        for text in ("let loaded: CaptureGateLoad", "let scope: GateScope", "let deadline: ContinuousClock.Instant", "consumed = false"):
            self.assertIn(text, baseline)
        check = block(API, "private func loadedGate(")
        for text in ("baseline.loaded === loaded", "!baseline.consumed", "gateResourceCurrent(baseline.scope)", "baseline.scope.session == session", "baseline.scope.tenant == tenant", "clock.now < baseline.deadline", "DirectoryValidation.now < loaded.expiresAt"):
            self.assertIn(text, check)
        self.assertNotIn("gateRequestNonce =", check)
        self.assertIn("baselineLifetime: TimeInterval = 300", VALUES)
        self.assertIn("min(CaptureGateValidation.baselineLifetime", block(API, "func loadCaptureGate("))
        ref = loaded(); old = ref.loaded; newer = ref.begin(); ref.accept(newer, policy()); current = ref.loaded; ref.confirmed = True
        with self.assertRaises(ValueError): ref.submit(old, True)
        self.assertIs(ref.loaded, current); self.assertFalse(current["consumed"])
        with self.assertRaises(ValueError): ref.submit(current, True, now=1300)

    def test_10_independent_gate_version_and_one_shot_before_dispatch(self):
        scope = block(API, "private struct GateScope")
        self.assertIn("accountGeneration: UInt64", scope)
        self.assertNotRegex(masked(scope), r"snapshotSerial|caption|version")
        save = block(API, "func saveCaptureGate(")
        self.assertIn("expected: expectedVersion", save)
        self.assertNotIn("selectedAccess?.version", save)
        ref = CaptureGateReference(); ref.load(); ref.confirmed = True; result = ref.submit(True)
        self.assertEqual(ref.posts, [{"expected_version": 0, "paused": True, "confirmed": True}])
        self.assertEqual(result["version"], 1)
        with self.assertRaises(ValueError): ref.submit(False)
        self.assertEqual(len(ref.posts), 1)

    def test_11_current_401_credential_lifecycle_before_sid_nonce_cancel_body(self):
        response = block(API, "private func gateRequest(")
        response = response[response.index("let (stream, response)"):]
        self.ordered(response, "guard gateCredentialCurrent(scope)", "response as? HTTPURLResponse", "response.statusCode == 401", "invalidateIdentity(); throw CaptureGateError.loginRequired", "guard gateResourceCurrent(scope)", "try requireGate(scope", "CaptureGateValidation.headers(response)")
        credential = block(API, "private func gateCredentialCurrent(")
        self.assertIn("accountCredentialGeneration == scope.accountGeneration && bearer == scope.token", credential)
        self.assertNotRegex(masked(credential), r"identityGeneration|sessionID|tenant|nonce|Task.isCancelled")
        ref = loaded(); ticket = ref.begin(); ref.select("other", "other_sid")
        self.assertTrue(ref.denied(ticket, 401))  # Same credential after resource switch still revokes.
        self.assertIsNone(ref.sid)
        ref = loaded(); old = ref.begin(); ref.login(); current = ref.begin()
        self.assertFalse(ref.denied(old, 401)); self.assertEqual(ref.busy, current)

    def test_12_resource_denial_survives_cancel_api_cleanup_before_body(self):
        response = block(API, "private func gateRequest(")
        response = response[response.index("let (stream, response)"):]
        self.ordered(response, "guard gateResourceCurrent(scope)", "[403, 404, 410]", "CaptureGateResourceError(status: response.statusCode)", "invalidateDirectory()", "throw failure", "try requireGate(scope")
        resource = block(API, "private func gateResourceCurrent(")
        self.assertIn("directory.selectedID == scope.tenant && sessionID == scope.session", resource)
        self.assertNotRegex(masked(resource), r"nonce|Task.isCancelled|selectedAccess")
        for status in (403, 404, 410):
            ref = loaded(); old = ref.begin(); ref.clear(); self.assertTrue(ref.denied(old, status))
            self.assertIsNone(ref.loaded)
            ref = loaded(); old = ref.begin(); ref.select("new", "new")
            self.assertFalse(ref.denied(old, status))

    def test_13_parent_credential_and_typed_resource_authority_before_operation(self):
        failure = block(MODEL, "private func failure(")
        self.ordered(failure, "guard ctx.credentialCurrent()", "case .loginRequired", "clearPrivate(); await ctx.authorityFailure(error)", "guard ctx.identityCurrent()", "error is CaptureGateResourceError", "guard ownsResult(")
        parent = block(APP, "private func gateFailed(")
        self.ordered(parent, "guard signedIn, api === owner, accountGeneration == account", "case .loginRequired", "invalidateIdentity()", "guard current(owner, identity: identity, session: sid), workspaceID == tenant", "case 403:", "beforeSwitch(workspace: true)", "await owner.invalidateDirectory()")
        self.assertNotRegex(masked(parent), r"canUse|canLoad|Task.isCancelled|operationSerial|busyOwner|nonce")
        ctx = block(APP, "private func gateContext(")
        self.assertIn("self.signedIn && self.api === owner && self.accountGeneration == account", ctx)
        self.assertIn("self.current(owner, identity: identity, session: sid) && self.workspaceID == tenant", ctx)

    def test_14_cancellation_own_ticket_old_finally_never_unlocks_successor(self):
        self.ordered(block(API, "func invalidateCaptureGate("), "guard gateOwnerTicket == ticket", "revokeGate()")
        self.ordered(block(API, "private func beginGate("), "try Task.checkCancellation()", "guard let token = bearer", "gateRequestNonce = UUID()")
        release = block(MODEL, "private func release(")
        for text in ("ctx.identityCurrent()", "context?.owner === ctx.owner", "context?.accountGeneration == ctx.accountGeneration", "operationSerial == serial", "busyOwner == ticket"):
            self.assertIn(text, release)
        cancel = block(MODEL, "private func cancelRequest(")
        self.ordered(cancel, "operationSerial &+= 1", "task?.cancel()", "actorTicket = nil; busyOwner = nil; busy = false", "Task<Void, Never>", "invalidateCaptureGate(ticket: ticket)")
        ref = loaded(); old = ref.begin(); successor = ref.begin(); ref.finish(old)
        self.assertEqual(ref.busy, successor); self.assertFalse(ref.accept(old, policy()))

    def test_15_only_verified_receipt_exact_increment_target_and_sid(self):
        validate = block(VALUES, "func validate(_ reply:")
        for text in ("reply.sessionID == session", "reply.version == expected_version + 1", "reply.paused == paused"):
            self.assertIn(text, validate)
        self.ordered(block(API, "func saveCaptureGate("), "await gateRequest(", "try patch.validate(reply, session: session)", "try requireGate(scope", "requiresFreshCapture = true", "return reply")
        for changes in ({"session_id": "wrong"}, {"version": 0}, {"version": 2}, {"paused": False}):
            ref = loaded(); baseline = ref.loaded; ref.confirmed = True; ticket = ref.submit(baseline, True)
            with self.assertRaises(ValueError): ref.saved(ticket, baseline, True, {**policy(), "version": 1, "paused": True, **changes})
        ref = loaded(); baseline = ref.loaded; ref.confirmed = True; ticket = ref.submit(baseline, True)
        self.assertTrue(ref.saved(ticket, baseline, True, dict(policy(), version=1, paused=True)))

    def test_16_conflict_uncertainty_success_freeze_save_until_explicit_load(self):
        fail = block(MODEL, "private func failure(")
        self.assertIn("if saving {", fail); self.assertIn("requiresReload = true", fail)
        self.assertIn("case .conflict", fail)
        self.assertNotIn("loaded = nil", fail)
        self.assertIn("Gate Save uncertain", fail)
        self.assertNotRegex(masked(fail), r"loadCaptureGate|saveCaptureGate|while|retry")
        save = block(MODEL, "func save()")
        self.assertIn("requiresReload = true; confirmed = false", save)
        self.assertNotRegex(masked(save), r"loadCaptureGate|while|retry")
        ref = CaptureGateReference(); ref.load(); ref.version += 1; ref.confirmed = True
        with self.assertRaises(ValueError): ref.submit(True)
        with self.assertRaises(ValueError): ref.submit(True)
        self.assertEqual(len(ref.posts), 1); self.assertTrue(ref.blocked)
        ref.load(); self.assertFalse(ref.blocked); self.assertFalse(ref.confirmed)

    def test_17_resume_requires_real_fresh_capture_authority_no_source_or_permission_grant(self):
        save = block(API, "func saveCaptureGate(")
        self.assertIn("snapshotSerial &+= 1; requiresFreshCapture = true", save)
        self.ordered(save, "gateBaseline?.consumed = true", "snapshotSerial &+= 1; requiresFreshCapture = true", "await gateRequest(")
        self.ordered(block(MODEL, "func save()"), "requiresReload = true; confirmed = false", "ctx.captureAuthorityInvalidated()", "task = Task<Void, Never>")
        self.assertIn("guard !requiresFreshCapture", block(API, "func createTrack("))
        self.assertIn("requiresFreshCapture = false", block(API, "func snapshot()"))
        invalidated = block(APP, "private func gateCaptureInvalidated(")
        self.assertIn("cancelSnapshotRequests(); requiresFreshCapture = true", invalidated)
        self.assertIn("!requiresFreshCapture", block(APP, "var canStartUpload:"))
        for text in (save, invalidated, block(MODEL, "func save()")):
            self.assertNotRegex(masked(text), r"capture\.start|capture\.permission|createTrack\(|start\(|capture\s*[:=]\s*true")
        ref = loaded(dict(policy(), paused=True, version=4)); baseline = ref.loaded; ref.confirmed = True
        ref.refresh_capture(True); ticket = ref.submit(baseline, False)
        self.assertTrue(ref.saved(ticket, baseline, False, dict(policy(), paused=False, version=5)))
        self.assertFalse(ref.capture_fresh); ref.refresh_capture(True); self.assertTrue(ref.capture_fresh)
        snapshot = {"capture_paused": True, "permissions": {"read": True, "capture": True}, "completed": False, "state": "idle", "expires_at": None}
        self.assertFalse(can_capture(snapshot)); self.assertFalse(capture_paused({}))

    def test_18_explicit_plain_ui_outside_owner_card_no_automatic_load_completed_readonly(self):
        ui = block(MODEL, "struct CaptureGateSection:")
        for text in ('Section("NEW-track admission · stop first")', 'Button("Load / Reload gate · discard confirmation"', 'Picker("Admission action"', 'Toggle("I explicitly confirm', 'Button("Save admission policy")', 'Button("Cancel gate")', ".textSelection(.enabled)", ".frame(minHeight: 44)"):
            self.assertIn(text, ui)
        self.assertIn("CaptureGateSection(model: model.captureGate", APP)
        self.assertIn("SessionManagementSection(model: model.sessionManagement", APP)
        self.assertNotIn("SessionManagementContext", MODEL)
        self.assertNotIn("onAppear", VALUES + MODEL + APP)
        for marker in ("func login()", "private func readSnapshot(", "private func startPolling("):
            self.assertNotRegex(masked(block(APP, marker)), r"loadCaptureGate|captureGate.load")
        self.assertIn("if action != oldValue { confirmed = false }", MODEL)
        self.assertIn("writing: false", block(API, "func loadCaptureGate("))
        ref = CaptureGateReference(); ref.load(); ref.confirmed = True
        with self.assertRaises(ValueError): ref.submit(True, completed=True)
        self.assertEqual(ref.posts, [])

    def test_19_lifecycle_clears_before_await_ordinary_snapshot_does_not_rebase(self):
        clear = block(MODEL, "func clearPrivate()")
        self.ordered(clear, "loaded = nil", "receipt = nil", "confirmed = false", "cancelRequest()", "context = nil")
        for marker in ("private func invalidateIdentity()", "private func beforeSwitch(", "func createSession()", "func start(", "func stop()", "func logout()", "func credentialsEdited()", "func obscured()"):
            action = block(APP, marker)
            self.assertIn("captureGate.clearPrivate()", action, marker)
            self.assertNotIn("await", masked(action[:action.index("captureGate.clearPrivate()")]))
        observe = block(MODEL, "func observe(")
        self.assertNotRegex(masked(observe), r"loaded\s*=|action\s*=|confirmed\s*=|load\(")
        self.assertIn("captureGate.observe(snapshot.access)", block(APP, "private func readSnapshot("))
        ref = loaded(); baseline = ref.loaded; ref.confirmed = True; ref.observe()
        self.assertIs(ref.loaded, baseline); self.assertTrue(ref.confirmed)
        for denied in ({"read": False}, {"control": False}, {"expired": True}):
            ref = loaded(); ref.observe(**denied); self.assertIsNone(ref.loaded)

    def test_20_reciprocal_busy_interlocks_and_logout_stop_cancel_escapes(self):
        availability = block(APP, "var canLoadCaptureGate:")
        for text in ("!changesDisabled", "!resourceBusy", "!loginInventory.busy", "selectedAccessObservedAt", "CaptureGateValidation.hintLifetime"):
            self.assertIn(text, availability)
        self.assertIn("CaptureGateValidation.permits(selectedAccess)", availability)
        for marker in ("func login()", "func refreshWorkspaces()", "func selectWorkspace()", "func refreshSessions()", "func selectSession()", "func createSession()", "func start(", "func canLoadManagement(", "var canPrepareExport:", "var canUseContent:", "var canUseLoginInventory:"):
            self.assertIn("!gateBusy", block(APP, marker), marker)
        for marker in ("func logout()", "func stop()", "func cancel()"):
            source = MODEL if marker == "func cancel()" else APP
            self.assertNotRegex(masked(block(source, marker)), r"guard.*gateBusy|guard.*busy")
        self.assertIn("captureGate.objectWillChange", APP)
        self.assertIn("var resourceBusy: Bool { transcriptContent.busy || transcriptExport.busy || sessionManagement.busy }", APP)
        self.assertIn("scopeChangesDisabled: Bool { changesDisabled || resourceBusy || loginInventory.busy }", APP)
        self.assertIn("model.scopeChangesDisabled || model.gateBusy", APP)
        self.assertIn("model.canLoadCaptureGate, load: model.loadCaptureGate", APP)

    def test_21_actual_all_tracks_ended_hint_gates_both_parent_actor_writes_only(self):
        snapshot = (SRC / "CaptionProjection.swift").read_text(encoding="utf-8")
        track = block(snapshot, "private struct CaptionTrack:")
        self.assertIn("c.contains(.state) ? try c.decode(String.self, forKey: .state) : nil", track)
        self.assertIn('allTracksEnded = tracks.allSatisfy({ $0.state == "ended" })', snapshot)
        self.assertIn("capturePaused: Bool = false, allTracksEnded: Bool = false", snapshot)
        self.assertIn("capturePaused: capturePaused, allTracksEnded: allTracksEnded", block(snapshot, "var access:"))
        self.assertIn("let allTracksEnded: Bool", block(DIRECTORY, "struct SessionAccess:"))
        self.assertIn("allTracksEnded: Bool = false", block(DIRECTORY, "struct SessionAccess:"))
        self.assertIn("access.allTracksEnded", block(VALUES, "static func permits("))
        self.assertIn("CaptureGateValidation.permits(selectedAccess, writing: true)", block(APP, "private var canSaveCaptureGate:"))
        self.assertIn("CaptureGateValidation.permits(selectedAccess, writing: writing)", block(API, "private func gateHints("))
        self.assertNotIn("allTracksEnded", block(DIRECTORY, "var captureAllowed:"))
        # Independent oracle: idle alone cannot override a created/active/draining or unknown track.
        for states in (["created"], ["active"], ["draining"], ["ended", "created"], [None]):
            ref = loaded(); ref.confirmed = True
            with self.subTest(states=states), self.assertRaises(ValueError):
                ref.submit(ref.loaded, True, idle=True, all_ended=all(state == "ended" for state in states))
            self.assertEqual(ref.posts, [])
        for states in ([], ["ended"], ["ended", "ended"]):
            ref = loaded(); ref.confirmed = True
            self.assertIsNotNone(ref.submit(ref.loaded, True, idle=True, all_ended=all(state == "ended" for state in states)))
        self.assertIn("writing: false", block(API, "func loadCaptureGate("))


if __name__ == "__main__":
    unittest.main()
