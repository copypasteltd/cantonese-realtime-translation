"""Windows directory source assertions + independent Python reference only.

Does NOT execute C#/.NET parsers, WPF, HTTP, SDK/compiler, browser/audio/model,
services or containers. Synthetic dictionaries describe the wire contract only.
Existing source checks and reference tests are not modified.
"""
import copy
from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[2]
API = (ROOT / "apps/windows/Native/ApiClient.cs").read_text(encoding="utf-8")
UI = (ROOT / "apps/windows/MainWindow.cs").read_text(encoding="utf-8")
DIRECTORY = (ROOT / "apps/windows/Native/WorkspaceDirectory.cs").read_text(encoding="utf-8")
MAX_SAFE = 9007199254740991


def section(source, first, last):
    start = source.index(first)
    return source[start:source.index(last, start + len(first))]


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ValueError("id")
    return value


def text(value, maximum):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError("text")
    if any(unicodedata.category(char) in {"Cc", "Cs", "Cf"} for char in value):
        raise ValueError("unicode")
    return value


def version(value):
    if type(value) is not int or not 1 <= value <= MAX_SAFE:
        raise ValueError("version")
    return value


def boolean(value):
    if type(value) is not bool:
        raise ValueError("bool")
    return value


@dataclass(frozen=True)
class Workspace:
    id: str
    name: str
    role: str
    version: int


def workspaces(payload):
    rows = payload["workspaces"]
    if not isinstance(rows, list) or len(rows) > 200:
        raise ValueError("rows")
    result, seen = [], set()
    for row in rows:
        key = identifier(row["id"])
        if key in seen or row["role"] not in {"org_admin", "member"}:
            raise ValueError("duplicate/role")
        seen.add(key)
        result.append(Workspace(key, text(row["name"], 100), row["role"], version(row["version"])))
    active = identifier(payload["active_tenant_id"])
    if active not in seen:
        raise ValueError("active")
    return tuple(result), active


@dataclass(frozen=True)
class Session:
    id: str
    title: str
    state: str
    completed: bool
    version: int
    permissions: tuple


def sessions(payload, tenant="ten_a"):
    identifier(tenant)
    rows = payload["sessions"]
    if not isinstance(rows, list) or len(rows) > 200:
        raise ValueError("rows")
    result, seen = [], set()
    for row in rows:
        key = identifier(row["id"])
        if key in seen or row["state"] not in {"idle", "live", "draining"}:
            raise ValueError("id/state")
        seen.add(key)
        for field in ("owner_id", "tenant_id"):
            if field in row:
                identifier(row[field])
        if "tenant_id" in row and row["tenant_id"] != tenant:
            raise ValueError("tenant")
        permissions = tuple(boolean(row["permissions"][field]) for field in ("read", "capture", "control", "edit", "export", "owner"))
        if not permissions[0]:
            raise ValueError("read")
        result.append(Session(key, text(row["title"], 160), row["state"], boolean(row["completed"]), version(row["version"]), permissions))
    return tuple(result)


def workspace_payload():
    return {"workspaces": [{"id": "ten_a", "name": "粤语工作区", "role": "member", "version": 1}], "active_tenant_id": "ten_a"}


def session_payload():
    return {"sessions": [{"id": "ses_a", "title": "Synthetic metadata", "state": "idle", "completed": False, "version": 1,
                          "permissions": {"read": True, "capture": True, "control": False, "edit": False, "export": False, "owner": False},
                          "segments": [{"source_text": "MUST NOT BE CACHED"}], "partial_segments": []}]}


class WindowsDirectorySourceTests(unittest.TestCase):
    def ordered(self, source, *pieces):
        position = 0
        for piece in pieces:
            index = source.find(piece, position)
            self.assertNotEqual(index, -1, piece)
            position = index + len(piece)

    def test_01_independent_typed_immutable_metadata_only(self):
        for piece in ("sealed record WorkspaceEntry", "sealed record SessionMetadata", "sealed record SessionPermissions", "Array.AsReadOnly", "IReadOnlyList<SessionMetadata>"):
            self.assertIn(piece, DIRECTORY)
        declarations = DIRECTORY[:DIRECTORY.index("public static class WorkspaceDirectory")]
        for forbidden in ("JsonElement", "segments", "Transcript", "FullJson"):
            self.assertNotIn(forbidden, declarations)

    def test_02_parser_bounds_ids_unicode_numbers(self):
        for piece in ("MaxWorkspaces = 200, MaxSessions = 200", "9007199254740991", "value.Length is >= 1 and <= 128",
                      'ReadText(row, "name", 100)', 'ReadText(row, "title", 160)', "Rune.TryGetRuneAt", "++count > maximum",
                      "UnicodeCategory.Control", "UnicodeCategory.Format", "UnicodeCategory.Surrogate", "!value.TryGetInt64(out var number)"):
            self.assertIn(piece, DIRECTORY)

    def test_03_entire_list_unique_active_present_before_publish(self):
        self.ordered(DIRECTORY, "!ids.Add(id)", "!ids.Contains(active)", "new WorkspaceView(parsed.ToArray(), active)")
        self.ordered(section(API, "private async Task<WorkspaceView> ReadWorkspacesAsync", "public async Task<WorkspaceView> SelectWorkspaceAsync"),
                     "WorkspaceDirectory.ParseWorkspaces(response)", "CheckGeneration(ticket)", "bearer != token", "Interlocked.Exchange(ref workspaces, next)")
        self.ordered(section(API, "public async Task<SessionDirectory> ListSessionsAsync", "public async Task<JsonElement> SelectSessionAsync"),
                     "WorkspaceDirectory.ParseSessions(response, tenant)", "serial != directorySerial", "Interlocked.Exchange(ref sessions, next)")
        self.assertIn("!ids.Add(next.Id)", DIRECTORY)
        self.assertIn("!names.Add(property.Name)", DIRECTORY)

    def test_04_permissions_actual_six_booleans_and_tenant_not_owner_inference(self):
        for field in ("read", "capture", "control", "edit", "export", "owner"):
            self.assertIn(f'ReadBoolean(permissions, "{field}")', DIRECTORY)
        for piece in ("JsonValueKind.True or JsonValueKind.False", "if (!read) throw Invalid()", 'new[] { "owner_id", "tenant_id" }',
                      'ReadIdentifier(row, "tenant_id") != expectedTenant'):
            self.assertIn(piece, DIRECTORY)
        self.assertNotIn("Permissions.Capture ||", DIRECTORY)

    def test_05_initial_identity_and_unknown_reset_discard_pending(self):
        reset = section(API, "private void ResetDirectoryLocked", "private string RequireWorkspaceLocked")
        for piece in ("generation = Guid.NewGuid()", "directoryReady = false", "SessionId = null", "selectedAccess = null", "pendingSession = null", "pendingTracks.Clear()", "WorkspaceView.Empty", "SessionDirectory.Empty"):
            self.assertIn(piece, reset)
        self.assertNotIn("bearer =", reset)
        credentials = section(API, "private void ClearCredentialsLocked", "public void ClearCredentials()")
        self.assertIn("directoryReady = false", credentials)
        self.assertIn("WorkspaceView.Empty", credentials)

    def test_06_workspace_post_once_no_key_then_reconcile_actual_not_requested(self):
        select = section(API, "public async Task<WorkspaceView> SelectWorkspaceAsync", "public async Task<SessionDirectory> ListSessionsAsync")
        self.assertEqual(select.count("HttpMethod.Post"), 1)
        self.ordered(select, "ResetDirectoryLocked(); selectingWorkspace = true", "await SendAuthorizedAsync(HttpMethod.Post",
                     '/select", new { }, true, null, ticket)', "catch", "CheckGeneration(ticket)", "return await ReadWorkspacesAsync(ticket, token)")
        for forbidden in ("operation.Key", "while (", "Task.Delay", "ActiveTenantId = tenantId"):
            self.assertNotIn(forbidden, select)
        reconcile = section(API, "public async Task<WorkspaceView> ReconcileWorkspacesAsync", "public async Task<WorkspaceView> SelectWorkspaceAsync")
        self.assertNotIn("HttpMethod.Post", reconcile)
        self.assertIn("AllowAutoRedirect = false", API)

    def test_07_reconcile_failure_stays_unknown_and_replacement_login_guarded(self):
        read = section(API, "private async Task<WorkspaceView> ReadWorkspacesAsync", "public async Task<WorkspaceView> SelectWorkspaceAsync")
        self.ordered(read, "catch", "generation == ticket && bearer == token", "directoryReady = false", "SessionId = null", "WorkspaceView.Empty")
        gate = section(API, "private string RequireWorkspaceLocked", "public Task<WorkspaceView> ListWorkspacesAsync")
        self.assertIn("!directoryReady || selectingWorkspace", gate)
        for first, last in (("public async Task<SessionDirectory> ListSessionsAsync", "public async Task<JsonElement> SelectSessionAsync"),
                            ("public async Task<JsonElement> SelectSessionAsync", "public async Task RefreshCapturePermissionAsync"),
                            ("public async Task CreateSessionAsync", "public Task<JsonElement> SnapshotAsync"),
                            ("private async Task<JsonElement> SnapshotValidatedAsync", "private static void ValidateTrackGrant"),
                            ("public async Task<JsonElement> CreateTrackAsync", "public Task<JsonElement> RenewTrackAsync")):
            self.assertIn("RequireWorkspaceLocked()", section(API, first, last))

    def test_08_session_get_validates_caption_and_server_permission_before_selection(self):
        select = section(API, "public async Task<JsonElement> SelectSessionAsync", "public async Task RefreshCapturePermissionAsync")
        self.ordered(select, "SessionId = null", "await SendAuthorizedAsync(HttpMethod.Get", "WorkspaceDirectory.ParseSelectedSession(snapshot, sessionId, tenant)",
                     "new CaptionProjection().Accept(snapshot, sessionId)", "CheckGeneration(ticket)", "SessionId = sessionId; selectedAccess = access")
        for piece in ("metadata.Id != expectedSid", "!Metadata.Completed", 'Metadata.State != "draining"', "ExpiresAt.Value", "!double.IsFinite(number)"):
            self.assertIn(piece, DIRECTORY)

    def test_09_explicit_controls_no_login_or_launch_network(self):
        for label in ("Refresh workspaces", "Select workspace", "Refresh sessions", "Select session"):
            self.assertIn(f'ActionButton("{label}"', UI)
        for first, last in (("public MainWindow()", "private void AddTrack"), ("private async Task Login()", "private async Task Logout()")):
            block = section(UI, first, last)
            for forbidden in ("ListWorkspacesAsync()", "ListSessionsAsync()", "SelectWorkspaceAsync(", "SelectSessionAsync("):
                self.assertNotIn(forbidden, block)
        self.assertNotIn("/members", API + UI)
        self.assertNotIn("/complete", API + UI)

    def test_10_switch_clears_before_await_stops_both_and_same_id_recovery_posts(self):
        select = section(UI, "private async Task SelectWorkspace()", "private async Task RefreshSessions()")
        self.ordered(select, "ClearCaptionState(); selectedSessionId = null", "ClearDirectoryUi(true)", "client.InvalidateDirectory()", "StopAll()", "await stopping", "SelectWorkspaceAsync(selected.Id)", "client.ActiveTenantId != view.ActiveTenantId", "ApplyWorkspaces(view)")
        self.assertNotIn("selected.Id ==", select)
        stop = UI[UI.index("private Task StopAll()") :]
        self.ordered(stop, "track.Starting?.Cancel()", "RequestStopForFailure", "Task.WhenAll(Stop(mic), Stop(system))")

    def test_11_scope_guards_lists_busy_ownership_and_login_drain(self):
        scope = section(UI, "private bool OwnsDirectory", "private void ApplyWorkspaces")
        for piece in ("ReferenceEquals(api, ticket.Client)", "uiIdentity == ticket.Identity", "directorySerial == ticket.Serial", "ScopeGeneration == ticket.Generation", "ActiveTenantId == ticket.Tenant"):
            self.assertIn(piece, scope)
        actions = section(UI, "private Button ActionButton", "private Task RefreshDevices")
        self.assertIn("finally { if (!stop && busyTicket == owner) busy = false; }", actions)
        self.assertIn("error.ClearedGeneration == client.ScopeGeneration", actions)
        login = section(UI, "private async Task Login()", "private async Task Logout()")
        self.ordered(login, "var identity = uiIdentity", "await StopAll()", "identity != uiIdentity", "new ApiClient")

    def test_12_upload_fresh_get_and_scope_check_before_create_local_independent_quality(self):
        start = section(UI, "private async Task Start(", "private Task Stop(")
        self.ordered(start, "if (upload)", "client.CaptureAllowed", "await client.RefreshCapturePermissionAsync()", "start.Token.ThrowIfCancellationRequested()",
                     "!CurrentDirectory(ticket)", "!client.CaptureAllowed", "await client.CreateTrackAsync(t.Type)", "await candidate.ConnectAsync", "before physical start", "new WasapiSource")
        self.assertNotIn("RequireWorkspace", start[:start.index("if (upload)")])
        self.assertIn("not independently validated", DIRECTORY)
        self.assertNotIn("phrase-based-pilot", UI)
        refresh = section(UI, "private async Task RefreshSnapshot", "private async Task Start(")
        self.ordered(refresh, "if (!IsCurrentSnapshot(ticket)) return", "captions.Accept(snapshot, ticket.Sid)",
                     "HasUploadingTrack() && !client.CaptureAllowed", "DropLiveCaptions()", "var stopping = StopAll()", "await stopping")


class WindowsDirectoryReferenceTests(unittest.TestCase):
    def test_13_workspace_boundaries_unicode_and_roles(self):
        payload = workspace_payload()
        payload["workspaces"][0]["id"] = "a" * 128
        payload["active_tenant_id"] = "a" * 128
        payload["workspaces"][0]["name"] = "𠮷" * 100
        self.assertEqual(len(workspaces(payload)[0][0].name), 100)
        for value in ("", " ", "a" * 101, "a\u0001", "a\u200b", "a\ud800"):
            bad = workspace_payload(); bad["workspaces"][0]["name"] = value
            with self.assertRaises(ValueError): workspaces(bad)
        for role in ("admin", "removed", "owner"):
            bad = workspace_payload(); bad["workspaces"][0]["role"] = role
            with self.assertRaises(ValueError): workspaces(bad)

    def test_14_reject_duplicate_missing_active_invalid_ids_and_201(self):
        payload = workspace_payload(); payload["workspaces"] *= 2
        with self.assertRaises(ValueError): workspaces(payload)
        payload = workspace_payload(); payload["active_tenant_id"] = "ten_missing"
        with self.assertRaises(ValueError): workspaces(payload)
        for value in ("", "x" * 129, "a/b", "a?b", "中文", 1):
            with self.assertRaises(ValueError): identifier(value)
        payload = workspace_payload(); payload["workspaces"] = [dict(payload["workspaces"][0], id=f"ten_{i}") for i in range(201)]
        with self.assertRaises(ValueError): workspaces(payload)

    def test_15_positive_safe_integer_not_bool_float_or_string(self):
        for value in (1, MAX_SAFE): self.assertEqual(version(value), value)
        for value in (True, False, 0, -1, MAX_SAFE + 1, 1.0, "1", None):
            with self.assertRaises(ValueError): version(value)

    def test_16_session_permission_bool_read_and_optional_owner_identifier(self):
        self.assertEqual(sessions(session_payload())[0].id, "ses_a")
        for field in ("read", "capture", "control", "edit", "export", "owner"):
            for value in (1, 0, "true", None):
                bad = session_payload(); bad["sessions"][0]["permissions"][field] = value
                with self.assertRaises(ValueError): sessions(bad)
            bad = session_payload(); del bad["sessions"][0]["permissions"][field]
            with self.assertRaises(KeyError): sessions(bad)
        bad = session_payload(); bad["sessions"][0]["permissions"]["read"] = False
        with self.assertRaises(ValueError): sessions(bad)
        bad = session_payload(); bad["sessions"][0]["tenant_id"] = "ten_other"
        with self.assertRaises(ValueError): sessions(bad)

    def test_17_sessions_metadata_only_atomic_reference_rejects_last_bad_row(self):
        payload = session_payload(); previous = sessions(payload)
        payload["sessions"].append(copy.deepcopy(payload["sessions"][0]))
        with self.assertRaises(ValueError): sessions(payload)
        self.assertEqual(previous[0].title, "Synthetic metadata")
        self.assertFalse(hasattr(previous[0], "segments"))
        self.assertNotIn("MUST NOT BE CACHED", repr(previous))
        payload = session_payload(); payload["sessions"][0]["state"] = "draining"
        payload["sessions"][0]["completed"] = True
        self.assertTrue(sessions(payload)[0].completed)

    def test_18_session_count_title_empty_and_malformed_late_rows(self):
        payload = session_payload(); template = payload["sessions"][0]
        payload["sessions"] = [dict(template, id=f"ses_{i}", title="𠮷" * 160) for i in range(200)]
        self.assertEqual(len(sessions(payload)), 200)
        payload["sessions"].append(dict(template, id="ses_201"))
        with self.assertRaises(ValueError): sessions(payload)
        payload = session_payload(); payload["sessions"][0]["completed"] = 1
        with self.assertRaises(ValueError): sessions(payload)
        payload = session_payload(); payload["sessions"][0]["title"] = " "
        with self.assertRaises(ValueError): sessions(payload)
        self.assertEqual(sessions({"sessions": []}), ())


if __name__ == "__main__":
    unittest.main()
