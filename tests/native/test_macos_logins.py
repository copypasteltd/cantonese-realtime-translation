"""20 offline macOS login-inventory source/reference tests, NOT Swift/Foundation execution.
No native compiler/SDK/app, services, browser, audio, models, install, containers or network.
The finite Python oracle and static assertions do not establish native runtime behavior.
"""
from copy import deepcopy
from pathlib import Path
import json
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from login_inventory_reference import (login_page, revocation, password, LoginInventoryReference, MAX_SAFE)

ROOT = HERE.parents[1]
SRC = ROOT / 'apps/macos/Sources'
API = (SRC / 'NativeAPI.swift').read_text(encoding='utf-8')
DOC = (SRC / 'LoginInventory.swift').read_text(encoding='utf-8')
MODEL = (SRC / 'LoginInventoryModel.swift').read_text(encoding='utf-8')
PARENT = (SRC / 'WorkspaceModel.swift').read_text(encoding='utf-8')
APP = (SRC / 'App.swift').read_text(encoding='utf-8')
LIMIT = 256 * 1024


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


ACCOUNT = section(API, 'private var loginCredentialGeneration', 'func completeSession()')
CARD = section(APP, '@MainActor private struct NativeLoginInventory', '@MainActor private struct NativeSessionManagement')


def row(key='login_a', current=False):
    return dict(login_id=key, kind='bearer', created_at=None, expires_at=2000000000, is_current=current)


def page(rows=None, next_after=None):
    return dict(logins=[row()] if rows is None else rows, limit=50, next_after=next_after,
                scope='account_credentials', device_identity='not_attested')


def receipt(key='login_a', current=False, count=0):
    return dict(ok=True, revoked_login_id=key, requires_login=current, revoked_tracks=count,
                scope='selected_credential_only')


def bounded(chunks, declared=None):
    data = bytearray()
    for chunk in chunks:
        if len(chunk) > LIMIT - len(data):
            raise ValueError('too_large')
        data.extend(chunk)
    if declared is not None and declared != len(data):
        raise ValueError('length')
    return bytes(data).decode('utf-8', 'strict')


def headers(fields):
    def one(name):
        values = [value for key, value in fields if key.lower() == name.lower()]
        if len(values) > 1:
            raise ValueError('duplicate')
        if not values:
            return None
        value = values[0]
        if type(value) is not str or len(value.encode()) > 128 or any(c in value for c in ',\r\n'):
            raise ValueError('header')
        return value
    kind = one('content-type')
    if kind is None:
        raise ValueError('mime')
    parts = [part.strip().lower() for part in kind.split(';')]
    if parts[0] != 'application/json' or len(parts) > 2 or len(parts) == 2 and parts[1] not in ('charset=utf-8', 'charset="utf-8"'):
        raise ValueError('mime')
    encoding = one('content-encoding')
    if encoding is not None and encoding.lower() != 'identity':
        raise ValueError('encoding')
    length = one('content-length')
    if length is not None and (re.fullmatch(r'0|[1-9][0-9]*', length) is None or int(length) > LIMIT):
        raise ValueError('length')
    return None if length is None else int(length)


class MacLoginInventoryTests(unittest.TestCase):
    def has(self, text, *parts):
        for part in parts:
            self.assertIn(part, text)

    def ordered(self, text, *parts):
        offset = 0
        for part in parts:
            found = text.find(part, offset)
            self.assertNotEqual(found, -1, part)
            offset = found + len(part)

    def ready(self, current=False):
        state = LoginInventoryReference()
        ticket = state.begin_load()
        self.assertTrue(state.accept(ticket, page([row(current=current)])))
        state.select('login_a'); state.confirmed = True; state.password_text = ' literal e\u0301𠮷 '
        return state

    def test_01_page_exact_projection_scope_and_no_device_claim(self):
        self.assertEqual(login_page(page()), page())
        for key, value in [('access_token', 'secret'), ('scope', 'workspace'), ('device_identity', 'attested')]:
            bad = page(); bad[key] = value
            with self.assertRaises(ValueError): login_page(bad)
        self.has(DOC, 'exactKeys(decoder', '"account_credentials"', '"not_attested"')
        self.has(CARD, 'not attested physical devices', 'cookie/bearer')

    def test_02_fifty_rows_unique_sorted_and_keyset(self):
        rows = [row(f'login_{i:03}') for i in range(50)]
        value = page(rows, rows[-1]['login_id'])
        self.assertEqual(len(login_page(value)['logins']), 50)
        for bad in [page(rows + [row('login_999')]), page([row(), row()]), page([row('b'), row('a')]), page([row('a')], 'a')]:
            with self.assertRaises(ValueError): login_page(bad)
        with self.assertRaises(ValueError): login_page(page([row('a')]), after='b')
        self.has(DOC, 'rows.count < 50', 'seen.insert(row.loginID).inserted', 'rows.count == 50', 'logins.allSatisfy({ $0.loginID > after })')

    def test_03_actual_bool_and_kind_never_coerced(self):
        for bad in [0, 1, 'true', None]:
            with self.assertRaises(ValueError): login_page(page([dict(row(), is_current=bad)]))
        for bad in ['device', '', 'Bearer', 1]:
            with self.assertRaises(ValueError): login_page(page([dict(row(), kind=bad)]))
        with self.assertRaises(ValueError): login_page(page([row('a', True), row('b', True)]))
        self.has(DOC, 'case cookie, bearer', 'c.decode(Bool.self, forKey: .isCurrent)', 'rows.filter({ $0.isCurrent }).count <= 1')

    def test_04_timestamps_null_legacy_and_finite_bounds(self):
        for created in [None, 0, 123.5]:
            self.assertEqual(login_page(page([dict(row(), created_at=created)]))['logins'][0]['created_at'], created)
        for key, bad in [('expires_at', 0), ('expires_at', float('nan')), ('expires_at', float('inf')), ('expires_at', 253402300800), ('expires_at', True), ('created_at', -1), ('created_at', 2000000001), ('created_at', '0')]:
            with self.assertRaises(ValueError): login_page(page([dict(row(), **{key: bad})]))
        self.has(DOC, '253_402_300_799.0', 'expiresAt.isFinite', '$0 >= 0 && $0 <= expiresAt')
        self.has(CARD, 'unknown (legacy credential)', 'Expires:')

    def test_05_opaque_ascii_identifier_complete_match(self):
        self.assertEqual(login_page(page([row('X' * 128)]))['logins'][0]['login_id'], 'X' * 128)
        for bad in ['', 'x' * 129, 'id\n', '../x', 'a/b', 'x?token', 'x%2Fy', '粵語']:
            with self.assertRaises(ValueError): login_page(page([row(bad)]))
        self.has(DOC, '(1...128).contains(value.utf8.count)', 'value.utf8.allSatisfy')
        self.assertNotIn('range(of:', section(DOC, 'static func identifier', 'static func password'))

    def test_06_password_scalar_bytes_nonblank_no_control_and_literal(self):
        for valid in [' e\u0301𠮷 ', '😀' * 1024, 'x\u200b', 'x\u2028']:
            self.assertEqual(password(valid), valid)
        for bad in ['', ' ' * 5, '\t', 'x\x00', 'x\n', '\ud800', 'a' * 1025]:
            with self.assertRaises((ValueError, UnicodeError)): password(bad)
        rule = section(DOC, 'static func password', 'static func exactKeys')
        self.has(rule, '(1...1024).contains(value.unicodeScalars.count)', 'value.utf8.count <= 4096', '[.control, .surrogate]')
        self.assertNotIn('precomposed', rule)
        self.assertNotIn('.format', rule)

    def test_07_body_exact_keys_preflight_and_no_retry_metadata(self):
        body = {'login_id': 'login_a', 'current_password': password(' e\u0301 '), 'confirmed': True}
        encoded = json.dumps(body, ensure_ascii=False).encode()
        self.assertLessEqual(len(encoded), 65536)
        self.assertEqual(json.loads(encoded)['current_password'], ' e\u0301 ')
        operation = section(ACCOUNT, 'func revokeLoginInventory(', '\n    }\n')
        self.ordered(operation, 'LoginInventoryValidation.revokeBody(', 'captureLoginCredentialScope()', 'loaded.rows[loginID] == isCurrent', 'invalidateLoginInventoryRequests()', 'await loginInventoryBytes')
        self.has(DOC, 'maximumBodyBytes = 65_536', '"current_password": currentPassword', '"confirmed": true')
        for bad in ['Idempotency-Key', 'PendingCreation', 'pendingLogin', 'Task.sleep']:
            self.assertNotIn(bad, ACCOUNT)

    def test_08_streamed_bound_exact_edge_and_invalid_utf8(self):
        self.assertEqual(len(bounded([b'a' * LIMIT])), LIMIT)
        with self.assertRaises(ValueError): bounded([b'a' * LIMIT, b'b'])
        for bad in [b'\xff', b'\xc0\xaf', b'\xed\xa0\x80']:
            with self.assertRaises(UnicodeError): bounded([bad])
        with self.assertRaises(ValueError): bounded([b'{}'], declared=3)
        self.assertEqual(ACCOUNT.count('transport.bytes(for: request)'), 1)
        self.assertNotIn('data(for:', ACCOUNT)
        self.ordered(ACCOUNT, 'for try await byte in bytes', 'data.count < LoginInventoryValidation.maximumBytes', 'data.append(byte)')
        self.has(DOC, 'maximumBytes = 256 * 1024', 'String(data: data, encoding: .utf8)')
        self.has(ACCOUNT, 'length == nil || length == data.count')

    def test_09_strict_mime_encoding_canonical_length(self):
        self.assertEqual(headers([('content-type', 'application/json; charset=utf-8'), ('content-length', str(LIMIT))]), LIMIT)
        for fields in [[('content-type', 'text/html')], [('content-type', 'application/json; charset=latin1')], [('content-type', 'application/json'), ('content-encoding', 'gzip')], [('content-type', 'application/json'), ('content-length', '02')], [('content-type', 'application/json'), ('content-length', str(LIMIT + 1))], [('content-type', 'application/json'), ('content-type', 'application/json')]]:
            with self.assertRaises(ValueError): headers(fields)
        self.has(DOC, 'fields.count <= 1', 'parts.first == "application/json"', 'encoding.lowercased() != "identity"', 'raw.utf8.first != 48')
        self.has(ACCOUNT, 'timeoutInterval: 15', 'forHTTPHeaderField: "Accept-Encoding"')

    def test_10_strict_json_no_duplicates_integer_exponents_or_extra_fields(self):
        self.has(DOC, 'private struct LoginInventoryJSONWire', 'keys.insert(Data(key.utf8)).inserted', 'depth <= 8', 'key == "limit" || key == "revoked_tracks"', 'token.allSatisfy({ (48...57).contains($0) })')
        for value in [50.0, True, '50']:
            with self.assertRaises(ValueError): login_page(dict(page(), limit=value))
        for key in ['token', 'auth_hash', 'user_id', 'session_id', 'IP', 'title']:
            with self.assertRaises(ValueError): login_page(page([dict(row(), **{key: 'private'})]))
        with self.assertRaises(ValueError): login_page(dict(page(), logins='array expected'))

    def test_11_credential_scope_has_no_workspace_or_sid_requirement(self):
        scope = section(ACCOUNT, 'private struct LoginCredentialScope', 'private struct LoginInventoryBaseline')
        self.has(scope, 'credentialGeneration: UUID', 'bearer: String')
        for forbidden in ['requireWorkspace', 'sessionID', 'selectedWorkspace', 'snapshot()', 'canUse', 'tenantID']:
            self.assertNotIn(forbidden, ACCOUNT)
        parent_gate = section(PARENT, 'var canLoadLogins:', 'private func loginInventoryContext')
        for forbidden in ['workspaceKnown', 'selectedSessionID', 'snapshot?', 'permissions']:
            self.assertNotIn(forbidden, parent_gate)
        self.has(ACCOUNT, 'URLQueryItem(name: "limit", value: "50")', '"/v1/auth/logins/revoke"')

    def test_12_current401_before_body_nonce_cancel_old_account_first(self):
        transport = section(ACCOUNT, 'private func loginInventoryBytes', 'func loadLoginInventory')
        after = transport[transport.index('transport.bytes(for: request)'):]
        self.ordered(after, 'checkLoginCredentialIdentity(scope)', 'response.statusCode == 401', 'resetCredentials()', 'if !revoking', 'LoginInventoryValidation.headers')
        failure = section(MODEL, 'private func failure', 'func load(context')
        self.ordered(failure, 'ctx.isCurrentAccount()', 'case .loginRequired', 'ctx.accountInvalidated()', 'ownsResult')
        state = self.ready(); ticket, selected = state.submit(); state.cancel()
        self.assertTrue(state.rejected(ticket, 401)); self.assertEqual(state.account, 1)
        state = self.ready(); ticket, selected = state.submit(); state.replace()
        self.assertFalse(state.rejected(ticket, 401)); self.assertEqual(state.account, 1)

    def test_13_self_success_wins_cancel_but_cannot_clear_new_login(self):
        state = self.ready(True); ticket, selected = state.submit(); state.cancel()
        self.assertTrue(state.completed(ticket, selected, receipt(current=True)))
        self.assertEqual(state.account, 1); self.assertIsNone(state.page)
        state = self.ready(True); ticket, selected = state.submit(); state.replace()
        self.assertFalse(state.completed(ticket, selected, receipt(current=True)))
        operation = section(ACCOUNT, 'func revokeLoginInventory(', '\n    }\n')
        self.ordered(operation, 'receipt.validate(loginID:', 'checkLoginCredentialIdentity(scope)', 'if receipt.requiresLogin', 'resetCredentials()', 'clearedLoginCredentialGeneration = scope.credentialGeneration', 'return LoginInventoryRevocationResult', 'checkLoginInventoryRequest')
        response = section(MODEL, 'let result = try await', '} catch { failure(error, ctx: ctx, expected: expected, ticket: ticket, revoking: true)')
        self.ordered(response, 'ctx.isCurrentAccount()', 'acceptsClearedLoginInventoryGeneration(cleared)', 'ctx.accountInvalidated()', 'ownsResult')

    def test_14_nonself_success_exact_scope_and_no_optimistic_teardown(self):
        self.assertEqual(revocation(receipt(count=MAX_SAFE), 'login_a', False)['revoked_tracks'], MAX_SAFE)
        for bad in [receipt('foreign'), receipt(current=True), dict(receipt(), revoked_tracks=True), dict(receipt(), revoked_tracks=1.0), receipt(count=MAX_SAFE + 1), dict(receipt(), scope='all_logins')]:
            with self.assertRaises(ValueError): revocation(bad, 'login_a', False)
        self.has(DOC, 'requiresLogin == isCurrent', 'revokedLoginID == loginID', 'maximumSafeInteger).contains(revokedTracks)')
        self.ordered(MODEL[MODEL.index('let result = try await'):], 'ownsResult(ctx', 'rows.removeAll { $0.loginID == selected.loginID }')
        state = self.ready(); ticket, selected = state.submit()
        self.assertTrue(state.completed(ticket, selected, receipt())); self.assertEqual(state.account, 0)

    def test_15_wrong_password_404_conflict_and_uncertainty_require_refresh(self):
        self.has(ACCOUNT, 'case 403: throw LoginInventoryFailure.wrongPassword', 'case 404: throw LoginInventoryFailure.notFound', 'case 409: throw LoginInventoryFailure.conflict')
        self.assertNotIn('scopedRequest(', ACCOUNT)
        self.assertNotIn('invalidateDirectory()', ACCOUNT)
        self.has(MODEL, 'loaded = nil; requiresRefresh = true; nextAfter = nil')
        for status in [403, 404, 409, 0, 500]:
            state = self.ready(); ticket, selected = state.submit()
            self.assertTrue(state.rejected(ticket, status)); self.assertEqual(state.account, 0)
            self.assertTrue(state.needs_refresh); self.assertEqual(state.password_text, '')
            with self.assertRaises(ValueError): state.submit()
        self.has(DOC, 'may have committed', 'no automatic retry')

    def test_16_explicit_page_replaces_no_autoload_poll_or_appearance(self):
        state = LoginInventoryReference(); old = state.begin_load()
        state.accept(old, page([row('a')]))
        new = state.begin_load(); state.accept(new, page([row('b')]), after='a')
        self.assertEqual([item['login_id'] for item in state.page['logins']], ['b'])
        self.has(MODEL, 'rows = value.page.logins', 'if next { guard !requiresRefresh, let cursor = nextAfter')
        for forbidden in ['.onAppear', '.onChange', '.task', 'Task.sleep', 'rows.append']:
            self.assertNotIn(forbidden, CARD + MODEL)
        poll = section(PARENT, 'private func startPolling', 'func cancelExport')
        self.assertNotIn('loadLogins', poll)
        self.has(CARD, 'Load / Refresh logins', 'Next page', 'Cancel & clear logins')

    def test_17_loaded_row_confirmation_and_unloaded_id_block_before_post(self):
        state = self.ready(); state.select('login_a'); self.assertFalse(state.confirmed)
        with self.assertRaises(ValueError): state.select('foreign')
        with self.assertRaises(ValueError): state.submit()
        self.has(MODEL, 'didSet { confirmed = false; clearSecureInput?() }', 'let selected = selectedRow', 'baseline.accountIdentity == ctx.accountIdentity')
        self.has(ACCOUNT, 'loaded.rows[loginID] == isCurrent', 'Date() < loaded.expiresAt')
        self.has(CARD, 'I confirm this exact login ID and current-login flag', 'Picker("Loaded login credential"')
        self.assertNotIn('TextField("Login ID', CARD)

    def test_18_secure_input_clear_before_submit_and_no_model_password(self):
        submit = section(CARD, '@objc func submit', '\n        }\n')
        self.ordered(submit, 'let literal = field.currentEditor()?.string ?? field.stringValue', 'clear()', 'guard enabled', 'onSubmit(literal)')
        self.has(CARD, 'NSSecureTextField()', 'field.action = #selector(Coordinator.submit(_:))', 'field.contentType = .password', 'currentEditor()?.string = ""', 'setAccessibilityLabel')
        self.assertNotRegex(MODEL, r'@Published[^\n]*(?:password|Password)')
        self.assertNotIn('currentPassword:', section(MODEL, 'private struct Loaded', 'private var loaded'))
        self.assertNotIn('stringValue', MODEL)
        self.assertNotIn('currentPassword', MODEL[MODEL.index('task = Task { // Retains'):])
        state = self.ready(); state.submit(); self.assertEqual(state.password_text, '')
        self.assertEqual(set(state.posts[0]), {'login_id', 'confirmed'})

    def test_19_start_stop_background_identity_clear_before_async_cleanup(self):
        for first, last in [('func start()', 'func stop(reason:'), ('func stop(reason:', 'func completeSession()')]:
            self.ordered(section(PARENT, first, last), 'clearLoginInventory()', 'Task {')
        self.has(PARENT, 'didSet { if oldValue != workspaceSelectionID { clearCaptureGate(); clearLoginInventory() } }', 'didSet { if oldValue != sessionSelectionID { clearCaptureGate(); clearLoginInventory() } }', 'func backgrounded() { clearCaptureGate(); cancelManagement() }')
        self.has(PARENT, 'func cancelManagement() { clearLoginInventory(); password = "";')
        context = section(PARENT, 'private func loginInventoryContext', 'func loadLogins(')
        self.ordered(context[context.index('accountInvalidated:'):], 'self.api === owner', 'self.clearPrivateSnapshot()', 'self.stopOwnSources()', 'self.signedIn = false', 'Task {')
        self.has(APP, 'applicationDidResignActive', 'model?.backgrounded()')

    def test_20_old_completion_never_releases_new_slot_or_leaks_storage(self):
        state = self.ready(); old, selected = state.submit(); state.cancel(); newer = state.begin_load()
        state.release(old); self.assertEqual(state.busy_owner, newer)
        self.assertFalse(state.completed(old, selected, receipt()))
        self.has(MODEL, 'serial == expected, busyOwner == ticket', 'if !observingRevocation { task?.cancel() }')
        for forbidden in ['UserDefaults.', 'NSPasteboard', 'print(', 'NSLog(', 'FileManager', '.write(to:', 'localStorage', 'sessionStorage', 'clipboard']:
            self.assertNotIn(forbidden, ACCOUNT + DOC + MODEL + CARD)
        self.assertNotIn('.onChange', APP)
        self.has(API, 'c.timeoutIntervalForRequest = 15; c.timeoutIntervalForResource = 20')


if __name__ == '__main__':
    unittest.main(verbosity=2)
