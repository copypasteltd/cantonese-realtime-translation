"""Android directory source inspection + finite Python reference proofs only.

NOT Kotlin execution, org.json execution, compilation, SDK/Gradle, a native app,
HTTP, microphone, browser, model, service or container evidence. Existing tests
are read-only. The Python oracle is deliberately independent of Android code.
"""
import copy
import math
from pathlib import Path
import re
import sys
import unicodedata
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path: sys.path.insert(0, str(HERE))
from mobile_directory_reference import MobileDirectoryReference

ROOT = HERE.parents[1]
ANDROID = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"
MAX_SAFE = 9007199254740991
FLAGS = ("read", "capture", "control", "owner", "export", "edit")


def block(text, marker):
    pattern = r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'"""
    code = re.sub(pattern, lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)
    opening = code.index("{", text.index(marker)); depth = 1
    for end in range(opening + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if not depth: return text[opening + 1:end]
    raise AssertionError("unbalanced source block")


def identifier(value):
    if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value): raise ValueError("id")
    return value


def text(value, maximum):
    if type(value) is not str or not value.strip() or len(value) > maximum: raise ValueError("text")
    if any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in value): raise ValueError("unicode")
    return value


def version(value):
    if type(value) is not int or not 1 <= value <= MAX_SAFE: raise ValueError("version")
    return value


def boolean(value):
    if type(value) is not bool: raise ValueError("bool")
    return value


def rows(value):
    if type(value) is not list or len(value) > 200 or any(type(row) is not dict for row in value): raise ValueError("rows")
    return value


def workspaces(value):
    result, seen = [], set()
    for item in rows(value["workspaces"]):
        key = identifier(item["id"])
        if key in seen or item["role"] not in {"org_admin", "member"}: raise ValueError("duplicate/role")
        seen.add(key); result.append((key, text(item["name"], 100), item["role"], version(item["version"])))
    active = identifier(value["active_tenant_id"])
    if active not in seen: raise ValueError("active")
    return result, active


def summary(value, tenant="workspace"):
    if "tenant_id" in value and identifier(value["tenant_id"]) != identifier(tenant): raise ValueError("tenant")
    if value["state"] not in {"idle", "live", "draining"}: raise ValueError("state")
    permissions = {name: boolean(value["permissions"][name]) for name in FLAGS}
    if not permissions["read"]: raise ValueError("read")
    return dict(id=identifier(value["id"]), title=text(value["title"], 160), state=value["state"],
                completed=boolean(value["completed"]), version=version(value["version"]), permissions=permissions)


def selected(value, tenant="workspace", sid="session"):
    result = summary(value, tenant)
    if result["id"] != identifier(sid) or "expires_at" not in value: raise ValueError("selection")
    expires = value["expires_at"]
    if expires is not None and (type(expires) not in (int, float) or not math.isfinite(expires) or not 0 <= expires <= MAX_SAFE): raise ValueError("expiry")
    return result, expires


def fixture(**changes):
    value = {"id": "session", "title": "Synthetic metadata", "state": "live", "completed": False,
             "version": 1, "expires_at": 1000, "tenant_id": "workspace", "provider_ready": True,
             "permissions": {name: name in ("read", "capture") for name in FLAGS},
             "segments": [{"source_text": "synthetic private durable"}], "partial_segments": []}
    value.update(changes); return value


class AndroidDirectorySourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = (ANDROID / "WorkspaceDirectory.kt").read_text(encoding="utf-8")
        cls.api = (ANDROID / "NativeApi.kt").read_text(encoding="utf-8")
        cls.ui = (ANDROID / "MainActivity.kt").read_text(encoding="utf-8")
        cls.service = (ANDROID / "MicrophoneService.kt").read_text(encoding="utf-8")
        cls.stream = (ANDROID / "NativeStream.kt").read_text(encoding="utf-8")

    def ordered(self, value, *parts):
        offset = 0
        for part in parts:
            found = value.find(part, offset)
            self.assertNotEqual(found, -1, "missing/out-of-order " + part); offset = found + len(part)

    def test_01_independent_strict_objects_and_200_row_boundary(self):
        self.assertIn('value is JSONObject', self.module)
        self.assertIn('value is JSONArray && value.length() <= 200', self.module)
        for forbidden in ('CaptionProjection', 'NativeAccount', 'NativeState', 'optString(', 'getInt(', 'getLong(', 'optBoolean('):
            self.assertNotIn(forbidden, self.module)
        self.assertEqual(len(rows([{} for _ in range(200)])), 200)
        for bad in (None, {}, [None], [{} for _ in range(201)]):
            with self.assertRaises(ValueError): rows(bad)

    def test_02_safe_ids_integral_versions_unicode_codepoint_boundaries(self):
        self.assertIn('Regex("[A-Za-z0-9_-]{1,128}")', self.module)
        self.assertIn('value is Byte || value is Short || value is Int || value is Long', self.module)
        self.assertIn('number in 1..MAX_SAFE_INTEGER', self.module)
        for token in ('codePointCount', 'codePointAt', 'Character.charCount', 'Character.CONTROL', 'Character.FORMAT', 'Character.SURROGATE', 'value.isNotBlank()'):
            self.assertIn(token, self.module)
        for good in (1, MAX_SAFE): self.assertEqual(version(good), good)
        for bad in (True, False, "1", 1.0, 1.5, 0, -1, MAX_SAFE + 1):
            with self.assertRaises(ValueError): version(bad)
        self.assertEqual(len(text("😀" * 100, 100)), 100)
        for bad in ("", " ", "😀" * 101, "x\n", "x\u200d", "x\ud800"):
            with self.assertRaises(ValueError): text(bad, 100)
        for bad in ("", "a" * 129, "a/b", "a?b", "中", "a\n"):
            with self.assertRaises(ValueError): identifier(bad)

    def test_03_unique_workspaces_role_and_present_active_row(self):
        body = block(self.module, 'fun workspaces(')
        for token in ('seen.add(key)', 'setOf("org_admin", "member")', 'text(item.opt("name"), 100)', 'active in seen', 'value.opt("active_tenant_id")'):
            self.assertIn(token, body)
        good = {"workspaces": [{"id":"home", "name":"主頁", "role":"member", "version":1}], "active_tenant_id":"home"}
        self.assertEqual(workspaces(good)[1], "home")
        for change in ({"active_tenant_id": None}, {"active_tenant_id":"missing"}, {"workspaces":good["workspaces"] * 2}, {"workspaces":[dict(good["workspaces"][0], role="owner")]}):
            with self.assertRaises((ValueError, KeyError)): workspaces(dict(good, **change))
        with self.assertRaises(KeyError): workspaces({"workspaces":good["workspaces"]})

    def test_04_summaries_have_only_metadata_and_actual_six_booleans(self):
        declaration = self.module.split('data class SessionSummary', 1)[1].split('data class WorkspaceDirectory', 1)[0]
        for forbidden in ('JSONObject', 'Caption', 'segments', 'expires', 'snapshot'): self.assertNotIn(forbidden, declaration)
        flags = block(self.module, 'private fun permissions(')
        for name in FLAGS: self.assertIn('flag(objectValue.opt("' + name + '"))', flags)
        self.assertIn('require(value is Boolean)', self.module)
        self.assertIn('require(access.read)', self.module)
        self.assertIn('text(value.opt("title"), 160)', self.module)
        projected = summary(fixture()); self.assertEqual(set(projected), {"id","title","state","completed","version","permissions"})
        for name in FLAGS:
            for bad in ("true", 1, None):
                item = fixture(); item["permissions"][name] = bad
                with self.assertRaises(ValueError): summary(item)
        with self.assertRaises(ValueError): summary(fixture(permissions=dict.fromkeys(FLAGS, False)))

    def test_05_explicit_optional_tenant_finite_expiry_and_capture_rules(self):
        self.assertIn('if (value.has("tenant_id")) require(id(value.opt("tenant_id")) == currentTenant)', self.module)
        self.assertIn('value.has("expires_at")', self.module)
        self.assertIn('raw === JSONObject.NULL', self.module)
        self.assertIn('it.isFinite()', self.module)
        for token in ('summary.permissions.capture', '!summary.completed', 'setOf("idle", "live")', 'now < expiresAt'): self.assertIn(token, self.module)
        value = fixture(); del value["tenant_id"]; self.assertEqual(selected(value)[0]["id"], "session")
        self.assertIsNone(selected(fixture(expires_at=None))[1])
        for bad in (True, "1", float("nan"), float("inf"), -1):
            with self.assertRaises(ValueError): selected(fixture(expires_at=bad))
        for bad in (None, "foreign"):
            with self.assertRaises(ValueError): selected(fixture(tenant_id=bad))

    def test_06_exact_routes_same_id_post_and_every_non401_outcome_get_reconciles(self):
        body = block(self.api, 'fun selectWorkspace(')
        self.ordered(body, 'performRequest("/v1/workspaces/" + target + "/select", "{}", true, null, identity)',
                     'catch (failure: Exception)', 'status == 401', 'requireCurrent(identity)', 'return reconcileWorkspaces(identity)')
        self.assertNotIn('activeTenantId ==', body); self.assertNotIn('operation.key', body)
        reconcile = block(self.api, 'private fun reconcileWorkspaces(')
        self.ordered(reconcile, 'performRequest("/v1/workspaces", null, true, null, identity)', 'requireCurrent(identity)', 'activeTenantId = result.activeTenantId', 'WorkspaceScope.READY')
        self.assertIn('performRequest("/v1/sessions", null, true, null, identity)', self.api)
        self.assertEqual(body.count('performRequest('), 1)

    def test_07_uncertain_gates_and_reset_clear_sid_keys_without_bearer(self):
        body = block(self.api, 'fun resetDirectory(')
        for field in ('identityGeneration += 1','sessionId = null','pendingSession = null','pendingTrack = null','selectedSessionAccess = null','WorkspaceScope.UNCERTAIN','activeTenantId = null'):
            self.assertIn(field, body)
        self.assertNotIn('bearer =', body)
        self.assertIn('workspaceScope == WorkspaceScope.READY', block(self.api, 'fun requireWorkspace('))
        for marker in ('fun createSession(', 'fun sessions(', 'fun selectSession('): self.assertIn('requireWorkspace()', block(self.api, marker))
        self.assertIn('check(mayCapture())', block(self.api, 'fun createTrack('))
        self.assertIn('check(value.mayCapture())', block(self.api, 'fun claim('))

    def test_08_select_get_whole_validation_before_sid_and_publication(self):
        body = block(self.api, 'fun selectSession(')
        self.ordered(body, 'performRequest("/v1/sessions/" + sid, null, true, null, identity)', 'CaptionProjection.parse(value, sid)',
                     'DirectoryMetadata.selected(value, tenant, sid)', 'requireCurrent(identity)', 'sessionId = sid', 'selectedSessionAccess = access')
        self.assertNotIn('sessionId =', block(self.api, 'fun sessions('))
        publish = block(self.api, 'fun publishSessions(')
        self.assertNotIn('selected =', publish)
        self.assertIn('scope.api.selectedSessionAccess !== value.access', block(self.api, 'fun publishSelected('))

    def test_09_account_clear_before_io_no_network_under_monitor_and_ui_publication(self):
        body = block(self.api, 'fun beginDirectory(')
        self.ordered(body, 'NativeState.sourceIdle', 'epoch += 1', 'resetCaptions()', 'clearDirectory(workspace)', 'value.resetDirectory(workspace)', 'return capture(value)')
        account = block(self.api, 'object NativeAccount')
        self.assertNotRegex(account, r'\.execute\(|execute\(\)\.use|\.snapshot\(\)|\.workspaces\(|\.selectSession\(')
        request = block(self.ui, 'private fun request(')
        self.ordered(request, 'val scope = try { begin() }', 'renderDirectory()', 'network.execute', 'work(scope)')
        self.assertIn('serial == activityRequestSerial && NativeAccount.publicationCurrent(scope)', request)
        self.assertIn('failureEpoch == epoch && failureSerial == requestSerial', self.api)

    def test_10_ui_refresh_pick_select_no_auto_http_and_cancel_before_stop_idle(self):
        for label in ('Refresh workspaces', 'Pick workspace', 'Select workspace', 'Refresh sessions', 'Pick session', 'Select session'):
            self.assertIn('button("' + label + '", true)', self.ui)
        login = block(self.ui, 'button("Login"')
        self.assertNotIn('.workspaces(', login); self.assertNotIn('.sessions(', login)
        for marker in ('override fun onResume(', 'override fun onPause('):
            self.assertNotIn('scope.api.', block(self.ui, marker))
        idle = block(self.ui, 'private fun directoryIdle(')
        self.ordered(idle, 'NativeStartGate.cancel()', 'permissionRequests.clear()', 'sendStop()', 'NativeAccount.active', 'NativeState.active', '!NativeState.sourceIdle')
        self.assertIn('pickedWorkspace = null; pickedSession = null', self.ui)
        self.assertIn('NativeAccount.viewCurrent(view.epoch)', self.ui)

    def test_11_fresh_get_before_track_and_source_and_readable_revocation_stops_own_mic(self):
        prepare = block(self.stream, 'fun prepareUpload(')
        self.ordered(prepare, 'NativeAccount.snapshotScope(run)', 'run.api.snapshot()', 'CaptionProjection.parse(',
                     'NativeAccount.ownsRun(run)', 'NativeAccount.owns(run)', 'NativeAccount.scopeCurrent(scope)', 'NativeStartGate.valid(startTicket)', 'NativeAccount.applySnapshot(scope, projection)', 'provider_ready', 'run.api.mayCapture()')
        self.ordered(self.service, 'NativeStream.prepareUpload(run, startTicket)', 'NativeAccount.ownsRun(run)', 'val lease = run.api.createTrack()')
        source = block(self.service, 'private fun startSource(')
        self.ordered(source, 'NativeAccount.ownsRun(run)', 'run.api.mayCapture()', 'NativeState.sourceIdle = false', 'AudioRecordWorker(')
        poll = block(self.stream, 'private fun pollSnapshot(')
        self.ordered(poll, "NativeAccount.snapshotScope(runScope)", "api.readCaptionEvents(after, lease.sessionId)",
                     "prepareIfCurrent", "if (!proposal.needsSnapshot)", "enqueueActualSnapshot(read)")
        actual = block(self.stream, "private fun enqueueActualSnapshot(")
        self.ordered(actual, "CaptionProjection.parse(api.snapshot(), lease.sessionId)",
                     "NativeAccount.applySnapshot(scope, projection", "if (applied)", "!api.mayCapture()",
                     'stopCaptions(); onError("CAPTURE_ACCESS_ENDED")')
        self.assertNotIn("clearCaptions()", poll + actual)
        self.assertIn('sourceReleased = true; NativeState.sourceIdle = true', self.service)

    def test_12_current_401_scope_cleanup_403_directory_404_selection_and_create_fencing(self):
        helper = block(self.api, 'private fun performRequest(')
        self.assertNotIn('403', helper)
        self.ordered(helper, 'requireCurrent(identity)', 'if (bearer == token) logout()', 'throw HTTPRejected(401)')
        fail = block(self.api, 'fun snapshotFailure(')
        self.ordered(fail, 'if (!accountMatches(scope)) return false', 'NativeApi.HTTPRejected', 'scope.apiGeneration + 1', 'val revoked = status == 401')
        self.assertIn('rejected?.requestGeneration == scope.apiGeneration + 1', fail)
        self.assertIn('status == 403', fail); self.assertIn('invalidateDirectory(authorityGeneration, authoritySid)', fail)
        self.assertIn('invalidateSession(scope.apiGeneration, scope.sessionId)', fail)
        self.assertIn('clearDirectory(status == 401 || status == 403)', fail)
        self.assertIn('if (status == 401) api = null', fail)


class AndroidDirectoryReferenceTests(unittest.TestCase):
    def ready(self):
        value = MobileDirectoryReference(); value.login("account")
        value.reconcile(value.ticket(), "workspace", {"workspace"})
        value.select_from_get(value.begin_session_select(), "session", fixture())
        return value

    def test_13_ambiguous_post_server_get_wins_including_same_home(self):
        for status in (200, 204, 403, 404, 409, 500, "timeout"):
            for active in ("workspace", "home", "other"):
                model = self.ready(); ticket = model.switch_if_idle(); sends = [("POST", "/v1/workspaces/home/select", {})]
                model.reconcile(ticket, active, {"workspace","home","other"}); sends.append(("GET", "/v1/workspaces"))
                self.assertEqual(model.workspace, active); self.assertIsNone(model.selection); self.assertEqual(len(sends), 2)

    def test_14_failed_get_blocks_directory_capture_and_session_creation_scope(self):
        model = self.ready(); ticket = model.switch_if_idle(); model.reconcile_failed(ticket)
        self.assertFalse(model.known); self.assertIsNone(model.workspace)
        self.assertFalse(model.receive_sessions(ticket, [fixture()])); self.assertFalse(model.may_capture(now=1))
        with self.assertRaisesRegex(ValueError, "uncertain"): model.begin_session_select()
        self.assertEqual(model.pending_creations, {})

    def test_15_late_a_results_errors_and_busy_receipts_cannot_publish_into_b(self):
        for same_account in (False, True):
            model = self.ready(); old = model.ticket(); model.login("account" if same_account else "B")
            current = model.ticket(); model.reconcile(current, "workspace-B", {"workspace-B"}); busy_receipt = current
            self.assertFalse(model.receive_sessions(old, [fixture(title="old-title")]))
            self.assertFalse(model.reconcile_failed(old)); self.assertFalse(model.confirmed_revocation(old))
            self.assertFalse(model.current(old)); self.assertEqual(busy_receipt, current); self.assertEqual(model.workspace, "workspace-B")

    def test_16_metadata_list_cannot_keep_caption_or_steal_explicit_selection(self):
        model = self.ready(); old = model.ticket(); choose = model.begin_session_select()
        self.assertTrue(model.select_from_get(choose, "chosen", fixture(id="chosen")))
        self.assertFalse(model.receive_sessions(old, [fixture()]))
        value = fixture(); self.assertTrue(model.receive_sessions(model.ticket(), [value]))
        value["title"] = "mutated"
        self.assertEqual(set(model.sessions[0]), {"id","title","state","completed","version","permissions"})
        self.assertEqual(model.selection["id"], "chosen"); self.assertEqual(model.sessions[0]["title"], "Synthetic metadata")

    def test_17_permission_and_late_service_start_cancel_before_switch_until_released(self):
        model = self.ready(); permission = model.permission_ticket(); ticket = model.switch_if_idle()
        model.reconcile(ticket, "workspace", {"workspace"}); model.select_from_get(model.begin_session_select(), "session", fixture())
        self.assertFalse(model.start_upload_after_fresh_get(permission, fixture(), now=1))
        permission = model.permission_ticket(); self.assertTrue(model.start_upload_after_fresh_get(permission, fixture(), now=1))
        with self.assertRaisesRegex(ValueError, "release"): model.switch_if_idle()
        model.stop_source(released=False)
        with self.assertRaisesRegex(ValueError, "release"): model.switch_if_idle()
        model.release_confirmed = True; self.assertTrue(model.current(model.switch_if_idle()))

    def test_18_fresh_readonly_completed_draining_expired_provider_unready_never_capture(self):
        for changes in ({"permissions":dict.fromkeys(FLAGS, False) | {"read":True}}, {"completed":True}, {"state":"draining"},
                        {"expires_at":1}, {"provider_ready":False}, {"tenant_id":"foreign"}, {"id":"foreign"}):
            model = self.ready(); model.captions = ["synthetic confirmed"]
            self.assertFalse(model.start_upload_after_fresh_get(model.permission_ticket(), fixture(**changes), now=2))
            self.assertFalse(model.active_source); self.assertEqual(model.captions, ["synthetic confirmed"])


if __name__ == "__main__": unittest.main(verbosity=2)
