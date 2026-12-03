"""20 offline macOS source/mock checks, not Swift/Foundation/native execution.
No compiler/SDK/app/audio/browser/service/model/install/container or network calls.
Native JSONDecoder, text editing, Unicode behavior and platform runtime are unverified.
"""
from pathlib import Path
import json
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from session_management_reference import (MAX_SAFE, NEEDS, roles, terms, role_patch,
    glossary_patch, retention_patch, SessionManagementReference)
ROOT = HERE.parents[1]
SRC = ROOT / 'apps/macos/Sources'
API = (SRC / 'NativeAPI.swift').read_text(encoding='utf-8')
WORKSPACE = (SRC / 'WorkspaceModel.swift').read_text(encoding='utf-8')
DOC = (SRC / 'SessionManagement.swift').read_text(encoding='utf-8')
MODEL = (SRC / 'SessionManagementModel.swift').read_text(encoding='utf-8')
APP = (SRC / 'App.swift').read_text(encoding='utf-8')


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


MANAGE = section(API, 'private var managementCredentialGeneration', 'private func captureContentScope')
CARDS = section(APP, '@MainActor private struct NativeSessionManagement', '@MainActor private struct NativeTranscriptContent')


def policy(version=7, expired=False):
    return dict(session_id='ses_a', retention_days=30, expires_at=1.0 if expired else None,
                version=version, completed=False, exists=True, expired=expired, blocked=False,
                accessible=not expired, original_audio_stored=False,
                deletion_scope='local_sqlite_content', needs_contract=sorted(NEEDS))


def bounded_json(chunks, declared=None):
    data = bytearray()
    for chunk in chunks:
        if len(chunk) > 1024 * 1024 - len(data):
            raise ValueError('too_large')
        data.extend(chunk)
    if declared is not None and declared != len(data):
        raise ValueError('length')
    return bytes(data).decode('utf-8', 'strict')


class ResponseFence:
    """Finite credential/resource precedence oracle; no adapter/network simulation."""
    def __init__(self):
        self.account = 1
        self.resource = ('tenant_a', 'ses_a')
        self.serial = 1
        self.signed_in = True
        self.private = True

    def receive(self, account, resource, serial, status):
        if account != self.account:
            return 'ignored'
        if status == 401:
            self.signed_in = self.private = False
            return 'credential'
        if resource != self.resource:
            return 'ignored'
        if status in (403, 404, 410):
            self.private = False
            return 'resource'
        return 'publish' if serial == self.serial else 'ignored'


class MacManagementTests(unittest.TestCase):
    def has(self, text, *needles):
        for needle in needles:
            self.assertTrue(needle in text, needle)

    def ordered(self, text, *needles):
        offset = 0
        for needle in needles:
            at = text.find(needle, offset)
            self.assertGreaterEqual(at, 0, needle)
            offset = at + len(needle)

    def ready(self, card='glossary'):
        state = SessionManagementReference()
        state.select('tenant_a', 'ses_a')
        ticket = state.begin(card)
        state.loaded(ticket, dict(version=3, entries=None))
        state.release(ticket)
        return state, ticket

    def test_01_typed_projections_have_bounded_collections_and_no_raw_retention(self):
        for name in ('SessionRoleRow', 'SessionRoleDocument', 'SessionRoleReply', 'SessionGlossaryEntry',
                     'SessionGlossaryEffective', 'SessionGlossaryDocument', 'SessionRetentionDocument'):
            self.has(DOC, 'struct ' + name + ': Decodable')
        self.has(DOC, 'maximum: 200', 'maximum: 50', 'maximum: 4', 'guard rows.count < maximum')
        self.assertNotIn('prefix(', DOC)
        for forbidden in ('UserDefaults', 'URLSession', 'access_token', 'rawBody', 'authorID'):
            self.assertNotIn(forbidden, DOC)

    def test_02_get_role_integer_and_post_boolean_are_distinct_then_normalized(self):
        get = section(DOC, 'struct SessionRoleRow:', 'struct SessionRoleDocument:')
        post = section(DOC, 'struct SessionRoleReply:', 'struct SessionGlossaryEntry:')
        self.has(get, 'c.decode(Int.self, forKey: .revoked)', 'raw == 0 || raw == 1', 'revoked = raw == 1')
        self.has(post, 'let revoked: Bool', 'Saved.self', 'saved.revoked')
        row = dict(user_id='user_a', role='viewer', version=1, revoked=0)
        self.assertFalse(roles({'roles': [row]})['roles'][0]['revoked'])
        self.assertTrue(roles({'role': {**row, 'revoked': True}}, saved=True)['roles'][0]['revoked'])
        for value in (True, False, '0', 0.0, 2):
            with self.assertRaises(ValueError): roles({'roles': [{**row, 'revoked': value}]})
        for value in (0, 1, 'true'):
            with self.assertRaises(ValueError): roles({'role': {**row, 'revoked': value}}, saved=True)

    def test_03_role_uniqueness_limit_and_new_grant_zero_cas(self):
        document = roles({'roles': [dict(user_id='u', role='viewer', revoked=0, version=8)]})
        self.assertEqual(role_patch(document, 'u', 'viewer', True, True)['expected_version'], 8)
        self.assertEqual(role_patch(document, 'u', 'collector', False, True)['expected_version'], 0)
        with self.assertRaises(ValueError): roles({'roles': [document['roles'][0]] * 201})
        with self.assertRaises(ValueError): roles({'roles': [dict(user_id='u', role='viewer', revoked=0, version=1)] * 2})
        self.has(DOC, 'seen.insert($0.id).inserted', 'userID + "/" + role.rawValue')
        self.has(MODEL, 'if existingRole { return found?.version }', 'return found == nil ? 0 : nil')

    def test_04_role_scope_confirmation_resets_when_draft_changes(self):
        self.has(MODEL, 'var roleUserID = "" { didSet { roleConfirmed = false } }',
                 'var role: SessionGrantRole = .viewer { didSet { roleConfirmed = false } }',
                 'var revoked = false { didSet { roleConfirmed = false } }', 'writableLoad(.roles) != nil && roleConfirmed')
        self.has(CARDS, 'Toggle("I confirm this user, capability, and grant/revoke scope"', 'Owner is implicit')
        for confirmed in (False, None, 1):
            with self.assertRaises(ValueError): role_patch({'roles': []}, 'u', 'viewer', False, confirmed)

    def test_05_glossary_limits_controls_and_literal_spelling(self):
        preserved = [{'source': ' 粵語e\u0301𠮷 ', 'target': '<b>literal</b>'}]
        self.assertEqual(terms(preserved), preserved)
        for bad in ('', 'a' * 81, 'x\x00', 'x\u200b', 'x\u2028', 'x\u2029', '   ', '\ud800'):
            with self.assertRaises(ValueError): terms([dict(source=bad, target='ok')])
        with self.assertRaises(ValueError): terms([dict(source=str(i), target='x') for i in range(51)])
        with self.assertRaises(ValueError): terms([dict(source=str(i) + 'x' * 77, target='y' * 80) for i in range(26)])
        self.has(DOC, 'entries.count <= 50', '(1...80).contains(value.unicodeScalars.count)', 'total <= 4000',
                 '.control, .format, .surrogate, .lineSeparator, .paragraphSeparator', 'left.utf8.elementsEqual(right.utf8)')

    def test_06_inherit_null_is_not_empty_override_unicode_claim_is_honest(self):
        self.assertIsNone(glossary_patch({'version': 2}, None)['entries'])
        self.assertEqual(glossary_patch({'version': 2}, [])['entries'], [])
        self.has(MANAGE, 'else { wireEntries = NSNull() }', '"allow_active": false')
        self.has(DOC, 'if text.isEmpty { return [] }', 'lowercased is NOT exact Unicode casefold',
                 'if normalized.unicodeScalars.allSatisfy({ $0.value < 128 })', 'Non-ASCII collision decisions remain server authority')
        self.has(CARDS, 'exact Unicode casefold collisions remain server authority', 'empty editor = explicit empty []')
        with self.assertRaises(ValueError): terms([dict(source='Straße', target='a'), dict(source='STRASSE', target='b')])

    def test_07_effective_glossary_hash_version_and_saved_payload_coherence(self):
        self.has(DOC, 'value.utf8.count == 64', '(97...102).contains($0)',
                 'components(separatedBy: "/session")', 'dropFirst(6)', '== sessionVersion',
                 'isOverride == (entries != nil)', 'appliesTo == "future_segments"',
                 'sameEntries(entries, effective.entries)', 'sameText(contentHash, effective.contentHash)',
                 'version == expected + 1', 'sameEntries(entries, requested)')
        self.has(CARDS, 'syntax only, not authenticity', 'future segments only', 'effective.effective.version')
        for valid in ('0' * 64, 'abcdef01' * 8): self.assertIsNotNone(re.fullmatch('[0-9a-f]{64}', valid))
        for bad in ('A' * 64, 'f' * 63, 'f' * 64 + '\n'): self.assertIsNone(re.fullmatch('[0-9a-f]{64}', bad))

    def test_08_retention_validates_real_status_fields_and_scope_only(self):
        retained = section(DOC, 'struct SessionRetentionDocument:', '\n    func validateSaved')
        self.has(retained, 'c.decode(Bool.self, forKey: .exists)', 'c.decode(Bool.self, forKey: .blocked)',
                 'c.decode(Bool.self, forKey: .accessible)', 'accessible == !(expired || blocked)',
                 '!originalAudioStored', 'deletionScope == "local_sqlite_content"', 'Set(needsContract) == SessionManagementValidation.needsContract',
                 'sessionID == session')
        self.assertNotIn('let state:', retained)
        self.assertEqual(set(policy()['needs_contract']), NEEDS)
        self.has(CARDS, 'completion TTL + 60 seconds', 'expire from session creation', 'No physical SQLite/WAL erasure')

    def test_09_retention_get_after_expiry_never_reads_content_snapshot(self):
        get = section(MANAGE, 'func loadSessionRetention()', 'func saveSessionRetention(')
        self.has(get, 'captureManagementScope()', 'makeManagementRequest(.retention', 'value.validate(session: scope.sessionID)', 'managementDeadline()')
        self.assertNotIn('managementSnapshot(', get)
        self.assertNotIn('snapshot()', get)
        gate = section(WORKSPACE, 'func canManage(', 'private func managementContext(')
        self.ordered(gate, 'card == .retention && !saving', 'return true', 'SessionManagementModel.ownerReadAllowed')
        with self.assertRaises(ValueError): retention_patch(policy(expired=True), 10)

    def test_10_retention_success_immediate_expiry_keeps_receipt_and_clears_content(self):
        save = section(MANAGE, 'func saveSessionRetention(', '\n    }\n')
        self.ordered(save, 'managementSnapshot(scope', 'managementRequest(makeManagementRequest(.retention',
                     'reply.validateSaved', 'if !reply.unavailable { _ = try await managementSnapshot', 'return reply')
        self.has(MODEL, 'if receipt.document.unavailable { requiresReload.insert(card); ctx.contentExpired() }',
                 'retentionReceipt = reply', 'if reply.unavailable { ctx.contentExpired() }')
        cleanup = section(WORKSPACE, 'private func clearExpiredManagementContent()', 'private func managementConfigurationChanged')
        self.has(cleanup, 'management.contentBecameUnavailable()', 'expireManagementContent()',
                 'content.clearPrivate()', 'cancelExport()', 'snapshot = nil', 'sessionRows = []')
        self.assertNotIn('clearSelectedSession()', cleanup)

    def test_11_dedicated_stream_and_request_preflight_bounds(self):
        transport = section(MANAGE, 'private func managementRequest', 'private func managementSnapshot')
        self.assertEqual(transport.count('transport.bytes(for: request)'), 1)
        self.assertNotIn('data(for:', transport)
        self.ordered(transport, 'for try await byte in bytes', 'data.count < SessionManagementValidation.maximumBytes', 'data.append(byte)')
        self.has(DOC, 'maximumBytes = 1 * 1024 * 1024', 'maximumBodyBytes = 65_536')
        for first, last in (('func saveSessionRole(', 'func loadSessionGlossary'), ('func saveSessionGlossary(', 'func loadSessionRetention'), ('func saveSessionRetention(', '\n    }\n')):
            self.ordered(section(MANAGE, first, last), 'SessionManagementValidation.body(', 'captureManagementScope()', 'await managementSnapshot')
        self.has(API, 'c.timeoutIntervalForRequest = 15; c.timeoutIntervalForResource = 20')
        self.has(MANAGE, 'timeoutInterval: 15', 'forHTTPHeaderField: "Accept-Encoding"')

    def test_12_mime_encoding_canonical_length_actual_utf8_bounds(self):
        headers = section(DOC, 'static func headers', 'static func body')
        self.has(headers, 'fields.count <= 1', '!value.contains(",")', 'parts.first == "application/json"',
                 'encoding.lowercased() != "identity"', 'decimal(raw, maximum: maximumBytes)')
        self.assertEqual(len(bounded_json([b'a' * 1048576])), 1048576)
        with self.assertRaises(ValueError): bounded_json([b'a' * 1048576, b'b'])
        for bad in (b'\xff', b'\xc0\xaf', b'\xed\xa0\x80'):
            with self.assertRaises(UnicodeError): bounded_json([bad])
        with self.assertRaises(ValueError): bounded_json([b'{}'], declared=3)
        self.has(MANAGE, 'length == nil || length == data.count', 'validateJSON(data)')
        for invalid in ('01', '+1', '1.0', '1e2', ' 1', '1\n'):
            self.assertIsNone(re.fullmatch(r'0|[1-9][0-9]*', invalid))

    def test_13_integer_tokens_safe_versions_and_fixed_paths(self):
        self.has(DOC, 'maximumVersion = 9_007_199_254_740_991', 'maximumExpectedVersion = maximumVersion - 1',
                 'private struct SessionManagementJSONWire', 'depth <= 64', 'keys.insert(Data(key.utf8)).inserted',
                 'integers.contains(key)', 'token.utf8.allSatisfy({ (48...57).contains($0) })')
        request = section(MANAGE, 'private func makeManagementRequest', 'private func managementRequest')
        self.has(request, 'SessionManagementCard?', 'components.queryItems = nil', 'url.scheme == origin.url.scheme',
                 'url.host == origin.url.host', 'url.port == origin.url.port')
        self.assertNotIn('setValue("Idempotency-Key"', request)
        with self.assertRaises(ValueError): glossary_patch({'version': MAX_SAFE}, None)
        for bad in (True, '1', 1.0, -1):
            with self.assertRaises(ValueError): glossary_patch({'version': bad}, None)

    def test_14_credential_401_precedes_resource_nonce_body_and_cancel(self):
        response = section(MANAGE, 'let (bytes, rawResponse)', 'let length =')
        self.ordered(response, 'checkManagementCredentialIdentity(scope)', 'response.statusCode == 401',
                     'resetCredentials()', 'throw NativeFailure.loginRequired', 'checkManagementIdentity(scope)',
                     'case 403:', 'checkManagementRequest(scope, nonce: nonce)')
        credential = section(MANAGE, 'private func checkManagementCredentialIdentity', 'private func checkManagementIdentity')
        self.has(credential, 'scope.credentialGeneration == managementCredentialGeneration', 'scope.bearer == bearer')
        for forbidden in ('sessionID', 'tenantID', 'Task.checkCancellation', 'managementNonce'):
            self.assertNotIn(forbidden, credential)
        fence = ResponseFence(); fence.resource = ('tenant_a', 'ses_b'); fence.serial += 1
        self.assertEqual(fence.receive(1, ('tenant_a', 'ses_a'), 1, 401), 'credential')
        fence = ResponseFence(); fence.account = 2
        self.assertEqual(fence.receive(1, fence.resource, 1, 401), 'ignored'); self.assertTrue(fence.signed_in)

    def test_15_resource_authority_survives_stale_operation_but_not_scope(self):
        failure = section(MODEL, 'private func failure(', 'private func record')
        self.ordered(failure, 'ctx.isCurrentAccount()', 'case .loginRequired', 'ctx.isCurrent()',
                     'case .rejected(403, _)', 'ctx.authorityFailure(error)', 'guard ownsResult')
        context = section(WORKSPACE, 'private func managementContext', 'func loadManagement')
        self.ordered(context, 'self.api === owner', 'case .loginRequired', 'self.handleFailure(error',
                     'guard self.owns(owner', 'self.selectedWorkspaceID == tenant')
        for status in (403, 404, 410):
            fence = ResponseFence(); fence.serial += 1
            self.assertEqual(fence.receive(1, fence.resource, 1, status), 'resource'); self.assertFalse(fence.private)
            fence = ResponseFence()
            self.assertEqual(fence.receive(1, ('tenant_b', 'ses_a'), 1, status), 'ignored'); self.assertTrue(fence.private)

    def test_16_per_card_baselines_consumed_before_post_and_reply_expected_plus_one(self):
        baseline = section(MANAGE, 'private func requireManagementBaseline', 'func loadSessionRoles')
        self.has(baseline, 'managementBaselines[card]', 'loaded.token == token', '!loaded.consumed',
                 'loaded.scope.tenantID == scope.tenantID', 'loaded.scope.sessionID == scope.sessionID',
                 'Date() < loaded.expiresAt', 'consumed.consumed = true')
        self.has(MANAGE, 'Date().addingTimeInterval(300)', 'min(bearerExpires', 'snapshot?.expiresAt')
        self.has(DOC, 'role.version == expected + 1', 'version == expected + 1')
        for first, last in (('func loadSessionRoles()', 'func saveSessionRole('), ('func loadSessionGlossary()', 'func saveSessionGlossary(')):
            self.assertEqual(section(MANAGE, first, last).count('await managementSnapshot'), 2)
        for first, last in (('func saveSessionRole(', 'func loadSessionGlossary'), ('func saveSessionGlossary(', 'func loadSessionRetention')):
            self.assertEqual(section(MANAGE, first, last).count('await managementSnapshot'), 2)

    def test_17_conflict_uncertain_save_retains_copyable_draft_no_auto_reload(self):
        save = section(MODEL, 'func save(_ card:', '\n    }\n')
        self.ordered(save, 'requiresReload.insert(card)', 'begin(ctx', 'task = Task', 'ctx.owner.saveSession')
        for forbidden in ('loadSessionRoles', 'loadSessionGlossary', 'loadSessionRetention', 'clearCard(', 'glossaryText =', 'daysText ='):
            self.assertNotIn(forbidden, save)
        self.has(MODEL, 'Draft and loaded version retained for copying', 'if card != .glossary || glossaryMode == .inherit { entries = nil }')
        state, ticket = self.ready(); state.draft = {'entries': [{'source': 'draft', 'target': 'copy'}]}
        state.submit(glossary_patch({'version': 3}, None)); state.rejected(ticket, 409)
        self.assertEqual(state.draft['entries'][0]['source'], 'draft')
        with self.assertRaises(ValueError): state.submit({'expected_version': 3})
        self.assertEqual(len(state.posts), 1)
        self.has(MODEL, 'reload || (!loaded(card) && !requiresReload.contains(card))', 'case .glossary: glossary = nil; glossaryReceipt = nil')

    def test_18_stable_metadata_preserves_drafts_and_old_finally_cannot_unlock_new(self):
        observe = section(MODEL, 'func observeSnapshot', 'func chooseRole')
        self.assertNotIn('loadSession', observe)
        self.assertNotIn('glossaryText =', observe)
        polling = section(WORKSPACE, 'private func startPolling', 'func cancelExport')
        self.assertNotIn('loadManagement', polling)
        release = section(MODEL, 'private func release(', 'private func failure(')
        self.has(release, 'ctx.isCurrent(), serial == expected, busyOwner == ticket')
        state, old = self.ready(); draft = state.draft.copy(); state.metadata(); self.assertEqual(state.draft, draft)
        newer = state.begin('roles'); state.release(old); self.assertEqual(state.busy, newer)

    def test_19_identity_session_start_stop_background_clear_before_await(self):
        clear = section(WORKSPACE, 'private func clearPrivateSnapshot()', 'private func stopOwnSources')
        self.ordered(clear, 'management.clearPrivate()', 'invalidateManagementRequests()', 'identityGeneration = UUID()')
        for first, last in (('func start()', 'func stop(reason:'), ('func stop(reason:', 'func completeSession()')):
            span = section(WORKSPACE, first, last)
            self.ordered(span, 'management.clearPrivate()', 'invalidateManagementRequests()', 'Task {')
        self.has(WORKSPACE, 'func backgrounded() { clearCaptureGate(); cancelManagement() }', 'managementConfigurationChanged()',
                 '!content.busy && !directoryLoading && snapshotInFlight == nil', 'SessionManagementModel.mutationAllowed')
        self.has(APP, 'applicationDidResignActive', 'clearManagement?()')
        state, old = self.ready(); state.select('tenant_a', 'ses_b')
        self.assertIsNone(state.draft); self.assertFalse(state.loaded(old, {'version': 1}))

    def test_20_plain_mainactor_cards_no_new_persistence_clipboard_file_or_side_effects(self):
        self.has(MODEL, '@MainActor final class SessionManagementModel', 'value?.state == "idle"',
                 'value?.tracks.allSatisfy({ $0.state == "ended" }) == true', '!glossary || value?.completed == false')
        self.has(CARDS, 'PlainTextEditor(text: $management.glossaryText', 'readOnly: true', 'Copyable retention days draft',
                 'Reload ', 'Save role once', 'Save glossary once', 'Save retention once')
        self.has(APP, 'view.isRichText = false', 'view.importsGraphics = false', 'view.isAutomaticLinkDetectionEnabled = false')
        for forbidden in ('UserDefaults', 'NSPasteboard', '.write(', 'print(', 'Logger(', 'WKWebView', 'URLSession',
                          'NSSavePanel', 'DELETE', 'tenantGlossary', 'setMember', 'workspaceMembers'):
            self.assertNotIn(forbidden, CARDS + MODEL)
        self.assertNotIn('permissions?.owner', WORKSPACE)
        self.assertLess(API.index('func saveSessionRetention'), API.index('func completeSession()'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
