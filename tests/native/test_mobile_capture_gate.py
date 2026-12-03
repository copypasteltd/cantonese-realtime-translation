"""T07 mobile admission guards: 12 offline source/finite-reference tests.

These inspect Android/iOS sources and use the lead-owned independent gate oracle
plus existing directory requirement examples. They do NOT execute Kotlin,
org.json, Swift/JSONDecoder, native compilers/SDKs/apps, services, sockets,
browsers, audio, models or providers. Explicit native control UI now has separate source-only suites.
Android's current OS permission request precedes its service's fresh GET; its
source checks here prove rejection before track allocation/AudioRecord only.
"""
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from capture_gate_reference import capture_paused, can_capture, CaptureGateReference
from test_android_directory import block, selected as android_selected, summary as android_summary
from test_ios_directory import validate_rows as ios_validate_rows

ROOT = HERE.parents[1]
ANDROID = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"
IOS = ROOT / "apps/ios/Sources"
FLAGS = ("read", "capture", "control", "owner", "export", "edit")
INVALID_FLAGS = (None, "true", "false", "", 0, 1, 0.0, 1.0, [], {}, [False])


def fixture(**changes):
    row = {
        "id": "session", "tenant_id": "workspace", "title": "Synthetic metadata",
        "state": "idle", "completed": False, "version": 7, "expires_at": 2000,
        "permissions": {name: name in ("read", "capture", "control", "export") for name in FLAGS},
        "tracks": [], "segments": [], "partial_segments": [],
    }
    row.update(deepcopy(changes))
    return row


def reference_summary(value, platform):
    """Requirement composition, not a port/execution of either native decoder."""
    if platform == "android":
        metadata = android_summary(value)
    else:
        ios_validate_rows([value], tenant="workspace")
        metadata = {key: deepcopy(value[key]) for key in ("id", "title", "state", "completed", "version", "permissions")}
    metadata["capture_paused"] = capture_paused(value)
    return metadata


def publish_reference_rows(state, rows, platform):
    # A bad later row must not partially publish the already-validated prefix.
    candidate = [reference_summary(row, platform) for row in rows]
    state["rows"] = candidate


class SourceAssertions(unittest.TestCase):
    def ordered(self, text, *parts):
        offset = 0
        for part in parts:
            found = text.find(part, offset)
            self.assertGreaterEqual(found, 0, "missing/out-of-order " + part)
            offset = found + len(part)

    def assert_pause_truth_table(self):
        # Even inconsistent permission=true cannot overrule admission. Opening
        # admission alone cannot overrule completed/state/expiry/capture rights.
        for paused, capture, completed, state, expiry in product(
                (False, True), (False, True), (False, True),
                ("idle", "live", "draining"), (None, 999, 1000, 1001)):
            row = fixture(capture_paused=paused, completed=completed, state=state, expires_at=expiry)
            row["permissions"]["capture"] = capture
            expected = (not paused and capture and not completed and state in ("idle", "live")
                        and (expiry is None or 1000 < expiry))
            with self.subTest(paused=paused, capture=capture, completed=completed, state=state, expiry=expiry):
                self.assertEqual(can_capture(row, now=1000), expected)


class AndroidCaptureGateTests(SourceAssertions):
    @classmethod
    def setUpClass(cls):
        cls.directory = (ANDROID / "WorkspaceDirectory.kt").read_text(encoding="utf-8")
        cls.api = (ANDROID / "NativeApi.kt").read_text(encoding="utf-8")
        cls.stream = (ANDROID / "NativeStream.kt").read_text(encoding="utf-8")
        cls.service = (ANDROID / "MicrophoneService.kt").read_text(encoding="utf-8")

    def test_01_android_default_last_and_missing_vs_strict_present_bool(self):
        declaration = self.directory.split("data class SessionSummary(", 1)[1].split("data class WorkspaceDirectory", 1)[0]
        self.assertRegex(declaration, r"val permissions: SessionPermissions, val capturePaused: Boolean = false\)")
        decode = block(self.directory, "private fun summary(")
        self.assertIn('if (value.has("capture_paused")) flag(value.opt("capture_paused")) else false', decode)
        self.assertIn("require(value is Boolean)", block(self.directory, "private fun flag("))
        self.assertNotIn("optBoolean(", self.directory)
        self.assertIs(reference_summary(fixture(), "android")["capture_paused"], False)
        for value in (False, True):
            row = fixture(capture_paused=value)
            self.assertIs(reference_summary(json.loads(json.dumps(row)), "android")["capture_paused"], value)
        for value in INVALID_FLAGS:
            with self.subTest(value=value), self.assertRaises(ValueError):
                reference_summary(fixture(capture_paused=value), "android")

    def test_02_android_paused_denies_even_when_permission_claims_true(self):
        selected_access = block(self.directory, "data class SelectedSessionAccess(")
        self.assertIn("summary.permissions.read && summary.permissions.capture && !summary.capturePaused && !summary.completed", selected_access)
        self.assertIn('summary.state in setOf("idle", "live")', selected_access)
        self.assertIn("expiresAt == null || now < expiresAt", selected_access)
        self.assert_pause_truth_table()
        unreadable = fixture(capture_paused=False)
        unreadable["permissions"]["read"] = False
        self.assertFalse(can_capture(unreadable))

    def test_03_android_nonowner_read_only_retains_metadata_and_permissions(self):
        decode = block(self.directory, "private fun summary(")
        self.assertIn("require(access.read)", decode)
        self.assertNotRegex(decode, r"require\(access\.(?:capture|owner|control)\)")
        for paused in (False, True):
            row = fixture(capture_paused=paused)
            row["permissions"].update(capture=False, owner=False)
            summary = reference_summary(row, "android")
            self.assertEqual(summary["permissions"], row["permissions"])
            self.assertEqual(summary["title"], row["title"])
            self.assertTrue(summary["permissions"]["read"])
            self.assertTrue(summary["permissions"]["export"])
            self.assertFalse(can_capture(row))

    def test_04_android_late_invalid_row_never_partially_publishes_directory(self):
        rows = block(self.directory, "fun sessions(")
        self.ordered(rows, "val item = summary(row(rows.opt(i)), currentTenant)", "result.add(item)", "return result.toList()")
        listing = block(self.api, "fun sessions(")
        self.ordered(listing, "DirectoryMetadata.sessions(", "requireCurrent(identity)", "return result")
        for position in (0, 2):
            for invalid in INVALID_FLAGS:
                state = {"rows": [{"id": "old"}], "captions": ["synthetic existing text"]}
                before = deepcopy(state)
                incoming = [fixture(id="s" + str(index), capture_paused=False) for index in range(3)]
                incoming[position]["capture_paused"] = invalid
                with self.subTest(position=position, invalid=invalid), self.assertRaises(ValueError):
                    publish_reference_rows(state, incoming, "android")
                self.assertEqual(state, before)
        state = {"rows": []}
        publish_reference_rows(state, [fixture(capture_paused=True)], "android")
        self.assertIs(state["rows"][0]["capture_paused"], True)

    def test_05_android_selected_snapshot_validation_precedes_track_and_source(self):
        selected = block(self.directory, "fun selected(")
        self.ordered(selected, "val item = summary(value, currentTenant)", "value.has(\"expires_at\")", "return SelectedSessionAccess(item, currentTenant, expiry)")
        snapshot = block(self.api, "fun snapshot()")
        self.ordered(snapshot, 'performRequest("/v1/sessions/" + sid', "CaptionProjection.parse(value, sid)",
                     "DirectoryMetadata.selected(value, requireWorkspace(), sid)", "acceptCaptureSnapshotLocked(access, captureFence)")
        publish = block(self.api, "private fun acceptCaptureSnapshotLocked(")
        self.ordered(publish, "fence == captureAuthorityFence", "needsFreshCapture = false", "selectedSessionAccess = if (needsFreshCapture) withoutCapture(access) else access")
        preflight = block(self.stream, "fun prepareUpload(")
        self.ordered(preflight, "val value = run.api.snapshot()", "NativeStartGate.valid(startTicket)", "check(run.api.mayCapture())")
        start = block(self.service, "override fun onStartCommand(")
        self.ordered(start, "NativeStream.prepareUpload(run, startTicket)", "run.api.mayCapture()", "val lease = run.api.createTrack()", "else startSource(stream)")
        for invalid in INVALID_FLAGS:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                reference_summary(fixture(capture_paused=invalid), "android")
        row = fixture(capture_paused=True)
        android_selected(row)  # Paused metadata remains readable/selectable.
        self.assertFalse(can_capture(row))

    def test_06_android_state_lifetime_and_native_control_boundary_remain(self):
        decode = block(self.directory, "private fun summary(")
        self.assertIn('state in setOf("idle", "live", "draining")', decode)
        self.assertNotIn('"paused"', decode)
        self.assertNotIn("capture-gate", self.directory)
        self.assertNotRegex(self.directory, r"(?:URLSession|OkHttpClient|requestPermissions|AudioRecord|Idempotency-Key)")
        for state in ("paused", "resumed", "stopped", "recording"):
            with self.subTest(state=state), self.assertRaises(ValueError):
                reference_summary(fixture(state=state, capture_paused=False), "android")
        gate = CaptureGateReference()
        gate.load(); gate.confirmed = True; gate.submit(True)
        self.assertEqual(gate.started, 0)
        gate.load(); gate.confirmed = True; gate.submit(False)
        self.assertEqual(gate.started, 0)  # Resume admission is not automatic Start.
        expired = fixture(capture_paused=False, expires_at=1000)
        self.assertFalse(can_capture(expired, now=1000))


class IOSCaptureGateTests(SourceAssertions):
    @classmethod
    def setUpClass(cls):
        cls.directory = (IOS / "WorkspaceDirectory.swift").read_text(encoding="utf-8")
        cls.projection = (IOS / "CaptionProjection.swift").read_text(encoding="utf-8")
        cls.api = (IOS / "NativeAPI.swift").read_text(encoding="utf-8")
        cls.app = (IOS / "App.swift").read_text(encoding="utf-8")

    def test_07_ios_summary_optional_missing_only_uses_actual_bool_decode(self):
        summary = block(self.directory, "struct SessionSummary:")
        decode = block(summary, "init(from decoder:")
        self.assertIn("let capturePaused: Bool", summary)
        self.assertIn('capturePaused = "capture_paused"', summary)
        self.assertIn("capturePaused = c.contains(.capturePaused) ? try c.decode(Bool.self, forKey: .capturePaused) : false", decode)
        self.assertNotIn("decodeIfPresent", decode)
        self.assertNotRegex(decode, r"try\?|NSNumber|boolValue")
        self.assertIs(reference_summary(fixture(), "ios")["capture_paused"], False)
        for value in (False, True):
            self.assertIs(reference_summary(fixture(capture_paused=value), "ios")["capture_paused"], value)
        for invalid in INVALID_FLAGS:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                reference_summary(fixture(capture_paused=invalid), "ios")

    def test_08_ios_actual_selected_snapshot_propagates_flag_before_publication(self):
        snapshot = block(self.projection, "struct SessionSnapshot:")
        decode = block(snapshot, "init(from decoder:")
        self.assertIn('capturePaused = "capture_paused"', snapshot)
        self.assertIn("let capturePaused: Bool", snapshot)
        self.ordered(decode, "for row in durable", "for row in live",
                     "capturePaused = c.contains(.capturePaused) ? try c.decode(Bool.self, forKey: .capturePaused) : false",
                     "id = sid; segments = durable; partial_segments = live.filter")
        self.assertNotIn("decodeIfPresent", decode)
        self.assertNotRegex(decode, r"try\?")
        self.assertIn("capturePaused: capturePaused", block(snapshot, "var access: SessionAccess"))
        self.assertIn("capturePaused: Bool = false, allTracksEnded: Bool = false, translation_drafts: [TranslationDraft] = [])", snapshot)
        self.assertIn("self.capturePaused = capturePaused", snapshot)
        selection = block(self.api, "func selectSession(")
        self.ordered(selection, 'let value: SessionSnapshot = try await request("v1/sessions/" + id',
                     "try value.validateSelection(id: id, tenant: tenant)", "selectedAccess = value.access")
        state = {"selected": fixture(), "captions": ["synthetic existing durable text"]}
        before = deepcopy(state)
        for invalid in INVALID_FLAGS:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                candidate = reference_summary(fixture(capture_paused=invalid), "ios")
                state["selected"] = candidate
            self.assertEqual(state, before)

    def test_09_ios_access_explicitly_blocks_paused_and_keeps_old_guards(self):
        access = block(self.directory, "struct SessionAccess:")
        allowed = block(access, "var captureAllowed:")
        self.assertIn("permissions?.read == true && permissions?.capture == true && !capturePaused && completed == false", allowed)
        for token in ('state == "idle" || state == "live"', "version != nil && expiryKnown",
                      "DirectoryValidation.now < expires_at!", "&& providerReady"):
            self.assertIn(token, allowed)
        self.assertNotIn("permissions?.owner", allowed)
        self.assertIn("providerReady: Bool, capturePaused: Bool = false, allTracksEnded: Bool = false)", access)
        self.assertIn("self.capturePaused = capturePaused", access)
        self.assert_pause_truth_table()

    def test_10_ios_bad_last_flag_aborts_entire_directory_decode(self):
        summaries = block(self.directory, "struct SessionSummaryList:")
        self.assertIn("sessions = try DirectoryValidation.rows(c, .sessions)", summaries)
        rows = block(self.directory, "static func rows<")
        self.ordered(rows, "result.append(try input.decode(T.self))", "return result")
        refresh = block(self.app, "func refreshSessions()")
        self.ordered(refresh, "await owner.sessions()", "currentDirectory(owner", "workspaceID == tenant", "sessionRows = value.sessions")
        for position in (0, 2):
            for invalid in INVALID_FLAGS:
                state = {"rows": [{"id": "old"}], "captions": ["synthetic existing text"]}
                before = deepcopy(state)
                incoming = [fixture(id="s" + str(index), capture_paused=False) for index in range(3)]
                incoming[position]["capture_paused"] = invalid
                with self.subTest(position=position, invalid=invalid), self.assertRaises(ValueError):
                    publish_reference_rows(state, incoming, "ios")
                self.assertEqual(state, before)
        state = {"rows": []}
        publish_reference_rows(state, [fixture(), fixture(id="new", capture_paused=True)], "ios")
        self.assertEqual([row["capture_paused"] for row in state["rows"]], [False, True])

    def test_11_ios_fresh_start_guard_before_permission_track_or_source(self):
        snapshot = block(self.api, "func snapshot()")
        self.ordered(snapshot, "selectedAccess = nil", "let value: SessionSnapshot = try await request(",
                     "try value.validateSelection(id: id, tenant: tenant)", "selectedAccess = value.access")
        start = block(self.app, "func start(")
        self.ordered(start, "if !diagnostic", "await owner.freshSelectedSnapshot()", "currentRun(ticket, identity: identity)",
                     "snapshot.access.captureAllowed", "await capture.permission()", "await owner.createTrack()", "try capture.start(ingress: mailbox)")
        self.assertIn("diagnostic || canStartUpload", start)
        create = block(self.api, "func createTrack(")
        self.ordered(create, "selectedAccess?.captureAllowed == true", "try await request(")
        requested = []
        for invalid in INVALID_FLAGS:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                row = fixture(capture_paused=invalid)
                capture_paused(row)
                requested.append("permission")
        self.assertEqual(requested, [])  # Finite reference rejection, not an OS invocation.
        self.assertFalse(can_capture(fixture(capture_paused=True)))

    def test_12_ios_read_only_metadata_and_content_not_discarded_by_pause(self):
        summary = block(self.directory, "struct SessionSummary:")
        self.assertIn("guard permissions.read else", summary)
        self.assertNotRegex(summary, r"guard\s+permissions\.(?:owner|capture)")
        selection = block(block(self.projection, "struct SessionSnapshot:"), "func validateSelection(")
        self.assertIn("permissions?.read == true", selection)
        self.assertNotIn("capturePaused", selection)
        self.assertNotIn("capture-gate", self.directory + self.projection)
        self.assertNotIn('state == "paused"', self.directory)
        for paused in (False, True):
            row = fixture(capture_paused=paused)
            row["permissions"].update(capture=False, owner=False)
            row["segments"] = [{"source_text": "synthetic retained readable content"}]
            original = deepcopy(row)
            metadata = reference_summary(row, "ios")
            self.assertEqual(metadata["permissions"], row["permissions"])
            self.assertTrue(metadata["permissions"]["read"])
            self.assertFalse(metadata["permissions"]["owner"])
            self.assertFalse(can_capture(row))
            self.assertEqual(row, original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
