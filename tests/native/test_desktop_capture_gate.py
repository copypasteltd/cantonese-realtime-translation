"""Desktop stop-first admission-hint source checks and independent oracle ONLY.

No C#/.NET/Swift decoder execution, compiler/SDK, app, browser, device/audio,
service, provider, container or real network. Source assertions cover the actual
selected-access/start paths; the Python oracle is not native decoder evidence.
Native Pause/Resume controls and full T07 acceptance remain deferred.
"""
from copy import deepcopy
from pathlib import Path
import unittest

from capture_gate_reference import CaptureGateReference, can_capture, capture_paused, document

ROOT = Path(__file__).resolve().parents[2]
WIN = (ROOT / "apps/windows/Native/WorkspaceDirectory.cs").read_text(encoding="utf-8")
WIN_API = (ROOT / "apps/windows/Native/ApiClient.cs").read_text(encoding="utf-8")
WIN_UI = (ROOT / "apps/windows/MainWindow.cs").read_text(encoding="utf-8")
MAC = (ROOT / "apps/macos/Sources/WorkspaceDirectory.swift").read_text(encoding="utf-8")
MAC_API = (ROOT / "apps/macos/Sources/NativeAPI.swift").read_text(encoding="utf-8")
MAC_MODEL = (ROOT / "apps/macos/Sources/WorkspaceModel.swift").read_text(encoding="utf-8")


def section(source, first, last):
    start = source.index(first)
    return source[start:source.index(last, start + len(first))]


def snapshot(**changes):
    value = dict(id="session", state="idle", completed=False, expires_at=2000,
                 permissions=dict(read=True, capture=True, control=False, edit=False, export=False, owner=False))
    value.update(changes)
    return value


class DesktopCaptureGateSourceTests(unittest.TestCase):
    def ordered(self, source, *parts):
        position = 0
        for part in parts:
            found = source.find(part, position)
            self.assertNotEqual(found, -1, "Missing/out-of-order source: " + part)
            position = found + len(part)

    def test_01_windows_optional_last_constructor_and_strict_present_hint(self):
        declaration = WIN[WIN.index("public sealed record SessionMetadata("):].split("\n", 1)[0]
        self.assertTrue(declaration.endswith("SessionPermissions Permissions, bool CapturePaused = false)"))
        parser = section(WIN, "public static SessionMetadata ParseSessionMetadata", "public static SelectedSessionAccess ParseSelectedSession")
        self.assertIn('row.TryGetProperty("capture_paused", out _) ? ReadBoolean(row, "capture_paused") : false', parser)
        self.ordered(parser, 'var capturePaused =', 'return new SessionMetadata(', 'owner), capturePaused)')
        boolean = section(WIN, "private static bool ReadBoolean", "private static JsonElement RequiredArray")
        self.assertIn("value.ValueKind is not (JsonValueKind.True or JsonValueKind.False)", boolean)
        self.assertIn("throw Invalid()", boolean)  # null/string/int all fail this exact JSON-kind check.
        self.assertIn("return value.ValueKind == JsonValueKind.True", boolean)

    def test_02_windows_selected_projection_blocks_before_track_and_physical_start(self):
        access = section(WIN, "public sealed record SelectedSessionAccess", "public static class WorkspaceDirectory")
        self.assertIn("!Metadata.CapturePaused && Metadata.Permissions.Read && Metadata.Permissions.Capture", access)
        for required in ("!Metadata.Completed", 'Metadata.State != "draining"', "ExpiresAt.Value"):
            self.assertIn(required, access)
        selected = section(WIN, "public static SelectedSessionAccess ParseSelectedSession", "public static bool IsIdentifier")
        self.ordered(selected, "var metadata = ParseSessionMetadata(row)", "new SelectedSessionAccess(metadata, expiresAt, quality)")
        fresh = section(WIN_API, "public async Task RefreshCapturePermissionAsync", "// Separate GET boundary")
        self.ordered(fresh, "await SnapshotValidatedAsync()", "!selectedAccess.CanCapture", "throw new InvalidOperationException")
        create = section(WIN_API, "public async Task<JsonElement> CreateTrackAsync", "public Task<JsonElement> RenewTrackAsync")
        self.ordered(create, "!selectedAccess.CanCapture", "new PendingCreation", "await SendCoreAsync(HttpMethod.Post")
        start = section(WIN_UI, "private async Task Start(", "private Task Stop(")
        self.ordered(start, "if (upload)", "await client.RefreshCapturePermissionAsync()", "!client.CaptureAllowed",
                     "await client.CreateTrackAsync(t.Type)", "await candidate.ConnectAsync", "!client.CaptureAllowed",
                     "source = new WasapiSource", "source.Start()")

    def test_03_macos_directory_hint_requires_actual_bool_when_present(self):
        summary = section(MAC, "struct SessionSummary:", "struct SessionSummaryList:")
        self.assertIn("let capturePaused: Bool", summary)
        self.assertIn('case capturePaused = "capture_paused"', summary)
        self.assertIn("capturePaused = try c.contains(.capturePaused) ? c.decode(Bool.self, forKey: .capturePaused) : false", summary)
        for forbidden in ("decodeIfPresent", "try?", "NSNumber", "as? Bool"):
            self.assertNotIn(forbidden, summary)  # Explicit null cannot fall back to false.
        self.ordered(summary, "capturePaused = try", "guard permissions.read")
        rows = section(MAC, "struct SessionSummaryList:", "// Only an explicit GET")
        self.assertIn("DirectoryValidation.array(SessionSummary.self, from: c, key: .sessions)", rows)

    def test_04_macos_actual_full_snapshot_decodes_and_keeps_legacy_callers(self):
        native = section(MAC_API, "struct NativeSnapshot:", "@MainActor final class NativeAPI")
        self.assertIn("let capturePaused: Bool", native)
        self.assertIn('case capturePaused = "capture_paused"', native)
        constructor = next(line for line in native.splitlines() if line.strip().startswith("init(id:"))
        self.assertTrue(constructor.endswith("expiresAt: Double? = nil, capturePaused: Bool = false, translationDrafts: [TranslationDraft] = []) throws {"))
        self.assertIn("self.capturePaused = capturePaused", native)
        decoder = section(native, "init(from decoder:", "func validateScope(")
        self.assertIn("capturePaused: c.contains(.capturePaused) ? c.decode(Bool.self, forKey: .capturePaused) : false", decoder)
        self.assertNotIn("decodeIfPresent(Bool.self, forKey: .capturePaused)", decoder)
        self.assertNotIn("try?", decoder)
        self.ordered(decoder, "try self.init(", "capturePaused:", "expiryKnown = c.contains(.expiresAt)")

    def test_05_macos_selected_bool_and_fresh_start_preflight_are_independent(self):
        selected = section(MAC_API, "private struct SelectedAccess", "private var selectedAccess:")
        self.assertIn("let capturePaused: Bool", selected)
        remember = section(MAC_API, "private func remember(", "private func scopedRequest")
        self.ordered(remember, "try value.validateScope(selected: tenant)", "selectedAccess = SelectedAccess(", "capturePaused: value.capturePaused")
        create = section(MAC_API, "func createTrack(source:", "// Called at 240s")
        self.ordered(create, "let access = selectedAccess", "!access.capturePaused", "access.permissions?.capture == true",
                     "let tag =", "PendingCreation(", "await request(")
        can_start = section(MAC_MODEL, "var canStart:", "var canCreateSession:")
        self.assertIn("snapshot?.capturePaused == false && snapshot?.permissions?.capture == true", can_start)
        start = section(MAC_MODEL, "func start()", "func stop(reason:")
        self.ordered(start, "guard canStart", "await fetchSnapshot", "snapshot?.capturePaused == false",
                     "snapshot?.permissions?.capture == true", "snapshot?.capabilities.ready", "capture.prepare",
                     "api.createTrack", "stream.connect", "guard snapshot?.capturePaused == false", "capture.start")

    def test_06_atomic_publications_and_policy_only_scope_remain_unchanged(self):
        win_rows = section(WIN, "public static SessionDirectory ParseSessions", "public static SessionMetadata ParseSessionMetadata")
        self.ordered(win_rows, "var next = ParseSessionMetadata(row)", "parsed.Add(next)", "return new SessionDirectory(parsed.ToArray())")
        win_snapshot = section(WIN_API, "private async Task<JsonElement> SnapshotValidatedAsync", "private static void ValidateTrackGrant")
        self.ordered(win_snapshot, "WorkspaceDirectory.ParseSelectedSession(snapshot, sid, tenant)", "CheckGeneration(ticket)", "selectedAccess = access")
        mac_fetch = section(MAC_MODEL, "private func fetchSnapshot(", "private func startPolling()")
        self.ordered(mac_fetch, "await api.snapshot()", "try value.validateScope(selected: tenant)", "snapshot = draining ? value.removingPartials() : value")
        self.assertIn('state is not ("idle" or "live" or "draining")', WIN)
        self.assertIn('["idle", "live"].contains(snapshot?.state ?? "")', MAC_MODEL)
        # Directory projections remain passive; explicit controls now live in a dedicated API/UI.
        for source in (WIN, MAC):
            for forbidden in ("/capture-gate", "capture_gate_version", "gateVersion", "loadToken"):
                self.assertNotIn(forbidden, source)
        self.assertIn("/capture-gate", MAC_API)
        self.assertIn("/capture-gate", WIN_API)
        for source in (WIN, MAC):
            for forbidden in ("URLSession", "HttpClient", "File.Write", "UserDefaults", "Task {"):
                self.assertNotIn(forbidden, source)


class DesktopCaptureGateReferenceTests(unittest.TestCase):
    """Lead-owned independent policy oracle; never a C# or Swift execution shim."""
    def test_07_reference_omission_and_both_real_bools_are_compatible(self):
        self.assertIs(capture_paused(snapshot()), False)
        for paused in (False, True):
            with self.subTest(paused=paused):
                self.assertIs(capture_paused(snapshot(capture_paused=paused)), paused)
        self.assertTrue(can_capture(snapshot()))
        self.assertTrue(can_capture(snapshot(capture_paused=False)))

    def test_08_reference_rejects_null_strings_numbers_and_containers(self):
        for invalid in (None, "true", "false", "", 0, 1, -1, 0.0, 1.0, [], {}, [True]):
            with self.subTest(invalid=invalid):
                value = snapshot(capture_paused=invalid)
                with self.assertRaises(ValueError):
                    capture_paused(value)
                with self.assertRaises(ValueError):
                    can_capture(value)

    def test_09_reference_paused_denies_even_capture_true_without_mutation(self):
        for state in ("idle", "live", "draining"):
            with self.subTest(state=state):
                value = snapshot(state=state, capture_paused=True)
                before = deepcopy(value)
                self.assertFalse(can_capture(value))
                self.assertIs(value["permissions"]["capture"], True)
                self.assertEqual(value, before)  # No role/permission or recording-state rewrite.

    def test_10_reference_resume_hint_never_grants_permissions_or_lifetime(self):
        base = snapshot(capture_paused=False)
        cases = [dict(completed=True), dict(state="draining"), dict(expires_at=1000), dict(expires_at=999)]
        for changes in cases:
            with self.subTest(changes=changes):
                self.assertFalse(can_capture(dict(deepcopy(base), **changes)))
        for permission in ("read", "capture"):
            for invalid in (False, None, "true", 1):
                value = deepcopy(base); value["permissions"][permission] = invalid
                self.assertFalse(can_capture(value))
        for other in ("owner", "control", "edit", "export"):
            value = deepcopy(base); value["permissions"][other] = False
            self.assertTrue(can_capture(value))

    def test_11_reference_confirmed_pause_resume_never_automatically_starts(self):
        gate = CaptureGateReference()
        gate.load(); gate.confirmed = True
        receipt = gate.submit(True)
        self.assertEqual(document(receipt, "session")["version"], 1)
        self.assertEqual(gate.started, 0)
        with self.assertRaisesRegex(ValueError, "session_capture_paused"):
            gate.start()
        gate.load(); gate.confirmed = True
        resumed = gate.submit(False)
        self.assertEqual(resumed["version"], 2)
        self.assertEqual(gate.started, 0)
        gate.start()  # Only this explicit new Start changes the independent source counter.
        self.assertEqual(gate.started, 1)

    def test_12_reference_conflict_requires_reload_without_hidden_retry(self):
        gate = CaptureGateReference()
        gate.load(); gate.confirmed = True; gate.version = 1
        with self.assertRaisesRegex(ValueError, "version_conflict"):
            gate.submit(True)
        self.assertEqual(len(gate.posts), 1)
        with self.assertRaisesRegex(ValueError, "reload_required"):
            gate.submit(True)
        self.assertEqual(len(gate.posts), 1)
        self.assertEqual(gate.started, 0)
        gate.load(); gate.confirmed = True
        self.assertEqual(gate.submit(True)["version"], 2)
        self.assertEqual(len(gate.posts), 2)
        self.assertEqual(gate.started, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
