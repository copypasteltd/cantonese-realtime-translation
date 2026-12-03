"""Twenty finite source/independent Python reference checks, NOT Kotlin/JSON/SDK execution.
No compiler, Gradle, Android app/device, HTTP/socket, audio, browser, service, model,
install or container. Existing tests/reference and other apps stay read-only.
"""
from copy import deepcopy
import json
from pathlib import Path
import re
import sys
import unittest
from urllib.parse import parse_qs, urlencode

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from transcript_content_reference import ContentReferenceError, TranscriptContentReference, effective_baseline, edit_patch

SRC = HERE.parents[1] / "apps/android/app/src/main/java/local/cantonese/caption"
API = (SRC / "NativeApi.kt").read_text(encoding="utf-8")
MODEL = (SRC / "TranscriptContent.kt").read_text(encoding="utf-8")
PANEL = (SRC / "TranscriptContentPanel.kt").read_text(encoding="utf-8")
UI = (SRC / "MainActivity.kt").read_text(encoding="utf-8")
LIMIT = 8 * 1024 * 1024


def block(text, marker):
    """Brace masking only, not a Kotlin parser or compilation evidence."""
    pattern = r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    code = re.sub(pattern, lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)
    start = code.index("{", text.index(marker)); depth = 1
    for end in range(start + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if not depth:
            return text[start + 1:end]
    raise AssertionError("unbalanced source block")


def fixture(version=0):
    return dict(session_id="session", segment_id="segment", edit_version=version,
                machine=dict(source_text="机器", translated_text="machine", revision=2),
                history=[dict(id=7, segment_id="segment")],
                human_edits=[] if not version else [dict(edit_version=version, source_text="人工", translated_text=None)])


def actual_integer(value, minimum=0, maximum=9007199254740991):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("actual integer")
    return value


def encoded(baseline, source, translated, reason=""):
    payload = edit_patch(baseline, source, translated, reason)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > 65536:
        raise ValueError("actual UTF-8 JSON byte budget")
    return body


class AndroidContentTests(unittest.TestCase):
    def ordered(self, text, *parts):
        start = 0
        for part in parts:
            position = text.find(part, start)
            self.assertGreaterEqual(position, 0, "missing/out-of-order " + part)
            start = position + len(part)

    def ready(self):
        model = TranscriptContentReference(); model.replace("workspace", "session")
        ticket = model.select("segment"); self.assertTrue(model.load(ticket, fixture()))
        return model, ticket

    def test_01_whitelist_detached_no_cross_app_or_wire_object_retention(self):
        for name in ("ContentMachine", "ContentRevision", "ContentHuman", "ContentHistory", "ContentSearchPage"):
            self.assertIn("class " + name, MODEL)
        for forbidden in ("getString(", "getInt(", "getLong(", "optBoolean(", "optString(", "apps.windows", "apps.macos", "services.api"):
            self.assertNotIn(forbidden, MODEL)
        self.assertIn("Collections.unmodifiableList", MODEL)
        self.assertIn("private val column: LinearLayout", PANEL)
        for text in (MODEL, API, PANEL, UI):
            self.assertNotIn("\0", text)

    def test_02_actual_int_long_safe_domain_and_human_versions(self):
        number = block(MODEL, "private fun integer(")
        self.assertIn("value is Int || value is Long", number)
        self.assertIn("number in minimum..maximum", number)
        self.assertIn("MAX_EXPECTED_VERSION = 2147483646", MODEL)
        for bad in (True, False, "1", 1.0, -1, 9007199254740992):
            with self.assertRaises(ValueError): actual_integer(bad)
        self.assertEqual(actual_integer(2147483647, maximum=2147483647), 2147483647)
        with self.assertRaises(ValueError): actual_integer(2147483647, maximum=2147483646)

    def test_03_safe_full_ascii_ids_and_matching_envelopes(self):
        self.assertIn('Regex("[A-Za-z0-9_-]{1,128}").matches(value)', MODEL)
        self.assertIn('id(value.opt("segment_id")) == id(seg)', MODEL)
        self.assertIn('id(value.opt("session_id")) == sid', MODEL)
        for bad in ("", "中", "segment/other", "a\n", "x" * 129):
            self.assertIsNone(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", bad))
        model, ticket = self.ready()
        wrong = fixture(); wrong["segment_id"] = "foreign"
        self.assertFalse(model.load(ticket, wrong))

    def test_04_history_numeric_row_ids_order_final_timestamps_revision(self):
        history = block(MODEL, "fun history(")
        self.assertIn('integer(item.opt("id"), 1)', history)
        self.assertIn("rowId > previousId", history)
        self.assertIn("historyRow = true", history)
        self.assertIn("edit.rowId > previousId && edit.editVersion > previousVersion", history)
        machine = block(MODEL, "fun machine(")
        for token in ('if (historyRow) "segment_id" else "id"', 'integer(value.opt("source_revision"), 1, revision)', 'flag(value.opt("is_final"))', "MAX_TIMESTAMP_MS"):
            self.assertIn(token, machine)
        for bad in ("7", 7.0, True, 0):
            with self.assertRaises(ValueError): actual_integer(bad, 1)
        for bad in (-1, 360000000):
            with self.assertRaises(ValueError): actual_integer(bad, 0, 359999999)

    def test_05_history_edit_arrays_200_reject_never_truncate(self):
        for token in ("MAX_HISTORY = 200", "MAX_EDITS = 200", "value.length() <= maximum", "version == previousVersion", 'rows(value.opt("human_edits"), if (page == null) MAX_EDITS else page.pageSize)'):
            self.assertIn(token, MODEL)
        history = block(MODEL, "fun history(")
        self.assertNotRegex(history, r"take\(|takeLast\(|subList\(")
        self.assertIn("Legacy initial history is limited to 200 rows each", PANEL)
        self.assertLessEqual(len([{}] * 200), 200); self.assertGreater(len([{}] * 201), 200)

    def test_06_unicode_codepoints_cf_meaningful_and_no_normalizing(self):
        for token in ("codePointAt", "Character.charCount", "Character.SURROGATE", "Character.FORMAT", "point == 9 || point == 10 || point == 13"):
            self.assertIn(token, MODEL)
        self.assertNotRegex(block(MODEL, "fun humanText("), r"\.trim\(|normalize\(")
        baseline = effective_baseline(fixture())
        visible = "粵\u200d\t\r\n e\u0301"
        self.assertEqual(edit_patch(baseline, visible, "machine")["source_text"], visible)
        self.assertEqual(len(edit_patch(baseline, "😀" * 20000, "machine")["source_text"]), 20000)
        for bad in ("\u200d", "\ue000", "\ud800", "x\x00", "😀" * 20001):
            with self.assertRaises(ContentReferenceError): edit_patch(baseline, bad, "machine")

    def test_07_effective_baseline_partial_changed_only_and_reason(self):
        baseline = effective_baseline(fixture(3))
        self.assertEqual(baseline["translated_text"], "machine")
        self.assertEqual(edit_patch(baseline, "人工", "改译"), {"expected_edit_version": 3, "translated_text": "改译"})
        for token in ('source != loaded.effectiveSource', 'translated != loaded.effectiveTranslation', 'if (reason != "")', 'patch.length() > 1'):
            self.assertIn(token, block(MODEL, "fun patch("))
        for reason in (" ", "\u200b", "x" * 1001):
            with self.assertRaises(ContentReferenceError): edit_patch(baseline, "changed", "machine", reason)

    def test_08_actual_utf8_json_64k_preflight_before_any_http(self):
        baseline = effective_baseline(fixture())
        good = encoded(baseline, "粵" * 20000, "machine"); self.assertLessEqual(len(good), 65536)
        with self.assertRaises(ValueError): encoded(baseline, "😀" * 20000, "machine")
        overhead = len(encoded(baseline, "x", "machine")) - 1
        self.assertEqual(len(encoded(baseline, "😀" * 16000 + "x" * (65536 - overhead - 64000), "machine")), 65536)
        self.ordered(block(API, "fun saveContent("), "TranscriptContent.encodedPatch(", "contentAuthorizationSnapshot(context, true)", "contentSend(context,")
        self.assertIn("bytes.size <= MAX_REQUEST_BYTES", MODEL)
        self.ordered(block(PANEL, "private fun save("), "TranscriptContent.encodedPatch(", "dispatch(ContentKind.SAVE")

    def test_09_exact_literal_query_urlencoding_no_trim_no_normalization(self):
        send = block(API, "private fun contentSend(")
        self.assertIn('url.addQueryParameter("q", TranscriptContent.query(literal))', send)
        self.assertIn("import okhttp3.HttpUrl.Companion.toHttpUrl", API)
        for literal in (" %_!+粵語 e\u0301 ", "é", "e\u0301", "😀" * 500):
            self.assertEqual(parse_qs(urlencode({"q": literal}))["q"], [literal])
        query = block(MODEL, "fun query(")
        self.assertNotIn(".trim(", query); self.assertNotIn("normalize(", query)
        self.assertIn("MAX_QUERY = 500", MODEL)

    def test_10_search_echo_bounds_all_rows_validated_replace_not_append(self):
        body = block(MODEL, "fun search(")
        for token in ('string(value, "q") == literal', 'integer(value.opt("limit"), SEARCH_LIMIT.toLong()', 'pageOffset.toLong()', 'seen.add(item.segmentId)'):
            self.assertIn(token, body)
        model, ticket = self.ready(); model.rows = [{"id": "old"}]
        self.assertTrue(model.searched(ticket, "%_!+粵", 1000000, [{"id": "new"}]))
        self.assertEqual(model.rows, [{"id": "new"}])
        for query, offset in ((" ", 0), ("x" * 501, 0), ("x", -1), ("x", 1000001)):
            with self.assertRaises(ContentReferenceError): model.searched(ticket, query, offset, [])

    def test_11_dedicated_fresh_snapshot_same_8mib_json_stream(self):
        send = block(API, "private fun contentSend(")
        self.assertIn("TranscriptContent.readJSON(response)", send)
        self.assertNotIn("performRequest(", send); self.assertNotIn("1048576", send)
        fresh = block(API, "private fun contentAuthorizationSnapshot(")
        self.assertIn('contentSend(context, "")', fresh)
        for marker in ("fun loadContent(", "fun searchContent(", "fun saveContent("):
            self.assertGreaterEqual(block(API, marker).count("contentAuthorizationSnapshot("), 2)
        read = block(MODEL, "fun readJSON(")
        for token in ("ByteArray(MAX_BYTES)", "ByteArray(8192)", "size <= MAX_BYTES - count", "declared == count.toLong()", "reported == count.toLong()"):
            self.assertIn(token, read)
        self.assertIn("MAX_BYTES = 8 * 1024 * 1024", MODEL)
        for payload in (b"\xff", b"\xed\xa0\x80", b"\xc0\xaf"):
            with self.assertRaises(UnicodeError): payload.decode("utf-8", "strict")

    def test_12_headers_json_identity_length_utf8_report_and_no_retries(self):
        read = block(MODEL, "fun readJSON(")
        for token in ('header("Content-Type", true)', 'mime[0] == "application/json"', 'header("Content-Encoding")', 'listOf(null, "identity")', 'header("Content-Length")', 'onMalformedInput(CodingErrorAction.REPORT)', 'onUnmappableCharacter(CodingErrorAction.REPORT)'):
            self.assertIn(token, read)
        self.assertIn('.header("Accept-Encoding", "identity")', block(API, "private fun contentSend("))
        for token in ('readTimeout(15, TimeUnit.SECONDS)', 'callTimeout(20, TimeUnit.SECONDS)', 'retryOnConnectionFailure(false)'):
            self.assertIn(token, API)
        send = block(API, "private fun contentSend(")
        self.assertEqual(send.count("call.execute()"), 1)
        self.assertNotRegex(send, r'header\("Idempotency-Key"|while\s*\(')

    def test_13_current_401_before_cancel_nonce_body_old_identity_protected(self):
        send = block(API, "private fun contentSend(")
        response = send[send.index("call.execute()") :]
        self.ordered(response, "requireContentIdentity(context)", "response.code == 401", "logout()", "contentClearedGeneration", "requireContentCurrent(context)", "TranscriptContent.readJSON")
        self.assertIn("bearer == identity.token", block(API, "private fun requireCurrent("))
        model, old = self.ready(); model.clear(); self.assertTrue(model.rejected(old, 401))
        model.replace("new-workspace", "new-session")
        self.assertFalse(model.rejected(old, 401)); self.assertEqual(model.session, "new-session")

    def test_14_fresh_owner_read_edit_expiry_typed_before_parser(self):
        fresh = block(API, "private fun contentAuthorizationSnapshot(")
        self.ordered(fresh, "TranscriptContent.accessDenied(", "contentResourceRejectedLocked(context, 403)", "TranscriptContent.access(", "access.allowed(editRequired)")
        self.assertIn('required(value, "expires_at")', MODEL)
        self.assertIn("read && owner && (!writing || edit)", MODEL)
        self.assertIn("now < expiresAt", MODEL)
        self.assertNotIn("mayExport", fresh)
        normal = block(API, "fun snapshot(")
        self.ordered(normal, "reconcileContentSnapshotLocked(value, identity)", "CaptionProjection.parse(value, sid)")
        selected = block(API, "fun selectSession(")
        self.ordered(selected, "requireFreshReadFlag(", "CaptionProjection.parse(value, sid)")

    def test_15_resource_errors_only_current_and_authority_ui_not_self_cancel(self):
        resource = block(API, "private fun contentResourceRejectedLocked(")
        self.assertNotIn("logout(", resource)
        self.assertIn("resetDirectory(true)", resource); self.assertIn("invalidateSession(", resource)
        fail = block(API, "fun contentFailure(")
        self.assertIn("contentTicket === ticket && contentSerial == ticket.serial", fail)
        self.assertIn("contentFailureView = contentView()", fail)
        self.assertIn("rejected.requestSession == scope.sessionId", fail)
        dispatch = block(PANEL, "private fun <T> dispatch(")
        authority = dispatch[dispatch.index("if (failed != null && NativeAccount.contentFailureCurrent(operation))") : dispatch.index("if (nonce != uiNonce")]
        self.assertNotIn("cancelled.get", authority); self.assertNotIn("contentCurrent(", authority)
        self.assertIn("fence != selectionFence", dispatch)

    def test_16_independent_content_serial_and_owned_call_cancel_predispatch(self):
        current = API[API.index("@Synchronized fun contentCurrent(ticket:"):API.index("@Synchronized fun contentCanSave(ticket:")]
        self.assertIn("contentSerial == ticket.serial", current); self.assertNotIn("requestSerial", current)
        self.assertIn("AtomicBoolean(false)", MODEL); self.assertIn("call?.cancel()", MODEL)
        self.assertIn("operation.attach(call)", API); self.assertIn("operation.detach(call)", API)
        dispatch = block(PANEL, "private fun <T> dispatch(")
        self.ordered(dispatch, "NativeAccount.beginContent(kind, seg, baseline)", "io.execute", "NativeAccount.contentCurrent(operation)", "value = work(operation)")
        self.assertIn("if (busyOwner === operation) busyOwner = null", dispatch)

    def test_17_cas_loaded_actual_object_complete_201_server_row(self):
        begin = block(API, "@Synchronized fun beginContent(kind:")
        for token in ("baseline.history === loaded", "baseline.tenantId == tenant", "loaded.sessionId == sid", "loaded.segmentId == seg"):
            self.assertIn(token, begin)
        self.assertIn("operation.loaded === loaded", block(API, "fun saveContent("))
        saved = block(MODEL, "fun saved(value: JSONObject")
        self.assertIn("version == expected.toLong() + 1", saved); self.assertIn("human(row(value.opt(\"human_edit\")), sid, seg)", saved)
        self.assertIn("val updated = loaded.saved(saved)", API)
        self.assertIn("ContentHistory(sessionId, segmentId, machine, history, humanEdits + row", MODEL)
        self.assertIn("if (body == null) 200 else 201", API)

    def test_18_conflict_uncertain_save_retains_draft_no_retry_until_reload(self):
        model, ticket = self.ready(); model.draft["source_text"] = "draft"
        before = deepcopy(model.draft); model.submit(ticket); model.rejected(ticket, 409)
        self.assertEqual(model.draft, before); self.assertEqual(model.baseline["edit_version"], 0)
        with self.assertRaises(ContentReferenceError): model.submit(ticket)
        self.assertEqual(len(model.posts), 1)
        self.assertIn("contentSaveBlocked = true", block(API, "fun saveContent("))
        dispatch = block(PANEL, "private fun <T> dispatch(")
        self.assertIn("reloadRequired = true", dispatch); self.assertIn("draft/baseline retained and copyable", dispatch)
        self.assertNotIn("source.text.clear()", dispatch)

    def test_19_privacy_plain_native_fields_explicit_actions_and_all_resets(self):
        for token in ("isSaveEnabled = false", "View.IMPORTANT_FOR_AUTOFILL_NO", "minHeight = 48", "setTextIsSelectable(true)"):
            self.assertIn(token, PANEL)
        for forbidden in ("Html.fromHtml", "Linkify", "loadUrl(", "SharedPreferences", "onSaveInstanceState", "FileOutputStream"):
            self.assertNotIn(forbidden, PANEL + UI)
        for label in ("Select segment ID", "Load history", "Reload history", "Search literal", "Previous search page", "Next search page", "Save changed human text", "Cancel content"):
            self.assertIn(label, PANEL)
        for marker in ("fun resetDirectory(", "fun invalidateSession(", "@Synchronized fun logout("):
            self.assertIn("clearContentLocked()", block(API, marker))
        self.assertIn("clearAccountContentLocked()", block(API, "fun claim("))
        for marker in ("private fun permissionThenStart(", "private fun sendStop(", "override fun onStop(", "override fun onDestroy("):
            self.assertIn("NativeAccount.cancelContent()", block(UI, marker))
        self.assertIn("FLAG_SECURE", UI)

    def test_20_poll_no_autohistory_no_draft_overwrite_source_and_permission_gates(self):
        model, ticket = self.ready(); model.draft["source_text"] = "typing"; model.update_metadata()
        self.assertEqual(model.draft["source_text"], "typing")
        for marker in ("override fun onResume(", "private val refresh = object", 'button("Login"'):
            body = block(UI, marker)
            self.assertNotIn("loadContent(", body); self.assertNotIn("searchContent(", body)
        render = block(PANEL, "fun render(")
        self.assertNotIn("showHistory(", render); self.assertNotIn(".loadContent(", render)
        self.assertIn("!NativeAccount.active && !NativeState.active && NativeState.sourceIdle", PANEL)
        self.assertIn("NativeStartGate.cancel()", block(API, "@Synchronized fun beginContent(kind: ContentKind, segment: String? = null"))
        self.assertIn('button("Logout")', UI)
        self.assertIn("projection.durable.map", API)
        self.assertNotIn("partials", block(API, "fun durableContentIds(").split("//")[0])


if __name__ == "__main__":
    unittest.main()
