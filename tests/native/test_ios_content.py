"""iOS T09 source checks and finite independent requirement examples only.
No Swift compiler/SDK/JSONDecoder/SwiftUI/native HTTP runtime, microphone, models,
services, browsers, installs or containers run. The Python oracle is NOT Swift evidence.
"""
from copy import deepcopy
import json
from pathlib import Path
import re
import sys
import unicodedata
import unittest
from urllib.parse import urlencode, parse_qs

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from transcript_content_reference import ContentReferenceError, TranscriptContentReference, effective_baseline, edit_patch

ROOT = HERE.parents[1]
SRC = ROOT / "apps/ios/Sources"
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")
CONTENT = (SRC / "TranscriptContent.swift").read_text(encoding="utf-8")
MODEL = (SRC / "TranscriptContentModel.swift").read_text(encoding="utf-8")


def masked(text):
    return re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"',
                  lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)


def block(text, marker):
    code = masked(text)
    start = code.index("{", text.index(marker))
    depth = 1
    for end in range(start + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if not depth:
            return text[start + 1:end]
    raise AssertionError("Unbalanced Swift source (not a parser): " + marker)


def history(version=0):
    return {"session_id": "session", "segment_id": "segment", "edit_version": version,
            "machine": {"source_text": "机器原稿", "translated_text": "机器译文", "revision": 2},
            "history": [{"id": 7, "segment_id": "segment", "source_text": "机器原稿", "translated_text": None}],
            "human_edits": [] if version == 0 else [{"edit_version": version, "source_text": "人工覆写", "translated_text": None}]}


def outbound(baseline, source, translation, reason=""):
    """Independent contract limit; no native encoder execution."""
    patch = edit_patch(baseline, source, translation, reason)
    data = json.dumps(patch, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8", "strict")
    if len(data) > 65536:
        raise ContentReferenceError("outbound_body_limit")
    return patch, data


class IOSContentSourceReferenceTests(unittest.TestCase):
    def ordered(self, text, *parts):
        at = 0
        for part in parts:
            found = text.find(part, at)
            self.assertGreaterEqual(found, 0, part)
            at = found + len(part)

    def ready(self):
        state = TranscriptContentReference(); state.replace("tenant", "session")
        ticket = state.select("segment"); self.assertTrue(state.load(ticket, history()))
        return state, ticket

    def test_01_independent_ios_modules_auto_included_no_private_persistence(self):
        self.assertIn("sources: [Sources]", (SRC.parent / "project.yml").read_text(encoding="utf-8"))
        for name in ("TranscriptMachine", "TranscriptHistoryRow", "TranscriptHumanEdit", "TranscriptHistory", "TranscriptSearch", "TranscriptEditReply", "TranscriptContentAuthority"):
            self.assertRegex(CONTENT, r"struct " + name + r": Decodable[^\n]*Sendable")
        for forbidden in ("apps/macos", "apps/windows", "apps/android", "import Desktop", "UserDefaults.", "Keychain.", "NSLog(", "print(", "UIPasteboard", "FileManager", "WKWebView"):
            self.assertNotIn(forbidden, CONTENT + MODEL)
        self.assertIn("@MainActor final class TranscriptContentModel", MODEL)
        self.assertIn("let transcriptContent = TranscriptContentModel()", APP)

    def test_02_closed_paths_querycomponents_literal_plus_and_generic_unchanged(self):
        route = block(API, "private func contentURL(")
        for part in ('"/v1/sessions/"', '"/segments/"', '"/history"', '"/edits"', '"/search"',
                     'URLQueryItem(name: "q", value: query)', 'URLQueryItem(name: "limit", value: "50")',
                     'URLQueryItem(name: "offset", value: String(offset))', 'replacingOccurrences(of: "+", with: "%2B")',
                     "url.scheme == origin.scheme", "url.host == origin.host", "url.port == origin.port", "c.user == nil", "c.password == nil", "c.fragment == nil"):
            self.assertIn(part, route)
        self.assertNotIn("token", route)
        generic = block(API, "private func request<")
        self.assertIn('!path.contains("?")', generic); self.assertIn("data.count <= 1_048_576", generic)
        self.assertNotIn("queryItems", generic); self.assertNotIn("403", masked(generic))
        self.assertIn("guard authenticated, body != nil, createPath", generic)
        for query in ("+", "%_!", "甲 + &?#%_!\n", "e\u0301", "é"):
            self.assertEqual(parse_qs(urlencode({"q": query, "limit": 50, "offset": 0}))["q"], [query])

    def test_03_all_content_including_fresh_scope_streams_eight_mib(self):
        request = block(API, "private func contentRequest<")
        self.assertEqual(request.count(".bytes(for: request)"), 1)
        self.assertNotIn(".data(for:", request)
        self.ordered(request, "try requireContent(scope", "await transport!.bytes(for: request)", "for try await byte in stream", "bytes.count < TranscriptContentValidation.maximumBytes", "bytes.append(byte)")
        self.assertIn("maximumBytes = 8 * 1024 * 1024", CONTENT)
        snapshot = block(API, "private func contentSnapshot(")
        self.assertIn("contentRequest(.authority", snapshot)
        self.assertNotRegex(masked(snapshot), r"\bsnapshot\(|\brequest\(")
        for part in ("c.timeoutIntervalForRequest = 15", "c.timeoutIntervalForResource = 30", "URLSessionConfiguration.ephemeral", "completionHandler(nil)"):
            self.assertIn(part, API)
        for part in ('forHTTPHeaderField: "Authorization"', 'request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")', "request.httpShouldHandleCookies = false", ".reloadIgnoringLocalCacheData"):
            self.assertIn(part, request)

    def test_04_headers_strict_json_utf8_identity_length_before_whole_decoder(self):
        header = block(CONTENT, "static func headers(")
        for part in ("fields.count <= 1", '!value.contains(",")', '!value.contains("\\r")', '!value.contains("\\n")',
                     'parts.first == "application/json"', '"charset=utf-8"', '"charset=\\"utf-8\\""',
                     'encoding.lowercased() != "identity"', "response.expectedContentLength <= Int64(maximumBytes)", "(48...57).contains($0)", "count <= maximumBytes"):
            self.assertIn(part, header)
        request = block(API, "private func contentRequest<")
        self.ordered(request, "TranscriptContentValidation.headers(response)", "for try await byte in stream", "length == bytes.count", "SnapshotJSON.validateUnicode(bytes)", "JSONDecoder().decode(T.self, from: bytes)")
        self.assertNotIn("String(decoding:", request)
        # Existing unicode byte preflight is reused, not permissive replacement decoding.
        raw = (SRC / "CaptionProjection.swift").read_text(encoding="utf-8")
        self.assertIn("String(data: data, encoding: .utf8) != nil", raw)
        self.assertIn("(0xDC00...0xDFFF)", raw)

    def test_05_actual_bool_int_safe_bounds_and_arrays_failclosed_not_truncated(self):
        for part in ("9_007_199_254_740_991", "2_147_483_647", "2_147_483_646", "maximumRows = 200", "searchLimit = 50", "maximumOffset = 1_000_000"):
            self.assertIn(part, CONTENT)
        rows = block(CONTENT, "static func rows<")
        for part in ("nestedUnkeyedContainer", "count > maximum", "guard result.count < maximum", "input.decode(T.self)"):
            self.assertIn(part, rows)
        self.assertNotRegex(CONTENT, r"\.prefix\(|\.suffix\(|compactMap|try\?")
        for part in ("c.decode(Int64.self", "c.decode(Int.self", "c.decode(Bool.self"):
            self.assertIn(part, CONTENT)
        self.assertIn("let maximum = historyPage?.pageSize ?? TranscriptContentValidation.maximumRows", CONTENT)
        self.assertIn("try TranscriptContentValidation.rows(c, .history, maximum: maximum)", CONTENT)
        self.assertIn("try TranscriptContentValidation.rows(c, .humanEdits, maximum: maximum)", CONTENT)
        self.assertIn("maximum: TranscriptContentValidation.searchLimit", CONTENT)

    def test_06_current_machine_segment_string_not_history_numeric_db_id(self):
        machine = block(CONTENT, "struct TranscriptMachine:")
        self.assertIn("if !historyRow { guard try c.decode(String.self, forKey: .id) == segmentID", machine)
        self.assertIn("guard try c.decode(Bool.self, forKey: .isFinal)", machine)
        row = block(CONTENT, "struct TranscriptHistoryRow:")
        self.assertIn("databaseID = try c.decode(Int64.self, forKey: .id)", row)
        self.assertIn("TranscriptMachine(from: decoder, historyRow: true)", row)
        self.assertIn('["insert", "update", "baseline"]', row)
        self.assertIn("sourceRevision <= revision, startMS <= endMS", machine)

    def test_07_required_nullable_humanfields_revisions_and_unknown_metadata_discarded(self):
        nullable = block(CONTENT, "static func nullableText<")
        self.ordered(nullable, "guard c.contains(key)", "c.decodeNil(forKey: key)", "c.decode(String.self, forKey: key)")
        human = block(CONTENT, "struct TranscriptHumanEdit:")
        for part in ("nullableText(c, .sourceText, meaningful: true)", "nullableText(c, .translatedText, meaningful: true)",
                     "nullableText(c, .reason, maximum: 1000, meaningful: true)", "sourceRevision <= machineRevision", "sourceText != nil || translatedText != nil"):
            self.assertIn(part, human)
        keys = block(human, "private enum CodingKeys:")
        for ignored in ("author_id", "token", "raw", "created_at", "captured_at"):
            self.assertNotIn(ignored, keys)

    def test_08_whole_history_and_search_scope_consistency_and_byte_exact_query_echo(self):
        value = block(CONTENT, "struct TranscriptHistory:")
        for part in ("row.machine.validateScope(session: sessionID, segment: segmentID, track: machine.trackID)",
                     "row.databaseID > lastID", "row.machine.revision <= machine.revision", "row.editVersion == lastEdit! + 1",
                     "row.machineRevision <= machine.revision", "guard editVersion == lastEdit"):
            self.assertIn(part, value)
        search = block(CONTENT, "struct TranscriptSearch:")
        for part in ("limit == TranscriptContentValidation.searchLimit", "segments.allSatisfy", "$0.machine.sessionID == sessionID", "seen.insert($0.id).inserted", "sameText(self.query, query)", "self.offset == offset"):
            self.assertIn(part, search)
        self.assertIn("left.utf8.elementsEqual(right.utf8)", CONTENT)
        self.assertIn("sameOptionalText(effectiveTranslation", CONTENT)

    def test_09_owner_read_load_search_edit_grant_only_for_save_not_capture(self):
        auth = block(CONTENT, "func authorize(")
        for part in ("permissions.owner, permissions.read", "!editing || permissions.edit", "APIError.rejected(403)", "DirectoryValidation.now < expiresAt!", "APIError.rejected(410)"):
            self.assertIn(part, auth)
        self.assertNotRegex(masked(auth), r"capture|control|provider|completed")
        self.assertIn("editing: Bool = false", CONTENT)
        self.assertIn("editing: Bool = false", block(API, "actor NativeAPI"))
        save = block(API, "func saveTranscriptEdit(")
        self.assertEqual(save.count("contentSnapshot(scope, nonce: nonce, editing: true)"), 2)
        for marker in ("func loadTranscriptHistory(", "func searchTranscript("):
            self.assertNotIn("editing: true", block(API, marker))
        self.assertIn("TranscriptContentValidation.permits(selectedAccess, editing: true)", APP)

    def test_10_actor_current401_headerfirst_before_nonce_cancel_body_decode(self):
        request = block(API, "private func contentRequest<")
        received = request[request.index("await transport!.bytes(for: request)"):]
        self.ordered(received, "guard contentIdentityCurrent(scope)", "response.statusCode == 401", "invalidateIdentity(); throw APIError.loginRequired",
                     "guard contentRequestNonce == nonce", "try requireContent(scope", "TranscriptContentValidation.headers", "for try await byte")
        guard = block(API, "private func contentIdentityCurrent(")
        for part in ("isCurrent(scope.identity)", "directory.selectedID == scope.tenant", "sessionID == scope.session"):
            self.assertIn(part, guard)
        self.assertNotIn("Task", guard)
        def receive(old, current, status, nonce_current, cancelled):
            if old != current: return "stale"
            if status == 401: return "logout"
            if not nonce_current or cancelled: return "cancel"
            return "read"
        self.assertEqual(receive("A", "A", 401, False, True), "logout")
        self.assertEqual(receive("A", "B", 401, True, False), "stale")

    def test_11_resource_errors_clear_even_after_self_invalidation_but_not_new_selection(self):
        api = block(API, "private func contentResourceFailure(")
        self.ordered(api, "guard contentIdentityCurrent(scope), contentRequestNonce == nonce", "case .rejected(403): invalidateDirectory()", "clearSelectedSession(ifMatching: scope.session)")
        failure = block(MODEL, "private func failure(")
        self.ordered(failure, "guard ownsIdentity(ctx)", "case .loginRequired, .rejected(401)", "guard ownsSelection(ctx, selection: selection)",
                     "case .rejected(403), .rejected(404), .rejected(410)", "clearPrivate(); await ctx.authorityFailure(error)", "guard ownsResult")
        resource = failure[failure.index("guard ownsSelection"):failure.index("guard ownsResult")]
        self.assertNotIn("canUse()", masked(resource)); self.assertNotIn("Task.isCancelled", masked(resource))
        ctx = block(APP, "private func contentContext()")
        self.assertIn("self.current(owner, identity: identity, session: sid) && self.workspaceID == tenant", ctx)
        parent = block(APP, "private func contentFailed(")
        self.assertNotIn("canUseContent", masked(parent)); self.assertIn("await owner.invalidateDirectory()", parent)
        state, old = self.ready(); newer = state.select("new")
        self.assertFalse(state.rejected(old, 403)); self.assertEqual(state.ticket(), newer)

    def test_12_opaque_load_baseline_actualidentity_and_verified_server201_increment(self):
        base = block(API, "private struct ContentBaseline")
        for part in ("let token: UUID", "let scope: ContentScope", "let history: TranscriptHistory", "requiresReload = false"):
            self.assertIn(part, base)
        save = block(API, "func saveTranscriptEdit(")
        self.ordered(save, "baseline.token == loadToken", "contentIdentityCurrent(baseline.scope)", "baseline.history.segmentID == segment", "baseline.history.patch", "await contentSnapshot", "contentBaseline?.requiresReload = true", "await contentRequest(.edit", "reply.validateScope", "return reply")
        request = block(API, "private func contentRequest<")
        self.assertIn("expectedStatus = 201", request); self.assertIn("response.statusCode == expectedStatus", request)
        self.assertIn("editVersion == expected + 1", CONTENT)
        self.assertNotRegex(masked(save), r"Idempotency|while|repeat|Task.sleep")
        self.assertNotIn("TranscriptEditReply(", save)

    def test_13_changed_only_partial_cas_exact_bytes_meaningful_unicode_and_maxversions(self):
        patch = block(CONTENT, "func patch(")
        self.assertIn("maximum: TranscriptContentValidation.maximumExpectedEditVersion", patch)
        self.assertIn("guard changedSource || changedTranslation", patch)
        self.assertIn("if !reason.isEmpty", patch)
        self.assertIn("changedSource ? source : nil", patch)
        self.assertIn("changedTranslation ? translation : nil", patch)
        self.assertIn("encodeIfPresent", block(CONTENT, "struct TranscriptEditPatch:"))
        baseline = effective_baseline(history())
        self.assertEqual(edit_patch(baseline, "改稿", "机器译文"), {"expected_edit_version": 0, "source_text": "改稿"})
        self.assertEqual(edit_patch(baseline, "机器原稿", "改译", "why"), {"expected_edit_version": 0, "translated_text": "改译", "reason": "why"})
        nfd = "e\u0301"; nfc = unicodedata.normalize("NFC", nfd)
        self.assertIn("source_text", edit_patch({**baseline, "source_text": nfc}, nfd, "机器译文"))
        self.assertEqual(edit_patch(baseline, "甲\u200b\n\t", "机器译文")["source_text"], "甲\u200b\n\t")
        for invalid in ("\u200b", " \t\n", "\x00a", "x\ud800", "x" * 20001):
            with self.assertRaises(ContentReferenceError): edit_patch(baseline, invalid, "机器译文")
        self.assertEqual(edit_patch({**baseline, "edit_version": 2147483646}, "改", "机器译文")["expected_edit_version"], 2147483646)
        with self.assertRaises(ContentReferenceError): edit_patch({**baseline, "edit_version": 2147483647}, "改", "机器译文")

    def test_14_outbound_body_count_65536_independent_of_scalar_and_response_budgets(self):
        request = block(API, "private func contentRequest<")
        self.ordered(request, "encoder.encode(patch)", "body.count <= 65_536", 'request.httpMethod = "POST"', "await transport!.bytes(for: request)")
        for text in (block(API, "func saveTranscriptEdit("), block(MODEL, "func save()")):
            self.assertIn("encoder.encode(patch).count <= 65_536", text)
        self.assertIn("Draft retained; no POST.", MODEL)
        baseline = effective_baseline(history())
        patch, data = outbound(baseline, "a" * 15000 + "😀" * 5000, "机器译文")
        self.assertEqual(len(patch["source_text"]), 20000); self.assertLessEqual(len(data), 65536)
        with self.assertRaises(ContentReferenceError): outbound(baseline, "😀" * 20000, "机器译文")
        with self.assertRaises(ContentReferenceError): outbound(baseline, '"' * 20000, "\\" * 20000)

    def test_15_conflict_and_uncertain_save_keep_draft_baseline_require_explicit_reload(self):
        state, ticket = self.ready(); state.draft["source_text"] = "copyable draft"
        state.submit(ticket); before = deepcopy((state.draft, state.baseline))
        self.assertTrue(state.rejected(ticket, 409)); self.assertEqual((state.draft, state.baseline), before)
        with self.assertRaises(ContentReferenceError): state.submit(ticket)
        self.assertEqual(len(state.posts), 1)
        fail = block(MODEL, "private func failure(")
        saving = fail[fail.index("if saving {"):]
        for part in ("requiresReload = true", "case .rejected(409)", "conflict = true"):
            self.assertIn(part, saving)
        for forbidden in ("resetDetail()", "history =", "draftSource =", "load(", "save()", "await"):
            self.assertNotIn(forbidden, masked(saving))
        save = block(MODEL, "func save()")
        self.assertIn("savedReply = reply; requiresReload = true", save)
        self.assertNotIn("loadTranscriptHistory", save); self.assertNotIn("Task.sleep", save)

    def test_16_old_search_select_busyrelease_and_delayed_pre_task_guard(self):
        state, old = self.ready(); new = state.select("new-segment")
        self.assertFalse(state.load(old, history())); self.assertFalse(state.searched(old, "x", 0, []))
        state.release(old); self.assertEqual(state.busy_owner, new)
        select = block(MODEL, "func selectSegment(")
        self.ordered(select, "selectionSerial &+= 1", "cancelRequest()", "resetDetail()", "segmentSelection = segment")
        release = block(MODEL, "private func release(")
        self.ordered(release, "guard ownsIdentity(ctx)", "operationSerial == serial, busyOwner == ticket", "busy = false")
        for marker, call in (("func load(", "await ctx.owner.loadTranscriptHistory"), ("func search(", "await ctx.owner.searchTranscript"), ("func save()", "await ctx.owner.saveTranscriptEdit")):
            action = block(MODEL, marker)
            self.ordered(action, "if let pending { await pending.value }", "guard ownsResult", call)
        self.ordered(block(API, "private func beginContent("), "try Task.checkCancellation()", "contentRequestNonce = UUID()")
        self.assertIn("searchPage = value // Replace", MODEL)
        self.assertNotIn("append(", block(MODEL, "func search("))

    def test_17_stable_poll_does_not_bind_nonce_or_reset_draft_no_auto_content_get(self):
        for marker in ("init()", "func login()", "private func startPolling("):
            value = block(APP, marker)
            self.assertNotRegex(value, r"loadContentHistory\(|searchContent\(|loadTranscriptHistory\(|searchTranscript\(")
        self.assertNotRegex(APP + MODEL, r"\.onAppear|\.task\s*\{")
        read = block(APP, "private func readSnapshot(")
        self.assertIn("if !TranscriptContentValidation.permits(snapshot.access, editing: transcriptContent.editing) { transcriptContent.clearPrivate() }", read)
        normal = block(API, "func snapshot()")
        self.assertIn("if !TranscriptContentValidation.permits(value.access) { revokeContent() }", normal)
        for marker in ("private func requireContent(", "private func contentIdentityCurrent(", "private func beginContent("):
            self.assertNotIn("snapshotSerial", block(API, marker))
        state, ticket = self.ready(); state.draft["source_text"] = "typing"
        state.update_metadata(); self.assertEqual(state.draft["source_text"], "typing")

    def test_18_scope_start_obscured_clear_private_before_await(self):
        for marker in ("private func invalidateIdentity()", "private func beforeSwitch(", "func refreshSessions()", "func createSession()", "func start(", "func obscured()"):
            value = block(APP, marker)
            self.assertIn("transcriptContent.clearPrivate()", value, marker)
            self.assertNotIn("await", masked(value[:value.index("transcriptContent.clearPrivate()")]))
        self.assertIn(".onDisappear { model.obscured() }", APP)
        self.assertIn("if value != .active { model.obscured() }", APP)
        cancel = block(MODEL, "private func cancelRequest(")
        self.ordered(cancel, "operationSerial &+= 1", "task?.cancel()", "actorTicket = nil; busyOwner = nil; busy = false", "await old.owner.invalidateContent(ticket: oldTicket)")
        self.assertIn("guard contentOwnerTicket == ticket", block(API, "func invalidateContent("))
        for marker in ("func invalidateDirectory()", "func invalidateSessionSelection()", "func clearSelectedSession(", "private func invalidateIdentity()", "func createSession(", "func createTrack("):
            self.assertIn("revokeContent()", block(API, marker))

    def test_19_plaintext_labelled_source_history_human_cas_controls_and_idle_gates(self):
        for label in ("Literal search query", "Previous 50", "Next 50", "Load history", "Reload (discard draft)", "Edit human copy", "Save human edit", "Cancel content", "Human source draft", "Human translation draft", "loaded CAS human version", "Machine history · read-only"):
            self.assertIn(label, MODEL)
        for part in ("view.isSelectable = true", "view.allowsEditingTextAttributes = false", "view.dataDetectorTypes = []", "view.isEditable = !readOnly", "readOnly: true", "minHeight: 44"):
            self.assertIn(part, MODEL)
        self.assertIn("busy || active || stopping || directoryBusy", APP)
        self.assertIn("api != nil && !changesDisabled", APP)
        self.assertIn(".disabled(!enabled || model.busy)", MODEL)
        self.assertIn("!model.canSave", MODEL)
        self.assertNotIn("attributedText", MODEL)

    def test_20_reference_identity_revocation_literal_pages_and_write_gate(self):
        state, old = self.ready(); state.select("other")
        self.assertTrue(state.rejected(old, 401)); self.assertIsNone(state.session)
        state.replace("new-tenant", "new-session"); replacement = state.ticket()
        self.assertFalse(state.rejected(old, 401)); self.assertEqual(state.ticket(), replacement)
        for denied in ({"allowed": False}, {"active": True}, {"expired": True}):
            model, ticket = self.ready(); model.draft["source_text"] = "改"
            with self.assertRaises(ContentReferenceError): model.submit(ticket, **denied)
            self.assertEqual(model.posts, [])
        model, ticket = self.ready(); model.rows = [{"id": "old"}]
        self.assertTrue(model.searched(ticket, "+%_!e\u0301", 50, [{"id": "new"}]))
        self.assertEqual(model.rows, [{"id": "new"}]); self.assertEqual(model.query, "+%_!e\u0301")
        for query, offset, rows in ((" ", 0, []), ("x" * 501, 0, []), ("x", -1, []), ("x", True, []), ("x", 1000001, []), ("x", 0, [{}] * 51)):
            with self.assertRaises(ContentReferenceError): model.searched(ticket, query, offset, rows)


if __name__ == "__main__":
    unittest.main(verbosity=2)
