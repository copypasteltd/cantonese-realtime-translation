"""20 macOS gate SOURCE/finite Python reference checks only; NOT Swift/Foundation execution.
No compiler/SDK/App, audio, browser, model/provider, service/socket or real network.
The unchanged read-only shared references are requirements oracles, not native runtime.
"""
import json
from pathlib import Path
import unittest

from capture_gate_reference import MAX_SAFE, CaptureGateReference, document, can_capture, capture_paused
from native_gate_reference import NativeGateLifecycle

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / 'apps/macos/Sources'
API = (SRC / 'NativeAPI.swift').read_text(encoding='utf-8')
PARENT = (SRC / 'WorkspaceModel.swift').read_text(encoding='utf-8')
MODEL = (SRC / 'CaptureGateModel.swift').read_text(encoding='utf-8')
VALUES = (SRC / 'CaptureGate.swift').read_text(encoding='utf-8')
APP = (SRC / 'App.swift').read_text(encoding='utf-8')
DIRECTORY = (SRC / 'WorkspaceDirectory.swift').read_text(encoding='utf-8')


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


GATE = section(API, '// Dedicated gate lifecycle:', '// Dedicated management ownership')
PANEL = section(APP, '@MainActor private struct NativeCaptureGate', '@MainActor private struct NativeLoginInventory')


def policy(version=0, paused=False):
    return {**CaptureGateReference().policy(), 'version': version, 'paused': paused}


def loaded_lifecycle():
    state = NativeGateLifecycle()
    state.select()
    ticket = state.begin()
    state.accept(ticket, policy())
    state.finish(ticket)
    state.confirmed = True
    return state, state.loaded


class MacCaptureGateControlsTests(unittest.TestCase):
    def has(self, text, *values):
        for value in values:
            self.assertIn(value, text)

    def ordered(self, text, *values):
        offset = 0
        for value in values:
            at = text.find(value, offset)
            self.assertGreaterEqual(at, 0, value)
            offset = at + len(value)

    def test_01_document_exact_six_keys_required_actual_types_and_boundary_flags(self):
        decoder = section(VALUES, 'init(from decoder:', 'func validateReceipt')
        self.has(decoder, 'Set(all.allKeys.map', '"session_id", "paused", "version", "scope", "requires_explicit_start", "applies_after_all_tracks_ended"',
                 'c.decode(Bool.self, forKey: .paused)', 'c.decode(Int.self, forKey: .version)',
                 'c.decode(Bool.self, forKey: .requiresExplicitStart)', 'c.decode(Bool.self, forKey: .appliesAfterAllTracksEnded)',
                 'scope == "new_tracks_only"', 'requiresExplicitStart == true, appliesAfterAllTracksEnded == true')
        for key in policy():
            bad = policy(); del bad[key]
            with self.assertRaises(ValueError): document(bad, 'session')
        with self.assertRaises(ValueError): document({**policy(), 'extra': True}, 'session')
        self.assertNotIn('decodeIfPresent', decoder)

    def test_02_safe_zero_max_integer_no_boolean_float_string_coercion(self):
        self.has(VALUES, 'maximumVersion = 9_007_199_254_740_991', 'maximumExpectedVersion = maximumVersion - 1',
                 'try SessionManagementValidation.validateJSON(data)', '(0...CaptureGateValidation.maximumVersion).contains(version)')
        for version in (0, MAX_SAFE):
            self.assertEqual(document(policy(version), 'session')['version'], version)
        for version in (True, False, 0.0, '0', -1, MAX_SAFE + 1, None):
            with self.assertRaises(ValueError): document(policy(version), 'session')
        for key in ('paused', 'requires_explicit_start', 'applies_after_all_tracks_ended'):
            for value in (None, 0, 1, 'true'):
                with self.assertRaises(ValueError): document({**policy(), key: value}, 'session')

    def test_03_controller_read_control_not_owner_with_redacted_tenant_scope(self):
        auth = section(VALUES, 'static func readControl', 'static func mutationAllowed')
        self.has(auth, 'value.id == sessionID', 'value.permissions?.read == true', 'value.permissions?.control == true',
                 'value.expiryKnown', '!value.expired', 'value.validateScope(selected: tenantID)')
        self.assertNotIn('permissions?.owner', auth + GATE + PARENT)
        self.has(DIRECTORY, 'guard c.contains(key) else { return nil }', 'let value = try c.decode(String.self, forKey: key)',
                 'if let tenantID, tenantID != selected')
        state, load = loaded_lifecycle()
        state.submit(load, True, read=True, control=True)
        other, load = loaded_lifecycle()
        with self.assertRaisesRegex(ValueError, 'forbidden'): other.submit(load, True, read=True, control=False)

    def test_04_target_session_safe_ascii_and_no_cross_resource_projection(self):
        self.has(VALUES, 'try TranscriptContentValidation.identifier(value)', 'value.sessionID == sessionID')
        self.has(GATE, 'try CaptureGateValidation.identifier(tenant)', 'try CaptureGateValidation.identifier(sid)',
                 'scope.tenantID == selectedWorkspaceID', 'scope.sessionID == sessionID')
        for sid in ('other', '../session', 'session?', 'é', '', 'a' * 129):
            with self.assertRaises(ValueError): document(policy(), sid)
        state, load = loaded_lifecycle(); state.select('other', 'session')
        with self.assertRaisesRegex(ValueError, 'reload_required'): state.submit(load, True)

    def test_05_exact_post_utf8_4096_preflight_before_any_http(self):
        body = section(VALUES, 'static func body', 'static func readControl')
        self.has(body, '(0...maximumExpectedVersion).contains(expected)', 'confirmed',
                 '["expected_version": expected, "paused": paused, "confirmed": true]', 'value.count <= maximumBodyBytes')
        save = GATE[GATE.index('func saveCaptureGate('):]
        self.ordered(save, 'CaptureGateValidation.body(', 'captureGateScope()', 'requireGateBaseline(',
                     'baseline.consumed = true', 'makeCaptureGateRequest(', 'await captureGateRequest(')
        wire = json.dumps({'expected_version': MAX_SAFE - 1, 'paused': True, 'confirmed': True}).encode('utf-8')
        self.assertLessEqual(len(wire), 4096)
        self.assertEqual(set(json.loads(wire)), {'expected_version', 'paused', 'confirmed'})

    def test_06_dedicated_stream_bounds_and_native_15second_request(self):
        request = section(GATE, 'private func makeCaptureGateRequest', 'private func captureGateRequest')
        stream = section(GATE, 'private func captureGateRequest', 'private func requireGateBaseline')
        self.has(VALUES, 'maximumBytes = 128 * 1024', 'maximumBodyBytes = 4096')
        self.has(request, 'timeoutInterval: 15', '.reloadIgnoringLocalCacheData')
        self.ordered(stream, 'await transport.bytes(for: request)', 'CaptureGateValidation.headers(response)',
                     'for try await byte in bytes', 'data.count < CaptureGateValidation.maximumBytes', 'data.append(byte)',
                     'length == nil || length == data.count', 'CaptureGateValidation.document(data')
        self.assertNotIn('data(for:', GATE)
        self.has(API, 'c.timeoutIntervalForRequest = 15; c.timeoutIntervalForResource = 20')

    def test_07_json_mime_identity_utf8_length_canonical_guard(self):
        self.has(VALUES, 'fields.count <= 1', 'parts.first == "application/json"', 'parts.count <= 2',
                 '"charset=utf-8"', 'encoding.lowercased() != "identity"', 'response.expectedContentLength <= Int64(maximumBytes)',
                 'SessionManagementValidation.decimal(raw, maximum: maximumBytes)', 'String(data: data, encoding: .utf8) != nil')
        self.has(GATE, 'forHTTPHeaderField: "Accept-Encoding"', 'length == nil || length == data.count')
        self.assertEqual(json.loads(json.dumps(policy()).encode('utf-8')), policy())
        with self.assertRaises(UnicodeDecodeError): b'\xff'.decode('utf-8', 'strict')

    def test_08_only_fixed_gate_route_no_snapshot_preflight_or_provider_calls(self):
        self.has(GATE, 'components.path = "/v1/sessions/" + scope.sessionID + "/capture-gate"',
                 'components.queryItems = nil; components.fragment = nil', 'url.user == nil, url.password == nil, url.query == nil')
        self.assertEqual(GATE.count('transport.bytes(for:'), 1)
        for forbidden in ('await snapshot(', 'managementSnapshot(', 'contentSnapshot(', '/health', 'capabilities.ready',
                          'capture.prepare(', 'capture.start(', 'createTrack(', 'setValue("Idempotency-Key'):
            self.assertNotIn(forbidden, GATE)

    def test_09_opaque_loaded_object_scope_epoch_not_session_or_caption_version(self):
        require = section(GATE, 'private func requireGateBaseline', 'func loadCaptureGate')
        self.has(require, 'baseline.load === load', '!baseline.consumed', 'load.document.version == expected',
                 'baseline.scope.credentialGeneration == scope.credentialGeneration', 'baseline.scope.scopeGeneration == scope.scopeGeneration',
                 'load.tenantID == scope.tenantID', 'Date() < load.expiresAt')
        self.has(GATE, 'private var gateCredentialGeneration = UUID()', 'private var gateNonce = UUID()',
                 'Date().addingTimeInterval(300)', 'min(bearerExpires,')
        self.assertNotIn('requestSerial', GATE)
        self.assertNotIn('snapshot.version', GATE)
        self.assertNotIn('managementNonce', GATE)
        state, load = loaded_lifecycle()
        self.assertLessEqual(load['deadline'], 1300)
        with self.assertRaisesRegex(ValueError, 'invalid'): state.submit(load, True, now=load['deadline'])

    def test_10_wrong_old_object_rejects_without_erasing_successor_then_consumed_once(self):
        state, old = loaded_lifecycle()
        new_ticket = state.begin(); state.accept(new_ticket, policy(4)); state.finish(new_ticket); current = state.loaded
        state.confirmed = True
        with self.assertRaisesRegex(ValueError, 'reload_required'): state.submit(old, True)
        self.assertIs(state.loaded, current)
        self.assertEqual(state.posts, [])
        state.submit(current, True)
        self.assertTrue(current['consumed'])
        with self.assertRaisesRegex(ValueError, 'reload_required'): state.submit(current, True)
        self.assertEqual(len(state.posts), 1)
        require = section(GATE, 'private func requireGateBaseline', 'func loadCaptureGate')
        self.assertNotIn('gateNonce =', require)
        self.assertNotIn('gateBaseline =', require)

    def test_11_noop_safe_max_confirm_reset_and_explicit_only_ui(self):
        state, load = loaded_lifecycle()
        with self.assertRaisesRegex(ValueError, 'invalid'): state.submit(load, False)
        self.assertEqual(state.posts, [])
        ref = CaptureGateReference(); ref.version = MAX_SAFE; ref.load(); ref.confirmed = True
        with self.assertRaisesRegex(ValueError, 'version_overflow'): ref.submit(True)
        self.has(MODEL, 'targetPaused = true { didSet { confirmed = false } }', 'requiresReload = true; confirmed = false',
                 '$0.paused != targetPaused', 'targetPaused = !value.document.paused')
        for token in ('Load / Reload gate', 'Pause NEW tracks', 'Resume admission only', 'I confirm this action', 'Save gate once', 'Cancel & clear gate'):
            self.assertIn(token, PANEL)
        for forbidden in ('.onAppear', '.onChange', '.task', 'Task.sleep', 'Timer'):
            self.assertNotIn(forbidden, PANEL + MODEL)
        self.assertNotIn('.onChange', APP)

    def test_12_current_401_credential_first_new_account_protected_after_cancel(self):
        response = section(GATE, 'let (bytes, rawResponse)', 'let length =')
        self.ordered(response, 'checkGateCredentialIdentity(scope)', 'response.statusCode == 401', 'resetCredentials()',
                     'checkGateResourceIdentity(scope)', 'switch response.statusCode', 'checkGateRequest(scope, nonce: nonce)')
        state, load = loaded_lifecycle(); old = load['ticket']; state.clear()
        self.assertTrue(state.denied(old, 401))
        state, load = loaded_lifecycle(); old = load['ticket']; state.login()
        self.assertFalse(state.denied(old, 401))
        parent_failure = section(MODEL, 'private func failure', 'func load(context')
        self.ordered(parent_failure, 'ctx.isCurrentAccount()', 'gateError == .loginRequired', 'ctx.isCurrent()', 'ownsResult(')

    def test_13_resource_denial_full_scope_before_cancel_survives_api_invalidation(self):
        response = section(GATE, 'if response.statusCode == 401', 'let length =')
        self.ordered(response, 'checkGateResourceIdentity(scope)', 'case 403: invalidateDirectory()',
                     'case 404: clearSelectedSession()', 'case 410: clearSelectedSession()', 'checkGateRequest(scope, nonce: nonce)')
        parent = section(PARENT, 'private func captureGateContext', 'func loadCaptureGate()')
        current = section(parent, '}, isCurrent:', '}, canUse:')
        self.has(current, 'self.owns(owner, identity: identity, sessionID: sid)', 'self.selectedWorkspaceID == tenant')
        self.assertNotIn('owner.sessionID', current)
        failure = section(MODEL, 'guard ctx.isCurrent() else', 'func load(context')
        self.ordered(failure, 'gateError.authorityFailure', 'ctx.authorityFailure(authority)', 'guard ownsResult(')
        for status in (403, 404, 410):
            state, load = loaded_lifecycle(); ticket = load['ticket']; state.clear()
            self.assertTrue(state.denied(ticket, status))
            state, load = loaded_lifecycle(); ticket = load['ticket']; state.select('another', 'session')
            self.assertFalse(state.denied(ticket, status))

    def test_14_old_cancel_finally_and_late_result_cannot_unlock_successor(self):
        release = section(MODEL, 'private func release', 'private func failure')
        self.ordered(release, 'ctx.isCurrent()', 'serial == expected', 'busyOwner == ticket', 'busy = false')
        self.has(MODEL, 'busyOwner == ticket && !Task.isCancelled', 'serial &+= 1; task?.cancel(); task = nil')
        state = NativeGateLifecycle(); state.select(); old = state.begin(); new = state.begin()
        state.finish(old); self.assertEqual(state.busy, new)
        self.assertFalse(state.accept(old, policy()))
        self.assertTrue(state.accept(new, policy()))

    def test_15_conflict_uncertainty_success_block_save_until_load_without_autohttp(self):
        self.has(GATE, 'response.statusCode == 409 { throw CaptureGateError.conflict }')
        save = MODEL[MODEL.index('func save(context'):]
        self.ordered(save, 'requiresReload = true; confirmed = false', 'task = Task', 'await ctx.owner.saveCaptureGate(', 'receipt = value; ctx.applyReceipt(value)')
        self.assertNotIn('requiresReload = false', save)
        self.assertNotIn('loadCaptureGate(', save)
        self.assertNotIn('invalidateDirectory()', save)
        ref = CaptureGateReference(); ref.load(); ref.confirmed = True; ref.version += 1
        with self.assertRaisesRegex(ValueError, 'version_conflict'): ref.submit(True)
        self.assertTrue(ref.blocked)
        ref.load(); ref.confirmed = True; reply = ref.submit(True)
        self.assertEqual(reply['version'], 2); self.assertTrue(ref.blocked)

    def test_16_verified_resume_never_grants_capture_cache_requires_real_get(self):
        self.has(VALUES, 'self.paused == paused, version == expected + 1', 'read = value.read; capture = false; control = value.control',
                 'capturePaused: value.paused', 'next.expiryKnown = expiryKnown')
        self.has(GATE, 'selectedAccess = nil; captureGateNeedsFreshSnapshot = true')
        remember = section(API, 'private func remember(', 'private func scopedRequest')
        self.has(remember, 'captureGateNeedsFreshSnapshot = false')
        self.has(PARENT, 'var canStart: Bool { !gateCaptureNeedsFreshSnapshot && api?.captureGateNeedsFreshSnapshot == false')
        state, load = loaded_lifecycle(); ticket = state.submit(load, True); state.saved(ticket, load, True, policy(1, True))
        state.refresh_capture(True); self.assertTrue(state.capture_fresh)
        state.clear(); ticket = state.begin(); state.accept(ticket, policy(1, True)); state.finish(ticket); load = state.loaded
        state.confirmed = True; ticket = state.submit(load, False); state.saved(ticket, load, False, policy(2, False))
        self.assertFalse(state.capture_fresh)
        state.refresh_capture(True); self.assertTrue(state.capture_fresh)
        sample = {'permissions': {'read': True, 'capture': True}, 'completed': False, 'state': 'idle', 'expires_at': None, 'capture_paused': True}
        self.assertFalse(can_capture(sample)); self.assertFalse(capture_paused({}))

    def test_17_ordinary_unchanged_snapshot_never_rebases_gate_draft(self):
        observe = section(MODEL, 'func observeSnapshot', 'private func begin')
        self.has(observe, 'if !CaptureGateValidation.readControl', 'clearPrivate()')
        for forbidden in ('document =', 'loaded =', 'targetPaused =', 'confirmed =', 'loadCaptureGate('):
            self.assertNotIn(forbidden, observe)
        fetch = section(PARENT, 'private func fetchSnapshot', 'private func startPolling')
        self.ordered(fetch, 'await api.snapshot()', 'try value.validateScope(selected: tenant)', 'gate.observeSnapshot(value')
        self.assertNotIn('loadCaptureGate(', fetch)
        state, load = loaded_lifecycle(); state.observe(); self.assertIs(state.loaded, load); self.assertTrue(state.confirmed)
        state.observe(control=False); self.assertIsNone(state.loaded)

    def test_18_reciprocal_busy_interlocks_all_local_operations_escape_cancel_logout(self):
        gate = section(PARENT, 'func canUseCaptureGate', 'private func captureGateContext')
        self.has(gate, '!busy, !logins.busy, !management.busy, !content.busy, !directoryLoading, !exporting',
                 '!active, !capture.releasePending, snapshotInFlight == nil', 'timeIntervalSince(gateSnapshotObservedAt) <= 15')
        for start, end in (('var canStart:', 'var canCreateSession:'), ('var canExport:', 'var canSaveExportCopy:'),
                           ('var canReadContent:', 'var canEditContent:'), ('var canCompleteSession:', 'init()'),
                           ('var canLoadLogins:', 'private func loginInventoryContext'), ('var canLoadManagement:', 'func canManage'),
                           ('func login()', 'private func publishWorkspaces'), ('func refreshWorkspaces()', 'func selectWorkspace'),
                           ('func selectWorkspace(', 'func refreshSessions'), ('func selectSession(', 'func createSession')):
            self.assertIn('!gate.busy', section(PARENT, start, end))
        self.has(APP, 'Button("Logout") { model.logout() }.disabled(!model.signedIn)', 'workspace.clearCaptureGate()',
                 '.disabled((!model.active && !model.gate.busy) || model.draining).keyboardShortcut(.cancelAction)')
        self.assertNotIn('.disabled(', next(line for line in PANEL.splitlines() if 'Button("Cancel & clear gate")' in line))

    def test_19_scope_start_stop_background_clear_before_task_or_await(self):
        for start, end in (('func start()', 'func stop(reason:'), ('func stop(reason:', 'func completeSession()'),
                           ('private func clearPrivateSnapshot()', 'private func stopOwnSources()')):
            value = section(PARENT, start, end)
            self.ordered(value, 'clearCaptureGate()', 'Task' if 'Task' in value else 'identityGeneration = UUID()')
        self.has(PARENT, 'func backgrounded() { clearCaptureGate(); cancelManagement() }',
                 'oldValue != workspaceSelectionID { clearCaptureGate(); clearLoginInventory()',
                 'oldValue != sessionSelectionID { clearCaptureGate(); clearLoginInventory()')
        self.has(APP, 'applicationDidResignActive', 'model?.backgrounded()', 'model.close()')
        self.assertNotIn('clearCaptureGate()', section(PARENT, 'func cancelManagement()', 'private func clearExpiredManagementContent'))

    def test_20_stop_first_completed_read_only_memory_only_unbuilt_disclosure(self):
        self.has(VALUES, 'value?.completed == false && value?.state == "idle"', '$0.state == "ended"')
        self.has(PANEL, 'Completed policy is read-only', 'NOT live pause, handoff', 'Resume grants no capture permission')
        self.assertLess(APP.index('NativeCaptureGate(workspace:'), APP.index('NativeSessionManagement(workspace:'))
        for forbidden in ('UserDefaults', 'FileManager', 'NSLog(', 'print(', 'NSPasteboard', 'URLSession'):
            self.assertNotIn(forbidden, MODEL + VALUES)
        self.assertNotIn('capabilities.ready', section(PARENT, 'func canUseCaptureGate', 'func start()'))
        caps = json.loads((ROOT / 'apps/macos/capabilities.json').read_text(encoding='utf-8'))
        self.assertEqual(caps['build']['status'], 'not_built')
        self.assertFalse(caps['build']['compiled'])
        ref = CaptureGateReference(); ref.load(); ref.confirmed = True
        for kwargs in ({'idle': False}, {'ended': False}, {'completed': True}, {'expired': True}):
            with self.assertRaises(ValueError): ref.submit(True, **kwargs)
        self.assertEqual(ref.posts, [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
