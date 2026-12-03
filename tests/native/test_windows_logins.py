"""Twenty Windows login source/finite-mock tests, NOT native execution.

Standard-library dictionaries and identity tickets only. No SDK/compiler/App,
listener, socket, browser, audio, model, install, container or real network.
Unchanged Windows regressions remain separate; this does not attest devices.
"""
from copy import deepcopy
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[2]
API = (ROOT / "apps/windows/Native/ApiClient.cs").read_text(encoding="utf-8")
MODEL = (ROOT / "apps/windows/Native/LoginInventory.cs").read_text(encoding="utf-8")
PANEL = (ROOT / "apps/windows/LoginInventoryPanel.cs").read_text(encoding="utf-8")
UI = (ROOT / "apps/windows/MainWindow.cs").read_text(encoding="utf-8")
MAX_BYTES, MAX_BODY, MAX_TIME, MAX_SAFE = 256 * 1024, 65536, 253402300799, 9007199254740991


def section(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start))]


def login_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value, flags=re.ASCII):
        raise ValueError("invalid_request")
    return value


def exact(value, fields):
    if type(value) is not dict or set(value) != set(fields.split()):
        raise ValueError("invalid_response")


def number(value, *, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or value > MAX_TIME or (positive and value == 0):
        raise ValueError("invalid_response")
    return value


def page(value, after=None):
    if after is not None:
        login_id(after)
    exact(value, "logins limit next_after scope device_identity")
    if type(value["limit"]) is not int or value["limit"] != 50 or value["scope"] != "account_credentials" or value["device_identity"] != "not_attested":
        raise ValueError("invalid_response")
    rows = value["logins"]
    if type(rows) is not list or len(rows) > 50:
        raise ValueError("invalid_response")
    previous, ids, currents = after, set(), 0
    for row in rows:
        exact(row, "login_id kind created_at expires_at is_current")
        current_id = login_id(row["login_id"])
        if current_id in ids or (previous is not None and current_id <= previous) or row["kind"] not in ("cookie", "bearer"):
            raise ValueError("invalid_response")
        ids.add(current_id)
        number(row["expires_at"], positive=True)
        if row["created_at"] is not None and number(row["created_at"]) > row["expires_at"]:
            raise ValueError("invalid_response")
        if type(row["is_current"]) is not bool:
            raise ValueError("invalid_response")
        currents += row["is_current"]
        if currents > 1:
            raise ValueError("invalid_response")
        previous = current_id
    if value["next_after"] is not None and (len(rows) != 50 or login_id(value["next_after"]) != rows[-1]["login_id"]):
        raise ValueError("invalid_response")
    return deepcopy(value)


def receipt(value, selected):
    exact(value, "ok revoked_login_id requires_login revoked_tracks scope")
    if value["ok"] is not True or value["revoked_login_id"] != selected["login_id"] or type(value["requires_login"]) is not bool or value["requires_login"] != selected["is_current"]:
        raise ValueError("invalid_response")
    if type(value["revoked_tracks"]) is not int or not 0 <= value["revoked_tracks"] <= MAX_SAFE or value["scope"] != "selected_credential_only":
        raise ValueError("invalid_response")
    return deepcopy(value)


def password(value):
    if type(value) is not str or not value.strip() or not 1 <= len(value) <= 1024 or any(unicodedata.category(c) in ("Cc", "Cs") for c in value):
        raise ValueError("invalid_request")
    if len(value.encode("utf-8")) > 4096:
        raise ValueError("invalid_request")
    return value


def payload(row, value, confirmed):
    if confirmed is not True:
        raise ValueError("invalid_request")
    body = json.dumps(dict(login_id=login_id(row["login_id"]), current_password=password(value), confirmed=True), ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_BODY:
        raise ValueError("invalid_request")
    return body


def wire_headers(mime="application/json; charset=utf-8", encoding=None, length=None):
    if mime.lower() not in ("application/json", "application/json; charset=utf-8") or encoding not in (None, "identity"):
        raise ValueError("invalid_response")
    if length is not None and (type(length) is not str or re.fullmatch(r"0|[1-9][0-9]*", length, flags=re.ASCII) is None or int(length) > MAX_BYTES):
        raise ValueError("invalid_response")
    return None if length is None else int(length)


def stream_json(chunks, declared=None):
    buffer = bytearray()
    for chunk in chunks:
        if len(buffer) + len(chunk) > MAX_BYTES:
            raise ValueError("too_large")
        buffer.extend(chunk)
    if declared is not None and len(buffer) != declared:
        raise ValueError("invalid_response")
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("invalid_response")
            result[key] = value
        return result
    return json.loads(buffer.decode("utf-8", errors="strict"), object_pairs_hook=unique_pairs)


def document(count=1, current=False, cursor=False):
    rows = [dict(login_id=f"login_{i:03d}", kind="bearer", created_at=None, expires_at=3000000000, is_current=current and i == 0) for i in range(count)]
    return dict(logins=rows, limit=50, next_after=rows[-1]["login_id"] if cursor and rows else None, scope="account_credentials", device_identity="not_attested")


def revoked(row):
    return dict(ok=True, revoked_login_id=row["login_id"], requires_login=row["is_current"], revoked_tracks=2, scope="selected_credential_only")


@dataclass(frozen=True)
class Ticket:
    generation: int
    bearer: object
    nonce: int


class AccountMock:
    """Finite independent oracle; not the C# implementation or an HTTP server."""
    def __init__(self):
        self.generation, self.bearer, self.nonce = 1, object(), 0
        self.loaded, self.consumed, self.proof = None, True, None
        self.private, self.posts, self.password_input, self.busy = ["caption", "content", "export", "management"], 0, "", None

    def begin(self):
        self.nonce += 1
        ticket = Ticket(self.generation, self.bearer, self.nonce)
        self.busy = ticket
        return ticket

    def same_account(self, ticket):
        return self.generation == ticket.generation and self.bearer is ticket.bearer

    def install(self, ticket, value):
        if not self.same_account(ticket) or ticket.nonce != self.nonce:
            return False
        self.loaded, self.consumed = page(value), False
        return True

    def submit(self, row_id, secret, confirmed=True):
        self.password_input = secret
        value, self.password_input = self.password_input, ""
        if self.consumed or self.loaded is None:
            raise ValueError("reload_required")
        row = next((r for r in self.loaded["logins"] if r["login_id"] == row_id), None)
        if row is None:
            raise ValueError("invalid_request")
        body = payload(row, value, confirmed)
        self.consumed = True
        ticket = self.begin()
        self.posts += 1
        return ticket, row, body

    def cancel(self):
        self.nonce += 1
        self.loaded, self.consumed, self.password_input, self.busy = None, True, "", None

    def clear_account(self):
        self.generation += 1
        self.bearer, self.private = None, []
        self.cancel()
        self.proof = None

    def response(self, ticket, row, value, canceled=False):
        if not self.same_account(ticket):
            return None
        result = receipt(value, row)
        if result["requires_login"]:
            self.clear_account()
            self.proof = (result, ticket.generation, self.generation)
            return result
        if canceled or ticket.nonce != self.nonce:
            return None
        self.cancel()
        return result

    def rejected(self, ticket, status):
        if not self.same_account(ticket):
            return "stale"
        if status == 401:
            self.clear_account()
            return "login_required"
        return {403: "wrong_password", 404: "not_found", 409: "conflict"}.get(status, "reload_required")

    def clearance(self, result, generation):
        proof = self.proof
        if proof is None or proof[0] is not result or proof[1] != generation or proof[2] != self.generation or self.bearer is not None:
            return False
        self.proof = None
        return True


class WindowsLoginSourceTests(unittest.TestCase):
    def ordered(self, text, *parts):
        offset = 0
        for part in parts:
            found = text.find(part, offset)
            self.assertGreaterEqual(found, 0, part)
            offset = found + len(part)

    def test_01_strict_secret_free_page_and_keyset_model(self):
        for text in ('PageLimit = 50, MaxBytes = 256 * 1024, MaxBodyBytes = 65536', 'double? CreatedAt', '"account_credentials"', '"not_attested"', 'kind is not ("cookie" or "bearer")', 'rows.GetArrayLength() > PageLimit', 'string.CompareOrdinal(id, previous) <= 0', '!ids.Add(id)', '++current > 1', 'next != result[^1].LoginId', 'names.SetEquals(fields)'):
            self.assertIn(text, MODEL)
        records = section(MODEL, 'public sealed record LoginCredential', '// Account credential metadata only')
        for forbidden in ('JsonElement', 'Bearer', 'Hash', 'Password', 'UserId', 'Tenant', 'SessionId'):
            self.assertNotIn(forbidden, records)
        self.assertIn('TryGetDouble(out var number)', MODEL)
        self.assertIn('TryGetInt64(out var number)', MODEL)
        self.assertIn('JsonValueKind.True or JsonValueKind.False', MODEL)
        self.assertIn('createdValue.ValueKind == JsonValueKind.Null', MODEL)
        self.assertIn('created.Value > expires', MODEL)
        self.assertIn('DateTimeOffset.UnixEpoch', MODEL)
        self.assertNotIn('DateTimeOffset', API)

    def test_02_account_only_ownership_no_resource_gates(self):
        account = section(API, '// Login inventory owns account-only', '// Management owns its nonce')
        self.assertIn('record LoginAccount(Guid Generation, string Bearer)', account)
        for forbidden in ('RequireWorkspace', 'SessionId', 'Scope.Tenant', 'SelectedAccess', 'FreshSnapshot', 'SendCoreAsync', 'CreateRequest(', 'ManagementScope'):
            self.assertNotIn(forbidden, account)
        self.assertIn('ReferenceEquals(loginPage, loaded)', account)
        self.assertIn('ReferenceEquals(row, selected)', account)
        self.assertIn('LoginInventory.IsFresh(loginLoadedAt)', account)
        self.assertIn('loginPageConsumed = true', account)
        for forbidden in ('SessionId', 'selectedSessionId', 'selectedTenantId', 'DirectoryReady', 'DirectorySerial'):
            self.assertNotIn(forbidden, section(PANEL, 'private sealed record LoginTicket', 'private void AddLoginInventory'))

    def test_03_401_before_body_cancel_and_fixed_403_not_resource_denial(self):
        response = section(API, 'private void CheckLoginResponse', 'private async Task<JsonElement> BoundedLoginSendAsync')
        self.ordered(response, 'CheckLoginAccountLocked(account)', 'HttpStatusCode.Unauthorized', 'ClearCredentialsLocked()', 'throw new ApiHttpException(401', 'HttpStatusCode.Forbidden', 'LoginInventoryStatus.WrongPassword')
        for forbidden in ('CheckLoginOperation', 'ThrowIfCancellationRequested', 'DenyManagement', 'InvalidateDirectory', 'ReadAs'):
            self.assertNotIn(forbidden, response)
        self.assertNotIn('InvalidateCaptionScope', PANEL)
        self.assertIn('this login remains signed in', PANEL)

    def test_04_dedicated_bounded_transport_headers_and_no_retry(self):
        send = section(API, 'private async Task<JsonElement> BoundedLoginSendAsync', 'public async Task<LoginPage> ListLoginsAsync')
        for text in ('/v1/auth/logins?limit=50', 'Uri.EscapeDataString(after)', '/v1/auth/logins/revoke', 'TimeSpan.FromSeconds(15)', 'HttpCompletionOption.ResponseHeadersRead', 'CheckLoginResponse(account, response)', 'LoginInventory.ValidateHeaders', 'memory.Length + count > LoginInventory.MaxBytes', 'length.Value != memory.Length', 'LoginInventory.ValidatePayload', 'MaxDepth = 16', 'Array.Clear(buffer)', 'Array.Clear(owned.Array)'):
            self.assertIn(text, send)
        self.assertEqual(send.count('http.SendAsync'), 1)
        for forbidden in ('ReadAsByteArrayAsync', 'ReadAsStringAsync', 'Idempotency-Key', 'CreateLinkedTokenSource', 'SendCoreAsync', 'CreateRequest(', 'Console.', 'GetRawText'):
            self.assertNotIn(forbidden, send)
        for text in ('"application/json"', '"utf-8"', '"identity"', 'Content-Length', 'text.Length > 1', 'DecoderFallbackException'):
            self.assertIn(text, MODEL)

    def test_05_selected_password_preflight_no_password_in_ticket(self):
        body = section(MODEL, 'internal static byte[] RevokeBody', 'internal static long? ValidateHeaders')
        for text in ('if (!confirmed', 'ValidatePassword(password)', 'login_id = selected.LoginId, current_password = password, confirmed = true', 'bytes.Length > MaxBodyBytes', 'Rune.TryGetRuneAt', 'scalars > 1024', 'UnicodeCategory.Control', 'UnicodeCategory.Surrogate', 'StrictUtf8.GetByteCount(value) > 4096'):
            self.assertIn(text, body)
        self.assertNotIn('.Trim(', body)
        submit = section(API, 'public Task<LoginRevocation> RevokeLoginAsync', 'private async Task<LoginRevocation> RevokeLoginCoreAsync')
        self.ordered(submit, 'LoginInventory.RevokeBody', 'CheckLoadedLoginsLocked', 'ThrowIfCancellationRequested', 'loginPageConsumed = true', 'RevokeLoginCoreAsync')
        self.assertNotIn('async Task', submit)
        records = section(API, 'private sealed record LoginAccount', 'private LoginPage? loginPage')
        self.assertNotIn('Password', records)

    def test_06_validated_self_before_nonce_cancel_private_clearance(self):
        core = section(API, 'private async Task<LoginRevocation> RevokeLoginCoreAsync', 'internal Guid? TakeLoginClearance')
        self.ordered(core, 'LoginInventory.ParseRevocation(wire, selected)', 'CheckLoginAccountLocked(operation.Account)', 'if (result.RequiresLogin)', 'ClearCredentialsLocked()', 'new LoginClearance(result', 'return result', 'CheckLoginOperationLocked(operation)', 'cancellationToken.ThrowIfCancellationRequested')
        proof = section(API, 'internal Guid? TakeLoginClearance', '// Management owns its nonce')
        for text in ('ReferenceEquals(proof.Result, result)', 'proof.RequestGeneration != requestGeneration', 'proof.ClearedGeneration != generation', 'bearer != null', 'loginClearance = null'):
            self.assertIn(text, proof)
        accept = section(PANEL, 'var result = await request;', 'catch (ApiHttpException error)')
        self.ordered(accept, 'MatchesLoginIdentity(work.Ticket)', 'TakeLoginClearance(result, work.Ticket.Generation)', 'ClearLoginAccountUi', 'CurrentLoginWork(work)')
        self.assertNotIn('selectedSessionId', accept)
        identity = section(PANEL, 'private bool MatchesLoginIdentity', 'private bool CurrentLoginWork')
        self.assertIn('ReferenceEquals(api, ticket.Client)', identity)
        self.assertIn('uiIdentity == ticket.Identity', identity)

    def test_07_explicit_plain_ui_selection_confirmation_no_autoload(self):
        for text in ('ListBox loginRows', 'PasswordBox loginPassword', 'Load / Refresh login credentials', 'Next login credentials', 'Cancel login request and clear', 'Revoke selected login credential', 'AutomationProperties.SetName', 'ReferenceEquals(item, row)', 'loginConfirmed.IsChecked = false', 'selectedLogin.LoginId', 'current credential (sign out here)', 'physical devices', 'not attested'):
            self.assertIn(text, PANEL)
        self.assertEqual(PANEL.count('await work.Ticket.Client.ListLoginsAsync('), 1)
        for marker in ('public MainWindow()', 'private void MeterTick()', 'private async Task Login()', 'private async Task RefreshSnapshot(bool automatic)'):
            start = UI.index(marker)
            self.assertNotIn('ListLoginsAsync', UI[start:start+1000])
        for forbidden in ('new TextBox', 'File.Write', 'Clipboard.', 'localStorage', 'sessionStorage', 'Console.', 'Debug.', 'GetRawText()', 'WebView', 'WebBrowser'):
            self.assertNotIn(forbidden, PANEL)

    def test_08_password_immediate_clear_busy_lifecycle_and_sync_cleanup(self):
        submit = section(PANEL, 'private Task RevokeSelectedLogin()', 'private async Task CompleteLoginRevoke')
        self.ordered(submit, 'loginPassword.Password', 'loginPassword.Clear()', 'loginConfirmed.IsChecked = false', 'loginReloadRequired = true', 'BeginLoginWork()', 'RevokeLoginAsync', 'CompleteLoginRevoke', 'enteredPassword = string.Empty')
        self.assertNotIn('await ', submit.replace('an await.', ''))
        for text in ('!TracksBusy()', 'contentBusyOwner == null', 'managementBusyOwner == null', 'exportCancellation == null', 'busyTicket = owner; busy = true', 'loginBusyOwner == work.Owner', 'pending?.Cancel(); api?.CancelLogins()'):
            self.assertIn(text, PANEL)
        self.assertIn('Deactivated += (_, _) => { CancelLogins(); password.Clear(); };', UI)
        for first, last in (('private void ClearCaptionState()', 'private void DropLiveCaptions'), ('private async Task Start(', 'private Task Stop('), ('private Task Stop(', 'private static async Task ClearStop'), ('private Task StopAll()', '\n}')):
            self.assertIn('CancelLogins()', section(UI, first, last))
        cleanup = section(PANEL, 'private Task ClearLoginAccountUi', 'private async Task LoadLoginPage')
        self.ordered(cleanup, 'ClearCaptionState()', 'ClearDirectoryUi(true)', 'password.Clear()', 'RequestStopForFailure', 'return StopAll()')
        self.assertNotIn('await ', cleanup)
        observe = section(UI, 'private async Task RefreshSnapshot', 'private static TextBox ContentTextBox')
        self.assertNotIn('CancelLogins()', observe)


class WindowsLoginFiniteMockTests(unittest.TestCase):
    def ready(self, current=False, count=1):
        state = AccountMock()
        state.install(state.begin(), document(count, current))
        return state

    def test_09_valid_null_created_numeric_time_and_secret_free_shape(self):
        value = document(current=True)
        self.assertIsNone(page(value)['logins'][0]['created_at'])
        for created in (0, 1, 1.5, 3000000000):
            value['logins'][0]['created_at'] = created
            self.assertEqual(page(value)['logins'][0]['created_at'], created)
        for bad in (True, '1', float('inf'), float('nan'), -1, MAX_TIME+1):
            value['logins'][0]['created_at'] = bad
            with self.subTest(created=bad), self.assertRaises(ValueError): page(value)
        value = document(); value['logins'][0]['password'] = 'should not be accepted'
        with self.assertRaises(ValueError): page(value)
        value = document(); del value['logins'][0]['created_at']
        with self.assertRaises(ValueError): page(value)

    def test_10_safe_ascii_ids_full_match_bounds_and_keyset_order(self):
        for good in ('a', 'A_0-', 'x'*128):
            self.assertEqual(login_id(good), good)
        for bad in ('', 'a/b', 'a?x', 'a#x', 'a\\b', 'é', 'x'*129, 'ok\n'):
            with self.subTest(bad=bad), self.assertRaises(ValueError): login_id(bad)
        value = document(2)
        self.assertEqual(len(page(value)['logins']), 2)
        value['logins'].reverse()
        with self.assertRaises(ValueError): page(value)
        value = document(2); value['logins'][1]['login_id'] = value['logins'][0]['login_id']
        with self.assertRaises(ValueError): page(value)
        with self.assertRaises(ValueError): page(document(), 'login_000')

    def test_11_list50_cursor_limits_current_boolean_and_kind(self):
        value = document(50, cursor=True)
        self.assertEqual(page(value)['next_after'], 'login_049')
        for changed in (dict(limit=True), dict(limit=50.0), dict(limit=49), dict(next_after='login_000'), dict(device_identity='attested'), dict(scope='workspace')):
            with self.subTest(changed=changed), self.assertRaises(ValueError): page(dict(value, **changed))
        with self.assertRaises(ValueError): page(document(51))
        with self.assertRaises(ValueError): page(document(1, cursor=True))
        for field, bad in (('is_current', 1), ('is_current', 'false'), ('kind', 'physical'), ('expires_at', 0), ('expires_at', True)):
            wrong = document(); wrong['logins'][0][field] = bad
            with self.subTest(field=field, bad=bad), self.assertRaises(ValueError): page(wrong)
        wrong = document(2); wrong['logins'][0]['is_current'] = wrong['logins'][1]['is_current'] = True
        with self.assertRaises(ValueError): page(wrong)

    def test_12_receipt_requires_exact_target_actual_bool_safe_integer(self):
        row = document(current=True)['logins'][0]
        self.assertTrue(receipt(revoked(row), row)['requires_login'])
        for changed in (dict(ok=1), dict(ok=False), dict(revoked_login_id='other'), dict(requires_login=1), dict(requires_login=False), dict(revoked_tracks=True), dict(revoked_tracks=2.0), dict(revoked_tracks=-1), dict(revoked_tracks=MAX_SAFE+1), dict(scope='all_logins')):
            with self.subTest(changed=changed), self.assertRaises(ValueError): receipt(dict(revoked(row), **changed), row)
        value = revoked(row); value['token'] = 'not permitted'
        with self.assertRaises(ValueError): receipt(value, row)

    def test_13_literal_password_scalars_body_preflight_no_normalization(self):
        row = document()['logins'][0]
        for good in (' literal ', 'Ａｂc', '𠮷'*1024, 'a‍', 'a '):
            body = payload(row, good, True)
            self.assertEqual(json.loads(body)['current_password'], good)
            self.assertLessEqual(len(body), MAX_BODY)
        for bad in ('', ' ', 'a\n', 'a\x00', 'a\ud800', 'a'*1025):
            with self.subTest(bad=repr(bad)), self.assertRaises(ValueError): payload(row, bad, True)
        for confirmation in (False, 1, None, 'true'):
            with self.assertRaises(ValueError): payload(row, 'literal', confirmation)

    def test_14_headers_and_stream_limit_utf8_length_duplicate_members(self):
        self.assertEqual(wire_headers(length=str(MAX_BYTES)), MAX_BYTES)
        for kwargs in (dict(mime='text/html'), dict(mime='application/json; charset=latin1'), dict(encoding='gzip'), dict(length='01'), dict(length='+2'), dict(length='2 '), dict(length=str(MAX_BYTES+1))):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError): wire_headers(**kwargs)
        raw = json.dumps(document()).encode('utf-8')
        self.assertEqual(stream_json([raw[:5], raw[5:]], len(raw)), document())
        for chunks, declared in (([raw], len(raw)+1), ([b'x'*(MAX_BYTES+1)], None), ([b'"\xff"'], None), ([b'{"ok":true,"ok":false}'], None)):
            with self.assertRaises((ValueError, UnicodeError)): stream_json(chunks, declared)

    def test_15_explicit_page_replace_and_reload_required_after_any_submit(self):
        state = self.ready(count=50)
        self.assertEqual(state.posts, 0)
        state.install(state.begin(), document(2))
        self.assertEqual(len(state.loaded['logins']), 2)
        state.submit('login_000', 'literal')
        self.assertEqual(state.password_input, '')
        with self.assertRaises(ValueError): state.submit('login_001', 'literal')
        self.assertEqual(state.posts, 1)
        state.install(state.begin(), document())
        state.submit('login_000', 'new literal')
        self.assertEqual(state.posts, 2)

    def test_16_unloaded_target_unconfirmed_invalid_secret_make_no_post(self):
        state = self.ready()
        for target, secret, confirmed in (('foreign', 'literal', True), ('login_000', 'literal', False), ('login_000', '\n', True)):
            with self.subTest(target=target, confirmed=confirmed), self.assertRaises(ValueError): state.submit(target, secret, confirmed)
            self.assertEqual(state.posts, 0)
            self.assertEqual(state.password_input, '')

    def test_17_wrong_password_notfound_conflict_preserve_account_and_block(self):
        for status in (403, 404, 409, 500):
            state = self.ready(); ticket, row, _ = state.submit('login_000', 'literal')
            before = state.bearer
            self.assertIn(state.rejected(ticket, status), ('wrong_password', 'not_found', 'conflict', 'reload_required'))
            self.assertIs(state.bearer, before)
            self.assertTrue(state.private)
            with self.assertRaises(ValueError): state.submit('login_000', 'not retained')
            self.assertEqual(state.posts, 1)

    def test_18_self_success_after_cancel_clears_same_account_before_nonce(self):
        state = self.ready(current=True); ticket, row, _ = state.submit('login_000', 'literal')
        state.cancel(); state.install(state.begin(), document())
        result = state.response(ticket, row, revoked(row), canceled=True)
        self.assertIsNotNone(result)
        self.assertIsNone(state.bearer)
        self.assertEqual(state.private, [])
        self.assertTrue(state.clearance(result, ticket.generation))
        self.assertFalse(state.clearance(result, ticket.generation))

    def test_19_old_identity_and_forged_public_receipt_cannot_clear_new(self):
        state = self.ready(current=True); ticket, row, _ = state.submit('login_000', 'literal')
        state.generation += 1; state.bearer = object(); current = state.bearer
        self.assertIsNone(state.response(ticket, row, revoked(row), canceled=True))
        self.assertEqual(state.rejected(ticket, 401), 'stale')
        self.assertIs(state.bearer, current)
        same = self.ready(current=True); ticket, row, _ = same.submit('login_000', 'literal')
        result = same.response(ticket, row, revoked(row))
        self.assertFalse(same.clearance(deepcopy(result), ticket.generation))
        self.assertTrue(same.clearance(result, ticket.generation))
        wrong = self.ready(); ticket, row, _ = wrong.submit('login_000', 'literal')
        with self.assertRaises(ValueError): wrong.response(ticket, row, dict(revoked(row), requires_login=True))
        self.assertIsNotNone(wrong.bearer)

    def test_20_current401_wins_cancel_nonself_stale_ignored_lifecycle_clears(self):
        state = self.ready(); ticket, row, _ = state.submit('login_000', 'literal')
        state.cancel()
        self.assertEqual(state.rejected(ticket, 401), 'login_required')
        self.assertIsNone(state.bearer)
        other = self.ready(); ticket, row, _ = other.submit('login_000', 'literal')
        current = other.bearer; other.cancel(); newest = other.begin(); other.install(newest, document(2))
        self.assertIsNone(other.response(ticket, row, revoked(row), canceled=True))
        self.assertIs(other.bearer, current)
        self.assertEqual(len(other.loaded['logins']), 2)
        self.assertEqual(other.busy, newest)
        other.password_input = 'temporary'; other.cancel()
        self.assertIsNone(other.loaded)
        self.assertIsNone(other.busy)
        self.assertEqual(other.password_input, '')


if __name__ == '__main__':
    unittest.main(verbosity=2)
