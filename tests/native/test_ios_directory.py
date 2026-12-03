"""iOS directory source assertions + finite Python requirements examples only.
Not Swift JSONDecoder, compiler, SwiftUI/SDK/native runtime, microphone or network evidence.
No services, models, browsers, audio, containers, or native tooling are invoked.
"""
import copy
import json
from pathlib import Path
import re
import unittest
import unicodedata

from caption_reference import project
from directory_reference import DirectoryReference

ROOT = Path(__file__).resolve().parents[2]
IOS = ROOT / "apps/ios/Sources"
PERMISSIONS = ("read", "capture", "control", "owner", "export", "edit")


def source(name):
    return (IOS / (name + ".swift")).read_text(encoding="utf-8")


def masked(text):
    # Bounded brace inspector only; not a Swift parser.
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
    raise AssertionError("Unbalanced source block: " + marker)


def validate_text(value, maximum):
    if (not isinstance(value, str) or not value.strip() or len(value) > maximum or
            any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in value)):
        raise ValueError("metadata")


def validate_rows(rows, *, tenant=None, workspaces=False, active=None):
    # Independent Python requirement oracle; it does not execute Swift decoding.
    if not isinstance(rows, list) or len(rows) > 200:
        raise ValueError("rows")
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("row")
        identifier = row.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", identifier) or identifier in seen:
            raise ValueError("id")
        seen.add(identifier)
        version = row.get("version")
        if type(version) is not int or not 1 <= version <= (1 << 53) - 1:
            raise ValueError("version")
        validate_text(row.get("name" if workspaces else "title"), 100 if workspaces else 160)
        if workspaces:
            if row.get("role") not in {"org_admin", "member"}:
                raise ValueError("role")
        else:
            permissions = row.get("permissions")
            if not isinstance(permissions, dict) or any(type(permissions.get(key)) is not bool for key in PERMISSIONS):
                raise ValueError("permissions")
            if permissions["read"] is not True or type(row.get("completed")) is not bool:
                raise ValueError("read")
            if not isinstance(row.get("state"), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", row["state"]):
                raise ValueError("state")
            if "tenant_id" in row and row["tenant_id"] != tenant:
                raise ValueError("tenant")
    if workspaces and active not in seen:
        raise ValueError("active")
    return seen


def summary(identifier="s1"):
    return {"id": identifier, "title": "Example", "state": "idle", "completed": False, "version": 1,
            "permissions": {key: key in {"read", "capture"} for key in PERMISSIONS}}


def may_capture(row, now=100):
    caps = row.get("capabilities", {})
    permissions = row.get("permissions", {})
    return (permissions.get("read") is True and permissions.get("capture") is True and
            row.get("completed") is False and row.get("state") in {"idle", "live"} and
            type(row.get("version")) is int and 1 <= row["version"] <= (1 << 53) - 1 and
            "expires_at" in row and (row["expires_at"] is None or now < row["expires_at"]) and
            caps.get("ready") is True and caps.get("provider_ready") is True and caps.get("status") == "ready" and
            caps.get("sample_rate") == 16000 and caps.get("translation") is True)


class IOSDirectorySourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = source("WorkspaceDirectory")
        cls.api = source("NativeAPI")
        cls.app = source("App")
        cls.projection = source("CaptionProjection")

    def ordered(self, text, *parts):
        at = 0
        for part in parts:
            found = text.find(part, at)
            self.assertGreaterEqual(found, 0, part)
            at = found + len(part)

    def test_01_independent_metadata_module_and_auto_inclusion(self):
        self.assertIn("sources: [Sources]", (IOS.parent / "project.yml").read_text(encoding="utf-8"))
        for name in ("WorkspaceRow", "WorkspaceList", "SessionPermissions", "SessionSummary", "SessionSummaryList"):
            self.assertIn("struct " + name + ": Decodable", self.directory)
        self.assertNotRegex(masked(self.directory), r"\b(?:CaptionSegment|SessionSnapshot|URLSession|Task|Timer|FileManager|JSONSerialization)\b")
        summary_source = block(self.directory, "struct SessionSummary:")
        self.assertNotRegex(masked(summary_source), r"segments|partial_segments|source_text|translated_text|Data|Any")
        self.assertNotRegex(self.directory + self.api + self.app, r"import .*Desktop|apps/macos|apps/windows|UserDefaults\.|Keychain\.|NSLog\(")

    def test_02_entire_directory_bounds_uniqueness_active_scope(self):
        self.assertIn("maximumRows = 200", self.directory)
        rows = block(self.directory, "static func rows<")
        for value in ("count > maximumRows", "guard result.count < maximumRows", "nestedUnkeyedContainer"):
            self.assertIn(value, rows)
        workspaces = block(self.directory, "struct WorkspaceList:")
        self.assertIn("ids.count == workspaces.count, ids.contains(active_tenant_id)", workspaces)
        self.assertIn("Set(sessions.map { $0.id }).count == sessions.count", self.directory)
        self.assertIn("for row in sessions { try DirectoryValidation.scope(row.tenant_id, selected: selected) }", self.directory)
        tenant = block(self.directory, "static func tenant<")
        self.assertIn("c.decode(String.self, forKey: key)", tenant)
        self.assertNotIn("decodeIfPresent", tenant)

    def test_03_safe_scalars_actual_booleans_and_positive_versions(self):
        for text in ("(1...128).contains(value.utf8.count)", "value.utf8.allSatisfy", "value.unicodeScalars.count <= maximum",
                     "case .control, .format, .surrogate: return false", "trimmingCharacters(in: .whitespacesAndNewlines).isEmpty",
                     "9_007_199_254_740_991", "(1...maxSafeInteger).contains(value)", '"org_admin", "member"',
                     "text(name, maximum: 100)", "text(title, maximum: 160)"):
            self.assertIn(text, self.directory)
        permissions = block(self.directory, "struct SessionPermissions:")
        for name in PERMISSIONS:
            self.assertIn("c.decode(Bool.self, forKey: ." + name + ")", permissions)
        self.assertNotRegex(masked(permissions), r"NSNumber|String\(|Int\(")

    def test_04_unknown_workspace_blocks_list_creation_and_upload(self):
        self.assertIn("private var directory: WorkspaceDirectoryState = .uncertain", self.api)
        gate = block(self.api, "private func requireWorkspace()")
        self.assertIn("directory.selectedID", gate)
        self.assertIn("APIError.workspaceUncertain", gate)
        for marker in ("func sessions()", "func createSession(", "func createTrack(", "func selectSession(", "func snapshot()"):
            self.assertIn("try requireWorkspace()", block(self.api, marker))
        invalidate = block(self.api, "func invalidateDirectory()")
        for text in ("identityGeneration &+= 1", "sessionID = nil", "selectedAccess = nil", "pendingSession = nil", "pendingTrack = nil", "directory = .uncertain"):
            self.assertIn(text, invalidate)
        self.assertNotIn("bearer = nil", invalidate)
        self.assertNotIn("await", masked(invalidate))

    def test_05_only_get_confirmation_single_post_exact_empty_body(self):
        self.assertEqual(self.api.count("directory = .ready(value)"), 1)
        confirm = block(self.api, "private func confirmWorkspaces(")
        self.ordered(confirm, "try requireCurrent(identity)", 'request("v1/workspaces", strictSnapshot: true)',
                     "try requireCurrent(identity)", "directory = .ready(value)")
        self.assertIn("case .loginRequired = failure { throw error }", confirm)
        select = block(self.api, "func selectWorkspace(")
        self.ordered(select, "invalidateDirectory(); let identity = captureIdentity()", 'body: Data("{}".utf8)',
                     "guard isCurrent(identity)", "case .loginRequired, .rejected(401): throw error", "confirmWorkspaces(identity)")
        self.assertEqual(select.count("try await request("), 1)
        self.assertNotRegex(masked(select), r"\b(?:while|repeat|for)\b")
        self.assertNotIn("idempotencyKey:", select)
        self.assertNotRegex(select, r"selectedID\s*==\s*(?:id|requested)|directory\s*=\s*\.ready")

    def test_06_old_select_cannot_reconcile_or_clear_new_identity(self):
        current = block(self.api, "private func isCurrent(")
        for text in ("identityGeneration == identity.generation", "bearer == identity.token", "sessionID == identity.session"):
            self.assertIn(text, current)
        select = block(self.api, "func selectWorkspace(")
        self.assertLess(select.index("captureIdentity()"), select.index("await"))
        self.assertLess(select.index("guard isCurrent(identity)"), select.index("confirmWorkspaces(identity)"))
        failure = block(self.api, "private func resourceFailure(")
        self.ordered(failure, "guard isCurrent(identity)", "case .rejected(403)", "invalidateDirectory()")
        request = block(self.api, "private func request<")
        self.assertNotIn("403", masked(request))
        self.ordered(request, "await transport!.data(for: r)", "identityGeneration == ticket", "response.statusCode == 401", "JSONDecoder().decode")

    def test_07_session_get_validates_full_snapshot_before_adoption(self):
        select = block(self.api, "func selectSession(")
        self.ordered(select, "invalidateSessionSelection(); let identity = captureIdentity()", "strictSnapshot: true",
                     "try requireCurrent(identity)", "directory.selectedID == tenant", "try value.validateSelection(id: id, tenant: tenant)",
                     "sessionID = id; selectedAccess = value.access")
        validate = block(self.projection, "func validateSelection(")
        for text in ("id == expected", "permissions?.read == true", "completed != nil", "state != nil", "version != nil", "expiryKnown",
                     "DirectoryValidation.scope(tenant_id, selected: tenant)"):
            self.assertIn(text, validate)
        for text in (".tracks, limit: 100", ".segments, limit: 10000", ".partial_segments, limit: 64"):
            self.assertIn(text, self.projection)
        self.assertIn("strictSnapshot { try SnapshotJSON.validateUnicode(data)", self.api)

    def test_08_legacy_fields_optional_capture_is_explicit_fail_closed(self):
        snapshot = block(self.projection, "struct SessionSnapshot:")
        for field in ("permissions", "completed", "state", "version", "capabilities"):
            self.assertIn("c.contains(." + field + ") ? try c.decode", snapshot)
        self.assertIn("expiryKnown = c.contains(.expires_at)", snapshot)
        self.assertIn("init(id: String, segments: [CaptionSegment], partial_segments: [CaptionSegment] = []", snapshot)
        access = block(self.directory, "struct SessionAccess:")
        for text in ('permissions?.read == true', 'permissions?.capture == true', 'completed == false', 'state == "idle" || state == "live"',
                     "version != nil && expiryKnown", "DirectoryValidation.now < expires_at!", "providerReady"):
            self.assertIn(text, access)
        create = block(self.api, "func createTrack(")
        self.ordered(create, "try requireWorkspace()", "selectedAccess?.captureAllowed == true", "try await request(")
        self.assertNotIn("Date()", self.api)

    def test_09_ui_explicit_picker_actions_stop_first_and_sync_clear(self):
        for text in ('@Published var workspaceRows: [WorkspaceRow]', '@Published var sessionRows: [SessionSummary]',
                     'Picker("Workspace", selection: $model.workspaceChoice)', 'Picker("Session", selection: $model.sessionChoice)',
                     'Button("Refresh workspaces")', 'Button("Select workspace")', 'Button("Refresh sessions")', 'Button("Select session")',
                     'Workspace UNCERTAIN', 'busy || active || stopping || directoryBusy'):
            self.assertIn(text, self.app)
        switch = block(self.app, "private func beforeSwitch(")
        for text in ("identityGeneration &+= 1; generation &+= 1", "cancelSnapshotRequests(); resetCaptions(); clearDirectoryRequests()", "sessionID = nil", "sessionRows = []"):
            self.assertIn(text, switch)
        self.assertNotIn("await", masked(switch))
        for marker in ("func refreshWorkspaces()", "func selectWorkspace()", "func selectSession()"):
            action = block(self.app, marker)
            self.assertIn("!changesDisabled", action)
            self.ordered(action, "beforeSwitch(", "await owner.invalidate", "currentDirectory(owner")
        for marker in ("init()", "func login()"):
            self.assertNotRegex(block(self.app, marker), r"owner\.(?:workspaces|sessions|selectWorkspace|selectSession)\(")
        self.assertNotRegex(self.app, r"\.task\s*\{|\.onAppear")

    def test_10_busy_release_owner_and_no_background_session_selection(self):
        release = block(self.app, "private func releaseDirectory(")
        self.ordered(release, "guard directoryBusyTicket == ticket", "directoryBusy = false")
        refresh = block(self.app, "func refreshSessions()")
        self.ordered(refresh, "let identity = identityGeneration", "await owner.sessions()", "currentDirectory(owner", "workspaceID == tenant", "sessionRows = value.sessions")
        self.assertNotRegex(masked(refresh), r"sessionID\s*=|hasSession\s*=|selectedAccess\s*=|projection\.")
        for marker in ("func refreshWorkspaces()", "func selectWorkspace()", "func refreshSessions()", "func selectSession()", "func createSession()"):
            self.assertIn("defer { releaseDirectory(ticket) }", block(self.app, marker))

    def test_11_start_preflight_before_permission_with_diagnostic_independence(self):
        start = block(self.app, "func start(")
        self.ordered(start, "cancelSnapshotRequests()", "active = true", "if !diagnostic", "await owner.freshSelectedSnapshot()",
                     "currentRun(ticket, identity: identity)", "snapshot.access.captureAllowed", "await capture.permission()", "await owner.createTrack()", "try capture.start(ingress: mailbox)")
        self.assertIn("diagnostic || canStartUpload", start)
        self.assertIn("try capture.start(ingress: nil)", start)
        self.assertIn("if busy { sourceInterrupted", block(self.app, "func stop()"))
        poll = block(self.app, "private func startPolling(")
        self.assertIn("Task.sleep(nanoseconds: 1_000_000_000)", poll)
        self.assertEqual(self.app.count("Task.sleep("), 2)
        self.assertNotRegex(masked(self.api), r"\b(?:Task|Timer|Thread)\s*[({]")

    def test_12_current_auth_wins_serial_scope_cleanup_and_capture_cutoff(self):
        failed = block(self.app, "private func snapshotFailed(")
        self.ordered(failed, "guard signedIn, api === owner, accountGeneration == account", "consumeCaptionEventAuthority",
                     "case .loginRequired, .rejected(401)", "invalidateIdentity()",
                     "guard current(owner", "case .rejected(403)",
                     "guard !Task.isCancelled, serial == requestSerial, snapshotOwner == slot")
        self.assertIn("clearDirectories()", failed)
        self.assertIn("await owner.invalidateDirectory()", failed)
        self.assertIn("await owner.clearSelectedSession(ifMatching: sid)", failed)
        read = block(self.app, "private func readSnapshot(")
        self.ordered(read, "serial == requestSerial, snapshot.id == sid", "projection.replace(with: snapshot)",
                     "!snapshot.access.captureAllowed", "finishWithoutTrack()")
        self.assertIn("projection.clearLive()", block(self.app, "private func dropLiveCaptions()"))
        self.assertNotIn("resetCaptions()", read)
        self.assertNotRegex(self.api + self.app, r'"/complete"|func completeSession|Button\("Complete')


class IOSDirectoryReferenceTests(unittest.TestCase):
    def test_13_reference_metadata_bounds_unicode_types_and_tenant(self):
        workspace = {"id": "t1", "name": "😀" * 100, "role": "member", "version": (1 << 53) - 1}
        self.assertEqual(validate_rows([workspace], workspaces=True, active="t1"), {"t1"})
        for patch in ({"name": "a\u0301" * 51}, {"name": "hidden\u200d"}, {"name": "\n"}, {"name": "x\ud800"},
                      {"version": True}, {"version": "1"}, {"version": 0}, {"version": 1 << 53}, {"role": "owner"}, {"id": "租户"}):
            with self.subTest(patch=repr(patch)), self.assertRaises(ValueError):
                validate_rows([{**workspace, **patch}], workspaces=True, active="t1")
        for rows in ([workspace] * 2, [{**workspace, "id": "t" + str(n)} for n in range(201)]):
            with self.assertRaises(ValueError):
                validate_rows(rows, workspaces=True, active="t1")
        with self.assertRaises(ValueError):
            validate_rows([workspace], workspaces=True, active="missing")
        row = summary()
        row["title"] = "😀" * 160
        validate_rows([row], tenant="t1")
        for patch in ({"tenant_id": "other"}, {"tenant_id": None}, {"completed": 0}):
            with self.assertRaises(ValueError):
                validate_rows([{**row, **patch}], tenant="t1")
        for key in PERMISSIONS:
            for invalid in (0, 1, "true", None):
                bad = copy.deepcopy(row); bad["permissions"][key] = invalid
                with self.assertRaises(ValueError):
                    validate_rows([bad], tenant="t1")

    def test_14_reference_legacy_projection_decode_is_not_capture_authority(self):
        vectors = json.loads((ROOT / "tests/native/caption-vectors.json").read_text(encoding="utf-8"))["vectors"]
        for vector in vectors:
            if vector["expected"]["accept"]:
                project(vector["snapshot"], "s1")
                self.assertFalse(may_capture(vector["snapshot"]))
        row = summary(); row.update(expires_at=None, capabilities={"ready": True, "provider_ready": True, "status": "ready", "sample_rate": 16000, "translation": True})
        self.assertTrue(may_capture(row))
        for key in ("permissions", "completed", "state", "version", "expires_at", "capabilities"):
            bad = copy.deepcopy(row); del bad[key]
            self.assertFalse(may_capture(bad), key)
        for patch in ({"completed": True}, {"state": "draining"}, {"expires_at": 100}, {"expires_at": 99}):
            self.assertFalse(may_capture({**row, **patch}))
        row["permissions"]["capture"] = False
        self.assertFalse(may_capture(row))

    def test_15_reference_reconciliation_actual_server_active_and_failure_blocks(self):
        state = DirectoryReference(); state.login("A")
        ticket = state.begin_switch()
        self.assertTrue(state.reconcile(ticket, "actual", ["requested", "actual"]))
        self.assertEqual(state.workspace, "actual")
        self.assertIsNone(state.selection)
        state.reconcile_failed(ticket)
        self.assertFalse(state.known)
        with self.assertRaises(ValueError):
            state.begin_session_select()
        # Same displayed home must still permit explicit POST intent; the model never suppresses switch by ID.
        next_ticket = state.begin_switch()
        self.assertTrue(state.reconcile(next_ticket, "home", ["home"]))
        self.assertIsNotNone(state.begin_switch())

    def test_16_reference_old_account_select_cannot_adopt_clear_or_unlock_new(self):
        for suffix in range(32):
            state = DirectoryReference(); state.login("A")
            old = state.begin_switch()
            state.login("B" + str(suffix)); new = state.begin_switch()
            self.assertTrue(state.reconcile(new, "B", ["B"]))
            self.assertFalse(state.reconcile(old, "A", ["A"]))
            self.assertFalse(state.reconcile_failed(old))
            self.assertEqual((state.workspace, state.known), ("B", True))
            owner = 2
            def release(ticket):
                nonlocal owner
                if ticket == owner:
                    owner = None
            release(1); self.assertEqual(owner, 2)
            release(2); self.assertIsNone(owner)

    def test_17_reference_session_list_metadata_detached_and_no_autoselect(self):
        state = DirectoryReference(); state.login("A")
        state.reconcile(state.begin_switch(), "t1", ["t1"])
        row = summary(); row.update(segments=[{"source_text": "private"}], partial_segments=[{"source_text": "volatile"}])
        self.assertTrue(state.receive_sessions(state.ticket(), [row]))
        self.assertIsNone(state.selection)
        self.assertNotIn("segments", state.sessions[0]); self.assertNotIn("partial_segments", state.sessions[0])
        row["permissions"]["capture"] = False
        self.assertTrue(state.sessions[0]["permissions"]["capture"])
        select_ticket = state.begin_session_select()
        self.assertFalse(state.select_from_get(select_ticket, "s1", {**summary("other"), "tenant_id": "t1"}))
        self.assertFalse(state.select_from_get(select_ticket, "s1", {**summary(), "tenant_id": "other"}))
        self.assertTrue(state.select_from_get(select_ticket, "s1", summary()))

    def test_18_reference_capture_downgrade_retains_only_authorized_durable(self):
        row = summary(); row.update(expires_at=101, capabilities={"ready": True, "provider_ready": True, "status": "ready", "sample_rate": 16000, "translation": True})
        capture, durable, partial = True, ["authorized final"], ["temporary"]
        self.assertTrue(may_capture(row))
        for patch in ({"completed": True}, {"state": "ended"}, {"expires_at": 99}):
            next_row = {**row, **patch}
            if not may_capture(next_row):
                capture = False; partial = []
            self.assertFalse(capture); self.assertEqual(partial, []); self.assertEqual(durable, ["authorized final"])
        state = DirectoryReference(); state.login("A")
        state.reconcile(state.begin_switch(), "t1", ["t1"])
        revocation = state.ticket(); state.ticket()
        self.assertTrue(state.confirmed_revocation(revocation))  # Same-identity authority beats display serial.
        self.assertIsNone(state.account)
        state.login("B")
        self.assertFalse(state.confirmed_revocation(revocation))


class IOSDirectoryRevocationOrderingTests(unittest.TestCase):
    def test_19_current_401_precedes_render_cancellation_but_not_identity_fence(self):
        request = block(source("NativeAPI"), "private func request<")
        identity_guard = "guard identityGeneration == ticket, sessionID == expectedSession, bearer == expectedBearer"
        self.assertLess(request.index(identity_guard), request.index("response.statusCode == 401"))
        self.assertLess(request.index("response.statusCode == 401"), request.index("guard !Task.isCancelled"))
        self.assertLess(request.index("invalidateIdentity()"), request.index("guard !Task.isCancelled"))
        self.assertNotIn("Task.isCancelled", request[:request.index("response.statusCode == 401")])
        # Finite requirement ordering only, not a URLSession/Swift execution.
        def receive(captured, current, status, cancelled):
            if captured != current:
                return "superseded", current
            if status == 401:
                return "login_required", None
            if cancelled:
                return "cancelled", current
            return "accepted", current
        self.assertEqual(receive((1, "A"), (1, "A"), 401, True), ("login_required", None))
        self.assertEqual(receive((1, "A"), (2, "B"), 401, True), ("superseded", (2, "B")))
        self.assertEqual(receive((1, "A"), (1, "A"), 200, True), ("cancelled", (1, "A")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
