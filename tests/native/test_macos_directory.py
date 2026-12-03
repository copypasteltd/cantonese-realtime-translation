"""Offline source assertions + an independent Python directory reference ONLY.

Does not execute Swift/JSONDecoder, compile an app, run XCTest, use a native SDK,
open audio, contact HTTP, launch a browser/service/model or run a container.
Passing this suite is not native build, decoder, microphone or runtime evidence.
"""
from copy import deepcopy
from pathlib import Path
import re
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "apps/macos/Sources"
DIRECTORY = (SOURCES / "WorkspaceDirectory.swift").read_text(encoding="utf-8")
API = (SOURCES / "NativeAPI.swift").read_text(encoding="utf-8")
MODEL = (SOURCES / "WorkspaceModel.swift").read_text(encoding="utf-8")
APP = (SOURCES / "App.swift").read_text(encoding="utf-8")
SAFE_MAX = 9_007_199_254_740_991
SCOPES = ("read", "capture", "control", "owner", "export", "edit")


def section(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start))]


def identifier(value):
    if type(value) is not str or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value) is None:
        raise ValueError("identifier")
    return value


def text(value, maximum):
    if type(value) is not str or not value.strip() or len(value) > maximum:
        raise ValueError("text")
    if any(unicodedata.category(ch) in {"Cc", "Cf", "Cs"} for ch in value):
        raise ValueError("text")
    return value


def version(value):
    if type(value) is not int or not 1 <= value <= SAFE_MAX:
        raise ValueError("version")
    return value


def tenant(value, selected):
    identifier(selected)
    if "tenant_id" in value and identifier(value["tenant_id"]) != selected:
        raise ValueError("tenant")
    return {"tenant_id": value["tenant_id"]} if "tenant_id" in value else {}


def rows(value):
    if type(value) is not list or len(value) > 200:
        raise ValueError("rows")
    return value


def workspaces(value):
    result, seen = [], set()
    for row in rows(value["workspaces"]):
        row_id = identifier(row["id"])
        if row_id in seen or row["role"] not in {"member", "org_admin"}:
            raise ValueError("workspace")
        seen.add(row_id)
        result.append(dict(id=row_id, name=text(row["name"], 100), role=row["role"], version=version(row["version"])))
    active = identifier(value["active_tenant_id"])
    if active not in seen:
        raise ValueError("active")
    return dict(workspaces=result, active_tenant_id=active)


def sessions(value, selected):
    tenant(value, selected)
    result, seen = [], set()
    for row in rows(value["sessions"]):
        row_id = identifier(row["id"])
        if row_id in seen or type(row["completed"]) is not bool or type(row["permissions"]) is not dict:
            raise ValueError("session")
        permissions = {key: row["permissions"][key] for key in SCOPES}
        if any(type(flag) is not bool for flag in permissions.values()) or not permissions["read"]:
            raise ValueError("permission")
        seen.add(row_id)
        result.append(dict(id=row_id, title=text(row["title"], 160), state=identifier(row["state"]),
                           version=version(row["version"]), completed=row["completed"], permissions=permissions,
                           **tenant(row, selected)))
    return result


def workspace(row_id="ten_home"):
    return dict(id=row_id, name="Workspace", role="member", version=1)


def summary(row_id="ses_a"):
    return dict(id=row_id, title="Session", state="idle", version=1, completed=False,
                permissions=dict(read=True, capture=False, control=False, owner=False, export=False, edit=False))


class DirectoryReference:
    """Deliberately independent finite scope model, not a Swift adapter simulation."""
    def __init__(self):
        self.owner, self.epoch, self.serial = object(), 0, 0
        self.known, self.selected, self.snapshot = True, "ten_home", object()
        self.session_id, self.keys, self.session_rows = "ses_a", [object()], []
        self.post_count, self.capture = 0, False
        self.signed_in = True

    def switch(self):
        self.epoch += 1
        self.serial += 1
        self.known, self.selected, self.snapshot = False, None, None
        self.session_id, self.keys, self.session_rows, self.capture = None, [], [], False
        self.post_count += 1

    def reconcile(self, value):
        if value is not None:
            checked = workspaces(value)
            self.known, self.selected = True, checked["active_tenant_id"]

    def ticket(self):
        return self.owner, self.epoch, self.selected, self.serial

    def publish(self, ticket, data, status=200):
        owner, epoch, selected, serial = ticket
        if owner is not self.owner or epoch != self.epoch or selected != self.selected:
            return False
        if status == 401:  # Current identity authority, independent of a display serial.
            self.switch()
            self.signed_in = False
            return False
        if serial != self.serial:
            return False
        self.session_rows = data
        return True

    def authorize(self, operation):
        if not self.known:
            raise ValueError(operation)


class MacDirectorySourceTests(unittest.TestCase):
    def ordered(self, source, *parts):
        at = 0
        for part in parts:
            found = source.find(part, at)
            self.assertNotEqual(found, -1, "Missing/out-of-order source: " + part)
            at = found + len(part)

    def test_01_independent_summary_projection_has_no_transcript_storage(self):
        for declaration in ("struct WorkspaceRow: Decodable", "struct WorkspaceList: Decodable",
                            "struct SessionSummary: Decodable", "struct SessionSummaryList: Decodable"):
            self.assertIn(declaration, DIRECTORY)
        for forbidden in ("CaptionProjection", "CaptionSegment", "NativeSnapshot", "JSONSerialization", "[String: Any]",
                          "URLSession", "Task {", "UserDefaults", "source_text", "segments", "rawJSON"):
            self.assertNotIn(forbidden, DIRECTORY)

    def test_02_strict_identifiers_codepoints_versions_and_text(self):
        for required in ("safeIntegerMax = 9_007_199_254_740_991", "value >= 1, value <= safeIntegerMax",
                         "value.unicodeScalars.count <= maximum", ".control, .format, .surrogate",
                         "(1...128).contains(value.utf8.count)", "maximum: 100", "maximum: 160",
                         "decode(Int.self, forKey: .version)", "trimmingCharacters(in: .whitespacesAndNewlines)"):
            self.assertIn(required, DIRECTORY)
        self.assertNotIn("NSNumber", DIRECTORY)

    def test_03_lists_bound_before_decode_unique_and_active_present(self):
        self.ordered(DIRECTORY, "maximumRows = 200", "nestedUnkeyedContainer(forKey: key)",
                     "count > maximumRows", "rows.count < maximumRows", "rows.append(try values.decode(T.self))")
        self.assertEqual(DIRECTORY.count("seen.insert($0.id).inserted"), 2)
        self.assertIn("seen.contains(activeTenantID)", DIRECTORY)
        self.assertIn('decode(String.self, forKey: .activeTenantID)', DIRECTORY)

    def test_04_permissions_and_completed_decode_actual_bools(self):
        permissions = section(DIRECTORY, "struct SessionPermissions:", "struct WorkspaceRow:")
        for key in SCOPES:
            self.assertIn(f"{key} = try c.decode(Bool.self, forKey: .{key})", permissions)
        self.assertIn("completed = try c.decode(Bool.self, forKey: .completed)", DIRECTORY)
        self.assertIn("guard permissions.read", DIRECTORY)

    def test_05_optional_tenant_must_match_selected_scope(self):
        self.assertIn("guard c.contains(key) else { return nil }", DIRECTORY)
        self.assertIn("if let tenantID, tenantID != selected", DIRECTORY)
        self.assertIn("for row in sessions { try DirectoryValidation.scope(row.tenantID, selected: selected) }", DIRECTORY)
        for required in ("try value.validateScope(selected: tenant)", "try remember(value, tenant: tenant)"):
            self.assertIn(required, API)
        self.assertNotIn("owner_id", API)

    def test_06_rest_paths_switch_one_post_then_reconcile_get(self):
        switch = section(API, "func selectWorkspace(id:", "func sessions()")
        self.ordered(switch, "invalidateDirectory()", "let ticket = generation",
                     'request("v1/workspaces/" + requested + "/select", body: [:])', "catch {", "return try await workspaces()")
        self.assertEqual(switch.count('"/select"'), 1)
        for forbidden in ("idempotencyKey:", "PendingCreation", "while ", "Task.sleep", "selectedWorkspaceID == requested"):
            self.assertNotIn(forbidden, switch)
        self.assertIn('request("v1/workspaces")', API)
        self.assertIn('scopedRequest("v1/sessions")', API)
        self.assertIn('scopedRequest("v1/sessions/" + requested)', API)
        self.assertIn("directory = .ready(value)", API)

    def test_07_unknown_scope_blocks_create_list_and_track_and_clears_keys(self):
        clear = section(API, "func clearSelectedSession()", "private func requireWorkspace()")
        self.ordered(clear, "generation = UUID(); sessionID = nil", "pendingSession = nil; pendingTracks.removeAll()",
                     "clearSelectedSession(); directory = .uncertain")
        for start, end in (("func sessions()", "func selectSession(id:"),
                           ("func createSession(title:", "func snapshot()"),
                           ("func createTrack(source:", "// Called at 240s")):
            self.assertIn("try requireWorkspace()", section(API, start, end))

    def test_08_api_current401_authority_preserved_and_scope_errors_not_bearer(self):
        request = section(API, "private func request<T:", "private func identifier(")
        self.ordered(request, "let ticket = generation; let capturedBearer = bearer", "await transport.data(for: request)",
                     "guard ticket == generation, !disposed, capturedBearer == bearer", "response.statusCode == 401",
                     "resetCredentials()", "guard data.count <=")
        self.assertEqual(request.count("await transport.data(for: request)"), 1)
        scoped = section(API, "private func scopedRequest<T:", "func workspaces()")
        self.assertIn("case .rejected(403, _): invalidateDirectory()", scoped)
        self.assertIn("case .rejected(404, _), .rejected(410, _): clearSelectedSession()", scoped)
        self.assertNotIn("403", request)
        fetch = section(MODEL, "private func fetchSnapshot(", "private func startPolling()")
        failure = fetch[fetch.index("        } catch {"):]
        self.ordered(failure, "parentSnapshotAuthorityFailure(error", "guard owns(api", "guard serial == requestSerial", "handleFailure(error")
        authority = section(MODEL, "private func parentSnapshotAuthorityFailure(", "private func fetchSnapshot(")
        self.ordered(authority, "api === owner", "recognizesSnapshotCredential",
                     "case .loginRequired, .rejected(401, _):", "handleFailure(authority",
                     "case .rejected(403, _), .rejected(404, _), .rejected(410, _):",
                     "guard owns(owner", "handleFailure(authority")

    def test_09_scope_switch_synchronously_cuts_capture_text_keys_before_post(self):
        switch = section(MODEL, "func selectWorkspace(id:", "func refreshSessions()")
        self.ordered(switch, "capture.stopImmediately()", "clearPrivateSnapshot()", "clearDirectoryUI()",
                     "stopOwnSources()", "api.invalidateDirectory()", "let identity = identityGeneration", "Task {",
                     "capture.flushTail()", "ownsDirectory(api", "await api.selectWorkspace(id: id)")
        self.assertNotIn("await self.api", switch)
        clear = section(MODEL, "private func clearDirectoryUI()", "private func clearPrivateSnapshot()")
        for required in ("workspaceKnown = false", "sessionRows = []", 'title = ""', 'sessionSelectionID = ""'):
            self.assertIn(required, clear)
        self.assertIn("$0.abort()", section(MODEL, "private func stopOwnSources()", "private func handleFailure("))

    def test_10_ui_is_explicit_no_login_directory_or_background_selection(self):
        for label in ("Refresh workspaces", "Select workspace", "Refresh sessions", "Select session"):
            self.assertIn(f'Button("{label}")', APP)
        self.assertIn("ForEach(model.workspaceRows)", APP)
        self.assertIn("ForEach(model.sessionRows)", APP)
        login = section(MODEL, "func login()", "private func publishWorkspaces(")
        for forbidden in ("api.workspaces()", "refreshWorkspaces()", "capture.prepare", "createSession()"):
            self.assertNotIn(forbidden, login)
        refresh = section(MODEL, "func refreshSessions()", "func selectSession(id:")
        for forbidden in ("snapshot = value", "selectedSessionID =", "startPolling()", "createTrack", "selectSession(id:"):
            self.assertNotIn(forbidden, refresh)
        self.assertNotIn(".onChange", APP)

    def test_11_list_and_selection_capture_owner_tenant_identity_serial(self):
        refresh = section(MODEL, "func refreshSessions()", "func selectSession(id:")
        self.ordered(refresh, "let tenant = selectedWorkspaceID", "let identity = identityGeneration", "let serial = sessionListSerial",
                     "Task {", "await api.sessions()", "ownsDirectory(api, identity: identity, tenantID: tenant)",
                     "serial == sessionListSerial", "sessionRows = value.sessions")
        selection = section(MODEL, "func selectSession(id:", "func createSession()")
        self.ordered(selection, "clearPrivateSnapshot()", "api.clearSelectedSession()", "let identity = identityGeneration, serial = selectionSerial",
                     "Task {", "await api.selectSession(id: id)", "serial == selectionSerial", "value.id == id", "snapshot = value")
        for start, end in (("private func directoryFailure(", "func refreshWorkspaces()"),
                           ("func refreshSessions()", "func selectSession(id:"),
                           ("func selectSession(id:", "func createSession()")):
            value = section(MODEL, start, end)
            failure = value[value.index("if let failure = error as? NativeFailure"):]
            self.ordered(failure, "case .loginRequired, .rejected(401, _):", "handleFailure(error", "guard serial ==")

    def test_12_capture_control_and_provider_status_are_not_owner_assumptions(self):
        self.assertIn("snapshot?.permissions?.capture == true", MODEL)
        self.assertIn("snapshot?.permissions?.control == true", MODEL)
        self.assertIn("snapshot?.expired == false", MODEL)
        self.assertIn('["idle", "live"].contains(snapshot?.state ?? "")', MODEL)
        start = section(MODEL, "func start()", "func stop(reason:")
        self.ordered(start, "await fetchSnapshot", "snapshot?.permissions?.capture == true", "capture.prepare")
        complete = section(API, "func completeSession()", "func logout()")
        self.ordered(complete, "await snapshot()", "current.permissions?.control == true", '"/complete"')
        self.assertNotIn("permissions?.owner", MODEL + complete)
        self.assertIn("value.isFinite", DIRECTORY)
        self.assertIn("Date().timeIntervalSince1970", API)
        self.assertIn("ready/configured · quality and latency unverified", APP)
        self.assertNotIn("phrase-based pilot; not true streaming", APP)


class MacDirectoryReferenceTests(unittest.TestCase):
    def test_13_workspace_caps_uniqueness_active_and_role(self):
        valid = dict(workspaces=[workspace(f"ten_{n}") for n in range(200)], active_tenant_id="ten_199")
        self.assertEqual(len(workspaces(valid)["workspaces"]), 200)
        for mutate in (lambda x: x["workspaces"].append(workspace("ten_201")),
                       lambda x: x["workspaces"].__setitem__(1, workspace("ten_0")),
                       lambda x: x.update(active_tenant_id="ten_missing"),
                       lambda x: x["workspaces"][0].update(role="removed"),
                       lambda x: x.pop("active_tenant_id")):
            value = deepcopy(valid); mutate(value)
            with self.assertRaises((ValueError, KeyError)):
                workspaces(value)

    def test_14_summary_cap_duplicate_required_actual_bool_permissions(self):
        valid = dict(sessions=[summary(f"ses_{n}") for n in range(200)])
        self.assertEqual(len(sessions(valid, "ten_home")), 200)
        for flag in (0, 1, "true", None, [], {}):
            for key in SCOPES:
                value = dict(sessions=[summary()]); value["sessions"][0]["permissions"][key] = flag
                with self.assertRaises(ValueError):
                    sessions(value, "ten_home")
        for mutate in (lambda x: x["sessions"].append(summary("ses_200")),
                       lambda x: x["sessions"].__setitem__(1, summary("ses_0")),
                       lambda x: x["sessions"][0].update(completed=1),
                       lambda x: x["sessions"][0]["permissions"].pop("control")):
            value = deepcopy(valid); mutate(value)
            with self.assertRaises((ValueError, KeyError)):
                sessions(value, "ten_home")

    def test_15_unicode_codepoint_nonblank_control_ids_and_safe_versions(self):
        self.assertEqual(text("😀" * 100, 100), "😀" * 100)
        self.assertEqual(text("字" * 160, 160), "字" * 160)
        for bad in ("", "   ", "x" * 101, "hi\x00", "hi\u200e", "hi\ud800", "a\n"):
            with self.assertRaises(ValueError): text(bad, 100)
        for bad in (True, False, 0, -1, 1.5, "1", SAFE_MAX + 1):
            with self.assertRaises(ValueError): version(bad)
        self.assertEqual(version(SAFE_MAX), SAFE_MAX)
        for bad in ("../a", "id?secret", "id/name", "a%2fb", "😀", "id\n", "x" * 129):
            with self.assertRaises(ValueError): identifier(bad)

    def test_16_projection_ignores_transcripts_and_optional_tenant_requires_match(self):
        value = summary(); value.update(segments=[{"source_text": "private"}], partial_segments=["private"],
                                        owner_id="owner", unknown={"raw": "private"})
        projected = sessions(dict(sessions=[value]), "ten_home")[0]
        self.assertEqual(set(projected), {"id", "title", "state", "version", "completed", "permissions"})
        self.assertNotIn("private", str(projected))
        value["state"] = "draining"
        self.assertEqual(sessions(dict(sessions=[value]), "ten_home")[0]["state"], "draining")
        for bad in ("ten_other", None, 1):
            value["tenant_id"] = bad
            with self.assertRaises(ValueError): sessions(dict(sessions=[value]), "ten_home")
        value["tenant_id"] = "ten_home"
        self.assertEqual(len(sessions(dict(sessions=[value], tenant_id="ten_home"), "ten_home")), 1)
        with self.assertRaises(ValueError): sessions(dict(sessions=[value], tenant_id="ten_other"), "ten_home")

    def test_17_ambiguous_switch_reconciles_server_active_or_blocks_until_refresh(self):
        for post_success in (True, False):
            state = DirectoryReference(); state.switch()
            self.assertFalse(state.known)
            self.assertIsNone(state.snapshot)
            self.assertEqual(state.keys, [])
            for operation in ("sessions", "create", "track"):
                with self.assertRaises(ValueError): state.authorize(operation)
            # POST result is intentionally not authority; GET chooses actual active, not requested.
            state.reconcile(dict(workspaces=[workspace("ten_actual")], active_tenant_id="ten_actual"))
            self.assertEqual(state.selected, "ten_actual")
            self.assertEqual(state.post_count, 1)
            self.assertFalse(state.capture)
        state = DirectoryReference(); state.switch(); state.reconcile(None)
        self.assertFalse(state.known)
        self.assertIsNone(state.session_id)
        self.assertEqual(state.session_rows, [])
        self.assertEqual(state.post_count, 1)  # No automatic retry or recovery creation.

    def test_18_stale_owner_tenant_serial_never_steals_selection_but_current401_wins(self):
        state = DirectoryReference(); old = state.ticket(); selected = state.session_id
        state.serial += 1
        self.assertFalse(state.publish(old, ["stale"]))
        self.assertEqual(state.session_id, selected)
        self.assertTrue(state.publish(state.ticket(), ["summary"]))
        self.assertIsNotNone(state.snapshot)
        self.assertEqual(state.session_id, selected)
        self.assertFalse(state.publish(old, [], status=401))
        self.assertFalse(state.signed_in)  # Same identity 401 is not defeated by Stop/display serial.
        state = DirectoryReference(); old = state.ticket(); state.owner = object()
        self.assertFalse(state.publish(old, [], status=401)); self.assertTrue(state.signed_in)
        state = DirectoryReference(); old = state.ticket(); state.switch()
        self.assertFalse(state.publish(old, ["other workspace"]))
        self.assertIsNone(state.snapshot)


if __name__ == "__main__":
    unittest.main(verbosity=2)
