"""macOS source assertions + independent Python oracle cases ONLY.

No Swift compiler, XCTest runner, SDK, app, HTTP, browser, audio, model or container
is executed. Passing these checks is NOT native compilation/runtime acceptance.
Shared vectors/oracle are read-only inputs owned by the coordinating lead.
"""
import copy
import json
from pathlib import Path
import re
import unittest

from caption_reference import ProjectionRejected, ScopedProjection, project

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "apps" / "macos"
API = (MAC / "Sources/NativeAPI.swift").read_text(encoding="utf-8")
MODEL = (MAC / "Sources/WorkspaceModel.swift").read_text(encoding="utf-8")
PROJECTION = (MAC / "Sources/CaptionProjection.swift").read_text(encoding="utf-8")
APP = (MAC / "Sources/App.swift").read_text(encoding="utf-8")
VECTORS = json.loads((Path(__file__).parent / "caption-vectors.json").read_text(encoding="utf-8"))


def section(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start))]


def vector(name):
    return copy.deepcopy(next(case["snapshot"] for case in VECTORS["vectors"] if case["name"] == name))


class MacOSPartialSourceTests(unittest.TestCase):
    def ordered(self, text, *parts):
        position = 0
        for part in parts:
            found = text.find(part, position)
            self.assertNotEqual(found, -1, f"Missing/out-of-order source: {part}")
            position = found + len(part)

    def test_01_typed_snapshot_whole_decode_and_legacy_default(self):
        snapshot = section(API, "struct NativeSnapshot:", "@MainActor final class NativeAPI")
        for text in ("init(from decoder: Decoder) throws", "partialSegments: [PartialCaptionSegment] = []",
                     'case partialSegments = "partial_segments"', "CaptionValidation.array(CaptionSegment.self",
                     "CaptionValidation.array(PartialCaptionSegment.self", "c.contains(.partialSegments)",
                     "let projection = try CaptionProjection", "self.projection = projection"):
            self.assertIn(text, snapshot)
        self.assertNotIn("decodeIfPresent([PartialCaptionSegment]", snapshot)
        self.assertIn("nestedUnkeyedContainer(forKey: key)", PROJECTION)

    def test_02_numeric_bool_and_unicode_are_strict(self):
        for text in ("safeIntegerMax = 9_007_199_254_740_991", "value <= safeIntegerMax",
                     "value.unicodeScalars.count <= maximum", ".control, .format, .surrogate",
                     "decode(Int.self, forKey: .revision)", "decode(Bool.self, forKey: .isFinal)"):
            self.assertIn(text, API + PROJECTION)
        for text in ("maximum: 2000, nonblank: true", "maximum: 4000", "sourceRevision <= revision"):
            self.assertIn(text, API)
        self.assertNotIn("NSNumber", PROJECTION)
        self.assertNotIn("Int(Double", API + PROJECTION)

    def test_03_partial_never_accepts_translation_cursor_or_event(self):
        partial = section(PROJECTION, "struct PartialCaptionSegment:", "struct CaptionRow:")
        for text in ("decode(Bool.self, forKey: .isFinal) == false", "!c.contains(.cursor)",
                     "!c.contains(.eventID)", "!c.decodeNil(forKey: .translatedText)",
                     'c.decode(String.self, forKey: .type) != "asr.partial"',
                     "sourceRevision == revision", "CaptionValidation.identifier(sessionID)"):
            self.assertIn(text, partial)
        stored = partial[:partial.index("enum CodingKeys:")]
        self.assertNotIn("translatedText", stored)
        self.assertNotIn("cursor", stored)
        self.assertIn("c.decode(Bool.self, forKey: .isFinal) == true", API)

    def test_04_separate_caps_known_tracks_duplicates_and_final_wins(self):
        for text in ("maximumDurable = 10_000", "maximumPartials = 64", "tracks.count <= 100",
                     "known.updateValue(track.sourceType, forKey: track.id) == nil", "known[partial.trackID] != nil",
                     "seenTracks.insert(partial.trackID).inserted", "partial.sessionID == sessionID",
                     'finals.insert(segment.trackID + ":" + segment.id).inserted',
                     '!finals.contains(partial.trackID + ":" + partial.id)', '["mic", "system", "tab"]'):
            self.assertIn(text, PROJECTION)
        self.assertNotIn("static var", PROJECTION)
        self.assertNotIn("UserDefaults", PROJECTION)
        self.assertNotIn("merge", PROJECTION)

    def test_05_ui_uses_bounded_temporary_untranslated_rows(self):
        self.assertIn("maximumRenderedFinals = 200", PROJECTION)
        self.assertIn("ordered.suffix(Self.maximumRenderedFinals)", PROJECTION)
        self.assertIn("rows = finalRows + partialRows", PROJECTION)
        self.assertIn("translatedText: nil, translationState: nil, temporary: true", PROJECTION)
        self.assertIn("ForEach(model.captionRows)", APP)
        self.assertIn("Temporary · untranslated · may be replaced", APP)
        self.assertNotIn("ForEach(model.snapshot?.segments", APP)
        self.assertIn("let segments: [CaptionSegment]", API)

    def test_06_atomic_snapshot_publication_and_narrow_partial_clear(self):
        fetch = section(MODEL, "private func fetchSnapshot(", "private func startPolling()")
        self.ordered(fetch, "let value = try await api.snapshot()", "serial == requestSerial",
                     "value.id == sessionID", "snapshot = draining ? value.removingPartials() : value")
        self.assertNotIn("segments.append", MODEL)
        self.assertNotIn("partialSegments.append", MODEL)
        clear = section(API, "func removingPartials() -> NativeSnapshot", "@MainActor final class NativeAPI")
        self.assertIn("copy.projection = projection.removingPartials()", clear)
        self.assertNotIn("segments =", clear)
        self.assertIn("rows.filter { !$0.temporary }", PROJECTION)

    def test_07_snapshot_get_captures_owner_sid_serial_before_await(self):
        fetch = section(MODEL, "private func fetchSnapshot(", "private func startPolling()")
        self.ordered(fetch, "owns(api, identity: identity, sessionID: sessionID)", "api.sessionID == sessionID",
                     "snapshotInFlight == nil", "let slot = UUID()", "let serial = requestSerial",
                     "await api.snapshot()", "owns(api, identity: identity, sessionID: sessionID)",
                     "serial == requestSerial")
        refresh = section(MODEL, "func refresh()", "private func fetchSnapshot(")
        self.ordered(refresh, "let api, let sessionID = selectedSessionID", "let identity = identityGeneration", "Task {")
        owner = section(MODEL, "private func owns(", "private func clearPrivateSnapshot()")
        for text in ("api === owner", "identityGeneration == identity", "selectedSessionID == sessionID", "!closed"):
            self.assertIn(text, owner)

    def test_08_one_poll_loop_and_no_manual_get_overlap(self):
        poll = section(MODEL, "private func startPolling()", "func start()")
        self.assertIn("guard pollTask == nil", poll)
        self.assertEqual(MODEL.count("pollTask = Task"), 1)
        self.assertEqual(MODEL.count("Task.sleep(nanoseconds: 1_000_000_000)"), 1)
        self.assertEqual(MODEL.count("await api.snapshot()"), 1)
        self.ordered(poll, "let identity = identityGeneration", "pollTask = Task", "await Task.sleep",
                     "self.owns(api, identity: identity, sessionID: sessionID)", "await self.fetchSnapshot")
        fetch = section(MODEL, "private func fetchSnapshot(", "private func startPolling()")
        self.assertIn("releaseSnapshotSlot(slot)", fetch)
        release = section(MODEL, "private func releaseSnapshotSlot(", "private func waitForSnapshotSlot(")
        self.ordered(release, "guard snapshotInFlight == slot", "snapshotInFlight = nil", "snapshotWaiter = nil", "waiter?.resume(returning: true)")
        self.ordered(fetch, "if automatic && active", "await api.scopedEventRead(after: changeFeed.cursor)",
                     "changeFeed.prepare", "if !staged.requiresRefresh", "changeFeed.commit(staged", "await api.snapshot()")

    def test_09_identity_and_session_changes_clear_before_task(self):
        clear = section(MODEL, "private func clearPrivateSnapshot()", "private func stopOwnSources()")
        for text in ("identityGeneration = UUID()", "requestSerial &+= 1", "pollTask?.cancel()",
                     "selectedSessionID = nil", "snapshot = nil"):
            self.assertIn(text, clear)
        for start, end in (("func login()", "func createSession()"), ("func createSession()", "func refresh()"),
                           ("func logout()", "func close()")):
            self.ordered(section(MODEL, start, end), "clearPrivateSnapshot()", "Task {")
        self.assertIn("clearPrivateSnapshot(); stopOwnSources()", MODEL[MODEL.index("func close()") :])
        start_stop = section(MODEL, "func start()", "func completeSession()")
        self.assertNotIn("identityGeneration = UUID()", start_stop)
        self.assertIn("generation = UUID()", start_stop)

    def test_10_http_statuses_have_distinct_identity_cleanup(self):
        failures = section(MODEL, "private func handleFailure(", "func login()")
        self.ordered(failures, "guard owns(owner", "case .loginRequired, .rejected(401, _):",
                     "clearPrivateSnapshot(); stopOwnSources(); owner.clearCredentials(); api = nil")
        private_loss = section(failures, "case .rejected(403, _)", "default: break")
        for status in (403, 404, 410):
            self.assertIn(f".rejected({status}, _)", private_loss)
        self.assertIn("clearPrivateSnapshot(); stopOwnSources()", private_loss)
        self.assertNotIn("clearCredentials", private_loss)
        self.assertNotIn("signedIn = false", private_loss)
        ordinary = failures[failures.index("snapshot = snapshot?.removingPartials()") :]
        self.assertNotIn("snapshot = nil", ordinary)
        self.assertIn("warn(apiStatus)", ordinary)

    def test_11_stop_refresh_and_old_callbacks_are_scoped(self):
        stop = section(MODEL, "func stop(reason:", "func completeSession()")
        self.ordered(stop, "capture.stopImmediately()", "let owner = api, identity = identityGeneration",
                     "stopTask = Task", "await startup?.value", "identity == identityGeneration", "capture.flushTail()",
                     "stream.end()", "await task.value", "identity == identityGeneration", "await fetchSnapshot(owner: owner")
        self.assertNotIn("; refresh()", stop)
        self.ordered(stop, "requestSerial &+= 1", "snapshot = snapshot?.removingPartials()", "stopTask = Task")
        for closure in ("stream.onState =", "stream.onWarning =", "stream.onFailure ="):
            line = next(line for line in MODEL.splitlines() if closure in line)
            self.assertIn("self.owns(api, identity: identity, sessionID: sessionID)", line)
            self.assertIn("self.generation == ticket", line)
        for line in MODEL.splitlines():
            if "defer {" in line and "busy = false" in line:
                self.assertTrue("owns(api" in line or "identity == identityGeneration" in line)
        logout = section(MODEL, "func logout()", "func close()")
        self.assertIn("Task { await owner?.logout() }", logout)
        self.assertNotIn("await owner?.logout();", logout)

    def test_12_startup_stays_inert_and_swiftpm_discovers_sources(self):
        init = section(MODEL, "    init()", "private func warn(")
        for forbidden in ("Task {", "login()", "startPolling()", "capture.prepare", "snapshot()"):
            self.assertNotIn(forbidden, init)
        self.assertNotIn("Timer", MODEL + PROJECTION)
        for forbidden in ("URLSession", "Task {", "await "):
            self.assertNotIn(forbidden, PROJECTION)
        package = (MAC / "Package.swift").read_text(encoding="utf-8")
        self.assertIn('.executableTarget(name: "CantoneseCaptionMac", path: "Sources")', package)
        self.assertIn("source has not been compiled or device-verified", APP)
        self.assertIn('components.path = "/v1/sessions/" + scope.sessionID + "/events"', API)
        self.assertIn('URLQueryItem(name: "after", value: after)', API)
        self.assertIn('URLQueryItem(name: "limit", value: "100")', API)
        self.assertIn('url.query == "after=" + after + "&limit=100"', API)
        self.assertNotIn("/events", PROJECTION)
        self.assertIn("if automatic && active", MODEL)

    def test_18_stop_serial_cannot_suppress_same_identity_401(self):
        fetch = section(MODEL, "private func fetchSnapshot(", "private func startPolling()")
        failure = fetch[fetch.index("        } catch {"):]
        self.ordered(failure, "parentSnapshotAuthorityFailure(error", "guard owns(api, identity: identity, sessionID: sessionID)",
                     "guard serial == requestSerial", "!Task.isCancelled", "handleFailure(error")
        authority = section(MODEL, "private func parentSnapshotAuthorityFailure(", "private func fetchSnapshot(")
        self.ordered(authority, "api === owner", "recognizesSnapshotCredential",
                     "case .loginRequired, .rejected(401, _):", "handleFailure(authority",
                     "case .rejected(403, _), .rejected(404, _), .rejected(410, _):", "guard owns(owner")
        self.assertNotIn("requestSerial", authority)
        self.assertNotIn("Task.isCancelled", authority)
        stop = section(MODEL, "func stop(reason:", "func completeSession()")
        self.assertIn("requestSerial &+= 1", stop)
        self.assertNotIn("identityGeneration = UUID()", stop)
        cleanup = section(MODEL, "private func handleFailure(", "func login()")
        revoked = section(cleanup, "case .loginRequired", "case .rejected(403")
        for text in ("clearPrivateSnapshot()", "stopOwnSources()", "owner.clearCredentials()",
                     "api = nil", "signedIn = false"):
            self.assertIn(text, revoked)
        # Authority comes from the existing API actor check, not a stale display ticket.
        request = section(API, "private func request<T: Decodable>", "private func identifier")
        self.ordered(request, "capturedBearer == bearer else", "response.statusCode == 401",
                     "resetCredentials()", "throw NativeFailure.loginRequired")


class MacOSPartialReferenceTests(unittest.TestCase):
    """These call a Python requirements oracle, never the Swift implementation."""
    def test_13_shared_json_vectors_are_reference_only(self):
        for case in VECTORS["vectors"]:
            with self.subTest(case=case["name"]):
                expected = case["expected"]
                if not expected["accept"]:
                    with self.assertRaises(ProjectionRejected):
                        project(case["snapshot"], VECTORS["expected_session_id"])
                else:
                    value = project(case["snapshot"], VECTORS["expected_session_id"])
                    self.assertEqual(len(value["segments"]), expected["durable_count"])
                    self.assertEqual(len(value["partial_segments"]), expected["partial_count"])

    def test_14_full_durable_budget_does_not_consume_partial_budget(self):
        value = vector("final_suppresses_live")
        final = value["segments"][0]
        value["segments"] = [{**final, "id": f"f{i}", "segment_id": f"f{i}", "start_ms": i, "end_ms": i + 1} for i in range(10000)]
        value["tracks"] = [{"id": f"t{i}", "source_type": "mic", "state": "active"} for i in range(64)]
        for row in value["segments"]:
            row["track_id"] = "t0"
        partial = value["partial_segments"][0]
        value["partial_segments"] = [{**partial, "id": f"live{i}", "segment_id": f"live{i}", "track_id": f"t{i}"} for i in range(64)]
        parsed = project(value, "s1")
        self.assertEqual((len(parsed["segments"]), len(parsed["partial_segments"])), (10000, 64))
        self.assertEqual(len(parsed["segments"][-200:] + parsed["partial_segments"]), 264)
        self.assertFalse(any(row["is_final"] is False for row in parsed["segments"]))
        value["segments"].append({**final, "id": "overflow", "segment_id": "overflow", "track_id": "t0"})
        with self.assertRaises(ProjectionRejected):
            project(value, "s1")

    def test_15_latest_request_and_new_identity_reject_old_results(self):
        gate = ScopedProjection(); gate.reset(object(), "s1")
        first = gate.begin(); second = gate.begin()
        empty = vector("empty")
        self.assertTrue(gate.accept(second, empty))
        self.assertFalse(gate.accept(first, vector("live_only")))
        old = gate.begin(); gate.reset(object(), "s1")
        self.assertFalse(gate.accept(old, vector("live_only")))
        self.assertFalse(gate.failed(old, 401))
        self.assertEqual(gate.value, {"segments": [], "partial_segments": []})

    def test_16_current_auth_loss_vs_ordinary_failure(self):
        for status in (None, 401, 403, 404, 410):
            with self.subTest(status=status):
                owner = object(); gate = ScopedProjection(); gate.reset(owner, "s1")
                value = vector("final_suppresses_live")
                value["partial_segments"][0].update(id="live", segment_id="live")
                self.assertTrue(gate.accept(gate.begin(), value))
                gate.failed(gate.begin(), status)
                self.assertEqual(gate.value["partial_segments"], [])
                self.assertEqual(len(gate.value["segments"]), 1 if status is None else 0)
                self.assertIs(gate.owner, None if status == 401 else owner)
                self.assertEqual(gate.session, "s1" if status is None else None)

    def test_17_invalid_full_snapshot_is_atomic_in_reference(self):
        gate = ScopedProjection(); gate.reset(object(), "s1")
        gate.accept(gate.begin(), vector("live_only")); before = copy.deepcopy(gate.value)
        bad = vector("live_only"); bad["partial_segments"].append({**bad["partial_segments"][0], "track_id": "foreign"})
        ticket = gate.begin()
        with self.assertRaises(ProjectionRejected):
            gate.accept(ticket, bad)
        self.assertEqual(gate.value, before)
        gate.failed(ticket)
        self.assertEqual(gate.value["partial_segments"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
