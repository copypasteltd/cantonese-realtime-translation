"""Twenty Android source/finite-reference cases; no Kotlin, Android, HTTP, audio or native execution.

Both capture_gate_reference and native_gate_reference are imported read-only. Source assertions
bind the finite requirements to the actual model/API/panel, not to an Android runtime claim.
"""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import re
import unittest

from capture_gate_reference import MAX_SAFE, CaptureGateReference, can_capture, capture_paused, document
from native_gate_reference import NativeGateLifecycle
from test_auth_revocation_cleanup import block

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"
MODEL = (BASE / "CaptureGate.kt").read_text(encoding="utf-8")
API = (BASE / "NativeApi.kt").read_text(encoding="utf-8")
PANEL = (BASE / "CaptureGatePanel.kt").read_text(encoding="utf-8")
UI = (BASE / "MainActivity.kt").read_text(encoding="utf-8")
ACCOUNT = API[API.index("object NativeAccount {"):]
LIMIT = 128 * 1024


def policy(paused=False, version=0):
    return dict(session_id="session", paused=paused, version=version, scope="new_tracks_only",
                requires_explicit_start=True, applies_after_all_tracks_ended=True)


def ordered(test, source, *parts):
    position = 0
    for part in parts:
        found = source.find(part, position)
        test.assertGreaterEqual(found, 0, "missing/out-of-order " + part)
        position = found + len(part)


def bounded_json(payload, mime="application/json; charset=utf-8", encoding="identity", length=None, reported=-1):
    """Finite in-memory response oracle only. Never opens an HTTP connection."""
    parts = [part.strip().lower() for part in mime.split(";")]
    if parts[0] != "application/json" or len(parts) > 2 or (len(parts) == 2 and parts[1] not in {"charset=utf-8", 'charset="utf-8"'}):
        raise ValueError("mime")
    if encoding not in (None, "identity") or reported < -1 or reported > LIMIT:
        raise ValueError("encoding/length")
    if length is not None and (not re.fullmatch(r"0|[1-9][0-9]{0,15}", length, re.ASCII) or int(length) > LIMIT):
        raise ValueError("declared length")
    result = bytearray()
    source = BytesIO(payload)
    while chunk := source.read(8192):
        if len(chunk) > LIMIT - len(result):
            raise ValueError("size")
        result.extend(chunk)
    if length is not None and int(length) != len(result) or reported != -1 and reported != len(result):
        raise ValueError("length mismatch")
    value = json.loads(result.decode("utf-8", errors="strict"))
    if type(value) is not dict:
        raise ValueError("object")
    return value


class AndroidGateControlsTests(unittest.TestCase):
    def ready(self, paused=False, version=0):
        state = NativeGateLifecycle(); state.login(); ticket = state.begin()
        self.assertTrue(state.accept(ticket, policy(paused, version)))
        state.finish(ticket)
        return state, state.loaded

    def test_01_exact_six_fields_no_missing_extra_alias(self):
        self.assertEqual(document(policy(), "session"), policy())
        for key in policy():
            bad = policy(); del bad[key]
            with self.subTest(key=key), self.assertRaises(ValueError): document(bad, "session")
        for bad in (policy() | {"owner": True}, policy() | {"scope": "live_pause"}, policy() | {"requires_explicit_start": 1}):
            with self.assertRaises(ValueError): document(bad, "session")
        self.assertIn("value.keys().asSequence().toSet() == keys", block(MODEL, "fun document("))
        self.assertIn("require(explicit && ended)", MODEL)

    def test_02_actual_boolean_actual_int_and_safe_zero_max(self):
        for value in (0, MAX_SAFE):
            self.assertEqual(document(policy(version=value), "session")["version"], value)
        for value in (-1, MAX_SAFE + 1, True, "0", 0.0, None):
            with self.subTest(value=value), self.assertRaises(ValueError): document(policy(version=value), "session")
        for value in (0, 1, "false", None):
            with self.assertRaises(ValueError): document(policy(paused=value), "session")
        self.assertIn("value is Int || value is Long", block(MODEL, "private fun integer("))
        self.assertIn("it in 0..maximum", MODEL); self.assertIn("value is Boolean", block(MODEL, "private fun flag("))
        for coercion in ("getBoolean(", "getInt(", "getLong(", "optBoolean(", "optLong("):
            self.assertNotIn(coercion, MODEL)

    def test_03_safe_sid_and_redacted_tenant_omission_present_mismatch(self):
        for bad in ("other", "../x", "x/y", "é", "", "a" * 129):
            with self.assertRaises(ValueError): document(policy(), bad)
        access = block(MODEL, "fun access(")
        self.assertIn('if (value.has("tenant_id")) require(id(value.opt("tenant_id")) == tenant)', access)
        self.assertIn('require(id(value.opt("id")) == id(sid))', access)
        directory = (BASE / "WorkspaceDirectory.kt").read_text(encoding="utf-8")
        self.assertIn('if (value.has("tenant_id")) require(id(value.opt("tenant_id")) == currentTenant)', directory)

    def test_04_controller_read_control_not_owner_or_model_readiness(self):
        access = block(MODEL, "fun access(")
        for key in ('permissions.opt("read")', 'permissions.opt("control")'):
            self.assertIn(key, access)
        self.assertNotIn('"owner"', access)
        self.assertIn("read && control", MODEL)
        gate = block(API, "private fun gateSend(") + block(API, "fun loadGate(")
        for forbidden in ("ownerRead", "snapshot(", "CaptionProjection", "provider", "health", "performRequest("):
            self.assertNotIn(forbidden, gate)
        state, loaded = self.ready(); state.confirmed = True
        self.assertIsNotNone(state.submit(loaded, True, read=True, control=True))
        for flags in ({"read": False}, {"control": False}):
            state, loaded = self.ready(); state.confirmed = True
            with self.assertRaises(ValueError): state.submit(loaded, True, **flags)

    def test_05_stop_first_idle_all_ended_completed_expiry_freshness(self):
        for flags in ({"idle": False}, {"all_ended": False}, {"completed": True}):
            state, loaded = self.ready(); state.confirmed = True
            with self.assertRaises(ValueError): state.submit(loaded, True, **flags)
        self.assertIn('state == "idle" && !completed && allTracksEnded', MODEL)
        self.assertIn("in 0..15_000L", MODEL); self.assertIn("now < expiresAt", MODEL)
        self.assertIn('ended = ended && status == "ended"', MODEL)
        self.assertIn("Completed sessions are read-only", PANEL)
        source = CaptureGateReference(); source.load(); source.confirmed = True
        with self.assertRaises(ValueError): source.submit(True, expired=True)

    def test_06_opaque_object_scope_and_maximum_lifetime_before_nonce(self):
        state, baseline = self.ready(); state.confirmed = True
        with self.assertRaises(ValueError): state.submit(deepcopy(baseline), True)
        self.assertIs(state.loaded, baseline); self.assertIsNone(state.busy)
        with self.assertRaises(ValueError): state.submit(baseline, True, now=1300)
        self.assertIn("300_000L", MODEL); self.assertIn("minOf(300_000L, expiryRemaining)", MODEL)
        source = block(API, "@Synchronized fun beginGate(saving:")
        ordered(self, source, "!gateCanSave(loaded)", "gateContext?.operation?.cancel()", "gateContext = GateContext")
        saveable = API[API.index("@Synchronized fun gateCanSave(loaded:"):API.index("@Synchronized fun gatePrivateAllowed")]
        for item in ("it.loaded === loaded", "it.credential == credentialGeneration", "it.token == bearer", "it.generation == identityGeneration", "loaded.tenantId == activeTenantId"):
            self.assertIn(item, saveable)

    def test_07_distinct_action_confirmation_noop_and_version_overflow(self):
        state, loaded = self.ready(); state.confirmed = True
        with self.assertRaises(ValueError): state.submit(loaded, False)
        self.assertEqual(state.posts, [])
        state, loaded = self.ready(version=MAX_SAFE); state.confirmed = True
        with self.assertRaises(ValueError): state.submit(loaded, True)
        mutation = block(MODEL, "fun mutation(")
        for part in ("require(confirmed", "paused != loaded.document.paused", "loaded.document.version <= MAX_EXPECTED_VERSION"):
            self.assertIn(part, mutation)
        self.assertIn("confirmation.isChecked = false", PANEL)
        self.assertIn("if (action != next)", PANEL)

    def test_08_utf8_4096_actual_post_preflight_consumed_before_single_dispatch(self):
        state, loaded = self.ready(); state.confirmed = True; state.submit(loaded, True)
        self.assertEqual(state.posts, [dict(expected_version=0, paused=True, confirmed=True)])
        self.assertTrue(loaded["consumed"])
        with self.assertRaises(ValueError): state.submit(loaded, True)
        mutation = block(MODEL, "fun mutation(")
        for part in ('.put("expected_version", loaded.document.version)', '.put("paused", paused)', '.put("confirmed", true)', 'toByteArray(Charsets.UTF_8)', "body.size <= MAX_REQUEST_BYTES"):
            self.assertIn(part, mutation)
        self.assertIn("const val MAX_REQUEST_BYTES = 4096", MODEL)
        ordered(self, block(API, "fun saveGate("), "mutation.body.size <= CaptureGate.MAX_REQUEST_BYTES", "gateSaveBlocked = true", "gateSend(context, mutation.body)")

    def test_09_dedicated_stream_128k_unknown_length_and_exact_bound(self):
        exact = b'{"x":"' + b'x' * (LIMIT - 8) + b'"}'
        self.assertEqual(len(exact), LIMIT)
        self.assertEqual(len(bounded_json(exact)["x"]), LIMIT - 8)
        with self.assertRaises(ValueError): bounded_json(exact + b" ")
        reader = block(MODEL, "fun readJSON(")
        for part in ("const val MAX_BYTES = 128 * 1024", "MAX_BYTES - count", "ByteArray(8192)", "body.byteStream()", "buffer.fill(0)", "chunk.fill(0)"):
            self.assertIn(part, MODEL if part.startswith("const") else reader)
        self.assertIn("1048576", block(API, "private fun performRequest("))

    def test_10_mime_identity_length_utf8_and_whole_json_fail_closed(self):
        self.assertEqual(bounded_json(b"{}", length="2", reported=2), {})
        for payload, kwargs in ((b'{}', {"mime": "text/plain"}), (b'{}', {"encoding": "gzip"}), (b'{}', {"length": "02"}), (b'{}', {"length": "3"}), (b'{}', {"reported": 3}), (b'{"x":"\xff"}', {}), (b'{}{}', {}), (b'[]', {})):
            with self.subTest(kwargs=kwargs), self.assertRaises((ValueError, UnicodeError)): bounded_json(payload, **kwargs)
        reader = block(MODEL, "fun readJSON(")
        for part in ('header("Content-Type", true)', 'header("Content-Encoding")', 'header("Content-Length")', "values.size <= 1", "CodingErrorAction.REPORT", "tokener.nextClean()", "declared == count.toLong()", "reported == count.toLong()"):
            self.assertIn(part, reader)
        self.assertNotIn(".string()", reader)

    def test_11_fixed_gate_route_no_preflight_retry_generic_transport(self):
        send = block(API, "private fun gateSend(")
        self.assertIn('"/v1/sessions/" + CaptureGate.id(context.operation.sessionId) + "/capture-gate"', send)
        self.assertIn("gateTransport.newCall", send); self.assertEqual(send.count("call.execute()"), 1)
        for forbidden in ("Idempotency-Key", "addQueryParameter", "snapshot()", "performRequest(", "transport.newCall", "Thread.sleep"):
            self.assertNotIn(forbidden, send)
        config = API[API.index("private val gateTransport"):API.index("private fun clearGateResourceLocked")]
        for part in ("retryOnConnectionFailure(false)", "readTimeout(15, TimeUnit.SECONDS)", "callTimeout(20, TimeUnit.SECONDS)"):
            self.assertIn(part, config)
        ordered(self, send, "body.size <= CaptureGate.MAX_REQUEST_BYTES", "Request.Builder()", "call.execute()")

    def test_12_current_401_credential_before_resource_cancel_body_old_account_safe(self):
        state, _ = self.ready(); old = state.begin(); state.clear()
        self.assertTrue(state.denied(old, 401))
        state, _ = self.ready(); old = state.begin(); state.select(sid="new")
        self.assertTrue(state.denied(old, 401))
        state, _ = self.ready(); old = state.begin(); state.login()
        self.assertFalse(state.denied(old, 401))
        source = block(API, "private fun gateSend("); source = source[source.index("call.execute()") :]
        ordered(self, source, "requireGateCredential(context)", "response.code == 401", "logout()", "failure.clearedCredential", "requireGateIdentity(context)", "requireGateCurrent(context)", "CaptureGate.readJSON")
        credential = block(API, "private fun requireGateCredential(")
        self.assertIn("credentialGeneration == context.credential && bearer == context.token", credential)
        for part in ("sessionId", "activeTenantId", "cancelled", "nonce", "identityGeneration"):
            self.assertNotIn(part, credential)

    def test_13_fullresource_403_404_410_before_self_cancel_markers_survive_parent(self):
        for status in (403, 404, 410):
            state, _ = self.ready(); old = state.begin(); state.clear()
            self.assertTrue(state.denied(old, status))
            state, _ = self.ready(); old = state.begin(); state.select(sid="new")
            self.assertFalse(state.denied(old, status))
        send = block(API, "private fun gateSend("); source = send[send.index("call.execute()") :]
        ordered(self, source, "requireGateIdentity(context)", "response.code in setOf(403, 404, 410)", "failure.clearedGeneration = identityGeneration", "requireGateCurrent(context)")
        failure = block(ACCOUNT, "fun gateFailure(")
        ordered(self, failure, "gateCredentialRevoked(rejected)", "epoch != ticket.epoch", "rejected.tenantId == ticket.operation.tenantId", "gateResourceCleared(rejected)", "gateFailureTicket = ticket")
        for forbidden in ("gateCurrent(ticket)", "gateSerial ==", "cancelled.get()", "gateCanSave("):
            self.assertNotIn(forbidden, failure)
        dispatch = block(PANEL, "private fun dispatch(")
        ordered(self, dispatch[dispatch.index("ui.post") :], "gateFailureCurrent(operation)", "nonce != uiNonce")

    def test_14_success_verified_plusone_target_not_request_echo(self):
        state, loaded = self.ready(); state.confirmed = True; ticket = state.submit(loaded, True)
        for bad in (policy(True, 0), policy(False, 1), policy(True, 2), policy(True, 1) | {"session_id": "other"}):
            with self.assertRaises(ValueError): state.saved(ticket, loaded, True, bad)
        self.assertTrue(state.saved(ticket, loaded, True, policy(True, 1)))
        saved = block(MODEL, "fun saved(")
        self.assertIn("receipt.version == mutation.expectedVersion + 1 && receipt.paused == mutation.paused", saved)
        ordered(self, block(API, "fun saveGate("), "CaptureGate.saved(gateSend", "needsFreshCapture = true", "return CaptureGateLoaded")

    def test_15_conflict_uncertain_success_all_frozen_until_explicit_load(self):
        oracle = CaptureGateReference(); oracle.load(); oracle.confirmed = True; oracle.version += 1
        with self.assertRaises(ValueError): oracle.submit(True)
        self.assertTrue(oracle.blocked); self.assertEqual(len(oracle.posts), 1)
        oracle.load(); oracle.confirmed = True; oracle.submit(True)
        self.assertTrue(oracle.blocked)
        save = block(API, "fun saveGate(")
        self.assertNotIn("gateSaveBlocked = false", save)
        self.assertIn("gateSaveBlocked = false", block(API, "fun loadGate("))
        self.assertIn("reloadRequired = saved", block(PANEL, "private fun show("))
        dispatch = block(PANEL, "private fun dispatch(")
        self.assertIn("if (saving) { reloadRequired = true; confirmation.isChecked = false }", dispatch)
        self.assertIn("CaptureGateError.CONFLICT", block(API, "private fun gateSend("))

    def test_16_resume_never_grants_capture_and_real_get_fenced_refresh_only(self):
        state, loaded = self.ready(paused=True, version=3); state.capture_fresh = True; state.confirmed = True
        ticket = state.submit(loaded, False); self.assertTrue(state.saved(ticket, loaded, False, policy(False, 4)))
        self.assertFalse(state.capture_fresh); state.refresh_capture(True); self.assertTrue(state.capture_fresh)
        self.assertIn("permissions = access.summary.permissions.copy(capture = false)", API)
        self.assertIn("!needsFreshCapture && workspaceScope", API)
        reset = block(API, "private fun acceptCaptureSnapshotLocked(")
        self.assertIn("if (fence == captureAuthorityFence) needsFreshCapture = false", reset)
        snapshot = block(API, "fun snapshot()")
        ordered(self, snapshot, "val captureFence", "performRequest(", "DirectoryMetadata.selected", "acceptCaptureSnapshotLocked(access, captureFence)")
        self.assertNotIn("capture = true", block(API, "fun saveGate("))
        self.assertIn("needsFreshCapture = true", block(ACCOUNT, "fun gateSaved("))
        self.assertIn("if (scope.api.captureAuthorityFresh()) needsFreshCapture = false", block(ACCOUNT, "fun applySnapshot("))
        self.assertIn("NativeAccount.captureReady()", UI)
        snap = dict(capture_paused=True, permissions=dict(read=True, capture=True), completed=False, state="idle", expires_at=None)
        self.assertFalse(can_capture(snap)); self.assertFalse(capture_paused({}))

    def test_17_independent_view_ticket_operation_poll_never_rebases_draft(self):
        for part in ("class NativeGateTicket", "class NativeGateView", "class CaptureGateOperation", "UUID.randomUUID()"):
            self.assertIn(part, MODEL)
        current = block(ACCOUNT, "fun gateCurrent(")
        for forbidden in ("requestSerial", "accountMatches(", "contentSerial", "managementSerial", "loginSerial"):
            self.assertNotIn(forbidden, current)
        reconcile = block(API, "private fun reconcileGateSnapshotLocked(")
        self.assertNotIn("gateBaseline =", reconcile); self.assertNotIn("loadGate(", reconcile)
        render = block(PANEL, "fun render(")
        for forbidden in ("loadGate(", "dispatch(", "action = value", "show("):
            self.assertNotIn(forbidden, render)
        self.assertIn("readable()", reconcile)

    def test_18_reciprocal_busy_interlocks_popup_and_queued_owned_dispatch(self):
        constructor = UI[UI.index("gatePanel = CaptureGatePanel"):UI.index("state = TextView", UI.index("gatePanel = CaptureGatePanel"))]
        for part in ("!busy", "!logoutPending", "exportBusyOwner == null", "contentPanel?.pending != true", "managementPanel?.pending != true", "loginPanel?.pending != true"):
            self.assertIn(part, constructor)
        for marker in ("private fun request(", "private fun permissionThenStart(", "private fun exportTranscript(", "private fun saveExportCopy(", "private fun directoryIdle(", "private fun pickExportFormat(", "private fun pickExportEdition("):
            self.assertIn("NativeAccount.gatePending()", block(UI, marker))
        for marker in ("fun beginContent(", "fun beginManagement(", "fun beginLogins(", "fun beginExport(", "fun beginDirectory(", "fun beginSessions(", "fun beginLogin(", "fun claim("):
            self.assertIn("check(!gatePending())", block(ACCOUNT, marker))
        ordered(self, block(PANEL, "private fun dispatch("), "io.execute", "NativeAccount.gateCurrent(operation)", "operation.api.saveGate")
        self.assertIn("if (gateBusyTicket === ticket) gateBusyTicket = null", block(ACCOUNT, "fun finishGate("))
        self.assertIn("sourceButtons.forEach { it.isEnabled = gateIdle", UI)
        self.assertIn("listOf(origin, email, password).forEach { it.isEnabled = gateIdle", UI)

    def test_19_start_stop_background_logout_clear_before_any_dispatch(self):
        ordered(self, block(UI, "private fun permissionThenStart("), "gatePanel?.clear", "NativeAccount.cancelGate()", "NativeStartGate.begin()", "requestPermission(")
        ordered(self, block(UI, "private fun sendStop("), "gatePanel?.clear", "NativeAccount.cancelGate()", "startService(")
        ordered(self, block(UI, "override fun onStop()"), "gatePanel?.stop()", "NativeAccount.cancelGate()", "super.onStop()")
        logout = UI[UI.index('button("Logout")'):UI.index("addTranscriptExport(column)")]
        ordered(self, logout, "gatePanel?.clear", "NativeAccount.cancelGate()", "sendStop()")
        for marker in ("fun stop()", "fun resume()", "fun clear("):
            self.assertNotIn("loadGate(", block(PANEL, marker))
        self.assertIn("Cancel/Logout/Stop", PANEL)

    def test_20_plain_native_memory_only_controls_no_auto_audio_or_new_privilege(self):
        for part in ("TextView(activity)", "Spinner(activity)", "CheckBox(activity)", "minHeight = 48", "isSaveEnabled = false", "IMPORTANT_FOR_AUTOFILL_NO", "setTextIsSelectable(true)"):
            self.assertIn(part, PANEL)
        self.assertIn("NEW TRACK admission", PANEL); self.assertIn("explicit Start still required", PANEL)
        for forbidden in ("WebView", "SharedPreferences", "Clipboard", "requestPermissions(", "startService(", "startForegroundService(", "createTrack(", "NativeStartGate.begin()", "Log.", "failure.message"):
            self.assertNotIn(forbidden, PANEL + MODEL)
        for source in (MODEL, PANEL, UI, API):
            self.assertNotIn("\x00", source)
        self.assertNotIn("loadGate(", block(PANEL, "fun resume()"))
        self.assertIn("not compiled/device tested", UI)


if __name__ == "__main__":
    unittest.main()
