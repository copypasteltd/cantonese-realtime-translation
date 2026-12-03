"""Twenty iOS event-change SOURCE and finite independent requirement tests.
No Swift/Foundation decoder, SDK/compiler/App, device, service, browser, audio,
provider, network or container runs. Python oracles are not native execution.
Numeric lexical/duplicate-key parity and 8MiB heap usage remain unverified.
"""
from copy import deepcopy
from pathlib import Path
import random
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from desktop_event_reference import ChangeDetector, cursor, page
from mobile_event_reference import MobileEventFlow

ROOT = HERE.parents[1]
SRC = ROOT / "apps/ios/Sources"
FEED = (SRC / "CaptionChangeFeed.swift").read_text(encoding="utf-8")
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")


def masked(text):
    return re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"',
                  lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)


def block(text, marker):
    code = masked(text)
    start = code.index("{", text.index(marker))
    depth = 1
    for end in range(start + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            return text[start + 1:end]
    raise AssertionError("Bounded source inspection only, not Swift parsing: " + marker)


def first(head="1", **changes):
    return {"events": [], "cursor": head, "resync_required": False,
            "snapshot": {"id": "session", "permissions": {"read": True}}, **changes}


def quiet(head="1", **changes):
    return {"events": [], "cursor": head, "resync_required": False, **changes}


def state(head="2", **changes):
    return {"type": "session.state", "session_id": "session", "event_id": "evt_" + head,
            "cursor": head, "created": 0, "state": "live", "completed": False, "version": 2, **changes}


def partial(**changes):
    return {"session_id": "session", "track_id": "track", "segment_id": "partial", "revision": 1,
            "source_revision": 1, "start_ms": 0, "end_ms": 100, "source_text": "synthetic",
            "is_final": False, "translated_text": None, **changes}


def final(head="2", **changes):
    return {**partial(), "type": "asr.final", "cursor": head, "event_id": "evt_" + head,
            "created": 0, "is_final": True, "model_profile_version": "fixture_profile",
            "translation_state": "pending", **changes}


def initialized():
    detector = ChangeDetector()
    detector.commit(detector.prepare(first(), now=0), True)
    return detector


class IOSEventChangeTests(unittest.TestCase):
    def ordered(self, text, *parts):
        offset = 0
        for part in parts:
            found = text.find(part, offset)
            self.assertGreaterEqual(found, 0, part)
            offset = found + len(part)

    def test_01_owned_pure_model_no_text_persistence_or_cross_app_import(self):
        self.assertIn("sources: [Sources]", (SRC.parent / "project.yml").read_text(encoding="utf-8"))
        pure = block(FEED, "struct CaptionChangeFeed")
        self.assertNotRegex(masked(pure), r"URLSession|Task|Timer|Date\(|ProcessInfo|ContinuousClock|FileManager|UserDefaults|print\(")
        self.assertNotRegex(API + APP + FEED, r"apps/(?:macos|windows|android)|import.*Desktop")
        self.assertNotRegex(masked(pure), r"\[CaptionSegment\]|SessionSnapshot|Data|\[String: Any\]")
        self.assertIn("private var pending: CaptionChangeProposal?", pure)

    def test_02_dedicated_fixed_route_does_not_expand_generic_request(self):
        route = block(API, "private func captionEventURL(")
        for value in ('"/v1/sessions/" + sid + "/events"', 'name: "after", value: after',
                      'name: "limit", value: "100"', "CaptionEventValidation.cursor(after)",
                      "url.scheme == origin.scheme", "url.host == origin.host", "url.port == origin.port"):
            self.assertIn(value, route)
        self.assertEqual(route.count("URLQueryItem("), 2)
        generic = block(API, "private func request<")
        self.assertIn('!path.contains("?")', generic)
        self.assertNotIn("CaptionEvent", generic)
        self.assertIn("guard authenticated, body != nil, createPath", generic)
        self.assertLess(API.index("func readCaptionEvents("), API.index("private enum LoginInventoryRoute"))

    def test_03_actual_stream_eight_mib_header_bound_and_fifteen_second_request(self):
        request = block(API, "func readCaptionEvents(")
        self.assertIn("maximumBytes = 8_388_608", FEED)
        self.assertIn("request.timeoutInterval = 15", request)
        self.assertIn("c.timeoutIntervalForRequest = 15; c.timeoutIntervalForResource = 30", API)
        self.assertNotIn(".data(for:", request)
        self.ordered(request, "await captionEventTransport!.bytes(for: request)", "CaptionEventValidation.headers(response)",
                     "for try await byte in stream", "bytes.count < CaptionEventValidation.maximumBytes", "bytes.append(byte)",
                     "length == bytes.count", "CaptionEventValidation.decode(bytes")
        headers = block(FEED, "static func headers(")
        for value in ("fields.count <= 1", '!value.contains(",")', '!value.contains("\\r")', '!value.contains("\\n")',
                      'parts.first == "application/json"', 'encoding.lowercased() != "identity"',
                      'raw == "0" || raw.utf8.first != 48', "length <= maximumBytes"):
            self.assertIn(value, headers)

    def test_04_transient_boolean_integer_types_no_one_mib_parser_reuse(self):
        self.assertIn("CFGetTypeID(number) == CFBooleanGetTypeID()", FEED)
        self.assertIn("CFGetTypeID(number) != CFBooleanGetTypeID()", FEED)
        integer = block(FEED, "private static func integer(")
        for value in ('spelling != "f", spelling != "d"', "CaptionValidation.maxSafeInteger", "number.doubleValue == Double(actual)"):
            self.assertIn(value, integer)
        decode = block(FEED, "static func decode(")
        self.ordered(decode, "SnapshotJSON.validateUnicode(bytes)", "JSONSerialization.jsonObject(with: bytes)",
                     "JSONDecoder().decode(EmbeddedSnapshot.self", "return CaptionEventSummary(")
        self.assertNotIn("SessionManagementJSON", masked(decode))
        self.assertIn("native lexical parity is UNVERIFIED", FEED)

    def test_05_canonical_signed64_cursor_generated_boundaries_no_coercion(self):
        source = block(FEED, "static func cursor(")
        for value in ("(1...19).contains(bytes.count)", 'value == "0" || bytes.first != 48',
                      "(48...57).contains($0)", "Int64(value)", "number >= 0"):
            self.assertIn(value, source)
        rng = random.Random(62031)
        for value in [0, 1, 9223372036854775807] + [rng.randrange(9223372036854775808) for _ in range(64)]:
            text = str(value)
            self.assertEqual(cursor(text), value)
            for bad in ("+" + text, "0" + text, text + "\n", text + ".0", " " + text):
                with self.assertRaises(ValueError): cursor(bad)
        for bad in (True, 1, 1.0, "9223372036854775808", "１", "١", "1e1", ""):
            with self.assertRaises(ValueError): cursor(bad)

    def test_06_sparse_order_last_row_atomicity_and_hundred_event_bound(self):
        d = initialized()
        good = quiet("5", events=[state("2"), state("5")])
        proposal = d.prepare(good, now=1)
        self.assertEqual(d.cursor, "1")
        bad = deepcopy(good); bad["events"][-1]["type"] = "usage.snapshot"
        with self.assertRaises(ValueError): d.prepare(bad, now=1)
        self.assertIs(d.pending, proposal)
        for value in (quiet("6", events=good["events"]), quiet("2", events=[state("2"), state("2")]),
                      quiet("102", events=[state(str(n)) for n in range(2, 103)])):
            with self.assertRaises(ValueError): d.prepare(value, now=1)
        decode = block(FEED, "static func decode(")
        self.assertIn("current > previous, current <= head", decode)
        self.assertIn("guard hasSnapshot || previous == head", decode)

    def test_07_initial_zero_resync_private_whole_snapshot_and_known_denial(self):
        d = ChangeDetector()
        p = d.prepare(first("0"), now=0); d.commit(p, True)
        self.assertTrue(d.prepare(first("0"), now=1).needs_snapshot)
        with self.assertRaises(ValueError): page(quiet("0"), "session", "0")
        with self.assertRaises(ValueError): page(first("0", resync_required=True, snapshot={"id": "session", "permissions": {"read": False}}), "session", "10")
        self.assertTrue(page(first("0", resync_required=True), "session", "10").resync)
        decode = block(FEED, "static func decode(")
        for value in ('after == "0" || resync', "!hasSnapshot || events.isEmpty", "head >= requested || (resync && hasSnapshot)",
                      "snapshotTypes(raw)", "snapshot.id == session", "DirectoryValidation.scope(snapshot.tenant_id, selected: tenant)",
                      "snapshot.permissions?.read != false", "snapshot.validateSelection(id: session, tenant: tenant)"):
            self.assertIn(value, decode)
        self.assertNotRegex(masked(decode), r"selectedAccess|captureGate|projection|requiresFreshCapture")

    def test_08_closed_events_required_fields_finite_times_and_warning_booleans(self):
        decode = block(FEED, "static func decode(")
        segment = block(FEED, "private static func segment(")
        for value in ('case "asr.final", "translation.final"', 'case "warning"', 'case "session.state"',
                      "default: throw CaptionEventError.invalidPage", "(0...maximumTimestamp).contains(created)"):
            self.assertIn(value, decode)
        for value in ('row.keys.contains("translated_text")', 'integer(row["revision"], minimum: 1)',
                      'integer(row["source_revision"], minimum: 1)', "source <= revision", 'row["translation_state"]',
                      'limit: 2000, nonblank: true', 'limit: 4000, nonblank: false', "[95, 45, 46, 58].contains($0)"):
            self.assertIn(value, segment if value != "[95, 45, 46, 58].contains($0)" else FEED)
        for changes in ({"created": True}, {"created": float("inf")}, {"created": -1}, {"revision": True},
                        {"is_final": 1}, {"source_revision": 2}, {"end_ms": -1}):
            with self.assertRaises(ValueError): page(quiet("2", events=[final(**changes)]), "session", "1")
        page(quiet("2", events=[final(type="warning", code="translation_failed", retryable=True)]), "session", "1")
        with self.assertRaises(ValueError): page(quiet("2", events=[final(type="warning", code="translation_failed", retryable=1)]), "session", "1")

    def test_09_partial_rows_one_per_new_track_and_drafts_array_marker_only(self):
        source = block(FEED, "private static func segment(")
        for value in ("!partial || source == revision", '!row.keys.contains("cursor")', '!row.keys.contains("event_id")',
                      'row["translated_text"] is NSNull', 'string(kind) == "asr.partial"', "integer(epoch) <= Int64(UInt32.max)"):
            self.assertIn(value, source)
        decode = block(FEED, "static func decode(")
        self.assertIn("tracks.insert(track).inserted", decode)
        self.assertNotIn("trackIDs.contains", decode)
        for value in (quiet(partial_segments=None), quiet(translation_drafts=None), quiet(translation_drafts=[{}] * 65),
                      quiet(partial_segments=[partial(), partial()]), quiet(partial_segments=[partial(is_final=0)])):
            with self.assertRaises(ValueError): page(value, "session", "1")
        rows = [partial(track_id="new_" + str(n)) for n in range(64)]
        self.assertTrue(page(quiet(partial_segments=rows, translation_drafts=[{}] * 64), "session", "1").volatile)
        self.assertIn('maximumDrafts = 64', FEED)
        self.assertNotIn("draft.text", FEED)

    def test_10_only_safe_summary_survives_transient_decode(self):
        summary = block(FEED, "struct CaptionEventSummary")
        self.assertNotRegex(masked(summary), r"CaptionSegment|SessionSnapshot|Data|\[Any\]|source_text|translated_text|token")
        self.assertIn("fileprivate init(", summary)
        request = block(API, "func readCaptionEvents(")
        self.assertIn("try requireCaptionEvents(scope, nonce: nonce); return summary", request)
        self.assertNotRegex(masked(request), r"(?:self\.)?(?:rawPage|eventCache|snapshotCache|lastPage)\s*=")
        self.assertNotRegex(FEED, r"UserDefaults\.|Keychain\.|NSLog\(|print\(|FileManager|URLSession")

    def test_11_fifteen_second_actual_metadata_age_and_quiet_no_refresh(self):
        d = initialized()
        for now in (1, 3, 8, 14.999):
            proposal = d.prepare(quiet(), now=now)
            self.assertFalse(proposal.needs_snapshot); d.commit(proposal)
            self.assertEqual(d.metadata_at, 0)
        self.assertTrue(d.prepare(quiet(), now=15).needs_snapshot)
        prepare = block(FEED, "mutating func prepare(")
        self.assertIn("now - metadataActualGETAt! >= 15", prepare)
        self.assertIn("summary.volatile || hadVolatile || due", prepare)
        self.assertNotRegex(masked(prepare), r"metadataActualGETAt\s*=(?!=)")

    def test_12_two_phase_owned_commit_original_cursor_failed_get_no_advance(self):
        d = initialized(); proposal = d.prepare(quiet("2", events=[state()]), now=1)
        with self.assertRaises(ValueError): d.commit(proposal)
        self.assertEqual(d.cursor, "1"); d.abort(proposal)
        with self.assertRaises(ValueError): d.commit(proposal, True)
        proposal = d.prepare(quiet("2", events=[state()]), now=2)
        d.commit(proposal, True); self.assertEqual(d.cursor, "2")
        commit = block(FEED, "mutating func commit(")
        for value in ("owns(proposal)", "!proposal.needsSnapshot || snapshotAccepted", "cursor = proposal.summary.nextCursor"):
            self.assertIn(value, commit)
        self.assertIn("pending === proposal", block(FEED, "func owns("))
        read = block(APP, "private func readSnapshot(")
        self.ordered(read, "await owner.snapshot()", "projection.replace(with: snapshot)", "captionChangeFeed.commit(proposal, snapshotAccepted: true")

    def test_13_late_actual_snapshot_partial_and_manual_volatility_force_clear(self):
        d = initialized(); proposal = d.prepare(quiet(), now=15)
        d.commit(proposal, True, snapshot_volatile=True)
        self.assertTrue(d.prepare(quiet(), now=16).needs_snapshot)
        d.commit(d.pending, True, snapshot_volatile=False)
        self.assertFalse(d.prepare(quiet(), now=17).needs_snapshot)
        d.remember_snapshot(18, True)
        self.assertTrue(d.prepare(quiet(), now=19).needs_snapshot)
        self.assertIn("proposal.summary.volatile || (snapshotAccepted && snapshotVolatile)", FEED)
        read = block(APP, "private func readSnapshot(")
        self.ordered(read, "if track == nil || !active || stopping { projection.clearLive() }",
                     "let snapshotVolatile = !projection.live.isEmpty", "snapshotVolatile: snapshotVolatile")
        self.assertIn("rememberSnapshot(now:", read)

    def test_14_monotonic_caller_clock_reset_and_stale_exact_proposal(self):
        d = initialized(); old = d.prepare(quiet(), now=1); d.reset()
        with self.assertRaises(ValueError): d.commit(old, True)
        for bad in (-1, float("inf"), float("nan")):
            with self.assertRaises(ValueError): d.prepare(first(), now=bad)
        current = d.prepare(first(), now=2)
        with self.assertRaises(ValueError): d.prepare(first(), now=1)
        self.assertIs(d.pending, current)
        reset = block(FEED, "mutating func reset(")
        for value in ('cursor = "0"', "hadVolatile = false", "metadataActualGETAt = nil", "pending = nil", "resetGeneration &+= 1"):
            self.assertIn(value, reset)
        self.assertIn("ProcessInfo.processInfo.systemUptime", APP)
        self.assertNotIn("ProcessInfo", FEED)

    def test_15_only_active_owned_track_automatic_and_quiet_no_authority_publication(self):
        polling = block(APP, "private func startPolling(")
        self.assertIn("active, track != nil, !stopping", polling)
        self.assertIn("sid: sid, automatic: true", polling)
        self.assertEqual(polling.count("Task.sleep"), 1)
        read = block(APP, "private func readSnapshot(")
        self.assertIn("!automatic || (track != nil && active && !stopping)", read)
        quiet_branch = block(read, "if !prepared.needsSnapshot")
        self.assertIn("captionChangeFeed.commit(prepared", quiet_branch)
        self.assertNotRegex(masked(quiet_branch), r"selectedAccess|requiresFreshCapture|captureGate|sessionManagement|projection|captions")
        flow = MobileEventFlow(); flow.replace(); self.assertIsNone(flow.begin()); flow.start(); flow.stop(); self.assertIsNone(flow.begin())

    def test_16_real_get_preserves_existing_capture_content_management_gate_safety(self):
        read = block(APP, "private func readSnapshot(")
        for value in ("selectedAccessObservedAt = DirectoryValidation.now; requiresFreshCapture = false; captureGate.observe(snapshot.access)",
                      "TranscriptExportValidation.permits(snapshot", "TranscriptContentValidation.permits(snapshot.access",
                      "sessionManagement.observe(snapshot.access)", "!snapshot.access.captureAllowed", "finishWithoutTrack()"):
            self.assertIn(value, read)
        request = block(API, "func readCaptionEvents(")
        self.assertNotRegex(masked(request), r"selectedAccess\s*=|selectedAccessObservedAt|requiresFreshCapture|revokeContent|revokeGate|managementBaselines")
        flow = MobileEventFlow(); flow.replace(); flow.start(); ticket = flow.begin(); proposal = flow.event_page(ticket, first(), 0)
        flow.publish(ticket, proposal, now=0); flow.settle(ticket); flow.capture_fresh = False
        ticket = flow.begin(); flow.event_page(ticket, quiet(), 1)
        self.assertFalse(flow.capture_fresh); self.assertEqual(flow.metadata_publications, 1)

    def test_17_manual_preflight_final_use_actual_get_not_event_only_skip(self):
        self.assertNotIn("automatic: true", block(APP, "func refresh()"))
        self.assertIn("await owner.freshSelectedSnapshot()", block(APP, "func start("))
        end = block(APP, "private func trackEnded(")
        self.assertIn("sid: sid, final: true", end)
        self.assertNotIn("refresh()", end)
        self.ordered(end, "stopping = true", "let accepted = await readSnapshot(", 'status = accepted ?')
        for kind in ("manual", "preflight", "final"):
            flow = MobileEventFlow(); flow.replace(); ticket = flow.begin(kind)
            self.assertTrue(flow.publish(ticket, now=1)); self.assertEqual(flow.actual_gets, 1); self.assertEqual(flow.events_gets, 0)

    def test_18_final_waiter_reserves_exact_slot_old_finally_cannot_release_successor(self):
        release = block(APP, "private func releaseSnapshot(")
        self.ordered(release, "guard snapshotOwner == ticket", "snapshotOwner = nil", "snapshotOwner = waiter.ticket", "waiter.continuation.resume")
        acquire = block(APP, "private func acquireSnapshot(")
        self.assertIn("guard final, finalSnapshotWaiter == nil", acquire)
        self.assertIn("withCheckedContinuation", acquire)
        self.assertIn("cancelFinalSnapshotWaiter(ticket)", acquire)
        self.assertIn("defer { releaseSnapshot(slot) }", block(APP, "private func readSnapshot("))
        flow = MobileEventFlow(); flow.replace(); flow.start(); old = flow.begin(); flow.stop()
        self.assertIsNone(flow.request_final()); final = flow.settle(old)
        self.assertEqual(final.kind, "final"); self.assertIsNone(flow.settle(old)); self.assertEqual(flow.slot, final)
        self.assertTrue(flow.publish(final, volatile=True, now=2)); self.assertFalse(flow.rendered_partial)

    def test_19_header_first_current_account401_full_scope403_and_opaque_clearance(self):
        request = block(API, "func readCaptionEvents(")
        response = request[request.index("let (stream, response)"):]
        self.ordered(response, "guard captionEventCredentialCurrent(scope)", "response.statusCode == 401",
                     "guard captionEventResourceCurrent(scope)", "[403, 404, 410].contains(response.statusCode)",
                     "try requireCaptionEvents(scope", "CaptionEventValidation.headers(response)")
        credential = block(API, "private func captionEventCredentialCurrent(")
        self.assertIn("accountCredentialGeneration == scope.accountGeneration && bearer == scope.token", credential)
        self.assertNotRegex(masked(credential), r"sessionID|nonce|Task.isCancelled")
        proof = block(API, "struct CaptionEventAuthorityError:")
        self.assertNotRegex(masked(proof), r"token|bearer|account|tenant|session")
        failed = block(APP, "private func snapshotFailed(")
        self.ordered(failed, "guard signedIn, api === owner, accountGeneration == account", "consumeCaptionEventAuthority",
                     "case .loginRequired, .rejected(401)", "guard current(owner", "case .rejected(403)", "guard !Task.isCancelled, serial == requestSerial")
        for code in (401, 403, 404, 410):
            flow = MobileEventFlow(); flow.replace(); flow.start(); ticket = flow.begin(); flow.stop()
            self.assertTrue(flow.denied(ticket, code))
            flow.replace(); account = flow.account
            self.assertFalse(flow.denied(ticket, code)); self.assertEqual(flow.account, account)

    def test_20_lifecycle_resets_before_await_failed_and_old_requests_never_commit(self):
        cancel = block(APP, "private func cancelSnapshotRequests()")
        self.ordered(cancel, "captionChangeFeed.reset()", "requestSerial &+= 1", "polling?.cancel()")
        self.assertIn("waiter.continuation.resume(returning: false)", cancel)
        for marker in ("private func invalidateIdentity(", "private func beforeSwitch(", "func start(", "func obscured()"):
            self.assertIn("cancelSnapshotRequests()", block(APP, marker))
        self.ordered(block(APP, "func stop()"), "dropLiveCaptions()", "capture.stop(flush: true)")
        self.assertIn("captionEventClearance = nil", block(API, "private func revokeCaptionEvents()"))
        rng = random.Random(150921)
        for _ in range(50):
            flow = MobileEventFlow(); flow.replace(); flow.start(); old = flow.begin()
            proposal = flow.event_page(old, first(), 0)
            flow.replace() if rng.randrange(2) else flow.select()
            flow.start(); successor = flow.begin()
            self.assertFalse(flow.publish(old, proposal, now=1)); self.assertIsNone(flow.settle(old))
            self.assertEqual(flow.slot, successor); self.assertEqual(flow.detector.cursor, "0")


if __name__ == "__main__":
    unittest.main()
