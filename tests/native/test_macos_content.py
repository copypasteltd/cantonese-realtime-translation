"""Offline source assertions + finite independent Python examples, not Swift execution.
Does not invoke Swift/JSONDecoder/Xcode/compiler/SDK/app/audio/browser/services/models,
installations or containers. Decoder token spelling/native UI/runtime remain unverified.
"""
from copy import deepcopy
from pathlib import Path
import re
import sys
import unittest
from urllib.parse import urlencode, parse_qs

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from transcript_content_reference import (ContentReferenceError, TranscriptContentReference,
                                          effective_baseline, edit_patch)
ROOT = HERE.parents[1]
SRC = ROOT / "apps/macos/Sources"
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
MODEL = (SRC / "WorkspaceModel.swift").read_text(encoding="utf-8")
CONTENT = (SRC / "TranscriptContent.swift").read_text(encoding="utf-8")
UI = (SRC / "TranscriptContentModel.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


def history(version=0):
    return dict(session_id="ses_a", segment_id="seg_a", edit_version=version,
                machine=dict(source_text="機器原稿", translated_text="机器译文"),
                history=[dict(id=7, segment_id="seg_a")],
                human_edits=[] if version == 0 else [dict(edit_version=version,
                                                          source_text="人工原稿", translated_text=None)])


class MacContentTests(unittest.TestCase):
    def ordered(self, text, *needles):
        cursor = 0
        for needle in needles:
            at = text.find(needle, cursor)
            self.assertNotEqual(at, -1, needle)
            cursor = at + len(needle)

    def ready(self):
        model = TranscriptContentReference()
        model.replace("tenant_a", "ses_a")
        ticket = model.select("seg_a")
        self.assertTrue(model.load(ticket, history()))
        return model, ticket

    def test_01_models_are_typed_bounded_and_ignore_unknown_fields(self):
        for name in ("TranscriptMachine", "TranscriptHistoryRow", "TranscriptHumanEdit", "TranscriptHistory", "TranscriptSearchRow", "TranscriptSearch", "TranscriptEditReply"):
            self.assertIn("struct " + name + ": Decodable", CONTENT)
        for forbidden in ("JSONSerialization", "[String: Any]", "rawBody", "access_token", "authorID", "createdAt"):
            if forbidden != "[String: Any]":
                self.assertNotIn(forbidden, CONTENT)
        arrays = section(CONTENT, "static func array", "static func nullableText")
        for item in ("maximumRows = 200", "searchLimit = 50", "maximumBytes = 8 * 1024 * 1024"):
            self.assertIn(item, CONTENT)
        self.ordered(arrays, "count > maximum", "while !values.isAtEnd", "result.count < maximum", "values.decode(T.self)")
        self.assertNotIn("prefix(", arrays)

    def test_02_history_row_id_is_numeric_not_segment_id(self):
        row = section(CONTENT, "struct TranscriptHistoryRow", "struct TranscriptHumanEdit")
        self.assertIn("databaseID = try c.decode(Int.self, forKey: .id)", row)
        self.assertIn("historyRow: true", row)
        machine = section(CONTENT, "struct TranscriptMachine", "struct TranscriptHistoryRow")
        self.assertIn("if !historyRow, try c.decode(String.self, forKey: .id) != segmentID", machine)
        self.assertIn("segmentID = try c.decode(String.self, forKey: .segmentID)", machine)
        self.assertEqual(history()["history"][0]["id"], 7)
        self.assertEqual(history()["history"][0]["segment_id"], "seg_a")

    def test_03_actual_int_bool_decodes_and_version_boundaries(self):
        for item in ("maximumVersion = 9_007_199_254_740_991", "maximumEditVersion = 2_147_483_647", "maximumExpectedEditVersion = 2_147_483_646", "maximumTimestamp = 359_999_999", "c.decode(Bool.self, forKey: .isFinal) == true", "c.decode(Int.self, forKey: .revision)", "c.decode(Int.self, forKey: .editVersion)"):
            self.assertIn(item, CONTENT)
        self.assertIn("editVersion <= TranscriptContentValidation.maximumExpectedEditVersion", CONTENT)
        baseline = effective_baseline(history())
        self.assertEqual(edit_patch({**baseline, "edit_version": 2147483646}, "改", baseline["translated_text"])["expected_edit_version"], 2147483646)
        for value in (True, 1.0, "1", -1, 2147483647):
            with self.assertRaises(ContentReferenceError):
                edit_patch({**baseline, "edit_version": value}, "改", baseline["translated_text"])

    def test_04_identifiers_ascii_exact_and_trailing_newline_forbidden(self):
        ids = section(CONTENT, "static func identifier", "static func integer")
        for item in ("(1...128).contains(value.utf8.count)", "unicodeScalars.allSatisfy", "scalar.value == 95", "scalar.value == 45"):
            self.assertIn(item, ids)
        self.assertNotIn("regularExpression", ids)
        for invalid in ("x\n", "x\r", "x/../z", "é", "a" * 129, ""):
            self.assertIsNone(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", invalid))

    def test_05_text_scalars_controls_cf_and_exact_preservation(self):
        validation = section(CONTENT, "static func text", "static func sameText")
        for item in ("unicodeScalars.count <= maximum", "data(using: .utf8)", "[9, 10, 13]", ".format", ".privateUse", ".spaceSeparator"):
            self.assertIn(item, validation)
        baseline = effective_baseline(history())
        text = " 粵語𠮷\te\u0301\r\n%_!\u200b "
        self.assertEqual(edit_patch(baseline, text, baseline["translated_text"])["source_text"], text)
        self.assertIn("left.utf8.elementsEqual(right.utf8)", CONTENT)
        for invalid in ("\u200b", "\u200d", "\ue000", " \t\n", "a\x00", "a" * 20001, "\ud800"):
            with self.assertRaises(ContentReferenceError):
                edit_patch(baseline, invalid, baseline["translated_text"])

    def test_06_nullable_human_partial_baseline_falls_back_machine(self):
        baseline = effective_baseline(history(2))
        self.assertEqual(baseline, dict(edit_version=2, source_text="人工原稿", translated_text="机器译文"))
        self.assertEqual(edit_patch(baseline, "人工原稿", "改译"), dict(expected_edit_version=2, translated_text="改译"))
        for item in ("guard c.contains(key)", "c.decodeNil(forKey: key)", "historyPage == nil ? humanEdits.last : latestHumanEdit", "effectiveHumanEdit?.sourceText ?? machine.sourceText", "effectiveHumanEdit?.translatedText ?? machine.translatedText"):
            self.assertIn(item, CONTENT)
        nil_translation = history()
        nil_translation["machine"]["translated_text"] = None
        self.assertEqual(effective_baseline(nil_translation)["translated_text"], "")

    def test_07_cas_contains_only_changed_fields_and_nonblank_reason(self):
        patch = section(CONTENT, "func editBody", "struct TranscriptSearchRow")
        self.ordered(patch, '"expected_edit_version": editVersion', "sameText(draftSource, effectiveSource)", 'body["source_text"]', "sameText(draftTranslated", 'body["translated_text"]', "guard body.count > 1", "if !reason.isEmpty", 'body["reason"]')
        baseline = effective_baseline(history())
        self.assertEqual(edit_patch(baseline, "改稿", baseline["translated_text"]), dict(expected_edit_version=0, source_text="改稿"))
        for reason in (" ", "\u200b", "x" * 1001):
            with self.assertRaises(ContentReferenceError):
                edit_patch(baseline, "改稿", baseline["translated_text"], reason)
        with self.assertRaises(ContentReferenceError):
            edit_patch(baseline, baseline["source_text"], baseline["translated_text"], "reason only")

    def test_08_search_query_literal_exact_echo_and_page_cap(self):
        query = "%_!+&粵語𠮷\ne\u0301"
        self.assertEqual(parse_qs(urlencode(dict(q=query, limit=50, offset=50)))["q"], [query])
        for item in ("(1...500).contains(value.unicodeScalars.count)", "sameText(self.query, query)", "maximum: TranscriptContentValidation.searchLimit", "limit == TranscriptContentValidation.searchLimit", "seen.insert($0.id).inserted"):
            self.assertIn(item, CONTENT)
        self.assertIn('replacingOccurrences(of: "+", with: "%2B")', API)
        self.assertNotIn("lowercased()", section(CONTENT, "static func query", "static func array"))

    def test_09_dedicated_urls_whitelist_same_origin_no_creation_header(self):
        make = section(API, "private func makeContentRequest", "private func contentRequest")
        for item in ('URLComponents(url: origin.url', 'URLQueryItem(name: "q"', 'URLQueryItem(name: "limit", value: "50")', 'URLQueryItem(name: "offset"', "url.scheme == origin.url.scheme", "url.host == origin.url.host", "url.port == origin.url.port", "url.user == nil", "url.password == nil", "url.fragment == nil"):
            self.assertIn(item, make)
        self.assertNotIn('"Idempotency-Key"', make)
        generic = section(API, "private func makeRequest", "// One HTTP attempt only")
        self.assertIn('!path.contains("?")', generic)
        self.assertNotIn("contentRequest", generic)

    def test_10_transport_is_bounded_actual_bytes_and_typed_parse_before_return(self):
        operation = section(API, "private func contentRequest", "private func contentSnapshot")
        self.assertEqual(operation.count("transport.bytes(for: request)"), 1)
        self.assertNotIn("data(for:", operation)
        self.ordered(operation, "for try await byte in contentBytes", "checkContentRequest", "data.count < TranscriptContentValidation.maximumBytes", "data.append(byte)", "String(data: data, encoding: .utf8)", "JSONDecoder().decode(T.self")
        self.assertIn("timeoutInterval: 15", API)
        for item in ("URLSessionConfiguration.ephemeral", "c.timeoutIntervalForRequest = 15", "c.timeoutIntervalForResource = 20", "completionHandler(nil)"):
            self.assertIn(item, API)

    def test_11_content_header_policy_and_no_remote_error_body(self):
        headers = section(CONTENT, "static func headers", "struct TranscriptMachine")
        for item in ('"Content-Type"', '"application/json"', '"Content-Encoding"', '"identity"', '"Content-Length"', "response.expectedContentLength", "fields.count <= 1"):
            self.assertIn(item, headers)
        operation = section(API, "private func contentRequest", "private func contentSnapshot")
        for item in ("JSONSerialization.jsonObject", '"error"', "localizedDescription"):
            self.assertNotIn(item, operation)
        self.assertIn('NativeFailure.rejected(409, "edit_version_conflict")', operation)

    def test_12_fresh_snapshot_is_also_bounded_and_owner_authorized(self):
        fresh = section(API, "private func contentSnapshot", "func history(segment:")
        self.assertIn("let value: NativeSnapshot = try await contentRequest", fresh)
        self.assertNotIn("snapshot()", fresh)
        for first, last in (("func history(segment:", "func search(query:"), ("func search(query:", "func saveEdit(segment:"), ("func saveEdit(segment:", "func completeSession()")):
            operation = section(API, first, last)
            self.ordered(operation, "await contentSnapshot", "requireContent(fresh", "await contentRequest", "validateScope")
        permission = section(API, "private func requireContent", "private func makeContentRequest")
        for item in ("value.expiryKnown", "!value.expired", "permissions?.read == true", "permissions?.owner == true", "permissions?.edit == true", "validateScope"):
            self.assertIn(item, permission)
        for item in ("permissions?.capture", "permissions?.control", "capabilities", "value.completed"):
            self.assertNotIn(item, permission)

    def test_13_current_401_authority_precedes_cancel_nonce_old_identity_first(self):
        operation = section(API, "let (contentBytes, contentResponse)", "let successStatus")
        self.ordered(operation, "checkContentIdentity(scope)", "response.statusCode == 401", "resetCredentials()", "throw NativeFailure.loginRequired", "checkContentRequest(scope, nonce: nonce)")
        identity = section(API, "private func checkContentIdentity", "private func checkContentRequest")
        for item in ("scope.generation == generation", "scope.bearer == bearer", "scope.sessionID == sessionID", "scope.tenantID == selectedWorkspaceID"):
            self.assertIn(item, identity)
        self.assertNotIn("Task.checkCancellation", identity)
        failure = section(UI, "private func failure", "func load(")
        self.ordered(failure, "guard ownsIdentity(ctx)", "case .loginRequired, .rejected(401", "ctx.authorityFailure(error)", "guard ownsResult")

    def test_14_conflict_retains_draft_baseline_blocks_resubmit_no_auto_get(self):
        model, ticket = self.ready()
        model.draft["source_text"] = "copyable draft"
        model.submit(ticket)
        before = deepcopy((model.draft, model.baseline))
        self.assertTrue(model.rejected(ticket, 409))
        self.assertEqual((model.draft, model.baseline), before)
        with self.assertRaises(ContentReferenceError): model.submit(ticket)
        self.assertEqual(len(model.posts), 1)
        conflict = section(UI, "case .rejected(409", "default: break")
        self.assertIn("conflict = true; requiresReload = true", conflict)
        for item in ("resetDetail", "history =", "baseline =", "draftSource =", "await", "load(", "save("):
            self.assertNotIn(item, conflict)

    def test_15_new_segment_clears_immediately_old_reply_error_cannot_unlock_new(self):
        change = section(UI, "func selectSegment", "private func begin")
        self.ordered(change, "cancelRequest()", "resetDetail()", "segmentSelection = segment")
        model, old = self.ready()
        new = model.select("seg_b")
        self.assertIsNone(model.history); self.assertIsNone(model.draft)
        self.assertFalse(model.load(old, history())); self.assertFalse(model.rejected(old, 409))
        model.release(old); self.assertEqual(model.busy_owner, new)
        release = section(UI, "private func release", "private func failure")
        self.ordered(release, "guard ownsIdentity(ctx), serial == expected, busyOwner == ticket", "busy = false")
        self.assertIn("context?.owner === ctx.owner", UI)

    def test_16_same_identity_401_clears_but_old_account_cannot_clear_replacement(self):
        model, old = self.ready()
        model.select("seg_b")
        self.assertTrue(model.rejected(old, 401)); self.assertIsNone(model.session)
        model.replace("tenant_b", "ses_b"); current = model.ticket()
        self.assertFalse(model.rejected(old, 401)); self.assertEqual(model.ticket(), current)
        for item in ("self.owns(owner, identity: identity, sessionID: sid)", "self.selectedWorkspaceID == tenant", "self.handleFailure(error, owner: owner"):
            self.assertIn(item, MODEL)
        request = section(API, "private func contentRequest", "private func contentSnapshot")
        for status in (403, 404, 410): self.assertIn("case " + str(status) + ":", request)
        self.assertIn("case 403: invalidateDirectory()", request)

    def test_17_no_auto_fetch_or_background_draft_reset_export_poll_receipt_preserved(self):
        init = section(MODEL, "    init()", "private func warn")
        polling = section(MODEL, "private func startPolling", "func cancelExport")
        for item in ("content.load", "content.search", "content.save", "history(segment:"):
            self.assertNotIn(item, init + polling)
        self.assertNotIn("clearExportReceipt", polling)
        model, ticket = self.ready(); model.draft["source_text"] = "typing"
        model.update_metadata(); self.assertEqual(model.draft["source_text"], "typing")
        self.assertIn("TranscriptContentModel.shouldClear(value, editing: content.editing)", MODEL)

    def test_18_scope_and_start_clear_private_synchronously_before_await(self):
        clear = section(MODEL, "private func clearPrivateSnapshot", "private func stopOwnSources")
        self.ordered(clear, "content.clearPrivate()", "invalidateContentRequests()", "identityGeneration = UUID()", "snapshot = nil")
        start = section(MODEL, "func start()", "func stop(reason:")
        self.ordered(start, "guard canStart", "content.clearPrivate()", "api.invalidateContentRequests()", "starting = true", "capture.prepare", "capture.start")
        for first, last in (("func logout()", "func close()"), ("func close()", "// Window/app termination")):
            self.assertIn("clearPrivateSnapshot()", section(MODEL, first, last))
        cancel = section(UI, "private func cancelRequest", "func clearPrivate")
        self.ordered(cancel, "serial &+= 1", "task?.cancel()", "invalidateContentRequests()", "busyOwner = nil")

    def test_19_explicit_plain_text_ui_has_separate_readonly_machine_and_draft(self):
        view = section(APP, "private struct NativeTranscriptContent", "private struct NativeSourceStatus")
        for label in ("Literal search query", "Previous 50", "Next 50", "Segment (durable machine finals only)", "Load history", "Reload (discard draft)", "Edit human copy", "Save human edit", "Cancel content", "loaded CAS human version", "Human source draft", "Human translation draft"):
            self.assertIn(label, view)
        for item in ("view.isRichText = false", "view.importsGraphics = false", "view.isAutomaticLinkDetectionEnabled = false", "view.isSelectable = true", "view.isEditable = !readOnly", "readOnly: true", "content.requiresReload"):
            self.assertIn(item, view)
        for forbidden in ("WKWebView", "NSWorkspace", "URLSession", "NSSavePanel", "UserDefaults", ".write(", "NSPasteboard"):
            self.assertNotIn(forbidden, view)

    def test_20_reply_validates_increment_and_search_pages_replace_without_optimism(self):
        self.assertIn("editVersion == expected + 1", CONTENT)
        save = UI[UI.index("func save(_ ctx:"): ]
        self.ordered(save, "await ctx.owner.saveEdit", "guard ownsResult", "reply.validateScope", "savedReply = reply; requiresReload = true")
        for forbidden in ("history =", "baseline = reply", "await ctx.owner.history", "Task.sleep", "while "):
            self.assertNotIn(forbidden, save)
        model, ticket = self.ready()
        model.rows = [dict(id="old")]
        self.assertTrue(model.searched(ticket, "%_!", 50, [dict(id="new")]))
        self.assertEqual(model.rows, [dict(id="new")])
        self.assertIn("searchPage = value // Replace the page", UI)
        self.assertNotIn("append(", section(UI, "func search(_ ctx:", "func beginEdit()"))


if __name__ == "__main__":
    unittest.main()
