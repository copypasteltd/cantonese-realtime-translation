"""iOS partial-caption SOURCE assertions and independent Python reference checks only.

No Swift parser/compiler/SDK, iOS app, service, model, socket, browser, audio or
container is started. Passing fixtures are NOT native runtime/decoder evidence.
"""
import copy
import json
from pathlib import Path
import re
import unittest

from caption_reference import ProjectionRejected, ScopedProjection, project

ROOT = Path(__file__).resolve().parents[2]
IOS = ROOT / "apps/ios"


def source(name):
    return (IOS / "Sources" / (name + ".swift")).read_text(encoding="utf-8")


def masked(text):
    # Bounded brace inspection, NOT a Swift parser. Keep offsets for ordering.
    pattern = r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"'
    return re.sub(pattern, lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)


def block(text, marker):
    code = masked(text)
    opening = code.index("{", text.index(marker))
    depth = 1
    for end in range(opening + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            return text[opening + 1:end]
    raise AssertionError("Unbalanced source block: " + marker)


def vectors():
    return json.loads((ROOT / "tests/native/caption-vectors.json").read_text(encoding="utf-8"))["vectors"]


def sample(name="live_only"):
    return copy.deepcopy(next(value["snapshot"] for value in vectors() if value["name"] == name))


class IOSPartialSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = source("NativeAPI")
        cls.app = source("App")
        cls.projection = source("CaptionProjection")

    def ordered(self, text, *values):
        position = 0
        for value in values:
            found = text.find(value, position)
            self.assertGreaterEqual(found, 0, value)
            position = found + len(value)

    def test_module_included_and_existing_read_interfaces_preserved(self):
        self.assertIn("sources: [Sources]", (IOS / "project.yml").read_text(encoding="utf-8"))
        for value in ("struct CaptionSegment: Decodable, Sendable", "struct SessionSnapshot: Decodable, Sendable",
                      "let id: String", "let source_text: String?", "let translated_text: String?",
                      "let segments: [CaptionSegment]", "let partial_segments: [CaptionSegment]",
                      "var captions: String", "struct CaptionProjection: Sendable"):
            self.assertIn(value, self.projection)
        self.assertNotIn("struct SessionSnapshot", self.api)
        self.assertNotRegex(masked(self.projection), r"\b(?:URLSession|Task|Timer|FileManager)\b")

    def test_snapshot_raw_unicode_preflight_and_actor_identity_fences(self):
        request = block(self.api, "private func request<")
        self.ordered(request, "await transport!.data(for: r)", "identityGeneration == ticket",
                     "response.statusCode == 401", "guard data.count <= 1_048_576",
                     "SnapshotJSON.validateUnicode(data)", "JSONDecoder().decode")
        snapshot = block(self.api, "func snapshot()")
        self.ordered(snapshot, "let ticket = identityGeneration", "strictSnapshot: true",
                     "identityGeneration == ticket, bearer == expectedBearer, sessionID == id, !Task.isCancelled",
                     "guard value.id == id", "return value")
        raw = block(self.projection, "static func validateUnicode(")
        for value in ("String(data: data, encoding: .utf8)", "0xD800...0xDBFF", "0xDC00...0xDFFF",
                      "bytes[index + 6] == 92", "bytes[index + 7] == 117", "index += 12", "index += 6"):
            self.assertIn(value, raw)

    def test_typed_json_bool_and_safe_positive_revision_numbers(self):
        self.assertIn("c.decode(Bool.self, forKey: .is_final)", self.projection)
        integers = block(self.projection, "static func integer<")
        self.assertIn("c.decode(Int64.self, forKey: key)", integers)
        self.assertIn("(0...maxSafeInteger).contains(value)", integers)
        self.assertIn("9_007_199_254_740_991", self.projection)
        self.assertIn("revision >= 1, sourceRevision >= 1", self.projection)
        self.assertIn("final || sourceRevision == revision", self.projection)
        self.assertIn("end >= start", self.projection)
        self.assertNotRegex(integers, r"Int64\(String|as\? NSNumber|String\(describing")

    def test_text_limits_count_unicode_scalars_and_reject_hidden_categories(self):
        text = block(self.projection, "static func text(")
        self.assertIn("value.unicodeScalars.count <= limit", text)
        self.assertIn("case .control, .surrogate, .format: return false", text)
        self.assertIn("trimmingCharacters(in: .whitespacesAndNewlines).isEmpty", text)
        self.assertNotIn("value.count", masked(text))
        self.assertIn("CaptionValidation.text(source, limit: 2000, nonblank: true)", self.projection)
        self.assertIn("CaptionValidation.text(translated, limit: 4000, nonblank: false)", self.projection)

    def test_full_array_bounds_and_missing_projection_not_null_coalescing(self):
        snapshot = block(self.projection, "struct SessionSnapshot:")
        for value in (".tracks, limit: 100", ".segments, limit: 10000", ".partial_segments, limit: 64",
                      "c.contains(.partial_segments) ? try", ": []"):
            self.assertIn(value, snapshot)
        self.assertNotIn("decodeIfPresent", snapshot)
        rows = block(self.projection, "static func rows<")
        self.assertIn("count > limit", rows)
        self.assertIn("guard result.count < limit", rows)
        self.assertIn("nestedUnkeyedContainer", rows)

    def test_track_scope_unique_keys_and_atomic_final_precedence(self):
        snapshot = block(self.projection, "struct SessionSnapshot:")
        for value in ("trackIDs.count == tracks.count", "row.session_id == sid", "trackIDs.contains(row.track_id)",
                      "finalKeys.insert(row.key).inserted", "liveKeys.insert(row.key).inserted",
                      "liveTracks.insert(row.track_id).inserted"):
            self.assertIn(value, snapshot)
        self.ordered(snapshot, "for row in durable", "for row in live", "id = sid; segments = durable",
                     "live.filter { !finalKeys.contains($0.key) }")
        ids = block(self.projection, "static func safeID(")
        self.assertIn("(1...128).contains(value.utf8.count)", ids)
        self.assertIn("value.utf8.allSatisfy", ids)
        self.assertNotIn("source_type", self.projection)  # Other authorized mic/system/tab tracks remain readable.

    def test_partial_requires_false_kind_null_or_missing_translation_and_no_event_identity(self):
        row = block(self.projection, "struct CaptionSegment:")
        for value in ('kind == "asr.partial"', "!c.contains(.cursor)", "!c.contains(.event_id)",
                      "c.decodeNil(forKey: .translated_text)", "rowID == nil || rowID == segmentID"):
            self.assertIn(value, row)
        self.assertIn("guard row.is_final", self.projection)
        self.assertIn("guard !row.is_final", self.projection)
        self.assertIn("normalizedID = segmentID", row)

    def test_render_last_200_durable_and_separate_temporary_label_with_valid_string_lines(self):
        projection = block(self.projection, "struct CaptionProjection:")
        for value in ("durable.suffix(200)", "live.map", "识别中 · 临时未翻译", "history + hypotheses",
                      "durable = snapshot.segments; live = snapshot.partial_segments", "live.removeAll()"):
            self.assertIn(value, projection)
        self.assertNotRegex(masked(projection), r"durable\.(?:append|appendContents)")
        # Catch accidental physical newlines inside ordinary Swift quoted strings.
        in_string = escaped = False
        for line in self.projection.splitlines():
            for char in line:
                if in_string:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == '"':
                        in_string = False
                elif char == '"':
                    in_string = True
            self.assertFalse(in_string, "Unterminated ordinary Swift string line")

    def test_manual_and_poll_share_one_serial_allocated_at_actual_request_start(self):
        read = block(self.app, "private func readSnapshot(")
        self.ordered(read, "guard !Task.isCancelled, current(owner", "requestSerial &+= 1; let serial = requestSerial",
                     "await owner.snapshot()", "!Task.isCancelled", "current(owner, identity: identity, session: sid)",
                     "serial == requestSerial, snapshot.id == sid", "projection.replace(with: snapshot)")
        self.assertIn("await readSnapshot(owner, identity: identity, sid: sid)", block(self.app, "func refresh()"))
        self.assertIn("await readSnapshot(owner, identity: identity, sid: sid, automatic: true)", block(self.app, "private func startPolling("))
        self.assertIn("await readSnapshot(owner, identity: identity, sid: sid, final: true)", block(self.app, "private func trackEnded("))
        self.ordered(read, "acquireSnapshot", "defer { releaseSnapshot(slot) }", "requestSerial &+= 1; let serial = requestSerial")
        self.assertEqual(self.app.count("await owner.snapshot()"), 1)
        self.assertIn("serial == requestSerial", block(self.app, "private func snapshotFailed("))

    def test_identity_transitions_clear_projection_before_any_network_await(self):
        invalidation = block(self.app, "private func invalidateIdentity(")
        self.assertIn("cancelSnapshotRequests(); resetCaptions()", invalidation)
        self.assertNotIn("await", masked(invalidation))
        self.ordered(block(self.app, "func login()"), "invalidateIdentity()", "await old.logout()")
        self.ordered(block(self.app, "func logout()"), "invalidateIdentity()", "await old.logout()")
        self.ordered(block(self.app, "func createSession()"), "resetCaptions()", "await owner.createSession()")
        self.assertIn("resetCaptions()", block(self.app, "func obscured()"))
        self.assertIn("projection.reset()", block(self.app, "private func resetCaptions()"))
        self.assertIn("requestSerial &+= 1", block(self.app, "private func cancelSnapshotRequests()"))

    def test_interrupt_end_and_old_stop_work_cannot_reintroduce_live_or_clear_new_identity(self):
        for marker in ("private func sourceInterrupted(", "private func trackFailed(", "private func trackEnded("):
            value = block(self.app, marker)
            self.assertIn("dropLiveCaptions()", value)
            self.ordered(value, "guard ", "generation &+= 1", "dropLiveCaptions()")
        live = block(self.app, "private func dropLiveCaptions()")
        self.assertIn("cancelSnapshotRequests(); projection.clearLive(); captions = projection.captions", live)
        self.assertNotIn("projection.reset()", live)
        stop = block(self.app, "private func finishWithoutTrack()")
        self.ordered(stop, "let oldTrack = track", "track = nil", "await oldTrack.abort()")
        self.assertNotRegex(stop[stop.index("await oldTrack.abort()"):], r"(?:captions|projection|sessionID|api)\s*[.=]")

    def test_current_snapshot_denials_stop_capture_clear_both_without_global_403_logout(self):
        failed = block(self.app, "private func snapshotFailed(")
        self.ordered(failed, "guard signedIn, api === owner, accountGeneration == account", "consumeCaptionEventAuthority",
                     "case .loginRequired, .rejected(401)", "invalidateIdentity()", "guard current(owner",
                     "case .rejected(403)", "guard !Task.isCancelled, serial == requestSerial, snapshotOwner == slot")
        for value in (".loginRequired, .rejected(401)", ".rejected(403), .rejected(404), .rejected(410)",
                      "finishWithoutTrack()", "invalidateIdentity()", "resetCaptions()", "hasSession = false"):
            self.assertIn(value, failed)
        resource_start = failed.index("case .rejected(403)")
        scoped = failed[resource_start:failed.index("default: break", resource_start)]
        self.assertNotIn("Task.isCancelled", scoped)
        self.assertNotIn("serial == requestSerial", scoped)
        self.assertNotIn("logout", masked(scoped))
        self.assertNotIn("invalidateIdentity()", scoped)
        api_reset = block(self.api, "func clearSelectedSession(")
        self.ordered(api_reset, "guard sessionID == id", "sessionID = nil")
        self.assertNotIn("bearer = nil", api_reset)
        self.assertIn("projection.clearLive(); captions = projection.captions", failed)
        self.assertNotRegex(failed, r"error\.(?:localizedDescription|description)|String\(describing: error")


class IOSPartialReferenceTests(unittest.TestCase):
    """Independent requirement examples; none execute or validate the Swift decoder."""
    def test_shared_vectors_have_expected_reference_acceptance_and_counts(self):
        for vector in vectors():
            with self.subTest(vector=vector["name"]):
                if not vector["expected"]["accept"]:
                    with self.assertRaises(ProjectionRejected):
                        project(vector["snapshot"], "s1")
                else:
                    value = project(vector["snapshot"], "s1")
                    self.assertEqual(len(value["segments"]), vector["expected"]["durable_count"])
                    self.assertEqual(len(value["partial_segments"]), vector["expected"]["partial_count"])

    def test_reference_empty_replace_and_final_precedence_never_append_partials_to_history(self):
        state = ScopedProjection()
        state.reset("owner-a", "s1")
        self.assertTrue(state.accept(state.begin(), sample()))
        self.assertEqual(len(state.value["partial_segments"]), 1)
        state.accept(state.begin(), sample("legacy_no_projection"))
        self.assertEqual(state.value["partial_segments"], [])
        state.accept(state.begin(), sample("final_suppresses_live"))
        self.assertEqual(len(state.value["segments"]), 1)
        self.assertEqual(state.value["partial_segments"], [])
        self.assertEqual(state.value["segments"][0]["id"], "seg1")

    def test_reference_unicode_and_scalar_type_boundaries_are_not_grapheme_or_utf16_limits(self):
        value = sample()
        row = value["partial_segments"][0]
        for text in ("😀" * 2000, "a\u0301" * 1000):
            row["source_text"] = text
            self.assertEqual(len(project(value, "s1")["partial_segments"]), 1)
        for text in ("😀" * 2001, "a\u0301" * 1001, "hidden\u200d", "control\n", "surrogate\ud800"):
            row["source_text"] = text
            with self.assertRaises(ProjectionRejected):
                project(value, "s1")
        row["source_text"] = "valid"
        for field, invalid in (("revision", True), ("revision", "1"), ("is_final", 0),
                               ("end_ms", 0.5), ("end_ms", 1 << 53)):
            bad = copy.deepcopy(value)
            bad["partial_segments"][0][field] = invalid
            with self.assertRaises(ProjectionRejected):
                project(bad, "s1")

    def test_reference_actor_confirmed_revocation_wins_over_newer_same_scope_request(self):
        # Finite requirement model only: the shared oracle's generic failed() does not
        # model NativeAPI's separate, authoritative bearer revocation/reset side effect.
        current_scope = (4, "owner-a", "s1")
        poll = (*current_scope, 10)
        manual = (*current_scope, 11)
        state = dict(scope=current_scope, serial=11, durable=["final"], live=["partial"], active=True, signed_in=True)

        def complete(captured, actor_revoked, cancelled=False):
            if captured[:3] != state["scope"]:
                return False
            if actor_revoked:
                state.update(scope=(captured[0] + 1, None, None), durable=[], live=[], active=False, signed_in=False)
                return True
            if cancelled or captured[3] != state["serial"]:
                return False
            state["live"] = []
            return True

        self.assertFalse(complete(poll, actor_revoked=False))
        self.assertTrue(complete(poll, actor_revoked=True, cancelled=True))
        # The newer manual transport then reports URLError(cancelled): it must not
        # preserve/reintroduce old durable captions or signed-in/capture state.
        self.assertFalse(complete(manual, actor_revoked=False, cancelled=True))
        self.assertEqual((state["durable"], state["live"], state["signed_in"], state["active"]), ([], [], False, False))
        state.update(scope=(6, "owner-b", "s1"), durable=["new final"], live=[], active=True, signed_in=True)
        self.assertFalse(complete(poll, actor_revoked=True))
        self.assertFalse(complete(manual, actor_revoked=True))
        self.assertEqual(state["durable"], ["new final"])

    def test_reference_request_order_account_switch_and_denial_transient_failures(self):
        state = ScopedProjection()
        state.reset("owner-a", "s1")
        old_poll = state.begin()
        newer_manual = state.begin()
        self.assertTrue(state.accept(newer_manual, sample("final_suppresses_live")))
        self.assertFalse(state.accept(old_poll, sample()))
        self.assertFalse(state.failed(old_poll, 401))
        state.failed(newer_manual)
        self.assertEqual(len(state.value["segments"]), 1)
        state.reset("owner-b", "s1")
        self.assertFalse(state.failed(newer_manual, 401))
        ticket = state.begin()
        state.accept(ticket, sample())
        state.failed(ticket, 403)
        self.assertEqual(state.owner, "owner-b")
        self.assertIsNone(state.session)
        state.reset("owner-b", "s1")
        state.failed(state.begin(), 401)
        self.assertIsNone(state.owner)


if __name__ == "__main__":
    unittest.main(verbosity=2)
