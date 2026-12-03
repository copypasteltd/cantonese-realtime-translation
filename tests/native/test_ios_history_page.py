"""iOS history-page-v1 source contracts + independent Python examples only.
No Swift compiler/SDK/JSONDecoder/SwiftUI, app, service, model, audio, browser,
install or container runs. Python reference outcomes are not native runtime proof.
"""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from urllib.parse import parse_qs, urlencode

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from history_page_reference import cursor, effective_baseline, validate_page, keyset_page, HistoryPageReference
from test_ios_content import block, masked

SRC = HERE.parents[1] / "apps/ios/Sources"
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
CONTENT = (SRC / "TranscriptContent.swift").read_text(encoding="utf-8")
MODEL = (SRC / "TranscriptContentModel.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")
PIN = "a1" * 32


def response(machine_after="0", human_after="0", count=245):
    machine = dict(id="seg", session_id="sid", segment_id="seg", track_id="track",
                   source_text="machine", translated_text="machine translation", revision=500,
                   source_revision=500, start_ms=0, end_ms=100, is_final=True,
                   translation_state="ready", model_profile_version="v1")
    machines = [dict(machine, id=i * 3, revision=i, source_revision=i, operation="update")
                for i in range(1, count + 1)]
    humans = [dict(id=i * 5, session_id="sid", segment_id="seg", edit_version=i,
                   machine_revision=i, source_revision=i, source_text="human " + str(i),
                   translated_text=None, reason="reason") for i in range(1, count + 1)]
    rows, mn, mp = keyset_page(machines, machine_after)
    edits, hn, hp = keyset_page(humans, human_after)
    return dict(session_id="sid", segment_id="seg", machine=machine, history=rows,
                human_edits=edits, edit_version=count, latest_human_edit=humans[-1] if humans else None,
                history_page=dict(version=PIN, page_size=20, machine_after=machine_after,
                                  human_after=human_after, machine_next=mn, human_next=hn,
                                  machine_previous=mp, human_previous=hp))


def requested(value):
    p = value["history_page"]
    return {"page_size": 20, "machine_after": p["machine_after"], "human_after": p["human_after"],
            "history_version": p["version"]}


class IOSHistoryPageSourceReferenceTests(unittest.TestCase):
    def ordered(self, text, *parts):
        at = 0
        for part in parts:
            found = text.find(part, at)
            self.assertGreaterEqual(found, 0, part)
            at = found + len(part)

    def test_01_initial_query_is_fixed_whitelist_sameorigin_get(self):
        route = block(API, "private func contentURL(")
        for name in ("page_size", "machine_after", "human_after", "history_version"):
            self.assertIn('URLQueryItem(name: "' + name + '"', route)
        self.assertIn('value: "20"', route)
        self.assertIn("url.scheme == origin.scheme, url.host == origin.host, url.port == origin.port", route)
        self.assertNotIn("token", route)
        load = block(API, "func loadTranscriptHistory(")
        self.ordered(load, "TranscriptHistoryPageRequest()", "contentRequest(.history(segment, page)", "value.validatePage(request: page)")
        self.assertEqual(parse_qs(urlencode({"page_size":20,"machine_after":"0","human_after":"0"})),
                         {"page_size":["20"],"machine_after":["0"],"human_after":["0"]})

    def test_02_cursor_decimal_strings_reject_bool_leadingzero_overflow(self):
        for good in ("0", "1", "9007199254740991"):
            self.assertEqual(cursor(good), int(good))
        for bad in (True, 0, 1.0, "", "01", "+1", "-1", " 1", "1 ", "1.0", "1e2", "١", "9007199254740992"):
            with self.assertRaises(ValueError): cursor(bad)
        code = block(CONTENT, "static func cursor(")
        for part in ("value.utf8.count <= 16", "(48...57).contains($0)", 'value == "0" || value.utf8.first != 48', "Int64(value)", "try integer(number)"):
            self.assertIn(part, code)

    def test_03_metadata_exact_keys_pin_and_actual_fixed_size(self):
        good = response()
        self.assertEqual(validate_page(good, "sid", "seg", requested(good)), good)
        variants = []
        for key in good["history_page"]:
            bad = deepcopy(good); del bad["history_page"][key]; variants.append(bad)
        for key, value in (("version", "A"*64), ("version", "a"*63), ("page_size", True), ("page_size", 21), ("extra", "untrusted")):
            bad = deepcopy(good); bad["history_page"][key] = value; variants.append(bad)
        for bad in variants:
            with self.assertRaises(ValueError): validate_page(bad, "sid", "seg", requested(good))
        page = block(CONTENT, "struct TranscriptHistoryPage:")
        self.assertIn("Set(keys.allKeys.map", page)
        self.assertIn("pageSize == TranscriptContentValidation.historyPageSize", page)
        self.assertIn("c.decode(Int.self, forKey: .pageSize)", page)

    def test_04_over_two_hundred_rows_first_page_latest_separate(self):
        value = response(count=245)
        validate_page(value, "sid", "seg", requested(value))
        self.assertEqual((len(value["history"]), len(value["human_edits"])), (20, 20))
        self.assertEqual(value["human_edits"][-1]["edit_version"], 20)
        self.assertEqual(value["latest_human_edit"]["edit_version"], 245)
        self.assertEqual(effective_baseline(value)["source_text"], "human 245")
        self.assertIn("let maximum = historyPage?.pageSize ?? TranscriptContentValidation.maximumRows", CONTENT)
        self.assertIn(".humanEdits, maximum: maximum", CONTENT)

    def test_05_browse_all_245_retains_only_current_twenty_each(self):
        state = HistoryPageReference(); state.select("sid", "seg"); state.load(response())
        seen = [r["id"] for r in state.page["history"]]
        while state.page["history_page"]["machine_next"] is not None:
            after = state.page["history_page"]["machine_next"]
            value = response(machine_after=after)
            self.assertTrue(state.navigate(value, requested(value), state.ticket()))
            self.assertLessEqual(len(state.page["history"]), 20)
            self.assertEqual(state.page["history_page"]["human_after"], "0")
            seen.extend(r["id"] for r in state.page["history"])
        self.assertEqual(len(set(seen)), 245)
        page = block(MODEL, "func pageHistory(")
        self.assertIn("history = value.history; loadToken = value.token", page)
        self.assertNotIn("append(", page)

    def test_06_middle_human_page_not_version_one_but_contiguous(self):
        value = response(human_after="1000")
        validate_page(value, "sid", "seg", requested(value))
        self.assertEqual(value["human_edits"][0]["edit_version"], 201)
        bad = deepcopy(value); bad["human_edits"][2]["edit_version"] += 1
        with self.assertRaises(ValueError): validate_page(bad, "sid", "seg", requested(value))
        self.assertIn('lastEdit: Int64? = humanAfter == 0 ? 0 : nil', CONTENT)
        self.assertIn("row.editVersion == lastEdit! + 1", CONTENT)
        self.assertIn("row.editVersion <= editVersion", CONTENT)

    def test_07_latest_override_falls_back_independently_not_page_last(self):
        value = response()
        value["latest_human_edit"]["source_text"] = None
        value["latest_human_edit"]["translated_text"] = "latest translation"
        baseline = effective_baseline(value)
        self.assertEqual(baseline, {"edit_version":245,"source_text":"machine","translated_text":"latest translation"})
        history = block(CONTENT, "struct TranscriptHistory:")
        self.assertIn("latestHumanEdit?.sourceText ?? machine.sourceText", history)
        self.assertIn('latestHumanEdit?.translatedText ?? machine.translatedText ?? ""', history)
        self.assertNotIn("humanEdits.last?.", history)

    def test_08_same_pin_rechecks_machine_and_latest_exact_bytes(self):
        page = block(CONTENT, "func validatePage(")
        for part in ("baseline.historyPage?.version == page.version", "editVersion == baseline.editVersion", "machine.sameSnapshot(as: baseline.machine)", "latest.sameSnapshot(as: prior)"):
            self.assertIn(part, page)
        self.assertIn("left.utf8.elementsEqual(right.utf8)", CONTENT)
        for kind in ("TranscriptMachine", "TranscriptHumanEdit"):
            compare = block(CONTENT, "func sameSnapshot(as other: " + kind)
            self.assertIn("sameOptionalText", compare)
        state = HistoryPageReference(); state.select("sid", "seg"); state.load(response())
        bad = response(machine_after="60"); bad["latest_human_edit"]["source_text"] = "different"
        with self.assertRaises(ValueError): state.navigate(bad, requested(bad))

    def test_09_latest_row_requires_scope_editversion_and_revisions(self):
        value = response()
        for key, bad_value in (("session_id", "other"), ("segment_id", "other"), ("edit_version", 244)):
            bad = deepcopy(value); bad["latest_human_edit"][key] = bad_value
            with self.assertRaises(ValueError): validate_page(bad, "sid", "seg", requested(value))
        history = block(CONTENT, "struct TranscriptHistory:")
        for part in ("guard c.contains(.latestHumanEdit)", "latestHumanEdit.validateScope", "editVersion == (latestHumanEdit?.editVersion ?? 0)", "latestHumanEdit.machineRevision <= machine.revision", "row.sameSnapshot(as: latestHumanEdit!)"):
            self.assertIn(part, history)
        empty = response(count=0); self.assertIsNone(empty["latest_human_edit"])
        validate_page(empty, "sid", "seg", requested(empty))

    def test_10_cursors_next_previous_bounds_order_duplicates(self):
        value = response(machine_after="60", human_after="100")
        for kind in ("machine", "human"):
            for suffix, wrong in (("_next", "0"), ("_next", "9007199254740992"), ("_previous", None), ("_previous", value["history_page"][kind+"_after"])):
                bad = deepcopy(value); bad["history_page"][kind+suffix] = wrong
                with self.assertRaises(ValueError): validate_page(bad, "sid", "seg", requested(value))
        for field in ("history", "human_edits"):
            bad = deepcopy(value); bad[field][1]["id"] = bad[field][0]["id"]
            with self.assertRaises(ValueError): validate_page(bad, "sid", "seg", requested(value))
        rows = block(CONTENT, "func validateRows(")
        self.assertIn("ids.count == pageSize", rows)
        self.assertIn("TranscriptContentValidation.cursor(next) == last", rows)
        self.assertIn("TranscriptContentValidation.cursor(previous) < cursor", rows)

    def test_11_continuation_cannot_accept_legacy_or_wrong_echo(self):
        value = response(machine_after="60")
        for request in ({**requested(value),"history_version":"b"*64}, {**requested(value),"machine_after":"0"}, {**requested(value),"human_after":"100"}):
            with self.assertRaises(ValueError): validate_page(value, "sid", "seg", request)
        legacy = deepcopy(value); del legacy["history_page"]
        with self.assertRaises(ValueError): validate_page(legacy, "sid", "seg", requested(value))
        check = block(CONTENT, "func validatePage(")
        self.assertIn('request.version == nil, request.machineAfter == "0", request.humanAfter == "0", baseline == nil', check)
        self.assertIn("TranscriptContentValidation.maximumRows", CONTENT)
        self.assertNotIn("try?", block(API, "func loadTranscriptHistoryPage("))

    def test_12_api_baseline_scope_token_pin_before_nonce_allocation(self):
        page = block(API, "func loadTranscriptHistoryPage(")
        self.ordered(page, "try Task.checkCancellation()", "baseline.token == loadToken", "!baseline.requiresReload", "contentIdentityCurrent(baseline.scope)", "baseline.scope.session == session", "baseline.scope.tenant == tenant", "baseline.history.segmentID == segment", "page.isNavigation(from: currentPage)", "beginContent(")
        self.assertIn("replacingBaseline: false", page)
        guard = block(CONTENT, "func isNavigation(")
        self.assertIn("version == page.version", guard)
        self.assertIn("humanAfter == page.humanAfter", guard)
        self.assertIn("machineAfter == page.machineAfter", guard)
        self.assertIn("[page.machineNext, page.machinePrevious]", guard)

    def test_13_cancelled_or_old_completion_cannot_steal_page_busy_nonce(self):
        begin = block(API, "private func beginContent(")
        self.ordered(begin, "try Task.checkCancellation()", "requireWorkspace() == tenant, sessionID == session", "contentRequestNonce = UUID()")
        page = block(MODEL, "func pageHistory(")
        self.ordered(page, "if let pending { await pending.value }", "guard ownsResult", "loadToken == boundToken", "await ctx.owner.loadTranscriptHistoryPage", "guard ownsResult", "history = value.history")
        release = block(MODEL, "private func release(")
        self.assertIn("operationSerial == serial, busyOwner == ticket", release)
        state = HistoryPageReference(); state.select("sid", "seg"); state.load(response()); old = state.ticket()
        state.select("new", "segment"); before = deepcopy(state.__dict__)
        self.assertFalse(state.navigate(response(machine_after="60"), {}, old))
        self.assertEqual(state.__dict__, before)

    def test_14_same_pin_page_preserves_all_draft_fields_rotates_token(self):
        state = HistoryPageReference(); state.select("sid", "seg"); state.load(response())
        state.draft.update(source_text="typed é", translated_text="typed translation", reason="typed reason")
        before = deepcopy((state.draft, state.baseline))
        value = response(human_after="100"); state.navigate(value, requested(value), state.ticket())
        self.assertEqual((state.draft, state.baseline), before)
        page = block(MODEL, "func pageHistory(")
        for forbidden in ("resetDetail(", "draftSource =", "draftTranslation =", "reason =", "editing ="):
            self.assertNotIn(forbidden, masked(page))
        actor = block(API, "func loadTranscriptHistoryPage(")
        self.ordered(actor, "value.validatePage(request: page, baseline: baseline.history)", "let token = UUID()", "contentBaseline = ContentBaseline(token: token", "TranscriptContentLoad(token: token")
        self.assertIn("history = value.history; loadToken = value.token", page)

    def test_15_page409_typed_preserves_copy_and_blocks_without_autoget(self):
        state = HistoryPageReference(); state.select("sid", "seg"); state.load(response()); state.draft["reason"] = "copy me"
        before = deepcopy((state.page, state.baseline, state.draft))
        self.assertTrue(state.rejected(409, state.ticket())); self.assertTrue(state.requires_reload)
        self.assertEqual((state.page, state.baseline, state.draft), before)
        with self.assertRaises(ValueError): state.navigate(response(machine_after="60"), requested(response(machine_after="60")))
        request = block(API, "private func contentRequest<")
        self.assertIn("response.statusCode == 409, case .history = route", request)
        self.assertIn("throw TranscriptContentError.historyVersionConflict", request)
        failure = block(MODEL, "private func failure(")
        paging = failure[failure.index("if paging,"):failure.index("if saving {")]
        self.assertIn("requiresReload = true; conflict = true", paging)
        for forbidden in ("history =", "draftSource =", "load(", "await", "save()"):
            self.assertNotIn(forbidden, masked(paging))

    def test_16_save_new_token_current_baseline_and_requires_reload_after201(self):
        save = block(API, "func saveTranscriptEdit(")
        self.ordered(save, "baseline.token == loadToken", "baseline.history.patch", "contentBaseline?.token == loadToken", "contentBaseline?.requiresReload = true", "contentRequest(.edit")
        page = block(API, "func loadTranscriptHistoryPage(")
        self.assertIn("contentBaseline?.requiresReload = true", page)
        model_save = block(MODEL, "func save()")
        self.assertIn("let history, let loadToken", model_save)
        self.assertIn("loadToken: loadToken", model_save)
        self.assertIn("savedReply = reply; requiresReload = true", model_save)
        self.assertIn("!requiresReload", block(MODEL, "private var canPageHistory:"))

    def test_17_four_explicit_buttons_independent_cursor_and_no_history_onchange(self):
        for label, call in (("Previous machine history", "pageHistory(true, false)"), ("Next machine history", "pageHistory(true, true)"), ("Previous human history", "pageHistory(false, false)"), ("Next human history", "pageHistory(false, true)")):
            self.assertIn('Button("' + label + '") { ' + call, MODEL)
        page = block(MODEL, "func pageHistory(")
        self.assertIn("machineAfter: machine ? after : current.machineAfter", page)
        self.assertIn("humanAfter: machine ? current.humanAfter : after", page)
        self.assertNotIn(".onChange", MODEL)
        self.assertIn("transcriptContent.pageHistory(context, machine: machine, next: next)", APP)
        self.assertIn("if history.historyPage != nil", MODEL)

    def test_18_fresh_authority_two_sides_readonly_eight_mib_and_post_limit(self):
        page = block(API, "func loadTranscriptHistoryPage(")
        self.assertEqual(page.count("contentSnapshot(scope, nonce: nonce)"), 2)
        self.assertNotIn("editing: true", page)
        self.assertNotIn(".edit(", page)
        self.ordered(page, "await contentSnapshot", "contentRequest(.history", "value.validatePage", "await contentSnapshot", "contentBaseline =")
        request = block(API, "private func contentRequest<")
        self.assertIn("bytes.count < TranscriptContentValidation.maximumBytes", request)
        self.assertIn("body.count <= 65_536", request)
        self.assertIn("SnapshotJSON.validateUnicode(bytes)", request)
        self.assertNotIn(".data(for:", request)
        self.assertEqual(block(API, "func saveTranscriptEdit(").count("editing: true"), 2)

    def test_19_current_resource_authority_precedes_cancel_not_new_account(self):
        failure = block(MODEL, "private func failure(")
        self.ordered(failure, "guard ownsIdentity(ctx)", "case .loginRequired, .rejected(401)", "guard ownsSelection", "case .rejected(403), .rejected(404), .rejected(410)", "guard ownsResult", "if paging,")
        context = block(APP, "private func contentContext()")
        self.assertIn("self.current(owner, identity: identity, session: sid) && self.workspaceID == tenant", context)
        state = HistoryPageReference(); state.select("sid", "seg"); state.load(response()); old = state.ticket()
        state.select("other", "other"); before = deepcopy(state.__dict__)
        self.assertFalse(state.rejected(401, old)); self.assertFalse(state.rejected(403, old))
        self.assertEqual(state.__dict__, before)
        self.assertTrue(state.rejected(403, state.ticket())); self.assertIsNone(state.page)

    def test_20_scope_reload_background_clear_before_await_and_typed_only(self):
        reset = block(MODEL, "private func resetDetail(")
        self.assertIn("history = nil; loadToken = nil", reset)
        self.assertIn('draftSource = ""; draftTranslation = ""; reason = ""', reset)
        load = block(MODEL, "func load(")
        self.ordered(load, "cancelRequest(); resetDetail()", "task = Task", "await ctx.owner.loadTranscriptHistory")
        for marker in ("private func beforeSwitch(", "func start(", "func obscured()"):
            value = block(APP, marker)
            self.assertNotIn("await", masked(value[:value.index("transcriptContent.clearPrivate()")]))
        for marker in ("struct TranscriptHistoryPage: Decodable, Sendable", "struct TranscriptHistoryPageRequest: Sendable"):
            self.assertIn(marker, CONTENT)
        for forbidden in ("WKWebView", "UserDefaults.", "Keychain.", "print(", "NSLog("):
            self.assertNotIn(forbidden, CONTENT + MODEL)
        generic = block(API, "private func request<")
        self.assertIn('!path.contains("?")', generic)
        self.assertNotIn("queryItems", generic)


if __name__ == "__main__":
    unittest.main(verbosity=2)
