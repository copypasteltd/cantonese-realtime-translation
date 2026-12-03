"""20 finite source + independent Python paging reference tests; NOT Kotlin/SDK execution.
No Gradle/compiler, app/device, HTTP, browser, audio, model, install or container.
"""
from copy import deepcopy
from pathlib import Path
import json
import re
import sys
import unittest
from urllib.parse import parse_qs, urlencode

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from history_page_reference import cursor, effective_baseline, validate_page, keyset_page, HistoryPageReference
from test_android_content import block, actual_integer

SRC = HERE.parents[1] / "apps/android/app/src/main/java/local/cantonese/caption"
MODEL = (SRC / "TranscriptContent.kt").read_text(encoding="utf-8")
API = (SRC / "NativeApi.kt").read_text(encoding="utf-8")
PANEL = (SRC / "TranscriptContentPanel.kt").read_text(encoding="utf-8")
UI = (SRC / "MainActivity.kt").read_text(encoding="utf-8")
PIN = "a1" * 32


def machine():
    return dict(id="segment", segment_id="segment", session_id="session", track_id="track", start_ms=0, end_ms=30,
                source_text="machine", translated_text="machine translation", revision=301, source_revision=301,
                is_final=True, model_profile_version="fixture", translation_state="ready")


def collections():
    revisions = [{**machine(), "id": 7 + i * 3, "revision": i + 1, "source_revision": i + 1} for i in range(263)]
    humans = [dict(id=11 + i * 5, session_id="session", segment_id="segment", edit_version=i + 1,
                   machine_revision=301, source_revision=301, source_text="human " + str(i + 1),
                   translated_text=None, reason=None) for i in range(247)]
    return revisions, humans


def request(machine_after="0", human_after="0", pin=PIN):
    value = dict(page_size=20, machine_after=machine_after, human_after=human_after)
    if pin is not None:
        value["history_version"] = pin
    return value


def page(machine_after="0", human_after="0"):
    revisions, humans = collections()
    mr, mn, mp = keyset_page(revisions, machine_after)
    hr, hn, hp = keyset_page(humans, human_after)
    return dict(session_id="session", segment_id="segment", machine=machine(), history=mr, human_edits=hr,
                edit_version=247, latest_human_edit=deepcopy(humans[-1]),
                history_page=dict(version=PIN, page_size=20, machine_after=machine_after, human_after=human_after,
                                  machine_next=mn, human_next=hn, machine_previous=mp, human_previous=hp))


class AndroidHistoryPageTests(unittest.TestCase):
    def ordered(self, text, *tokens):
        start = 0
        for token in tokens:
            at = text.find(token, start)
            self.assertGreaterEqual(at, 0, token)
            start = at + len(token)

    def ready(self):
        state = HistoryPageReference(); state.select("session", "segment"); state.load(page())
        return state

    def test_01_initial_get_fixed20_zero_zero_builder_only(self):
        load = block(API, "fun loadContent(")
        self.assertIn("val request = ContentHistoryRequest()", load)
        self.assertIn("historyRequest = request", load)
        init = block(MODEL, "class ContentHistoryRequest(")
        self.assertIn("pageSize = TranscriptContent.HISTORY_PAGE_SIZE", init)
        send = block(API, "private fun contentSend(")
        for field in ("page_size", "machine_after", "human_after", "history_version"):
            self.assertIn('addQueryParameter("' + field + '"', send)
        self.assertIn('require(suffix == "/segments/" + TranscriptContent.id(operation.segmentId) + "/history")', send)
        self.assertIn("require(body == null && literal == null && offset == 0", send)
        self.assertNotIn("performRequest(", send)
        query = parse_qs(urlencode(request(pin=None)))
        self.assertEqual(query, {"page_size": ["20"], "machine_after": ["0"], "human_after": ["0"]})

    def test_02_more_than200_keyset_rows_and_sparse_numeric_ids(self):
        first = validate_page(page(), "session", "segment", request(pin=None))
        second = validate_page(page("64", "106"), "session", "segment", request("64", "106"))
        self.assertEqual([r["id"] for r in first["history"]], list(range(7, 65, 3)))
        self.assertEqual(second["human_edits"][0]["edit_version"], 21)
        self.assertEqual(len(collections()[0]), 263); self.assertEqual(len(collections()[1]), 247)
        self.assertIn("ContentKind.PAGE", block(API, "fun pageContent("))

    def test_03_canonical_cursor_safe_integer_actual_types(self):
        for good in ("0", "1", "9007199254740991"):
            self.assertEqual(cursor(good), int(good))
        for bad in (0, True, 1.0, None, "00", "+1", "-1", " 1", "1 ", "1.0", "１", "9007199254740992"):
            with self.subTest(bad=bad), self.assertRaises(ValueError): cursor(bad)
        self.assertIn('Regex("0|[1-9][0-9]{0,15}").matches(value)', MODEL)
        self.assertIn("value is Int || value is Long", block(MODEL, "private fun integer("))
        for bad in (True, "20", 20.0):
            with self.assertRaises(ValueError): actual_integer(bad)

    def test_04_exact_metadata_bad_pin_size_unknown_missing(self):
        for mutate in (lambda p: p.update(version=PIN.upper()), lambda p: p.update(version="a" * 63),
                       lambda p: p.update(page_size=True), lambda p: p.update(page_size=20.0),
                       lambda p: p.update(page_size=0), lambda p: p.update(page_size=21),
                       lambda p: p.update(extra="unknown"), lambda p: p.pop("human_next")):
            value = page(); mutate(value["history_page"])
            with self.assertRaises(ValueError): validate_page(value, "session", "segment", request())
        self.assertIn("require(keys == setOf", block(MODEL, "private fun historyPage("))
        self.assertIn("size == request.pageSize", MODEL)

    def test_05_request_echo_wrong_pin_and_each_cursor(self):
        for req in (request(pin="b" * 64), request("64"), request(human_after="106"), {**request(), "page_size": 19}):
            with self.assertRaises(ValueError): validate_page(page(), "session", "segment", req)
        self.assertIn("request.historyVersion == null || request.historyVersion == version", MODEL)
        self.assertIn("machineAfter == request.machineAfter && humanAfter == request.humanAfter", MODEL)

    def test_06_human_middle_contiguous_not_forced1_scoped_latest(self):
        value = page("64", "106"); self.assertEqual(validate_page(value, "session", "segment")["human_edits"][0]["edit_version"], 21)
        for bad in (True, 1.0, "21", 248):
            broken = deepcopy(value); broken["human_edits"][0]["edit_version"] = bad
            with self.assertRaises(ValueError): validate_page(broken, "session", "segment")
        broken = deepcopy(value); broken["human_edits"][1]["edit_version"] += 1
        with self.assertRaises(ValueError): validate_page(broken, "session", "segment")
        self.assertIn('i == 0 && page != null && page.humanAfter != "0"', MODEL)
        self.assertIn("it.editVersion <= version && last != null && it.rowId <= last.rowId", MODEL)

    def test_07_latest_baseline_independent_fieldwise_machine_fallback(self):
        value = page(); value["human_edits"][-1]["translated_text"] = "early translation"
        baseline = effective_baseline(value)
        self.assertEqual(baseline, dict(edit_version=247, source_text="human 247", translated_text="machine translation"))
        self.assertIn("latestHumanEdit?.sourceText ?: machine.sourceText", MODEL)
        self.assertIn('latestHumanEdit?.translatedText ?: machine.translatedText ?: ""', MODEL)
        self.assertIn('required(value, "latest_human_edit")', MODEL)

    def test_08_next_previous_hint_consistency_and_last_page(self):
        value = page("724", "1206")
        self.assertEqual(len(value["history"]), 20); self.assertEqual(len(value["human_edits"]), 7)
        self.assertIsNone(value["history_page"]["human_next"])
        validate_page(value, "session", "segment", request("724", "1206"))
        for field, bad in (("machine_next", "999"), ("machine_previous", "724"), ("human_previous", None)):
            broken = deepcopy(value); broken["history_page"][field] = bad
            with self.assertRaises(ValueError): validate_page(broken, "session", "segment")
        self.assertIn("next.toLong() == ids.last()", MODEL)
        self.assertIn("previous.toLong() < cursor", MODEL)

    def test_09_duplicate_overlimit_order_scope_fail_before_replace(self):
        for field in ("history", "human_edits"):
            for mutate in (lambda rows: rows.append(deepcopy(rows[-1])), lambda rows: rows.reverse(),
                           lambda rows: rows[1].update(id=rows[0]["id"]), lambda rows: rows[0].update(session_id="foreign")):
                value = page(); mutate(value[field])
                with self.assertRaises(ValueError): validate_page(value, "session", "segment")
        self.assertIn("rowId > previousId", MODEL); self.assertIn("edit.rowId > previousId", MODEL)
        self.assertNotRegex(block(MODEL, "fun history("), r"take\(|subList\(|takeLast\(")

    def test_10_legacy_initial_only_never_pinned_downgrade(self):
        value = page(); value.pop("history_page"); value.pop("latest_human_edit")
        with self.assertRaises(ValueError): validate_page(value, "session", "segment", request("64"))
        history = block(MODEL, "fun history(")
        self.assertIn('request.historyVersion == null && request.machineAfter == "0" && request.humanAfter == "0"', history)
        self.assertIn("if (page == null) MAX_HISTORY else page.pageSize", history)
        self.assertIn("if (page == null) MAX_EDITS else page.pageSize", history)
        send = block(API, "private fun contentSend(")
        self.assertEqual(send.count("call.execute()"), 1); self.assertNotIn("loadContent(", send)

    def test_11_same_actual_baseline_reference_not_lookalike(self):
        begin = block(API, "@Synchronized fun beginContent(kind:")
        for token in ("kind == ContentKind.SAVE || kind == ContentKind.PAGE", "baseline.history === loaded", "baseline.tenantId == tenant", "loaded.sessionId == sid", "loaded.segmentId == seg"):
            self.assertIn(token, begin)
        navigate = block(API, "fun pageContent(")
        self.assertIn("operation.loaded === loaded", navigate)
        self.assertIn("TranscriptContent.sameHistoryPin(loaded, updated)", navigate)
        self.assertNotIn("contentBaseline = null", navigate)
        original = object(); lookalike = object(); self.assertIsNot(original, lookalike)

    def test_12_page_replaces_bounded_rows_exact_draft_preserved(self):
        state = self.ready(); state.draft.update(source_text=" draft\n é 😀 ", translated_text=" exact ", reason="why\n")
        before = deepcopy(state.draft); baseline = deepcopy(state.baseline)
        for n in range(1, 11):
            revisions, humans = collections(); ma = str(revisions[n * 20 - 1]["id"]); ha = str(humans[n * 20 - 1]["id"])
            held_human = state.page["history_page"]["human_after"]
            self.assertTrue(state.navigate(page(ma, held_human), request(ma, held_human), state.ticket()))
            self.assertTrue(state.navigate(page(ma, ha), request(ma, ha), state.ticket()))
            self.assertEqual(len(state.page["history"]), 20); self.assertEqual(len(state.page["human_edits"]), 20)
        self.assertEqual(state.draft, before); self.assertEqual(state.baseline, baseline)
        self.assertIn("showHistory(value, preserveDraft = true)", PANEL)
        self.assertIn("if (!preserveDraft)", block(PANEL, "private fun showHistory("))
        self.assertNotIn(".addAll(", PANEL); self.assertNotIn("humanEdits +", block(API, "fun pageContent("))

    def test_13_four_explicit_independent_cursor_controls_no_total(self):
        for label in ("Previous machine history page", "Next machine history page", "Previous human history page", "Next human history page"):
            self.assertIn(label, PANEL)
        navigate = block(PANEL, "private fun historyPage(")
        self.assertIn("if (machineRows) cursor else pin.machineAfter", navigate)
        self.assertIn("if (machineRows) pin.humanAfter else cursor", navigate)
        self.assertNotIn("cancelOwned()", navigate); self.assertNotIn("clearSegmentMemory()", navigate)
        self.assertIn("Page hints do not prove totals", navigate)
        api = block(API, "fun pageContent(")
        self.assertIn("machineMove != humanMove", api)

    def test_14_history409_preserve_block_until_explicit_reload(self):
        state = self.ready(); state.draft["source_text"] = "unsaved"
        before = deepcopy((state.page, state.baseline, state.draft)); self.assertTrue(state.rejected(409, state.ticket()))
        self.assertEqual((state.page, state.baseline, state.draft), before)
        with self.assertRaises(ValueError): state.navigate(page("64"), request("64"))
        state.load(page()); self.assertFalse(state.requires_reload)
        send = block(API, "private fun contentSend(")
        self.assertIn("response.code == 409 && historyRequest != null", send)
        self.assertIn("contentSaveBlocked = true; throw ContentHistoryChanged()", send)
        dispatch = block(PANEL, "private fun <T> dispatch(")
        self.assertIn("failure is NativeApi.ContentHistoryChanged", dispatch)
        self.assertIn("Save and page blocked until explicit Reload", dispatch)
        self.assertNotIn(".loadContent(", dispatch)

    def test_15_save201_invalidates_paged_pin_never_fakeappend(self):
        saved = block(MODEL, "internal fun saved(row:")
        paged = block(saved, "if (historyPage != null)")
        self.assertIn("machine, history, humanEdits, row.editVersion, historyPage, row", paged)
        self.assertNotIn("humanEdits + row", paged)
        self.assertIn("contentSaveBlocked = updated.historyPage != null", block(API, "fun saveContent("))
        self.assertIn("reloadRequired = value.historyPage != null", block(PANEL, "private fun save("))
        self.assertIn("response.code != (if (body == null) 200 else 201)", API)

    def test_16_old_page_reply_identity_selection_busy_not_overwritten(self):
        state = self.ready(); old = state.ticket(); state.select("other-session", "other-segment")
        self.assertFalse(state.navigate(page("64"), request("64"), old))
        self.assertIsNone(state.page); self.assertIsNone(state.draft)
        dispatch = block(PANEL, "private fun <T> dispatch(")
        self.ordered(dispatch, "fence != selectionFence", "NativeAccount.contentFailureCurrent(operation)", "nonce != uiNonce", "if (busyOwner === operation) busyOwner = null")
        self.assertIn("capturedIdentity.sameIdentity(NativeAccount.contentView())", dispatch)
        self.assertIn("NativeAccount.contentCurrent(operation)", dispatch)

    def test_17_current401_header_before_cancel_and_known403_marker(self):
        send = block(API, "private fun contentSend("); response = send[send.index("call.execute()") :]
        self.ordered(response, "requireContentIdentity(context)", "response.code == 401", "logout()", "contentClearedGeneration", "requireContentCurrent(context)", "TranscriptContent.readJSON")
        self.assertIn("bearer == identity.token", block(API, "private fun requireCurrent("))
        resource = block(API, "private fun contentResourceRejectedLocked(")
        self.assertIn("failure.contentClearedGeneration = identityGeneration", resource)
        publication = block(API, "fun contentFailure(")
        self.assertIn("contentTicket === ticket && contentSerial == ticket.serial", publication)
        self.assertIn("contentFailureView = contentView()", publication)
        self.assertIn("now.generation == (identity.generation ?: -2L) + 1", block(PANEL, "fun render("))

    def test_18_fresh_owner_expiry_twice_stream8mib_and_save64k(self):
        navigate = block(API, "fun pageContent(")
        self.assertEqual(navigate.count("contentAuthorizationSnapshot(context, false)"), 2)
        self.ordered(navigate, "TranscriptContent.history(", "TranscriptContent.sameHistoryPin(", "contentAuthorizationSnapshot(context, false)", "contentBaseline = ContentBaseline(")
        self.assertIn("size <= MAX_BYTES - count", block(MODEL, "fun readJSON("))
        self.assertIn("MAX_BYTES = 8 * 1024 * 1024", MODEL)
        save = block(API, "fun saveContent(")
        self.ordered(save, "TranscriptContent.encodedPatch(", "contentAuthorizationSnapshot(context, true)")
        self.assertNotIn("encodedPatch(", navigate)
        self.assertGreater(len(json.dumps({"source_text": "😀" * 20000}, ensure_ascii=False).encode("utf-8")), 65536)

    def test_19_content_serial_source_epoch_lifecycle_and_poll_draft_safety(self):
        account = API[API.index("@Synchronized fun contentCurrent(ticket:"):API.index("@Synchronized fun contentCanSave(ticket:")]
        self.assertIn("contentSerial == ticket.serial", account); self.assertNotIn("requestSerial", account)
        self.assertIn("sourceIdleForExport()", account)
        for marker in ("override fun onStart(", "override fun onStop(", "override fun onDestroy("):
            self.assertIn("NativeAccount.cancelContent()", block(UI, marker))
        render = block(PANEL, "fun render(")
        self.assertNotIn("showHistory(", render); self.assertNotIn("pageContent(", render)
        self.assertIn("!NativeAccount.active && !NativeState.active && NativeState.sourceIdle", PANEL)
        self.assertIn("loaded = null", block(PANEL, "private fun clearSegmentMemory("))

    def test_20_core_trace_history_changed_vs_edit_and_supplementary_text(self):
        state = self.ready(); state.draft["source_text"] = "粵 é 😀\n"
        original = deepcopy(state.draft); state.navigate(page("64"), request("64"), state.ticket())
        self.assertEqual(state.draft, original); state.rejected(409, state.ticket()); self.assertTrue(state.requires_reload)
        old = state.ticket(); state.select("session2", "segment2"); self.assertFalse(state.rejected(401, old))
        self.assertEqual(state.session, "session2")
        self.assertIn("ContentKind.PAGE", API); self.assertIn("kind == ContentKind.SAVE", block(PANEL, "private fun <T> dispatch("))
        self.assertIn('Regex("[A-Za-z0-9_-]{1,128}")', MODEL)
        self.assertIn("codePointAt", MODEL); self.assertIn("Character.charCount(point)", MODEL)
        self.assertNotRegex(block(MODEL, "fun humanText("), r"\.trim\(|normalize\(")
        for coercion in ("getInt(", "getLong(", "getBoolean(", "optBoolean("):
            self.assertNotIn(coercion, MODEL)


if __name__ == "__main__":
    unittest.main()
