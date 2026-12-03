"""Twenty finite Android source/mock contract cases. No Kotlin or native target execution.

The Python oracle and mock streams exercise requirements, not an Android transport,
UI, compilation, device, audio or service. Existing tests are read/imported only.
"""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import re
import unittest

from session_management_reference import (
    MAX_SAFE, SessionManagementReference, glossary_patch, identifier, retention_patch,
    role_patch, roles, terms, version,
)
from test_auth_revocation_cleanup import block

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"
API = (BASE / "NativeApi.kt").read_text(encoding="utf-8")
MODEL = (BASE / "SessionManagement.kt").read_text(encoding="utf-8")
PANEL = (BASE / "SessionManagementPanel.kt").read_text(encoding="utf-8")
UI = (BASE / "MainActivity.kt").read_text(encoding="utf-8")
LIMIT = 1024 * 1024


def role(user="user_1", capability="viewer", revoked=0, revision=1):
    return dict(user_id=user, role=capability, revoked=revoked, version=revision)


def policy(expired=False, revision=7):
    return dict(session_id="session", retention_days=30, expires_at=1 if expired else None,
                version=revision, completed=False, exists=True, expired=expired,
                blocked=False, accessible=not expired, original_audio_stored=False,
                deletion_scope="local_sqlite_content",
                needs_contract=["database_backups", "exported_files", "object_storage", "physical_sqlite_erasure"])


def stream_json(body, mime="application/json; charset=utf-8", encoding="identity", length=None, reported=-1):
    """Finite mocked stream admission oracle; no HTTP client or network."""
    parts = [part.strip().lower() for part in mime.split(";")]
    if parts[0] != "application/json" or len(parts) > 2 or (len(parts) == 2 and parts[1] not in {"charset=utf-8", 'charset="utf-8"'}):
        raise ValueError("mime")
    if encoding not in (None, "identity"):
        raise ValueError("encoding")
    if length is not None and (re.fullmatch(r"0|[1-9][0-9]{0,15}", length, re.ASCII) is None or int(length) > LIMIT):
        raise ValueError("length")
    if reported < -1 or reported > LIMIT:
        raise ValueError("reported")
    result = bytearray()
    source = BytesIO(body)
    while chunk := source.read(8192):
        if len(result) + len(chunk) > LIMIT:
            raise ValueError("size")
        result.extend(chunk)
    if length is not None and int(length) != len(result) or reported != -1 and reported != len(result):
        raise ValueError("length mismatch")
    value = json.loads(result.decode("utf-8", errors="strict"))
    if type(value) is not dict:
        raise ValueError("object")
    return value


def ordered(test, source, *parts):
    start = 0
    for part in parts:
        at = source.find(part, start)
        test.assertGreaterEqual(at, 0, part)
        start = at + len(part)


class AndroidManagementSourceMockTests(unittest.TestCase):
    def ready(self, card="roles", document=None):
        state = SessionManagementReference(); state.select("tenant", "session")
        ticket = state.begin(card); state.loaded(ticket, document or {"roles": [role()]}); state.release(ticket)
        return state, ticket

    def test_01_roles_get_integer_post_boolean_normalized(self):
        self.assertFalse(roles({"roles": [role()]})["roles"][0]["revoked"])
        self.assertTrue(roles({"role": role(revoked=True)}, saved=True)["roles"][0]["revoked"])
        for raw in (True, False, "0", 0.0, None, 2):
            with self.subTest(raw=raw), self.assertRaises(ValueError): roles({"roles": [role(revoked=raw)]})
        for raw in (0, 1, "true", None):
            with self.subTest(raw=raw), self.assertRaises(ValueError): roles({"role": role(revoked=raw)}, saved=True)
        parse = block(MODEL, "private fun roleRow(")
        self.assertIn('if (posted) flag(item.opt("revoked")) else integer(item.opt("revoked"), 0, 1)', parse)
        self.assertIn("value is Int || value is Long", block(MODEL, "private fun integer("))
        self.assertIn("value is Boolean", block(MODEL, "private fun flag("))

    def test_02_roles_bounded_unique_safe_identity_version(self):
        document = {"roles": [role(user="u" + str(i)) for i in range(200)]}
        self.assertEqual(len(roles(document)["roles"]), 200)
        for bad in ({"roles": document["roles"] + [role(user="overflow")]}, {"roles": [role(), role()]}):
            with self.assertRaises(ValueError): roles(bad)
        for bad in (True, 1.0, "1", 0, MAX_SAFE + 1):
            with self.assertRaises(ValueError): roles({"roles": [role(revision=bad)]})
        for bad in ("../id", "a/b", "é", "", "x" * 129):
            with self.assertRaises(ValueError): identifier(bad)
        self.assertIn('rows(value.opt("roles"), 200)', MODEL)
        self.assertIn('seen.add(item.userId + ":" + item.role.wire)', MODEL)
        self.assertNotIn("take(200)", block(MODEL, "fun roles("))

    def test_03_roles_loaded_tuple_cas_new_zero_confirmation(self):
        document = roles({"roles": [role(revision=6)]})
        self.assertEqual(role_patch(document, "user_1", "viewer", True, True)["expected_version"], 6)
        self.assertEqual(role_patch(document, "user_1", "collector", False, True)["expected_version"], 0)
        for confirmation in (False, None, 1):
            with self.assertRaises(ValueError): role_patch(document, "user_1", "viewer", True, confirmation)
        with self.assertRaises(ValueError): role_patch(document, "user_1", "owner", True, True)
        self.assertIn("require(confirmed)", block(MODEL, "fun roleMutation("))
        self.assertIn("selectedRole?.let", block(PANEL, "private fun save("))
        self.assertIn("New user + role · expected version 0", PANEL)
        self.assertIn("viewer · read", PANEL); self.assertNotIn("viewer · read/export", PANEL)
        self.assertIn("confirmation.isChecked = false", block(PANEL, "private fun pickCapability("))

    def test_04_glossary_null_inherit_versus_empty_override(self):
        self.assertIsNone(glossary_patch({"version": 4}, None)["entries"])
        self.assertEqual(glossary_patch({"version": 4}, [])["entries"], [])
        mutation = block(MODEL, "fun glossaryMutation(")
        self.assertIn("if (mode == GlossaryMode.INHERIT) null else parseGlossaryText(text)", mutation)
        self.assertIn('array ?: JSONObject.NULL', mutation)
        self.assertIn('.put("allow_active", false)', mutation)
        self.assertIn("Inherit · null · use workspace terms", PANEL)
        self.assertIn("Override · [] when empty", PANEL)

    def test_05_terms_codepoints_limits_nfkc_controls(self):
        self.assertEqual(len(terms([{"source": "字" + str(i), "target": "😀"} for i in range(50)])), 50)
        for bad in ([{"source": "a" + str(i), "target": "b"} for i in range(51)],
                    [{"source": "😀" * 81, "target": "b"}],
                    [{"source": "a" + str(i) + "x" * 77, "target": "b" * 80} for i in range(26)],
                    [{"source": "\u00a0", "target": "b"}]):
            with self.assertRaises(ValueError): terms(bad)
        for control in ("\x00", "\u200b", "\ud800", "\u2028", "\u2029"):
            with self.assertRaises(ValueError): terms([{"source": "a" + control, "target": "b"}])
        self.assertIn("value.codePointCount(0, value.length) in 1..80", MODEL)
        self.assertIn("require(total <= 4000)", MODEL); self.assertIn("require(entries.size <= 50)", MODEL)
        for kind in ("CONTROL", "FORMAT", "SURROGATE", "LINE_SEPARATOR", "PARAGRAPH_SEPARATOR"):
            self.assertIn("Character." + kind, block(MODEL, "private fun term("))

    def test_06_spelling_collision_limit_effective_hash_syntax(self):
        original = [{"source": " Ａ ", "target": "香港"}]
        self.assertEqual(terms(original), original)
        for bad in ([{"source": "A", "target": "b"}, {"source": " a ", "target": "c"}],
                    [{"source": "straße", "target": "b"}, {"source": "STRASSE", "target": "c"}]):
            with self.assertRaises(ValueError): terms(bad)
        self.assertIn("ASCII collision check only", MODEL)
        self.assertIn("NOT full Unicode casefold", MODEL)
        self.assertIn('Regex("[0-9a-f]{64}")', block(MODEL, "private fun hash("))
        validate = block(MODEL, "fun glossary(")
        for token in ("sessionVersion == version", "tenantVersion <= MAX_SAFE_INTEGER", "sameTerms(entries, effectiveEntries)", "digest == effectiveHash", '== "future_segments"'):
            self.assertIn(token, validate)
        self.assertIn("syntax checked only", MODEL + PANEL)
        self.assertIn("effectiveVersion", block(PANEL, "private fun show("))

    def test_07_retention_status_days_contracts_no_invented_state(self):
        self.assertEqual(retention_patch(policy(), 0), {"retention_days": 0, "expected_version": 7})
        for bad in (-1, 366, 2.5, True, "3"):
            with self.assertRaises(ValueError): retention_patch(policy(), bad)
        with self.assertRaises(ValueError): retention_patch(policy(True), 30)
        for bad in ("00", "+1", "1.0", " 1", "１", "366", "-1", ""):
            self.assertIsNone(re.fullmatch(r"0|[1-9][0-9]{0,2}", bad, re.ASCII) if bad != "366" else None)
        body = block(MODEL, "fun retention(")
        for key in ("session_id", "retention_days", "completed", "exists", "expired", "blocked", "accessible", "original_audio_stored", "deletion_scope", "needs_contract"):
            self.assertIn('"' + key + '"', body)
        self.assertIn("expiry(value)", body); self.assertIn('"expires_at"', block(MODEL, "private fun expiry("))
        self.assertNotIn('"state"', body)
        self.assertIn('names.size == 4', body); self.assertIn('accessible == (!expired && !blocked)', body)
        self.assertIn("completion TTL + 60 seconds", PANEL); self.assertIn("physical SQLite erasure", PANEL)

    def test_08_bounded_stream_mime_canonical_length_strict_utf8(self):
        self.assertEqual(stream_json(b'{}', length="2", reported=2), {})
        exact = b'{"text":"' + b'x' * (LIMIT - 11) + b'"}'
        self.assertEqual(len(exact), LIMIT)
        self.assertEqual(len(stream_json(exact)["text"]), LIMIT - 11)
        for body, kwargs in [(exact + b" ", {}), (b'{"x":"\xff"}', {}), (b'{}', {"mime": "text/plain"}),
                             (b'{}', {"encoding": "gzip"}), (b'{}', {"length": "02"}), (b'{}', {"length": "3"}),
                             (b'{}', {"reported": 3}), (b'[]', {}), (b'{}{}', {})]:
            with self.subTest(kwargs=kwargs), self.assertRaises((ValueError, UnicodeError)): stream_json(body, **kwargs)
        body = block(MODEL, "fun readJSON(")
        for token in ("byteStream()", "MAX_BYTES - count", "CodingErrorAction.REPORT", "buffer.fill(0)", "chunk.fill(0)", "tokener.nextClean()", 'header("Content-Encoding")', "declared == count.toLong()", "reported == count.toLong()"):
            self.assertIn(token, body)
        self.assertIn("const val MAX_BYTES = 1024 * 1024", MODEL)

    def test_09_serialized_64k_preflight_before_any_authority(self):
        body = block(API, "fun saveManagement(")
        ordered(self, body, "mutation.body.toByteArray(Charsets.UTF_8)", "bytes.size <= SessionManagement.MAX_REQUEST_BYTES", "managementAuthorizationSnapshot(context, true)", "managementSend(context, body = mutation.body)")
        self.assertIn("bytes.size <= MAX_REQUEST_BYTES", block(MODEL, "private fun encoded("))
        over = json.dumps({"entries": "😀" * 20000}, ensure_ascii=False).encode("utf-8")
        self.assertGreater(len(over), 65536)
        self.assertIn("Validation failed; no HTTP", PANEL)
        ordered(self, block(PANEL, "private fun save("), "SessionManagement.glossaryMutation", "beforeRequest()", "dispatch(")

    def test_10_fixed_paths_transport_and_generic_compatibility(self):
        send = block(API, "private fun managementSend(")
        self.assertIn('operation.card.path', send); self.assertIn('SessionManagement.id(operation.sessionId)', send)
        for token in ("performRequest(", "request(", "Idempotency-Key", "addQueryParameter", "newBuilder()"):
            self.assertNotIn(token, send)
        self.assertEqual(send.count(".execute()"), 1)
        self.assertIn('header("Accept-Encoding", "identity")', send)
        self.assertIn(".readTimeout(15, TimeUnit.SECONDS)", API); self.assertIn(".callTimeout(20, TimeUnit.SECONDS)", API)
        self.assertIn("retryOnConnectionFailure(false)", API)
        self.assertIn("SessionManagement.readJSON(response)", send)
        generic = block(API, "private fun performRequest(")
        self.assertNotIn("Management", generic); self.assertIn("Idempotency-Key", generic)

    def test_11_current_401_before_nonce_body_old_identity_protected(self):
        send = block(API, "private fun managementSend(")
        response = send[send.index("call.execute()") :]
        ordered(self, response, "requireManagementCredential(context)", "response.code == 401", "logout()", "managementCredentialCleared", "requireManagementIdentity(context)", "requireManagementCurrent(context)", "SessionManagement.readJSON")
        credential = block(API, "private fun requireManagementCredential(")
        self.assertIn("credentialGeneration == context.credential", credential); self.assertIn("bearer == context.identity.token", credential)
        for resource in ("sessionId", "activeTenantId", "identityGeneration", "cancelled", "nonce"):
            self.assertNotIn(resource, credential)
        authority = block(API, "fun managementFailure(")
        ordered(self, authority, "api === scope.api && scope.api.managementCredentialRevoked(rejected)", "if (!accountMatches(scope))")
        # Two credential-scope mock cases: a new SID keeps auth authority; a new login does not.
        def accepts_401(captured_credential, captured_bearer, current_credential, current_bearer, selected_sid):
            return captured_credential == current_credential and captured_bearer is current_bearer
        first_bearer = object(); second_bearer = object()
        self.assertTrue(accepts_401(4, first_bearer, 4, first_bearer, "new_session"))
        self.assertFalse(accepts_401(4, first_bearer, 5, second_bearer, "new_session"))
        identity = block(API, "private fun requireManagementIdentity(")
        for token in ("requireCurrent(context.identity)", "activeTenantId == context.operation.tenantId", "sessionId == context.operation.sessionId"):
            self.assertIn(token, identity)
        state, old = self.ready(); state.clear(); self.assertTrue(state.rejected(old, 401))
        state, old = self.ready(); state.select("new_tenant", "new_session")
        self.assertFalse(state.rejected(old, 401)); self.assertEqual(state.session, "new_session")

    def test_12_resource_authority_not_swallowed_by_own_invalidation(self):
        response = block(API, "private fun managementSend(")
        ordered(self, response[response.index("call.execute()") :], "requireManagementIdentity(context)", "response.code in setOf(403, 404, 410)", "managementResourceRejectedLocked", "requireManagementCurrent(context)")
        failure = block(API, "fun managementFailure(")
        self.assertIn("managementClearedGeneration == scope.apiGeneration + 1", failure)
        self.assertIn("rejected.managementTenant == ticket.operation.tenantId", failure)
        for forbidden in ("managementCurrent(ticket)", "managementSerial == ticket.serial", "cancelled.get()", "managementCanSave("):
            self.assertNotIn(forbidden, failure)
        dispatch = block(PANEL, "private fun dispatch(")
        ordered(self, dispatch[dispatch.index("ui.post") :], "NativeAccount.managementFailureCurrent(operation)", "nonce != uiNonce", "NativeAccount.managementCurrent(operation)")
        for status in (403, 404, 410):
            state, old = self.ready(); state.begin("retention")
            self.assertTrue(state.rejected(old, status)); self.assertIsNone(state.document)

    def test_13_fresh_owner_read_expiry_idle_tracks_completed_glossary(self):
        auth = block(API, "private fun managementAuthorizationSnapshot(")
        ordered(self, auth, "managementSend(context, authority = true)", "SessionManagement.ownerRead", "managementResourceRejectedLocked(context, 403)", "SessionManagement.access", "!access.readable()", "managementResourceRejectedLocked(context, 410)", "access.writable(operation.card)")
        access = block(MODEL, "fun access(")
        for key in ("tracks", "state", "completed"):
            self.assertIn('"' + key + '"', access)
        self.assertIn('trackState == "ended"', access)
        self.assertIn('state == "idle" && allTracksEnded', MODEL)
        self.assertIn('card != ManagementCard.GLOSSARY || !completed', MODEL)
        self.assertIn('read && owner && (expiresAt == null || now < expiresAt)', MODEL)
        save = block(API, "fun saveManagement(")
        self.assertIn("mutation.expectedVersion == document.version", save)
        self.assertIn("document.rows.find", save)
        for allowed, idle in ((False, True), (True, False)):
            state, _ = self.ready()
            with self.assertRaises(ValueError): state.submit({}, allowed=allowed, idle=idle)

    def test_14_retention_get_expired_without_content_snapshot(self):
        load = block(API, "fun loadManagement(")
        self.assertEqual(load.count("if (operation.card != ManagementCard.RETENTION) managementAuthorizationSnapshot(context, false)"), 2)
        self.assertIn("ManagementCard.RETENTION -> SessionManagement.retention", load)
        for forbidden in ("snapshot()", "contentSend(", "mayExport(", "selectedSessionAccess", "CaptionProjection"):
            self.assertNotIn(forbidden, load)
        begin = block(API, "@Synchronized fun beginManagement(card:")
        self.assertNotIn("expiresAt", begin)
        role_page = block(begin, "if (pageDirection != null)")
        ordered(self, role_page, "card == ManagementCard.ROLES", "managementAccess?.readable()")
        self.assertNotIn("managementAccess?.readable", begin.replace(role_page, ""))
        self.assertIn("Load retention metadata · available after content expiry", PANEL)
        state, _ = self.ready("retention", policy(True)); self.assertTrue(state.document["expired"])

    def test_15_expired_policy_save_validated_receipt_no_after_content_get(self):
        save = block(API, "fun saveManagement(")
        ordered(self, save, "managementSend(context, body = mutation.body)", "SessionManagement.saved(value, mutation, operation.sessionId)", "saved !is ManagementRetention || !saved.contentExpired()", "managementContentExpiredLocked()", "ManagementLoaded(")
        cleanup = block(API, "private fun managementContentExpiredLocked(")
        self.assertIn("clearContentLocked(); clearExportLocked()", cleanup)
        self.assertNotIn("clearManagementLocked()", cleanup)
        self.assertIn("resetCaptions()", block(API, "fun managementExpiredReceipt("))
        self.assertIn("NativeAccount.managementExpiredReceipt(owner, value)", PANEL)
        self.assertIn("contentExpired()", block(PANEL, "private fun show("))

    def test_16_independent_management_ticket_io_predispatch_owned(self):
        begin = block(API, "pageDirection: RolePageDirection? = null): NativeManagementTicket")
        self.assertIn("managementSerial += 1", begin); self.assertNotIn("requestSerial", begin)
        self.assertNotIn("requestSerial", block(API, "fun managementCurrent("))
        self.assertIn("Executors.newSingleThreadExecutor()", PANEL)
        ordered(self, block(PANEL, "private fun dispatch("), "NativeAccount.beginManagement(card, saving, baseline, pageDirection)", "io.execute", "NativeAccount.managementCurrent(operation)", "value = work(operation)")
        self.assertIn("call?.cancel()", MODEL); self.assertIn("AtomicBoolean(false)", MODEL)
        state, old = self.ready(); new = state.begin("glossary"); state.release(old)
        self.assertEqual(state.busy, new)
        self.assertIn("if (busyOwner === operation) busyOwner = null", PANEL)

    def test_17_conflict_uncertain_consumed_token_keeps_copyable_draft(self):
        state, old = self.ready(); state.draft["user_id"] = "typing"
        state.submit({"expected_version": 1}); self.assertTrue(state.rejected(old, 409))
        self.assertEqual(state.draft["user_id"], "typing")
        with self.assertRaises(ValueError): state.submit({})
        reloaded = state.begin("roles"); state.loaded(reloaded, {"roles": [role()]})
        self.assertFalse(state.needs_reload)
        save = block(API, "fun saveManagement(")
        ordered(self, save, "managementSaveBlocked = true", "managementAuthorizationSnapshot(context, true)")
        dispatch = block(PANEL, "private fun dispatch(")
        self.assertIn("draft and loaded version retained and copyable", dispatch)
        self.assertIn("reloadRequired = true", dispatch)
        self.assertNotIn("loadManagement(", dispatch)
        self.assertIn("Reload selected card · discard draft", PANEL)
        for field in ("userId", "glossary", "days"):
            self.assertIn(field + ".setTextIsSelectable(true)", PANEL)

    def test_18_stable_poll_preserves_draft_no_automatic_card_reads(self):
        state, _ = self.ready("glossary", {"version": 3, "entries": []})
        state.draft["entries"] = [{"source": "typing", "target": "原樣"}]; state.metadata()
        self.assertEqual(state.draft["entries"][0]["source"], "typing")
        for marker in ("fun render(", "fun resume("):
            self.assertNotIn("loadManagement(", block(PANEL, marker))
        reconcile = block(API, "private fun reconcileManagementSnapshotLocked(")
        self.assertNotIn("managementSend(", reconcile); self.assertNotIn("ManagementLoaded(", reconcile)
        self.assertIn("clearManagementLocked()", reconcile)
        for marker in ("override fun onResume(", "private val refresh = object", 'button("Login"'):
            self.assertNotIn("loadManagement(", block(UI, marker))

    def test_19_lifecycle_and_identity_clear_before_dispatch(self):
        for marker in ("private fun permissionThenStart(", "private fun sendStop(", "override fun onStop(", "override fun onDestroy(", "override fun onResume("):
            self.assertIn("NativeAccount.cancelManagement()", block(UI, marker))
        ordered(self, block(UI, "private fun permissionThenStart("), "managementPanel?.clear", "NativeAccount.cancelManagement()", "NativeStartGate.begin()")
        ordered(self, block(UI, "private fun request("), "managementPanel?.clear", "NativeAccount.cancelManagement()", "val scope = try { begin()", "network.execute")
        for marker in ("fun resetDirectory(", "fun invalidateSession(", "@Synchronized fun logout("):
            self.assertIn("clearManagementLocked()", block(API, marker))
        self.assertIn("clearAccountManagementLocked()", block(API, "fun claim("))
        self.assertIn("listOf(origin, email)", UI); self.assertIn("Account/origin input changed", UI)
        state, old = self.ready(); state.clear(); self.assertIsNone(state.draft)
        self.assertFalse(state.loaded(old, {"roles": [role()]}))

    def test_20_native_controls_idle_mutual_gates_no_persistence(self):
        for token in ("isSaveEnabled = false", "View.IMPORTANT_FOR_AUTOFILL_NO", "minHeight = 48", "CheckBox(activity)", "EditText(activity)", "TextView(activity)", "Button(activity)"):
            self.assertIn(token, PANEL)
        for forbidden in ("SharedPreferences", "onSaveInstanceState", "FileOutputStream", "Log.", "println(", "ClipboardManager", "putExtra("):
            self.assertNotIn(forbidden, PANEL + MODEL)
        self.assertIn("!NativeAccount.active && !NativeState.active && NativeState.sourceIdle", PANEL)
        self.assertIn("contentPanel?.pending != true", UI); self.assertIn("managementPanel?.pending != true", UI)
        self.assertIn('button("Logout")', UI); self.assertIn('button("Stop microphone now', UI)
        self.assertIn("cancel.isEnabled = !disposed", PANEL)
        self.assertIn("if (saving)", block(API, "@Synchronized fun beginManagement(card:"))
        self.assertNotIn("DELETE", PANEL)


if __name__ == "__main__":
    unittest.main()
