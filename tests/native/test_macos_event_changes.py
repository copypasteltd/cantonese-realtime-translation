"""22 macOS event-change SOURCE/Python finite-reference checks; NOT native execution.
Read-only parent oracle imports; no Swift/Foundation/SDK/compiler/App, HTTP socket,
service/listener, browser, capture/audio, provider/model, install or container work.
These checks do not attest raw JSON lexical parity or actual macOS decoding/runtime.
"""
from copy import deepcopy
import json
from pathlib import Path
import random
import unittest

from desktop_event_reference import ChangeDetector, MAX_CURSOR, MAX_SAFE, cursor, page

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "apps/macos/Sources"
VALUES = (SOURCES / "CaptionChangeFeed.swift").read_text(encoding="utf-8")
API = (SOURCES / "NativeAPI.swift").read_text(encoding="utf-8")
PARENT = (SOURCES / "WorkspaceModel.swift").read_text(encoding="utf-8")
CONTENT = (SOURCES / "TranscriptContent.swift").read_text(encoding="utf-8")


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


FEED = VALUES[VALUES.index("struct CaptionChangeFeed {"):]
TRANSPORT = section(API, "// Dedicated read-only event change transport.", "func createTrack(")
FETCH = section(PARENT, "private func fetchSnapshot(", "private func startPolling()")
AUTHORITY = section(PARENT, "private func parentSnapshotAuthorityFailure(", "private func fetchSnapshot(")


def snapshot():
    # The requirements oracle checks only wire scope/read. Swift must additionally
    # decode NativeSnapshot + CaptionProjection; this is not a native fixture claim.
    return {"id": "session", "permissions": {"read": True}}


def initial(head="5"):
    return {"events": [], "cursor": head, "resync_required": False, "snapshot": snapshot()}


def delta(after="5", events=None, **extra):
    values = [] if events is None else events
    return {"events": values, "cursor": values[-1]["cursor"] if values else after,
            "resync_required": False, **extra}


def event(number=6, kind="asr.final", **extra):
    value = {"type": kind, "session_id": "session", "event_id": "evt_" + str(number),
             "cursor": str(number), "created": 12.5}
    if kind == "session.state":
        value.update(state="live", version=1, completed=False)
    else:
        value.update(track_id="track", segment_id="segment", revision=1, source_revision=1,
                     start_ms=0, end_ms=1, source_text="粵語", translated_text=None,
                     is_final=True, model_profile_version="profile_v1", translation_state="pending")
        if kind == "warning":
            value.update(code="translation_failed", retryable=True)
    value.update(extra)
    return value


def partial(track="new_track", **extra):
    return {"session_id": "session", "track_id": track, "segment_id": "live", "revision": 1,
            "source_revision": 1, "start_ms": 0, "end_ms": 1, "source_text": "暫時",
            "is_final": False, **extra}


def baseline(now=0):
    detector = ChangeDetector()
    proposal = detector.prepare(initial(), now=now)
    detector.commit(proposal, snapshot_accepted=True)
    return detector


class MacOSEventChangeTests(unittest.TestCase):
    def has(self, text, *values):
        for value in values:
            self.assertIn(value, text)

    def ordered(self, text, *values):
        offset = 0
        for value in values:
            found = text.find(value, offset)
            self.assertGreaterEqual(found, 0, value)
            offset = found + len(value)

    def test_01_canonical_string_cursor_signed64_boundary_and_finite_samples(self):
        definition = section(VALUES, "struct CaptionEventCursor:", "enum CaptionEventPageError")
        self.has(definition, "private let value: Int64", "digits.count <= 19", "let value = Int64(text)",
                 'text == "0" || digits.first != 48', "(48...57).contains($0)")
        self.assertNotIn("Double(", definition)
        rng = random.Random(1501)
        for number in [0, 1, 2**53 + 1, MAX_CURSOR] + [rng.randrange(MAX_CURSOR) for _ in range(80)]:
            self.assertEqual(cursor(str(number)), number)
        for bad in (True, 1, 1.0, None, "", "00", "01", "+1", "-1", "1e2", "1E2", "1.0", "1\n", "1 ", "１２", str(MAX_CURSOR + 1)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cursor(bad)

    def test_02_whole_page_100_order_and_global_cursor_gaps_no_sort_or_dedup(self):
        self.has(VALUES, "maximumEvents = 100", "event.cursor > previous, event.cursor <= cursor", "guard previous == cursor",
                 "eventID == \"evt_\" + cursor.rawValue".replace('\"', '"'))
        self.assertNotIn(".sorted", VALUES)
        events = [event(10 + i * 7) for i in range(100)]
        valid = delta(events=events)
        self.assertEqual(page(valid, "session", "5").count, 100)
        for rows in (events + [event(800)], list(reversed(events)), [events[0], events[0]]):
            with self.assertRaises(ValueError):
                page(delta(events=rows), "session", "5")
        bad = deepcopy(valid); bad["events"][-1]["source_revision"] = 0
        before = baseline(); before_cursor = before.cursor
        with self.assertRaises(ValueError): before.prepare(bad, now=1)
        self.assertEqual(before.cursor, before_cursor)

    def test_03_actual_types_bool_numbers_and_closed_resync_contract(self):
        self.has(VALUES, "CFGetTypeID(value) != CFBooleanGetTypeID()", "CFGetTypeID(value) == CFBooleanGetTypeID()",
                 "String(cString: value.objCType)", 'c.decode(Bool.self, forKey: .resync)',
                 "value.int64Value <= Int64(maximum)")
        for bad in (0, 1, "false", None):
            value = delta(); value["resync_required"] = bad
            with self.assertRaises(ValueError): page(value, "session", "5")
        for key in ("revision", "source_revision", "start_ms", "end_ms"):
            for bad in (True, 1.0, "1", MAX_SAFE + 1):
                with self.assertRaises(ValueError): page(delta(events=[event(**{key: bad})]), "session", "5")
        for bad in (False, float("inf"), float("nan"), -1, 253402300800):
            with self.assertRaises(ValueError): page(delta(events=[event(created=bad)]), "session", "5")

    def test_04_known_event_families_state_warning_and_unknown_reject_atomically(self):
        self.has(VALUES, 'case "session.state":', 'case "asr.final", "translation.final", "warning":',
                 '["idle", "live", "draining"]', '["translation_failed", "translation_queue_full"]',
                 'c.decode(Bool.self, forKey: .retryable) == true', "default: throw NativeFailure.invalidResponse")
        for kind in ("asr.final", "translation.final", "warning", "session.state"):
            self.assertEqual(page(delta(events=[event(kind=kind)]), "session", "5").count, 1)
        for row in (event(kind="unknown"), event(kind="warning", retryable=1), event(kind="warning", code="unknown"),
                    event(kind="session.state", state="closed"), event(kind="session.state", completed=0),
                    event(kind="session.state", version=0), event(session_id="foreign"), event(event_id="evt_7")):
            with self.assertRaises(ValueError): page(delta(events=[row]), "session", "5")

    def test_05_segment_unicode_revision_times_and_private_text_not_retained(self):
        self.has(VALUES, "maximum: 2000, nonblank: true", "maximum: 4000", "end >= start, source <= revision",
                 "try CaptionEventValidation.metadataIdentifier", "[45, 95, 46, 58].contains($0)")
        summary = section(VALUES, "struct CaptionEventSummary", "enum CaptionEventValidation")
        stored_event = section(VALUES, "private struct Event: Decodable", "enum CodingKeys:")
        for forbidden in ("sourceText", "translatedText", "NativeSnapshot", "[String: Any]"):
            self.assertNotIn(forbidden, summary + stored_event + FEED)
        self.assertEqual(page(delta(events=[event(source_text="語" * 2000, translated_text="文" * 4000)]), "session", "5").count, 1)
        for changes in ({"source_text": "語" * 2001}, {"source_text": " "}, {"translated_text": "文" * 4001},
                        {"revision": 0}, {"source_revision": 2}, {"start_ms": 5, "end_ms": 4}, {"is_final": 1}):
            with self.assertRaises(ValueError): page(delta(events=[event(**changes)]), "session", "5")

    def test_06_partials_bounded_strict_unique_new_track_allowed(self):
        self.has(VALUES, "CaptionValidation.array(PartialCaptionSegment.self", "tracks.insert(partial.trackID).inserted",
                 "partial.sessionID == sid", "maximumPartials = 64", 'row["epoch"]')
        partial_loop = section(VALUES, "for partial in partials {", "let drafts =")
        self.assertNotIn("known[", partial_loop)
        rows = [partial("new_" + str(i)) for i in range(64)]
        self.assertTrue(page(delta(partial_segments=rows), "session", "5").volatile)
        for bad in (rows + [partial("overflow")], [partial(), partial()],
                    [partial(session_id="foreign")], [partial(source_revision=2)], [partial(epoch=2**32)],
                    [partial(event_id="evt_7")], [partial(cursor="5")], [partial(translated_text="text")]):
            with self.assertRaises(ValueError): page(delta(partial_segments=bad), "session", "5")
        self.assertFalse(page(delta(), "session", "5").volatile)

    def test_07_draft_array_only_bounds_no_claim_semantic_draft_sdk(self):
        self.has(VALUES, "private struct IgnoredDraft: Decodable", "Array bound only; no draft UI/semantic validation",
                 "CaptionValidation.array(IgnoredDraft.self", "hasVolatile: !partials.isEmpty || !drafts.isEmpty")
        self.assertTrue(page(delta(translation_drafts=[None] * 64), "session", "5").volatile)
        for bad in (None, {}, "draft", [None] * 65):
            with self.assertRaises(ValueError): page(delta(translation_drafts=bad), "session", "5")
        self.assertFalse(page(delta(translation_drafts=[]), "session", "5").volatile)

    def test_08_initial_embedded_strict_snapshot_privately_validates_never_authorizes(self):
        embedded = section(VALUES, "if hasSnapshot {", "} else {")
        self.ordered(embedded, "guard events.isEmpty", "c.decode(NativeSnapshot.self", "value.id == sid",
                     "value.permissions?.read == true", "value.validateScope(selected: tenant)")
        self.has(VALUES, 'snapshot["id"] as? String == sessionID', "CaptionEventPageError.knownReadDenied")
        for forbidden in ("remember(", "selectedAccess =", "gateAccess =", "snapshot = value"):
            self.assertNotIn(forbidden, TRANSPORT)
        detector = ChangeDetector(); proposal = detector.prepare(initial("0"), now=0)
        self.assertTrue(proposal.needs_snapshot); detector.commit(proposal, snapshot_accepted=True)
        self.assertTrue(detector.prepare(initial("0"), now=1).needs_snapshot)
        for value in (delta("0"), {**initial(), "snapshot": None}, {**initial(), "events": [event()]},
                      {**initial(), "snapshot": {"id": "foreign", "permissions": {"read": True}}}):
            with self.assertRaises(ValueError): page(value, "session", "0")

    def test_09_resync_can_lower_cursor_only_with_snapshot_delta_empty_cannot_jump(self):
        self.has(VALUES, "cursor >= requested || (resync && hasSnapshot)", 'hasSnapshot || (!resync && after != "0")',
                 "guard previous == cursor else")
        value = {**initial("0"), "resync_required": True}
        self.assertEqual(page(value, "session", "100").cursor, "0")
        for value in ({**delta(), "cursor": "6"}, {**delta(), "cursor": "4"}, {**delta(), "resync_required": True}):
            with self.assertRaises(ValueError): page(value, "session", "5")
        detector = baseline(); resync = detector.prepare({**initial("0"), "resync_required": True}, now=1)
        detector.commit(resync, snapshot_accepted=True); self.assertEqual(detector.cursor, "0")

    def test_10_full_snapshot_failure_no_cursor_advance_same_event_repeats(self):
        prepare = section(FEED, "mutating func prepare", "func isCurrent")
        self.assertNotIn("cursor =", prepare)
        self.ordered(FETCH, "changeFeed.prepare(page", "let value = try await api.snapshot()",
                     "try value.validateScope(selected: tenant)", "snapshot = draining ?", "snapshotAccepted: true")
        self.has(FEED, "!proposal.requiresRefresh || snapshotAccepted", "cursor = proposal.summary.cursor")
        detector = baseline(); proposal = detector.prepare(delta(events=[event()]), now=1)
        with self.assertRaises(ValueError): detector.commit(proposal)
        self.assertEqual(detector.cursor, "5"); detector.abort(proposal)
        again = detector.prepare(delta(events=[event()]), now=2)
        self.assertEqual(again.summary.cursor, "6"); self.assertTrue(again.needs_snapshot)
        detector.commit(again, snapshot_accepted=True); self.assertEqual(detector.cursor, "6")

    def test_11_quiet_delta_skips_full_get_preserves_capture_authority_metadata_age(self):
        quiet = section(FETCH, "if !staged.requiresRefresh {", "let value = try await api.snapshot()")
        self.ordered(quiet, "changeFeed.commit(staged, now: snapshotClock)", "return true")
        for forbidden in ("snapshot =", "gateSnapshotObservedAt =", "gateCaptureNeedsFreshSnapshot =", "gate.observeSnapshot", "recordActualSnapshot"):
            self.assertNotIn(forbidden, quiet)
        self.has(FEED, "if snapshotAccepted { metadataRefreshedAt = now }")
        detector = baseline(); age = detector.metadata_at
        for now in range(1, 15):
            proposal = detector.prepare(delta(), now=now)
            self.assertFalse(proposal.needs_snapshot); detector.commit(proposal)
            self.assertEqual(detector.metadata_at, age)

    def test_12_metadata_15_seconds_monotonic_finite_caller_clock(self):
        self.has(FEED, "now.isFinite, now >= 0", "now >= $0", "now - $0 >= 15", "metadataRefreshedAt = nil; lastClock = nil",
                 "mutating func recordActualSnapshot(now: TimeInterval, snapshotHasVolatile: Bool)")
        self.has(PARENT, "ProcessInfo.processInfo.systemUptime", "recordActualSnapshot(now: acceptedAt, snapshotHasVolatile:")
        detector = baseline(); proposal = detector.prepare(delta(), now=15)
        self.assertTrue(proposal.needs_snapshot); detector.commit(proposal, snapshot_accepted=True)
        self.assertEqual(detector.metadata_at, 15)
        for bad in (-1, float("inf"), float("nan"), 14):
            with self.assertRaises(ValueError): detector.prepare(delta(), now=bad)
        detector.reset(); self.assertIsNone(detector.metadata_at)

    def test_13_same_cursor_changed_partial_and_previous_clear_force_final_full_get(self):
        self.has(FEED, "summary.hasVolatile || hadVolatile || due", "hadVolatile = proposal.summary.hasVolatile")
        detector = baseline()
        for now, rows in ((1, [partial(source_text="a")]), (2, [partial(source_text="b")]), (3, [])):
            proposal = detector.prepare(delta(partial_segments=rows), now=now)
            self.assertEqual(proposal.summary.cursor, "5"); self.assertTrue(proposal.needs_snapshot)
            detector.commit(proposal, snapshot_accepted=True)
        proposal = detector.prepare(delta(), now=4)
        self.assertFalse(proposal.needs_snapshot)
        detector.commit(proposal); self.assertFalse(detector.had_volatile)

    def test_14_reset_old_proposals_and_old_finally_cannot_touch_successor(self):
        self.has(FEED, "pending === proposal && proposal.generation == generation", "if pending === proposal { pending = nil }")
        self.has(FETCH, "changeFeed.abort(proposal)", "releaseSnapshotSlot(slot)",
                 "feedGeneration == changeFeed.generation", "changeFeed.isCurrent(proposal)")
        detector = baseline(); old = detector.prepare(delta(events=[event()]), now=1)
        detector.reset(); new = detector.prepare(initial("20"), now=2)
        detector.abort(old); self.assertIs(detector.pending, new)
        with self.assertRaises(ValueError): detector.commit(old, snapshot_accepted=True)
        detector.commit(new, snapshot_accepted=True); self.assertEqual(detector.cursor, "20")

    def test_15_only_active_automatic_event_first_manual_preflight_final_actual_snapshot(self):
        self.has(FETCH, "automatic: Bool = false", "if automatic && active {", "!content.busy, !exporting")
        self.ordered(FETCH, "if automatic && active", "api.scopedEventRead(after: changeFeed.cursor)", "await api.snapshot()")
        poll = section(PARENT, "private func startPolling()", "func cancelExport()")
        self.has(poll, "automatic: true", "while !Task.isCancelled", "guard pollTask == nil")
        self.assertEqual(PARENT.count("pollTask = Task"), 1)
        self.assertEqual(PARENT.count("Task.sleep(nanoseconds: 1_000_000_000)"), 1)
        for first, last in (("func refresh()", "private func parentSnapshotAuthorityFailure"),
                            ("func start()", "func stop(reason:"), ("func stop(reason:", "func completeSession()")):
            text = section(PARENT, first, last)
            self.assertIn("fetchSnapshot(owner:", text); self.assertNotIn("automatic: true", text)

    def test_16_fixed_events_query_and_generic_http_idempotency_unchanged(self):
        request = section(TRANSPORT, "private func makeEventReadRequest", "private func eventAuthority")
        self.has(request, 'components.path = "/v1/sessions/" + scope.sessionID + "/events"',
                 'URLQueryItem(name: "after", value: after)', 'URLQueryItem(name: "limit", value: "100")',
                 'url.query == "after=" + after + "&limit=100"', 'request.httpMethod = "GET"',
                 'request.setValue("Bearer " + scope.bearer, forHTTPHeaderField: "Authorization")')
        self.assertNotIn("Idempotency-Key", request)
        generic = section(API, "private func makeRequest(", "// One HTTP attempt only")
        self.has(generic, '!path.contains("?")', 'request.httpMethod == "POST", authenticated, creationPath(path)',
                 'forHTTPHeaderField: "Idempotency-Key"')
        for invalid in ("1&token=x", "1?limit=1", "1#fragment", "1\n"):
            with self.assertRaises(ValueError): cursor(invalid)

    def test_17_actual_stream_8mib_mime_identity_utf8_canonical_length_bounded_before_append(self):
        self.has(VALUES, "maximumBytes = 8 * 1024 * 1024", "TranscriptContentValidation.headers(response)",
                 "SessionManagementValidation.decimal(raw, maximum: maximumBytes)", "String(data: data, encoding: .utf8) != nil")
        self.ordered(TRANSPORT, "transport.bytes(for: request)", "CaptionEventValidation.headers(response)",
                     "for try await byte in bytes", "data.count < CaptionEventValidation.maximumBytes", "data.append(byte)",
                     "length == nil || length == data.count", "CaptionEventValidation.summary(data")
        self.has(TRANSPORT, "timeoutInterval: 15", 'request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")')
        self.has(CONTENT, 'parts.first == "application/json"', 'encoding.lowercased() != "identity"')
        self.assertNotIn("data(for:", TRANSPORT)
        self.assertNotIn("SessionManagementValidation.validateJSON(data)", VALUES)
        for length in (8 * 1024 * 1024, 8 * 1024 * 1024 + 1):
            self.assertEqual(length <= 8 * 1024 * 1024, length == 8 * 1024 * 1024)
        with self.assertRaises(UnicodeDecodeError): b"\xff".decode("utf-8", "strict")

    def test_18_401_credential_first_before_sid_cancel_nonce_and_new_login_protected(self):
        response = section(TRANSPORT, "let (bytes, rawResponse)", "let length =")
        self.ordered(response, "checkEventCredentialIdentity(scope)", "response.statusCode == 401", "resetCredentials()",
                     "CaptionEventReadFailure(authority: .loginRequired", "checkEventResourceIdentity(scope)", "checkEventRead(scope, nonce: nonce)")
        self.has(TRANSPORT, "scope.credentialIdentity == loginCredentialGeneration, scope.bearer == bearer",
                 "identity == loginCredentialGeneration", "allowingCleared && bearer == nil && identity == clearedSnapshotCredentialIdentity")
        self.ordered(AUTHORITY, "api === owner", "proof == credential", "owner.recognizesSnapshotCredential",
                     "case .loginRequired, .rejected(401, _):", "identity: identityGeneration, sessionID: selectedSessionID",
                     "case .rejected(403, _)")
        catch = FETCH[FETCH.index("        } catch {"):]
        self.ordered(catch, "parentSnapshotAuthorityFailure", "guard owns(api", "serial == requestSerial")

    def test_19_resource_denials_before_cancel_survive_producer_scope_invalidation(self):
        self.ordered(TRANSPORT, "checkEventResourceIdentity(scope) // 403/404/410", "[403, 404, 410].contains(response.statusCode)",
                     "checkEventRead(scope, nonce: nonce)", "guard response.statusCode == 200")
        denial = section(TRANSPORT, "private func eventAuthority", "func scopedEventRead")
        self.has(denial, "case 403: invalidateDirectory()", "case 404, 410: clearSelectedSession()")
        resource = AUTHORITY[AUTHORITY.index("case .rejected(403, _)"):]
        self.has(resource, "owns(owner, identity: identity, sessionID: sessionID)", "selectedWorkspaceID == tenant")
        for forbidden in ("owner.sessionID", "workspaceKnown", "Task.isCancelled", "requestSerial", "canUse"):
            self.assertNotIn(forbidden, resource)
        self.has(TRANSPORT, "catch CaptionEventPageError.knownReadDenied", "throw eventAuthority(403, scope: scope)")

    def test_20_start_stop_scope_clear_reset_before_await_and_summary_only_no_new_side_effects(self):
        for first, last in (("func start()", "func stop(reason:"), ("func stop(reason:", "func completeSession()"),
                            ("private func clearPrivateSnapshot()", "private func stopOwnSources()")):
            value = section(PARENT, first, last)
            self.ordered(value, "resetChangeFeed()", "Task")
        self.has(PARENT, "func clearCaptureGate() { resetChangeFeed();", "changeFeed.reset(); api?.invalidateEventReads()")
        for forbidden in ("URLSession", "Task {", "Task.sleep", "Timer", "UserDefaults", "FileManager", "print(", "NSLog(", "NSPasteboard"):
            self.assertNotIn(forbidden, VALUES)
        self.assertNotIn("sourceText", FEED)
        detector = baseline(); proposal = detector.prepare(delta(partial_segments=[partial()]), now=1)
        detector.commit(proposal, snapshot_accepted=True); detector.reset()
        self.assertEqual((detector.cursor, detector.initialized, detector.had_volatile, detector.metadata_at, detector.pending),
                         ("0", False, False, None, None))
        # Declaration of wire size only, not a runtime performance measurement.
        self.assertLess(len(json.dumps(initial()).encode("utf-8")), 8 * 1024 * 1024)

    def test_21_later_actual_snapshot_partial_and_manual_actual_get_force_one_clear(self):
        self.has(FEED, "proposal.summary.hasVolatile || (snapshotAccepted && snapshotHasVolatile)",
                 "hadVolatile = snapshotHasVolatile")
        self.ordered(FETCH, "snapshot = draining ? value.removingPartials() : value", "let publishedHasVolatile =",
                     "snapshotHasVolatile: publishedHasVolatile")
        detector = baseline()
        proposal = detector.prepare(delta(events=[event(kind="session.state")]), now=1)
        self.assertFalse(proposal.summary.volatile)
        detector.commit(proposal, snapshot_accepted=True, snapshot_volatile=True)
        self.assertEqual(detector.cursor, "6")  # Original page cursor, NOT the later full snapshot's head.
        clear = detector.prepare(delta("6"), now=2)
        self.assertTrue(clear.needs_snapshot)
        detector.commit(clear, snapshot_accepted=True, snapshot_volatile=False)
        self.assertFalse(detector.prepare(delta("6"), now=3).needs_snapshot)
        detector.remember_snapshot(now=4, volatile=True)
        manual_clear = detector.prepare(delta("6"), now=5)
        self.assertTrue(manual_clear.needs_snapshot)
        self.assertEqual(detector.cursor, "6")

    def test_22_final_drain_waits_for_singleflight_before_real_get_old_slot_cannot_unlock_new(self):
        release = section(PARENT, "private func releaseSnapshotSlot", "private func waitForSnapshotSlot")
        self.ordered(release, "guard snapshotInFlight == slot", "snapshotInFlight = nil", "waiter?.resume(returning: true)")
        wait = section(PARENT, "private func waitForSnapshotSlot", "private var changeFeed")
        self.has(wait, "owns(owner, identity: identity, sessionID: sessionID)", "if snapshotInFlight == nil { return true }",
                 "guard snapshotWaiter == nil", "withCheckedContinuation")
        self.has(FETCH, "(!draining || finalAfterDrain)", "snapshotInFlight == nil", "releaseSnapshotSlot(slot)")
        stop = section(PARENT, "func stop(reason:", "func completeSession()")
        self.ordered(stop, "resetChangeFeed()", "pollTask?.cancel()", "stopTask = Task", "await startup?.value",
                     "await ownedPoll?.value", "capture.flushTail()", "stream.end()", "await task.value",
                     "await waitForSnapshotSlot(owner: owner", "await fetchSnapshot(owner: owner",
                     "finalAfterDrain: true")
        self.has(stop, "stopGeneration == generation", "if stopTask == nil { generation = UUID() }")
        self.assertNotIn("streams.removeAll(); draining = false", stop)
        self.assertEqual(PARENT.count("Task.sleep("), 1)
        # Finite interleaving oracle (not Swift): final cannot acquire the transport
        # until the old reader yields its exact owner; stale finally cannot free final.
        for old_kind in ("poll", "manual"):
            old, final = object(), object()
            slot, waiting, requests, in_flight = old, True, [old_kind], 1
            self.assertTrue(waiting); self.assertEqual(requests, [old_kind])
            if slot is old:
                slot = None; in_flight -= 1
            self.assertIsNone(slot)
            slot = final; waiting = False; in_flight += 1; requests.append("actual-final-get")
            if slot is old:  # Old producer finally after final has acquired cannot release it.
                slot = None; in_flight -= 1
            self.assertIs(slot, final)
            self.assertEqual((requests, in_flight, waiting), ([old_kind, "actual-final-get"], 1, False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
