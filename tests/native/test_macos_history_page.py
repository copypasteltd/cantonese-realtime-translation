"""Offline macOS source assertions and independent finite paging-oracle examples.
Not Swift/JSONDecoder/UI execution: no Swift, Xcode, SDK, compiler, app, browser,
service, model, audio, installation or container. Foundation lexical JSON number
acceptance and native event timing remain unverified; no replacement parser.
"""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from history_page_reference import (cursor, effective_baseline, validate_page,
                                    keyset_page, HistoryPageReference)

SRC = HERE.parents[1] / "apps/macos/Sources"
CONTENT = (SRC / "TranscriptContent.swift").read_text(encoding="utf-8")
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
MODEL = (SRC / "TranscriptContentModel.swift").read_text(encoding="utf-8")
WORKSPACE = (SRC / "WorkspaceModel.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")
PIN = "a" * 64
SID, SEG = "ses_a", "seg_a"


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


def machine(revision=245):
    return dict(id=SEG, segment_id=SEG, session_id=SID, track_id="trk_a",
                revision=revision, source_revision=revision, is_final=True,
                source_text="機器𠮷e\u0301", translated_text="机器译文", translation_state="ready",
                start_ms=0, end_ms=1000, model_profile_version="profile_a")


def rows(count=245):
    machines, humans = [], []
    for version in range(1, count + 1):
        machines.append(dict(machine(version), id=1000 + version * 2, operation="update"))
        humans.append(dict(id=5000 + version * 3, session_id=SID, segment_id=SEG,
                           edit_version=version, machine_revision=version, source_revision=version,
                           source_text="人工" + str(version), translated_text=None, reason=None))
    return machines, humans


def request(ma="0", ha="0", pin=PIN):
    return dict(page_size=20, machine_after=ma, human_after=ha, history_version=pin)


def page(ma="0", ha="0", count=245):
    machines, humans = rows(count)
    mh, mn, mp = keyset_page(machines, ma)
    hh, hn, hp = keyset_page(humans, ha)
    return dict(session_id=SID, segment_id=SEG, machine=machine(max(1, count)), history=mh,
                human_edits=hh, edit_version=count, latest_human_edit=deepcopy(humans[-1]) if humans else None,
                history_page=dict(version=PIN, page_size=20, machine_after=ma, human_after=ha,
                                  machine_next=mn, human_next=hn, machine_previous=mp, human_previous=hp))


class MacHistoryPageTests(unittest.TestCase):
    def ordered(self, text, *needles):
        at = 0
        for needle in needles:
            pos = text.find(needle, at)
            self.assertNotEqual(pos, -1, needle)
            at = pos + len(needle)

    def ready(self):
        state = HistoryPageReference()
        state.select(SID, SEG)
        state.load(page())
        return state

    def test_01_typed_exact_metadata_and_bounded_collections(self):
        metadata = section(CONTENT, "struct TranscriptHistoryPage: Decodable", "struct TranscriptHistory: Decodable")
        for text in ("CaseIterable", "Set(fields.allKeys.map", "Set(CodingKeys.allCases.map", "pageSize == TranscriptContentValidation.historyPageSize", "c.contains(key)"):
            self.assertIn(text, metadata)
        for key in ("page_size", "machine_after", "human_after", "machine_next", "human_next", "machine_previous", "human_previous"):
            self.assertIn('"' + key + '"', metadata)
        for forbidden in ("JSONSerialization", "[String: Any]", "rawBody"):
            self.assertNotIn(forbidden, metadata)
        self.assertIn("maximum: bound", CONTENT)
        self.assertIn("historyPageSize = 20", CONTENT)

    def test_02_dedicated_initial_query_whitelist_same_origin_generic_unchanged(self):
        make = section(API, "private func makeContentRequest", "private func contentRequest")
        for text in ('URLQueryItem(name: "page_size", value: "20")', 'URLQueryItem(name: "machine_after", value: page.machineAfter)',
                     'URLQueryItem(name: "human_after", value: page.humanAfter)', 'URLQueryItem(name: "history_version", value: version)',
                     "url.scheme == origin.url.scheme", "url.host == origin.url.host", "url.port == origin.url.port", "url.user == nil", "url.password == nil"):
            self.assertIn(text, make)
        initial = section(API, "func history(segment:", "func historyPage(segment:")
        self.assertIn("let page = try TranscriptHistoryPageRequest()", initial)
        self.assertIn('machineAfter: String = "0", humanAfter: String = "0"', CONTENT)
        self.assertIn('!path.contains("?")', section(API, "private func makeRequest", "// One HTTP attempt only"))
        self.assertNotIn('"Idempotency-Key"', make)

    def test_03_canonical_safe_cursors(self):
        for value in ("0", "1", "9007199254740991"):
            self.assertEqual(cursor(value), int(value))
        for value in ("", "00", "01", "+1", "-1", " 1", "1\n", "1e2", "1.0", "１", "9007199254740992", 1, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                cursor(value)
        cursor_source = section(CONTENT, "static func cursor", "static let searchLimit")
        for text in ('value == "0" || value.utf8.first != 48', "number <= maximumVersion", "value.utf8.allSatisfy", "value.utf8.count == 64"):
            self.assertIn(text, cursor_source)

    def test_04_metadata_rejects_unknown_missing_bad_version_and_actual_size(self):
        changes = [("version", "A" * 64), ("version", "a" * 63), ("page_size", True), ("page_size", 21), ("page_size", 19)]
        for field, invalid in changes:
            value = page(); value["history_page"][field] = invalid
            with self.subTest(field=field, invalid=invalid), self.assertRaises(ValueError):
                validate_page(value, SID, SEG, request())
        for field in ("machine_previous", "version"):
            value = page(); del value["history_page"][field]
            with self.assertRaises(ValueError): validate_page(value, SID, SEG)
        value = page(); value["history_page"]["extra"] = "ignored?"
        with self.assertRaises(ValueError): validate_page(value, SID, SEG)

    def test_05_over_two_hundred_machine_rows_keyset_and_previous_roundtrip(self):
        after, seen = "0", []
        while True:
            value = validate_page(page(after), SID, SEG, request(after))
            self.assertLessEqual(len(value["history"]), 20)
            seen.extend(row["id"] for row in value["history"])
            following = value["history_page"]["machine_next"]
            if following is None: break
            after = following
        self.assertEqual(len(seen), 245)
        self.assertEqual(seen, [row["id"] for row in rows()[0]])
        last = page(after)
        previous = page(last["history_page"]["machine_previous"])
        self.assertEqual(previous["history_page"]["machine_next"], after)
        self.assertNotEqual(seen[0], 1)  # Actual database IDs, not array/edit versions.

    def test_06_human_middle_page_starts_above_one_contiguous_only_within_page(self):
        human_after = page()["history_page"]["human_next"]
        value = validate_page(page(ha=human_after), SID, SEG, request(ha=human_after))
        self.assertEqual(value["human_edits"][0]["edit_version"], 21)
        self.assertEqual(value["human_edits"][-1]["edit_version"], 40)
        value["human_edits"][8]["edit_version"] += 1
        with self.assertRaises(ValueError): validate_page(value, SID, SEG)
        self.assertIn('historyPage?.humanAfter != "0"', CONTENT)
        self.assertIn("row.editVersion == lastEdit + 1", CONTENT)

    def test_07_latest_off_page_baseline_and_per_field_machine_fallback(self):
        value = page()
        self.assertEqual(value["human_edits"][-1]["edit_version"], 20)
        self.assertEqual(value["latest_human_edit"]["edit_version"], 245)
        self.assertEqual(effective_baseline(value), dict(edit_version=245, source_text="人工245", translated_text="机器译文"))
        value["latest_human_edit"]["source_text"] = None
        value["latest_human_edit"]["translated_text"] = "最终人工译文"
        self.assertEqual(effective_baseline(value)["source_text"], value["machine"]["source_text"])
        self.assertEqual(effective_baseline(value)["translated_text"], "最终人工译文")
        self.assertIn("historyPage == nil ? humanEdits.last : latestHumanEdit", CONTENT)
        self.assertNotIn("baseline.humanEdits.last?", APP)

    def test_08_latest_version_scope_mismatch_and_full_row_coherence_fail_closed(self):
        for field, bad in (("edit_version", 244), ("segment_id", "seg_other"), ("session_id", "ses_other")):
            value = page(); value["latest_human_edit"][field] = bad
            with self.assertRaises(ValueError): validate_page(value, SID, SEG)
        for text in ("editVersion == latestHumanEdit.editVersion", "row.databaseID <= latestHumanEdit.databaseID", "row.sameValues(as: latestHumanEdit)", "last.sameValues(as: latestHumanEdit)"):
            self.assertIn(text, CONTENT)
        empty = page(count=0)
        self.assertIsNone(validate_page(empty, SID, SEG)["latest_human_edit"])

    def test_09_exact_pin_and_both_cursors_before_whole_publish(self):
        state = self.ready(); before = deepcopy(state.page)
        for field, bad in (("version", "b" * 64), ("machine_after", "1"), ("human_after", "1")):
            value = page(); value["history_page"][field] = bad
            with self.assertRaises(ValueError): state.navigate(value, request())
            self.assertEqual(state.page, before)
        self.assertIn("request.machineAfter == machineAfter, request.humanAfter == humanAfter", CONTENT)
        navigate = section(MODEL, "func pageHistory", "func search(")
        self.ordered(navigate, "await ctx.owner.historyPage", "guard ownsResult", "value.validateScope", "value.validatePage", "history = value; baseline = value")

    def test_10_overlimit_duplicate_descending_foreign_rows_reject(self):
        variations = []
        value = page(); value["history"].append(value["history"][-1]); variations.append(value)
        value = page(); value["human_edits"][1]["id"] = value["human_edits"][0]["id"]; variations.append(value)
        value = page(); value["history"].reverse(); variations.append(value)
        value = page(); value["history"][3]["segment_id"] = "other"; variations.append(value)
        for value in variations:
            with self.assertRaises(ValueError): validate_page(value, SID, SEG)
        self.assertIn("guard id > last", CONTENT)
        self.assertNotIn("prefix(", section(CONTENT, "static func array", "static func nullableText"))

    def test_11_next_equals_last_and_previous_order_and_empty_next_reject(self):
        for field, bad in (("machine_next", "1020"), ("human_previous", "0"), ("human_next", "9007199254740992")):
            value = page(); value["history_page"][field] = bad
            with self.assertRaises(ValueError): validate_page(value, SID, SEG)
        value = page(); value["history"] = []
        with self.assertRaises(ValueError): validate_page(value, SID, SEG)
        for text in ("ids.count == pageSize", "ids.last", "cursor(next) == final", "cursor(previous) < cursor"):
            self.assertIn(text, CONTENT)

    def test_12_every_page_has_fresh_bounded_authorization_and_one_attempt(self):
        pinned = section(API, "func historyPage(segment:", "func search(query:")
        self.ordered(pinned, "baseline.validateScope", "await contentSnapshot", "requireContent(fresh", "await contentRequest", "value.validateScope", "value.validatePage(page, baseline: baseline)")
        operation = section(API, "private func contentRequest", "private func contentSnapshot")
        self.assertEqual(operation.count("transport.bytes(for: request)"), 1)
        self.ordered(operation, "for try await byte in contentBytes", "checkContentRequest", "data.count < TranscriptContentValidation.maximumBytes", "data.append(byte)")
        self.assertIn("maximumBytes = 8 * 1024 * 1024", CONTENT)
        self.assertNotIn("data(for:", operation)
        for forbidden in ("while ", "catch", "legacy", "retry"):
            self.assertNotIn(forbidden, pinned)

    def test_13_legacy_initial_only_no_pinned_fallback_controls(self):
        validate = section(CONTENT, "func validatePage", "func editBody")
        self.assertIn('request.version == nil, request.machineAfter == "0", request.humanAfter == "0", baseline == nil', validate)
        self.assertIn("historyPage == nil ? TranscriptContentValidation.maximumRows", CONTENT)
        self.assertIn("if let page = value.historyPage", APP)
        self.assertIn("page navigation unavailable", APP)
        self.assertIn('value.historyPage == nil ? "Legacy complete history loaded', MODEL)

    def test_14_same_pin_replaces_only_page_preserves_draft_baseline(self):
        state = self.ready()
        state.draft.update(source_text="正在輸入𠮷", translated_text=" draft ", reason="原因")
        before = deepcopy((state.draft, state.baseline))
        following = page()["history_page"]["machine_next"]
        self.assertTrue(state.navigate(page(following), request(following), state.ticket()))
        self.assertEqual((state.draft, state.baseline), before)
        self.assertEqual(len(state.page["history"]), 20)
        self.assertEqual(state.page["history"][0]["id"], rows()[0][20]["id"])
        navigate = section(MODEL, "func pageHistory", "func search(")
        for forbidden in ("resetDetail", "draftSource =", "draftTranslated =", "reason =", "append(", "await ctx.owner.saveEdit"):
            self.assertNotIn(forbidden, navigate)
        for text in ("baseline.machine.sameValues(as: machine)", "baseline.editVersion == editVersion", "sameOptionalText(baseline.effectiveTranslation", "baseline.latestHumanEdit?.sameValues"):
            self.assertIn(text, CONTENT)

    def test_15_four_buttons_independent_cursors_and_pending_save_gate(self):
        for label in ("Previous machine history", "Next machine history", "Previous human history", "Next human history"):
            self.assertIn('Button("' + label + '")', APP)
        self.assertIn("collection == .machine ? cursor : page.machineAfter", MODEL)
        self.assertIn("collection == .human ? cursor : page.humanAfter", MODEL)
        self.assertIn("history?.historyPage != nil && !busy && !requiresReload && !conflict", MODEL)
        action = section(WORKSPACE, "func pageContent", "func searchContent")
        self.ordered(action, "guard !content.busy", "content.canPageHistory", "contentContext()", "cancelExport()", "content.pageHistory")
        self.assertNotIn("permissions?.owner", WORKSPACE)

    def test_16_history_conflict_retains_all_blocks_until_explicit_reload(self):
        state = self.ready(); state.draft["reason"] = "copy me"
        before = deepcopy((state.page, state.baseline, state.draft))
        self.assertTrue(state.rejected(409, state.ticket()))
        self.assertEqual((state.page, state.baseline, state.draft), before)
        with self.assertRaises(ValueError): state.navigate(page(), request())
        conflict = section(MODEL, "case .rejected(409", "default: break")
        for forbidden in ("resetDetail", "history =", "baseline =", "draftSource =", "await", "load("):
            self.assertNotIn(forbidden, conflict)
        self.assertIn('code == "history_version_conflict"', conflict)
        route = section(API, "case 409:", "let length = try TranscriptContentValidation.headers")
        self.assertIn('request.url?.lastPathComponent == "history"', route)
        self.assertIn('NativeFailure.rejected(409, "history_version_conflict")', route)
        self.assertIn('NativeFailure.rejected(409, "edit_version_conflict")', route)
        self.assertIn("!conflict, !requiresReload", MODEL)

    def test_17_successful_save_invalidates_paging_without_synthetic_machine_page(self):
        save = MODEL[MODEL.index("func save(_ ctx:"):]
        self.ordered(save, "await ctx.owner.saveEdit", "reply.validateScope", "savedReply = reply; requiresReload = true")
        for forbidden in ("history =", "baseline = reply", "await ctx.owner.history", "pageHistory(", "append("):
            self.assertNotIn(forbidden, save)
        load = section(MODEL, "func load(", "enum HistoryCollection")
        self.ordered(load, "resetDetail(); searchPage = nil", "begin(ctx", "task = Task", "await ctx.owner.history")
        self.assertIn("guard reload || (history == nil && !requiresReload)", load)

    def test_18_identity_authority_first_known403_and_old_busy_ownership(self):
        operation = section(API, "let (contentBytes, contentResponse)", "let successStatus")
        self.ordered(operation, "checkContentIdentity(scope)", "response.statusCode == 401", "resetCredentials()", "throw NativeFailure.loginRequired", "checkContentRequest(scope, nonce: nonce)")
        failure = section(MODEL, "private func failure", "func load(")
        self.ordered(failure, "guard ownsIdentity(ctx)", "case .loginRequired", "context?.owner === ctx.owner", "case .rejected(403", "guard ownsResult")
        release = section(MODEL, "private func release", "private func failure")
        self.ordered(release, "guard ownsIdentity(ctx), serial == expected, busyOwner == ticket", "busy = false")
        state = self.ready(); old = state.ticket(); state.select(SID, "seg_b")
        self.assertFalse(state.navigate(page(), request(), old))
        self.assertFalse(state.rejected(401, old))
        self.assertEqual(state.segment, "seg_b")

    def test_19_scope_stop_start_clear_pins_before_await_no_automatic_pages(self):
        for first, last in (("func start()", "func stop(reason:"), ("func stop(reason:", "func completeSession()")):
            action = section(WORKSPACE, first, last)
            self.ordered(action, "content.clearPrivate()", "invalidateContentRequests()", "Task {")
        reset = section(MODEL, "private func resetDetail", "private func cancelRequest")
        self.assertIn("history = nil; baseline = nil", reset)
        self.assertIn('draftSource = ""; draftTranslated = ""; reason = ""', reset)
        for first, last in (("func logout()", "func close()"), ("func close()", "// Window/app termination")):
            self.assertIn("clearPrivateSnapshot()", section(WORKSPACE, first, last))
        polling = section(WORKSPACE, "private func startPolling", "func cancelExport")
        for forbidden in ("content.load", "content.pageHistory", "historyPage(", "draftSource"):
            self.assertNotIn(forbidden, polling)

    def test_20_scalar_utf8_search_plus_and_native_limitations_remain_honest(self):
        self.assertIn("value.unicodeScalars.count <= maximum", CONTENT)
        self.assertIn("left.utf8.elementsEqual(right.utf8)", CONTENT)
        self.assertIn('replacingOccurrences(of: "+", with: "%2B")', API)
        self.assertIn("lexical JSON numeric spelling remains unverified", CONTENT)
        self.assertIn("view.isRichText = false", APP)
        self.assertIn("view.isSelectable = true", APP)
        self.assertNotIn("WKWebView", APP)
        self.assertIn("readOnly: blocked || content.busy || content.requiresReload", APP)


if __name__ == "__main__":
    unittest.main()
