"""Twenty-one iOS login-inventory source + finite independent requirements tests.
No Swift/Foundation execution, native compiler/SDK/app, service, browser, audio or HTTP.
Python reference checks do not establish native decoder, UI, cancellation or device behavior.
"""
from copy import deepcopy
from pathlib import Path
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from login_inventory_reference import LoginInventoryReference, login_page, revocation, password

ROOT = HERE.parents[1]
SRC = ROOT / "apps/ios/Sources"
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")
VALUES = (SRC / "LoginInventory.swift").read_text(encoding="utf-8")
MODEL = (SRC / "LoginInventoryModel.swift").read_text(encoding="utf-8")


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
    raise AssertionError("Bounded source inspection, not a Swift parser: " + marker)


def row(key="login_A", current=False, **changes):
    return {"login_id": key, "kind": "bearer", "created_at": None,
            "expires_at": 2000000000, "is_current": current, **changes}


def page(rows=None, **changes):
    return {"logins": [row()] if rows is None else rows, "limit": 50,
            "next_after": None, "scope": "account_credentials", "device_identity": "not_attested", **changes}


def receipt(key="login_A", current=False, **changes):
    return {"ok": True, "revoked_login_id": key, "requires_login": current,
            "revoked_tracks": 0, "scope": "selected_credential_only", **changes}


def loaded(current=False):
    ref = LoginInventoryReference()
    ticket = ref.begin_load()
    assert ref.accept(ticket, page([row(current=current)]))
    ref.release(ticket); ref.select("login_A")
    return ref


class IOSLoginInventorySourceReferenceTests(unittest.TestCase):
    def ordered(self, text, *parts):
        start = 0
        for part in parts:
            found = text.find(part, start)
            self.assertGreaterEqual(found, 0, part)
            start = found + len(part)

    def test_01_ios_owned_whitelisted_values_without_private_cross_app_imports(self):
        self.assertIn("sources: [Sources]", (SRC.parent / "project.yml").read_text(encoding="utf-8"))
        for name in ("LoginInventoryPage", "LoginInventoryRevocation", "LoginInventoryLoad"):
            self.assertIn("struct " + name + ":", VALUES)
        self.assertIn("@MainActor final class LoginInventoryModel", MODEL)
        for forbidden in ("UserDefaults.", "Keychain.", "NSLog(", "print(", "UIPasteboard", "WKWebView", "FileManager", "Timer(", "URLSession"):
            self.assertNotIn(forbidden, MODEL + VALUES)
        self.assertNotRegex(API + APP + VALUES + MODEL, r"apps/(?:macos|android|windows)|import.*Desktop")
        public = block(VALUES, "struct LoginInventoryRow:")
        self.assertNotRegex(masked(public), r"token|csrf|userID|tenant|sessionID|IP|title")

    def test_02_fixed_account_routes_never_selected_resource_authority(self):
        route = block(API, "private func loginInventoryURL(")
        for part in ('"/v1/auth/logins"', '"/revoke"', 'name: "limit", value: "50"', 'name: "after", value: after', "url.scheme == origin.scheme", "url.host == origin.host", "url.port == origin.port"):
            self.assertIn(part, route)
        account = API[API.index("private enum LoginInventoryRoute"):API.index("func currentSessionID()")]
        self.assertNotRegex(masked(account), r"requireWorkspace|snapshot\(|sessionID|selectedAccess|directory\.|Idempotency")
        generic = block(API, "private func request<")
        self.assertIn(".data(for: r)", generic); self.assertNotIn("LoginInventory", generic)
        self.assertIn("guard authenticated, body != nil, createPath", generic)

    def test_03_dedicated_stream_cap_and_existing_request_resource_timeouts(self):
        request = block(API, "private func loginInventoryRequest(")
        self.assertIn("maximumBytes = 262_144", VALUES)
        self.assertIn("maximumBodyBytes = 65_536", VALUES)
        self.assertIn("c.timeoutIntervalForRequest = 15; c.timeoutIntervalForResource = 30", API)
        self.assertNotIn(".data(for:", request)
        self.ordered(request, "body.count <= LoginInventoryValidation.maximumBodyBytes", "await loginInventoryTransport!.bytes(for: request)", "for try await byte in stream", "bytes.count < LoginInventoryValidation.maximumBytes", "bytes.append(byte)", "length == bytes.count", "LoginInventoryJSON.validate(bytes)")
        self.assertIn('request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")', request)
        self.assertIn("request.httpShouldHandleCookies = false", request)

    def test_04_strict_headers_unicode_and_integer_spelling_preflight(self):
        headers = block(VALUES, "static func headers(")
        for part in ("fields.count <= 1", '!value.contains(",")', '!value.contains("\\r")', '!value.contains("\\n")', 'parts.first == "application/json"', 'encoding.lowercased() != "identity"', 'raw == "0" || raw.utf8.first != 48', "count <= maximumBytes"):
            self.assertIn(part, headers)
        lexical = block(VALUES, "enum LoginInventoryJSON")
        for part in ("SnapshotJSON.validateUnicode(data)", '"limit", "revoked_tracks"', "raw.allSatisfy", "raw.count == 1 || raw.first != 48"):
            self.assertIn(part, lexical)
        self.assertNotIn("JSONSerialization.jsonObject", VALUES)

    def test_05_exact_page_and_row_types_reject_extra_metadata_coercions(self):
        self.assertIn("Set(keys.allKeys.map { $0.stringValue }) == names", VALUES)
        self.assertIn("kind = try c.decode(LoginCredentialKind.self", VALUES)
        self.assertIn("isCurrent = try c.decode(Bool.self", VALUES)
        self.assertIn('case cookie, bearer', VALUES)
        self.assertEqual(login_page(page())["scope"], "account_credentials")
        invalid = [page(limit=True), page(limit="50"), page(scope="selected_session"), page(device_identity="attested"), page(extra="secret"), page([row(token="bad")]), page([row(kind="device")]), page([row(is_current=1)])]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError): login_page(value)

    def test_06_nullable_created_and_finite_positive_bounded_expiry(self):
        source = block(VALUES, "struct LoginInventoryRow:")
        for part in ("expiresAt.isFinite", "expiresAt > 0", "maximumTimestamp", "createdAt!.isFinite", "createdAt! >= 0", "createdAt! <= expiresAt"):
            self.assertIn(part, source)
        for created in (None, 0, 1.25):
            self.assertEqual(login_page(page([row(created_at=created)]))["logins"][0]["created_at"], created)
        for changes in ({"expires_at": True}, {"expires_at": 0}, {"expires_at": float("inf")}, {"expires_at": float("nan")}, {"expires_at": 253402300800}, {"created_at": -1}, {"created_at": float("nan")}, {"created_at": 2000000001}):
            with self.subTest(changes=changes), self.assertRaises(ValueError): login_page(page([row(**changes)]))

    def test_07_page_fifty_sorted_unique_keyset_and_replaces_not_append(self):
        rows = [row(f"id_{n:03}") for n in range(50)]
        self.assertEqual(len(login_page(page(rows, next_after="id_049"))["logins"]), 50)
        for value, after in ((page(rows + [row("id_050")]), None), (page([row(), row()]), None), (page([row("z"), row("a")]), None), (page([row("id_050")]), "id_050"), (page(rows, next_after="id_048"), None), (page([row()], next_after="login_A"), None), (page([row("a", True), row("b", True)]), None)):
            with self.subTest(value=value), self.assertRaises(ValueError): login_page(value, after)
        value = block(VALUES, "struct LoginInventoryPage:")
        self.assertIn("rows.count < 50", value); self.assertIn("currentCount <= 1", value)
        self.assertIn("seen.insert(row.loginID).inserted", value)
        self.assertIn("rows.last?.loginID == nextAfter", value)
        self.assertIn("page = value.page", block(MODEL, "func next()"))
        self.assertNotRegex(masked(MODEL), r"page\.logins\.append|historyStack|previousPages")

    def test_08_literal_password_scalar_and_utf8_rules_without_normalization(self):
        validate = block(VALUES, "static func password(")
        for part in ("1...1024", "value.unicodeScalars.count", "value.utf8.count <= 4096", "!$0.properties.isWhitespace", "case .control, .surrogate"):
            self.assertIn(part, validate)
        self.assertNotRegex(masked(validate), r"trimming|precomposed|lowercased|value\.count")
        for literal in (" x ", "e\u0301", "é", "\u200d", "😀" * 1024):
            self.assertEqual(password(literal), literal)
        for literal in ("", " ", "\t", "x\n", "a\x7f", "\ud800", "😀" * 1025):
            with self.subTest(literal=repr(literal)), self.assertRaises(ValueError): password(literal)

    def test_09_native_secure_text_clears_before_task_or_await(self):
        secure = block(MODEL, "final class LoginInventorySecureInput")
        self.assertIn("private weak var field: UITextField?", secure)
        self.ordered(block(MODEL, "func take()"), 'let literal = field?.text ?? ""', 'field?.text = ""', "return literal")
        field = block(MODEL, "struct LoginInventoryPasswordField:")
        for part in ("UITextField()", "field.isSecureTextEntry = true", "field.textContentType = .password", "field.autocorrectionType = .no", 'field.text = ""'):
            self.assertIn(part, field)
        view = block(MODEL, "struct LoginInventorySection:")
        self.ordered(view, "let literal = model.secureInput.take()", "model.revokeSelected(currentPassword: literal)")
        self.assertNotRegex(masked(MODEL), r"(?:@Published|@State|private var|let)\s+(?:currentPassword|password|secret)\s*[:=]")

    def test_10_body_exact_boolean_preflight_transport_local_never_retry_slot(self):
        body = block(VALUES, "static func body(")
        for part in ('"login_id": loginID', '"current_password": currentPassword', '"confirmed": true', "guard confirmed", "bytes.count <= maximumBodyBytes"):
            self.assertIn(part, body)
        revoke = block(API, "func revokeLoadedLogin(")
        self.ordered(revoke, "try Task.checkCancellation()", "baseline.token == loadToken", "$0.loginID == loginID", "LoginInventoryValidation.validateBody(encodedBody, loginID: loadedRow.loginID)", "beginLoginInventory(ticket:", "requiresRefresh = true", "Task<LoginInventoryResponse, Error>", "await producer.value")
        baseline = block(API, "private struct LoginBaseline")
        self.assertNotRegex(masked(baseline), r"body|password|secret|Data|retry")
        self.assertNotIn("Idempotency-Key", revoke)

    def test_11_current_401_before_cancel_nonce_body_but_new_account_protected(self):
        request = block(API, "private func loginInventoryRequest(")
        response = request[request.index("let (stream, response)"):]
        self.ordered(response, "guard loginCredentialCurrent(scope)", "response as? HTTPURLResponse", "response.statusCode == 401", "invalidateIdentity(); throw APIError.loginRequired", "try requireLoginInventory(scope", "LoginInventoryValidation.headers(response)")
        scope = block(API, "private func loginCredentialCurrent(")
        self.assertIn("accountCredentialGeneration == scope.generation && bearer == scope.token", scope)
        self.assertNotRegex(masked(scope), r"sessionID|directory|tenant|nonce|Task.isCancelled")
        ref = loaded(); ticket = ref.begin_load(); ref.cancel()
        account = ref.account; self.assertTrue(ref.rejected(ticket, 401)); self.assertEqual(ref.account, account + 1)
        newer = ref.begin_load(); self.assertFalse(ref.rejected(ticket, 401)); self.assertEqual(ref.busy_owner, newer)

    def test_12_verified_actual_loaded_self_receipt_beats_cancel_and_nonce(self):
        request = block(API, "private func loginInventoryRequest(")
        selfpart = request[request.index("case .revoke:"):]
        self.ordered(selfpart, "guard let loadedRow", "JSONDecoder().decode(LoginInventoryRevocation.self", "try value.validate(loadedRow: loadedRow)", "guard loginCredentialCurrent(scope)", "if value.requiresLogin", "invalidateIdentity()", "return .revoked(value)", "try requireLoginInventory(scope")
        producer = block(API, "func revokeLoadedLogin(")
        self.assertNotIn("withTaskCancellationHandler", producer)
        self.ordered(producer, "await producer.value", "guard case let .revoked(value)", "return value")
        ref = loaded(True); ref.confirmed = True; ref.password_text = "literal"
        ticket, selected = ref.submit(); ref.cancel(); account = ref.account
        self.assertTrue(ref.completed(ticket, selected, receipt(current=True))); self.assertEqual(ref.account, account + 1)
        self.assertIsNone(ref.page); self.assertEqual(ref.password_text, "")

    def test_13_receipt_current_target_boolean_and_safe_integer_mismatch_rejected(self):
        validate = block(VALUES, "func validate(loadedRow:")
        self.assertIn("revokedLoginID == loadedRow.loginID, requiresLogin == loadedRow.isCurrent", validate)
        for invalid in (receipt(current=True), receipt(key="other"), receipt(ok=1), receipt(requires_login=1), receipt(revoked_tracks=True), receipt(revoked_tracks=1.5), receipt(revoked_tracks=-1), receipt(revoked_tracks=9007199254740992), receipt(extra="token")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError): revocation(invalid, "login_A", False)
        ref = loaded(); ref.confirmed = True; ref.password_text = "literal"
        ticket, selected = ref.submit(); ref.cancel()
        self.assertFalse(ref.completed(ticket, selected, receipt())); self.assertEqual(ref.account, 0)

    def test_14_wrong_password_403_fixed_message_preserves_account_not_resource_failure(self):
        request = block(API, "private func loginInventoryRequest(")
        self.assertIn("case 403: throw LoginInventoryError.wrongPassword", request)
        self.assertNotRegex(masked(request), r"resourceFailure|invalidateDirectory|clearSelectedSession|APIError\.rejected|decode.*error")
        failure = block(MODEL, "private func failure(")
        self.assertIn("case .wrongPassword?", failure); self.assertIn("Current password is incorrect", failure)
        self.assertNotIn("loadLoginInventory", failure)
        ref = loaded(); ref.confirmed = True; ref.password_text = "not stored"
        ticket, _ = ref.submit(); self.assertTrue(ref.rejected(ticket, 403))
        self.assertEqual(ref.account, 0); self.assertEqual(ref.password_text, ""); self.assertTrue(ref.needs_refresh)
        self.assertNotIn("not stored", repr(ref.posts))

    def test_15_not_found_conflict_uncertainty_require_explicit_refresh_no_post_retry(self):
        request = block(API, "private func loginInventoryRequest(")
        self.assertIn("case 404: throw LoginInventoryError.notFound", request)
        self.assertIn("case 409: throw LoginInventoryError.conflict", request)
        failure = block(MODEL, "private func failure(")
        self.assertIn("if saving { requiresRefresh = true; loadToken = nil }", failure)
        for status in (404, 409, 500):
            ref = loaded(); ref.confirmed = True; ref.password_text = "literal"
            ticket, _ = ref.submit(); self.assertTrue(ref.rejected(ticket, status)); self.assertEqual(ref.account, 0)
            with self.assertRaises(ValueError): ref.submit()
            self.assertEqual(len(ref.posts), 1)
        self.assertNotRegex(masked(block(MODEL, "func revokeSelected(")), r"loadLoginInventory|nextLoginInventory|while|retry")

    def test_16_pre_task_cancel_and_old_token_cannot_erase_new_baseline(self):
        begin = block(API, "private func beginLoginInventory(")
        self.ordered(begin, "try Task.checkCancellation()", "guard let token = bearer", "loginInventoryNonce = UUID()")
        cancel = block(API, "func invalidateLoginInventory(")
        self.ordered(cancel, "guard loginInventoryOwnerTicket == ticket", "revokeLoginInventory()")
        for marker in ("func nextLoginInventory(", "func revokeLoadedLogin("):
            self.ordered(block(API, marker), "try Task.checkCancellation()", "baseline.token == loadToken", "beginLoginInventory(ticket:")
        release = block(MODEL, "private func release(")
        for part in ("ctx.credentialCurrent()", "context?.owner === ctx.owner", "context?.accountGeneration == ctx.accountGeneration", "operationSerial == serial", "busyOwner == ticket"):
            self.assertIn(part, release)
        ref = loaded(); old = ref.begin_load(); newer = ref.begin_load(); ref.release(old)
        self.assertEqual(ref.busy_owner, newer); self.assertFalse(ref.accept(old, page()))

    def test_17_loaded_row_selection_confirmation_resets_and_no_arbitrary_target_input(self):
        select = block(MODEL, "func select(")
        self.ordered(select, "page?.logins.first", "secureInput.clear()", "selected = loaded; confirmed = false")
        ui = block(MODEL, "struct LoginInventorySection:")
        for part in ("ForEach(page.logins)", "model.select(row)", 'Toggle("Confirm only " + selected.loginID', "selected.isCurrent", 'Button("Revoke selected login credential"', 'Button("Cancel login inventory")'):
            self.assertIn(part, ui)
        self.assertNotRegex(masked(ui), r"TextField|TextEditor")
        ref = loaded()
        with self.assertRaises(ValueError): ref.select("not_loaded")
        ref.confirmed = True; ref.password_text = "literal"; ref.select("login_A")
        self.assertFalse(ref.confirmed); self.assertEqual(ref.password_text, "")
        with self.assertRaises(ValueError): ref.submit()

    def test_18_lifecycle_clears_list_password_before_await_with_no_autoload(self):
        clear = block(MODEL, "func clearPrivate()")
        self.ordered(clear, "secureInput.clear()", "page = nil", "selected = nil", "confirmed = false", "loadToken = nil", "cancelRequest()")
        for marker in ("private func invalidateIdentity()", "private func beforeSwitch(", "func createSession()", "func start(", "func stop()", "func logout()", "func credentialsEdited()", "func obscured()"):
            action = block(APP, marker)
            self.assertIn("loginInventory.clearPrivate()", action, marker)
            self.assertNotIn("await", masked(action[:action.index("loginInventory.clearPrivate()")]))
        self.assertIn(".onDisappear { model.obscured() }", APP)
        self.assertNotIn("onAppear", MODEL + VALUES + APP)
        for marker in ("func login()", "private func startPolling(", "private func readSnapshot("):
            action = block(APP, marker)
            self.assertNotRegex(masked(action), r"loadLoginInventory|loginInventory\.(?:load|next)|loginInventory\.clearPrivate")

    def test_19_mutual_capture_scope_content_export_management_interlocks(self):
        availability = block(APP, "var canUseLoginInventory:")
        for part in ("signedIn && api != nil", "!changesDisabled", "!transcriptContent.busy", "!transcriptExport.busy", "!sessionManagement.busy"):
            self.assertIn(part, availability)
        self.assertNotRegex(masked(availability), r"directoryKnown|hasSession|sessionID|workspaceID|selectedAccess")
        for marker in ("func login()", "func refreshWorkspaces()", "func selectWorkspace()", "func refreshSessions()", "func selectSession()", "func createSession()", "func start(", "func canLoadManagement(", "var canPrepareExport:", "var canUseContent:"):
            self.assertIn("!loginInventory.busy", block(APP, marker), marker)
        self.assertIn("loginInventory.objectWillChange", APP)
        self.assertIn("scopeChangesDisabled: Bool { changesDisabled || resourceBusy || loginInventory.busy }", APP)
        self.assertIn("LoginInventorySection(model: model.loginInventory, enabled: model.canUseLoginInventory", APP)

    def test_20_parent_account_fence_self_teardown_before_owned_cleanup_new_login_safe(self):
        context = block(APP, "private func loginInventoryContext(")
        self.assertIn("let identity = accountGeneration", context)
        self.assertIn("self.signedIn && self.api === owner && self.accountGeneration == identity", context)
        self.assertNotRegex(masked(context), r"sessionID|workspaceID|identityGeneration|canStart|directoryKnown")
        parent = block(APP, "private func loginInventoryAccountInvalidated(")
        self.ordered(parent, "guard signedIn, api === owner, accountGeneration == identity", "let old = invalidateIdentity()", "finishWithoutTrack()", "await old.logout()")
        self.assertNotRegex(masked(parent), r"canUse|Task.isCancelled|nonce|serial|sessionID|workspaceID")
        completion = block(MODEL, "func revokeSelected(")
        self.ordered(completion[completion.index("let value = try await"):], "guard ctx.credentialCurrent()", "if value.requiresLogin", "clearPrivate(); ctx.accountInvalidated()", "guard ownsResult")
        ref = loaded(True); ref.confirmed = True; ref.password_text = "literal"
        ticket, selected = ref.submit(); ref.replace(); new_ticket = ref.begin_load(); ref.accept(new_ticket, page([row("new_B")]))
        self.assertFalse(ref.completed(ticket, selected, receipt(current=True))); self.assertFalse(ref.rejected(ticket, 401))
        self.assertEqual(ref.page["logins"][0]["login_id"], "new_B")

    def test_21_revoke_task_captures_only_preencoded_temporary_transport_body(self):
        revoke = block(MODEL, "func revokeSelected(")
        self.ordered(revoke, "secureInput.clear()", "let encodedBody: Data", "LoginInventoryValidation.body(loginID: row.loginID, currentPassword: currentPassword, confirmed: confirmed)", "begin(ctx)", "task = Task", "await pending.value", "encodedBody: encodedBody")
        owned_task = block(revoke, "task = Task")
        self.assertNotIn("currentPassword", masked(owned_task))
        self.assertIn("encodedBody: encodedBody", owned_task)
        self.assertNotIn("LoginInventoryValidation.body(", owned_task)
        api = block(API, "func revokeLoadedLogin(")
        signature = API[API.index("func revokeLoadedLogin("):API.index("{", API.index("func revokeLoadedLogin("))]
        self.assertIn("encodedBody: Data", signature)
        self.assertNotIn("currentPassword", signature)
        self.ordered(api, "baseline.token == loadToken", "let loadedRow = baseline.page.logins.first", "LoginInventoryValidation.validateBody(encodedBody, loginID: loadedRow.loginID)", "beginLoginInventory(ticket:", "Task<LoginInventoryResponse, Error>")
        validate = block(VALUES, "static func validateBody(")
        for part in ("bytes.count <= maximumBodyBytes", "SnapshotJSON.validateUnicode(bytes)", "decode(LoginInventoryRevokeBody.self", "payload.loginID == loginID", "currentPassword: payload.currentPassword", "confirmed: payload.confirmed", "bytes == canonical", "catch { throw LoginInventoryError.invalidRequest }"):
            self.assertIn(part, validate)
        decoded = block(VALUES, "private struct LoginInventoryRevokeBody:")
        for part in ('["login_id", "current_password", "confirmed"]', "c.decode(Bool.self", "c.decode(String.self"):
            self.assertIn(part, decoded)
        self.assertNotRegex(masked(MODEL), r"(?:@Published|private var)\s+(?:encodedBody|payload)\b")


if __name__ == "__main__":
    unittest.main()
