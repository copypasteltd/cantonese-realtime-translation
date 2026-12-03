"""Twenty Android login-inventory source/finite-mock checks; no Kotlin execution.

The Python oracle is not Android, native compilation, SDK, UI, transport or device
runtime evidence. BytesIO only: no sockets, listeners, model, audio or real network.
"""
from copy import deepcopy
from io import BytesIO
import json
import math
from pathlib import Path
import re
import unicodedata
import unittest

from test_auth_revocation_cleanup import block

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"
API = (BASE / "NativeApi.kt").read_text(encoding="utf-8")
MODEL = (BASE / "LoginInventory.kt").read_text(encoding="utf-8")
PANEL = (BASE / "LoginInventoryPanel.kt").read_text(encoding="utf-8")
UI = (BASE / "MainActivity.kt").read_text(encoding="utf-8")
LIMIT = 256 * 1024
MAX_SAFE = 9007199254740991


def identifier(value):
    if type(value) is not str or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value, re.ASCII) is None:
        raise ValueError("id")
    return value


def timestamp(value, positive=True):
    if type(value) not in (float, int) or not math.isfinite(value) or value > 253402300799 or positive and value <= 0:
        raise ValueError("time")
    return value


def row(login="login_a", current=False):
    return dict(login_id=login, kind="bearer", created_at=None, expires_at=2000000000, is_current=current)


def page(rows=None, next_after=None):
    return dict(logins=[row()] if rows is None else rows, limit=50, next_after=next_after,
                scope="account_credentials", device_identity="not_attested")


def validate_page(value, after=None):
    if after is not None:
        identifier(after)
    if type(value) is not dict or set(value) != {"logins", "limit", "next_after", "scope", "device_identity"}:
        raise ValueError("shape")
    if type(value["limit"]) is not int or value["limit"] != 50 or value["scope"] != "account_credentials" or value["device_identity"] != "not_attested":
        raise ValueError("scope")
    rows = value["logins"]
    if type(rows) is not list or len(rows) > 50:
        raise ValueError("rows")
    previous = after
    current = 0
    for item in rows:
        if type(item) is not dict or set(item) != {"login_id", "kind", "created_at", "expires_at", "is_current"}:
            raise ValueError("row")
        login = identifier(item["login_id"])
        if previous is not None and login <= previous:
            raise ValueError("keyset")
        previous = login
        if item["kind"] not in {"cookie", "bearer"} or type(item["is_current"]) is not bool:
            raise ValueError("kind/current")
        expires = timestamp(item["expires_at"])
        if item["created_at"] is not None and timestamp(item["created_at"], False) > expires:
            raise ValueError("order")
        current += item["is_current"]
        if current > 1:
            raise ValueError("current count")
    cursor = value["next_after"]
    if cursor is not None and (identifier(cursor) != (rows[-1]["login_id"] if rows else None) or len(rows) != 50):
        raise ValueError("next")
    return deepcopy(value)


def receipt(target=None, requires=False):
    return dict(ok=True, revoked_login_id=(target or row())["login_id"], requires_login=requires,
                revoked_tracks=0, scope="selected_credential_only")


def validate_receipt(value, target):
    if type(value) is not dict or set(value) != {"ok", "revoked_login_id", "requires_login", "revoked_tracks", "scope"}:
        raise ValueError("receipt shape")
    if value["ok"] is not True or identifier(value["revoked_login_id"]) != target["login_id"] or value["scope"] != "selected_credential_only":
        raise ValueError("receipt target")
    if type(value["requires_login"]) is not bool or value["requires_login"] != target["is_current"]:
        raise ValueError("self mismatch")
    if type(value["revoked_tracks"]) is not int or not 0 <= value["revoked_tracks"] <= MAX_SAFE:
        raise ValueError("tracks")
    return deepcopy(value)


def password(value):
    if type(value) is not str or not 1 <= len(value) <= 1024 or not value.strip() or any(unicodedata.category(c) in {"Cc", "Cs"} for c in value):
        raise ValueError("password")
    if len(value.encode("utf-8")) > 4096:
        raise ValueError("password bytes")
    return value


def payload(loaded, target, secret, confirmed):
    if confirmed is not True or not any(item is target for item in loaded["logins"]):
        raise ValueError("selection")
    encoded = json.dumps(dict(login_id=identifier(target["login_id"]), current_password=password(secret), confirmed=True), ensure_ascii=False).encode("utf-8")
    if len(encoded) > 65536:
        raise ValueError("request bytes")
    return encoded


def stream_json(raw, mime="application/json; charset=utf-8", encoding="identity", length=None, reported=-1):
    parts = [part.strip().lower() for part in mime.split(";")]
    if parts[0] != "application/json" or len(parts) > 2 or len(parts) == 2 and parts[1] not in {"charset=utf-8", 'charset="utf-8"'}:
        raise ValueError("mime")
    if encoding not in (None, "identity") or reported < -1 or reported > LIMIT:
        raise ValueError("encoding/reported")
    if length is not None and (re.fullmatch(r"0|[1-9][0-9]{0,15}", length) is None or int(length) > LIMIT):
        raise ValueError("length")
    source = BytesIO(raw)
    result = bytearray()
    while chunk := source.read(8192):
        if len(chunk) > LIMIT - len(result):
            raise ValueError("stream size")
        result.extend(chunk)
    if length is not None and int(length) != len(result) or reported != -1 and reported != len(result):
        raise ValueError("length mismatch")
    parsed = json.loads(result.decode("utf-8", errors="strict"))
    if type(parsed) is not dict:
        raise ValueError("json object")
    return parsed


def ordered(test, source, *parts):
    offset = 0
    for part in parts:
        position = source.find(part, offset)
        test.assertGreaterEqual(position, 0, part)
        offset = position + len(part)


class CredentialOracle:
    """Finite account fencing oracle; deliberately no HTTP, Android or Kotlin."""
    def __init__(self):
        self.api = object()
        self.generation = 4
        self.token = object()
        self.sid = None
        self.serial = 0
        self.loaded = None
        self.blocked = False
        self.private = True

    def begin(self):
        self.serial += 1
        return dict(api=self.api, generation=self.generation, token=self.token, serial=self.serial, cancelled=False)

    def current(self, ticket):
        return ticket["api"] is self.api and ticket["generation"] == self.generation and ticket["token"] is self.token

    def cancel(self, ticket):
        ticket["cancelled"] = True
        self.serial += 1

    def relogin(self):
        self.api = object()
        self.generation += 1
        self.token = object()

    def receive(self, ticket, target, value=None, status=200):
        if not self.current(ticket):
            return "old_account"
        if status == 401:
            self.generation += 1; self.token = None; self.private = False
            return "clear"
        if status != 200:
            self.blocked = True
            return {403: "wrong_password", 404: "not_found", 409: "conflict"}.get(status, "failed")
        result = validate_receipt(value, target)
        if result["requires_login"]:
            self.generation += 1; self.token = None; self.private = False
            return "clear"
        if ticket["cancelled"] or ticket["serial"] != self.serial:
            return "cancelled"
        self.loaded = None; self.blocked = True
        return "other_revoked"


class AndroidLoginsSourceMockTests(unittest.TestCase):
    def test_01_exact_page_contract_credential_not_device(self):
        self.assertEqual(validate_page(page())["scope"], "account_credentials")
        for change in ({"scope": "devices"}, {"device_identity": "attested"}, {"token": "secret"}):
            with self.subTest(change=change), self.assertRaises(ValueError): validate_page(page() | change)
        self.assertIn('exact(value, pageKeys)', block(MODEL, "fun page("))
        self.assertIn('"not_attested"', MODEL)
        self.assertIn("login credentials ≠ physical devices", PANEL)

    def test_02_opaque_ascii_ids_not_prefix_or_partial_match(self):
        for good in ("x", "Z_9-", "x" * 128): self.assertEqual(identifier(good), good)
        for bad in ("", "a" * 129, "a\n", "a b", "粤", "a?token=bad", "a/b"):
            with self.subTest(bad=bad), self.assertRaises(ValueError): identifier(bad)
        self.assertIn('Regex("[A-Za-z0-9_-]{1,128}").matches(value)', block(MODEL, "fun id("))

    def test_03_actual_numbers_booleans_and_strict_fields(self):
        for change in ({"is_current": 1}, {"is_current": "true"}, {"expires_at": True}, {"expires_at": "2000"}, {"kind": "device"}, {"extra": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError): validate_page(page([row() | change]))
        for bad in ("50", True, 50.0):
            with self.assertRaises(ValueError): validate_page(page() | {"limit": bad})
        self.assertIn("value is Boolean", block(MODEL, "private fun flag("))
        self.assertIn("value is Int || value is Long", block(MODEL, "private fun integer("))
        self.assertIn("exact(row, rowKeys)", block(MODEL, "fun page("))

    def test_04_nullable_legacy_created_finite_positive_expiry(self):
        self.assertIsNone(validate_page(page())["logins"][0]["created_at"])
        self.assertEqual(validate_page(page([row() | {"created_at": 0}]))["logins"][0]["created_at"], 0)
        for change in ({"expires_at": 0}, {"expires_at": -1}, {"expires_at": math.inf}, {"expires_at": math.nan}, {"expires_at": 253402300800}, {"created_at": 2000000001}):
            with self.subTest(change=change), self.assertRaises(ValueError): validate_page(page([row() | change]))
        self.assertIn("created == null || created <= expires", MODEL)
        self.assertIn("unknown · legacy credential", PANEL)

    def test_05_fifty_keyset_unique_order_and_current_count(self):
        many = [row(f"id_{i:03}") for i in range(50)]
        self.assertEqual(len(validate_page(page(many, "id_049"))["logins"]), 50)
        for rows, after in ((many + [row("id_050")], None), ([row(), row()], None), ([row("z"), row("a")], None), ([row("a")], "a"), ([row("a", True), row("b", True)], None)):
            with self.assertRaises(ValueError): validate_page(page(rows), after)
        self.assertIn("rows.length() <= PAGE_SIZE", MODEL); self.assertIn("currentCount <= 1", MODEL)
        self.assertIn("loginId > previous!!", MODEL)

    def test_06_next_cursor_equals_last_complete_page(self):
        many = [row(f"id_{i:03}") for i in range(50)]
        validate_page(page(many, "id_049"), "id-previous")
        for sample in (page([], "a"), page([row()], "login_a"), page(many, "wrong")):
            with self.assertRaises(ValueError): validate_page(sample)
        self.assertIn("result.size == PAGE_SIZE && next == result.last().loginId", MODEL)
        self.assertIn("Next page · replaces this page", PANEL)
        self.assertNotIn("addAll", PANEL)

    def test_07_receipt_exact_target_self_bool_and_safe_tracks(self):
        target = row(current=True); self.assertTrue(validate_receipt(receipt(target, True), target)["requires_login"])
        for change in ({"requires_login": False}, {"requires_login": 1}, {"revoked_login_id": "foreign"}, {"revoked_tracks": True}, {"revoked_tracks": -1}, {"revoked_tracks": MAX_SAFE + 1}, {"token": "echo"}):
            with self.subTest(change=change), self.assertRaises(ValueError): validate_receipt(receipt(target, True) | change, target)
        self.assertIn("requiresLogin == target.isCurrent", block(MODEL, "fun revocation("))
        self.assertIn("exact(value, receiptKeys)", MODEL)

    def test_08_literal_unicode_password_boundaries_no_normalization(self):
        for value in (" pass ", "e\u0301", "😀" * 1024, "x\u200dy"):
            self.assertEqual(password(value), value)
        for bad in ("", " \u3000", "x" * 1025, "a\x00", "a\n", "a\ud800"):
            with self.assertRaises(ValueError): password(bad)
        source = block(MODEL, "fun password(")
        for token in ("codePointCount", "Character.CONTROL", "Character.SURROGATE", "bytes.size <= 4096", "bytes.fill(0)"):
            self.assertIn(token, source)
        self.assertNotIn("Normalizer", source); self.assertNotIn(".trim(", source)

    def test_09_only_loaded_selected_object_confirmed_body_preflight(self):
        loaded = page(); target = loaded["logins"][0]
        parsed = json.loads(payload(loaded, target, " literal password ", True))
        self.assertEqual(parsed, dict(login_id=target["login_id"], current_password=" literal password ", confirmed=True))
        for selected, confirmed in ((deepcopy(target), True), (target, False), (target, 1)):
            with self.assertRaises(ValueError): payload(loaded, selected, "password", confirmed)
        ordered(self, block(API, "fun revokeLogin("), "LoginInventory.validateRevokeBody", "loginRevokeBlocked = true", "loginSend(context, payload)")
        self.assertIn("bytes.size > MAX_REQUEST_BYTES", MODEL)
        self.assertIn("loaded.page.rows.any { it === target }", MODEL)

    def test_10_stream_256k_unknown_length_and_exact_boundary(self):
        self.assertEqual(stream_json(b'{}'), {})
        exact = b'{"x":"' + b'x' * (LIMIT - 8) + b'"}'
        self.assertEqual(len(exact), LIMIT)
        self.assertEqual(len(stream_json(exact, length=str(LIMIT), reported=LIMIT)["x"]), LIMIT - 8)
        with self.assertRaises(ValueError): stream_json(exact + b" ")
        reader = block(MODEL, "fun readJSON(")
        for token in ("body.byteStream()", "MAX_BYTES - count", "ByteArray(8192)", "buffer.fill(0)", "chunk.fill(0)"):
            self.assertIn(token, reader)
        self.assertIn("const val MAX_BYTES = 256 * 1024", MODEL)
        self.assertIn("1048576", block(API, "private fun performRequest("))

    def test_11_strict_mime_encoding_length_utf8_trailing_json(self):
        for raw, options in ((b'{}', {"mime": "text/html"}), (b'{}', {"encoding": "gzip"}), (b'{}', {"length": "02"}), (b'{}', {"length": "3"}), (b'{}', {"reported": 3}), (b'{"x":"\xff"}', {}), (b'[]', {}), (b'{}{}', {})):
            with self.subTest(options=options), self.assertRaises((ValueError, UnicodeError)): stream_json(raw, **options)
        reader = block(MODEL, "fun readJSON(")
        for token in ('header("Content-Type", true)', 'header("Content-Encoding")', 'header("Content-Length")', "values.size <= 1", "CodingErrorAction.REPORT", "tokener.nextClean()", "declared == count.toLong()", "reported == count.toLong()"):
            self.assertIn(token, reader)
        self.assertNotIn(".string()", reader)

    def test_12_dedicated_fixed_account_paths_no_resource_dependency(self):
        send = block(API, "private fun loginSend(")
        for token in ('"/v1/auth/logins"', '"/v1/auth/logins/revoke"', 'addQueryParameter("limit", "50")', 'addQueryParameter("after"', 'header("Accept-Encoding", "identity")', "LoginInventory.readJSON(response)"):
            self.assertIn(token, send)
        for marker in ("private fun requireLoginCredential(", "@Synchronized fun beginLogins(after:", "private fun loginSend("):
            for forbidden in ("requireWorkspace(", "sessionId", "activeTenantId", "selectedSessionAccess", "requireCurrent(", "snapshot(", "Idempotency-Key", "performRequest("):
                self.assertNotIn(forbidden, block(API, marker))
        self.assertEqual(send.count(".execute()"), 1)
        for token in ("readTimeout(15, TimeUnit.SECONDS)", "callTimeout(20, TimeUnit.SECONDS)", "retryOnConnectionFailure(false)"):
            self.assertIn(token, API)

    def test_13_current_401_before_body_cancel_and_old_account_guard(self):
        state = CredentialOracle(); ticket = state.begin(); state.sid = "changed_sid"; state.cancel(ticket)
        self.assertEqual(state.receive(ticket, row(), status=401), "clear"); self.assertFalse(state.private)
        state = CredentialOracle(); ticket = state.begin(); state.relogin()
        self.assertEqual(state.receive(ticket, row(), status=401), "old_account"); self.assertTrue(state.private)
        send = block(API, "private fun loginSend("); response = send[send.index("call.execute()") :]
        ordered(self, response, "requireLoginCredential(context)", "response.code == 401", "logout()", "clearedCredentialGeneration", "requireLoginCurrent(context)", "LoginInventory.readJSON")
        self.assertIn("credentialGeneration == context.credential && bearer == context.token", block(API, "private fun requireLoginCredential("))

    def test_14_wrong_password_403_not_resource_denial_or_logout(self):
        state = CredentialOracle(); ticket = state.begin(); token = state.token
        self.assertEqual(state.receive(ticket, row(), status=403), "wrong_password")
        self.assertIs(state.token, token); self.assertTrue(state.private); self.assertTrue(state.blocked)
        errors = block(API, "private fun loginSend(")
        self.assertIn("403 -> if (body != null) LoginError.WRONG_PASSWORD", errors)
        for forbidden in ("resetDirectory(", "invalidateSession(", "snapshotFailure(", "HTTPRejected(", "response.body.string"):
            self.assertNotIn(forbidden, errors)
        self.assertIn("Current password incorrect; account kept", MODEL)
        self.assertIn("failure.kind == LoginError.REQUIRED", API)

    def test_15_self_200_before_cancel_or_session_fence_producer_marker(self):
        state = CredentialOracle(); ticket = state.begin(); state.cancel(ticket); state.sid = "new_sid"
        self.assertEqual(state.receive(ticket, row(current=True), receipt(row(current=True), True)), "clear")
        self.assertFalse(state.private); self.assertIsNone(state.token)
        source = block(API, "fun revokeLogin(")
        ordered(self, source, "LoginInventory.revocation(", "requireLoginCredential(context)", "if (result.requiresLogin)", "logout()", "result.clearedCredentialGeneration", "return result", "requireLoginCurrent(context)")
        ordered(self, block(API, "private fun consumeLoginClearLocked("), "api !== ticket.api", "inventoryCleared(ticket.credential, marker)", "clearDirectory(true)", "resetCaptions()", "api = null")
        self.assertIn("marker == credential + 1", API)
        for forbidden in ("accountMatches(", "requestSerial", "sessionId", "cancelled.get()", "loginSerial =="):
            self.assertNotIn(forbidden, block(API, "private fun consumeLoginClearLocked("))
        ordered(self, block(PANEL, "private fun submit("), "NativeAccount.inventoryRevoked(operation", "ui.post", "NativeAccount.inventoryClearCurrent(operation)", "nonce != uiNonce")

    def test_16_self_old_account_or_mismatch_cannot_erase_successor(self):
        state = CredentialOracle(); ticket = state.begin(); state.relogin(); new = state.token
        self.assertEqual(state.receive(ticket, row(current=True), receipt(row(current=True), True)), "old_account")
        self.assertIs(state.token, new); self.assertTrue(state.private)
        state = CredentialOracle(); ticket = state.begin()
        with self.assertRaises(ValueError): state.receive(ticket, row(), receipt(requires=True))
        self.assertTrue(state.private)
        self.assertIn("api !== ticket.api", block(API, "private fun consumeLoginClearLocked("))
        self.assertIn("credentialGeneration == marker && bearer == null", API)
        self.assertIn("loginClearNonce == ticket.operation.nonce", API)

    def test_17_other_success_and_404_409_uncertainty_explicit_refresh(self):
        state = CredentialOracle(); ticket = state.begin(); token = state.token
        self.assertEqual(state.receive(ticket, row(), receipt()), "other_revoked")
        self.assertTrue(state.private); self.assertIs(state.token, token); self.assertTrue(state.blocked)
        for status in (404, 409, 500):
            state = CredentialOracle(); ticket = state.begin(); state.receive(ticket, row(), status=status)
            self.assertTrue(state.private); self.assertTrue(state.blocked)
        state = CredentialOracle(); ticket = state.begin(); state.cancel(ticket)
        self.assertEqual(state.receive(ticket, row(), receipt()), "cancelled")
        source = block(API, "fun revokeLogin(")
        ordered(self, source, "loginRevokeBlocked = true", "loginSend(context, payload)")
        self.assertIn("loginBaseline = null", source)
        self.assertIn("No retry", PANEL); self.assertIn("Explicit Refresh required", PANEL)

    def test_18_explicit_ui_and_no_autoload_stable_metadata(self):
        for text in ("Load / Refresh login credentials", "Select one loaded login credential", "Revoke selected login credential", "Cancel login inventory", "confirmation.isChecked = false", "targetLabel.text", "current="):
            self.assertIn(text, PANEL)
        self.assertNotIn("loginId = EditText", PANEL)
        for marker in ("fun render(", "fun resume(", "init {"):
            self.assertNotIn(".loadLogins(", block(PANEL, marker))
        for marker in ("override fun onResume(", "private val refresh = object", 'button("Login"'):
            self.assertNotIn(".loadLogins(", block(UI, marker))
        self.assertIn("loaded === baseline && fence == selectionFence", block(PANEL, "private fun pickRow("))
        self.assertIn("class NativeLoginTicket", MODEL); self.assertNotIn("val scope: NativeScope", MODEL)

    def test_19_secure_input_immediate_clear_queue_fence_and_payload_wipe(self):
        secure = block(PANEL, "private class LoginSecureEditText")
        for text in ("TYPE_TEXT_VARIATION_PASSWORD", "isSaveEnabled = false", "View.IMPORTANT_FOR_AUTOFILL_NO"):
            self.assertIn(text, secure)
        submit = block(PANEL, "private fun submit(")
        ordered(self, submit, "val secret = password.text.toString(); password.text.clear()", "if (!idle()", "LoginInventory.revokeBody", "beforeRequest()", "NativeAccount.beginLogins", "io.execute", "NativeAccount.inventoryCurrent(operation)", "operation.api.revokeLogin")
        self.assertIn("finally { payload.fill(0) }", submit)
        self.assertIn("finally { payload.fill(0) }", block(API, "fun revokeLogin("))
        for forbidden in ("val password:", "val secret:", "val payload:"):
            self.assertNotIn(forbidden, block(MODEL, "class LoginOperation"))
        self.assertIn("io.shutdown()", PANEL); self.assertNotIn("io.shutdownNow()", PANEL)

    def test_20_lifecycle_mutual_interlocks_no_storage_remote_logout(self):
        for marker in ("private fun permissionThenStart(", "private fun sendStop(", "override fun onStart(", "override fun onStop(", "override fun onDestroy(", "override fun onResume(", "private fun request("):
            self.assertIn("NativeAccount.cancelLogins()", block(UI, marker))
        self.assertIn("loginPanel?.pending != true", UI); self.assertIn("loginPanel?.pending == true", UI)
        self.assertIn("!NativeAccount.active && !NativeState.active && NativeState.sourceIdle", PANEL)
        self.assertIn("cancel.isEnabled = !disposed", PANEL)
        self.assertIn("clearLoginsLocked()", block(API, "@Synchronized fun logout("))
        self.assertIn("clearAccountLoginsLocked()", block(API, "fun claim("))
        self.assertIn('button("Logout")', UI); self.assertIn('button("Stop microphone now', UI)
        for forbidden in ("SharedPreferences", "onSaveInstanceState", "FileOutputStream", "Log.", "println(", "ClipboardManager", "end_owner", "/v1/auth/logout"):
            self.assertNotIn(forbidden, PANEL + MODEL + block(API, "private fun loginSend("))
        for source in (PANEL, MODEL):
            self.assertNotIn("\x00", source)


if __name__ == "__main__":
    unittest.main()
