"""iOS export source assertions + finite, independent Python requirements examples.
NOT Swift compilation/SDK/type checking, URLSession/SwiftUI/UIDocumentPicker, real
filesystem/provider, network, audio, or app evidence. Stdlib only; starts no service.
"""
import hashlib
import itertools
import math
from pathlib import Path
import re
import unittest
from urllib.parse import urlencode, urlsplit, parse_qs

ROOT = Path(__file__).resolve().parents[2]
IOS = ROOT / "apps/ios/Sources"
MIME = {"txt": "text/plain", "json": "application/json", "srt": "application/x-subrip", "vtt": "text/vtt"}
EDITIONS = ("machine", "reviewed")
MAX_BYTES = 8 * 1024 * 1024
VERSION = "a" * 64


def masked(text):
    # Bounded brace inspection only; NOT a Swift parser.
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
    raise AssertionError("Unbalanced bounded source block: " + marker)


def endpoint(session, fmt, edition):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", session) or fmt not in MIME or edition not in EDITIONS:
        raise ValueError("selection")
    return "https://api.example/v1/sessions/" + session + "/transcript/export?" + urlencode({"format": fmt, "edition": edition})


def authorize(row, now=100, session="s1", tenant="t1"):
    if not isinstance(row, dict) or row.get("id") != session:
        raise ValueError("identity")
    if "tenant_id" in row and row["tenant_id"] != tenant:
        raise ValueError("tenant")
    perms = row.get("permissions", {})
    if perms.get("read") is not True or perms.get("export") is not True:
        raise ValueError("permission")
    if type(row.get("completed")) is not bool or not isinstance(row.get("state"), str):
        raise ValueError("metadata")
    if type(row.get("version")) is not int or not 1 <= row["version"] <= (1 << 53) - 1:
        raise ValueError("version")
    if "expires_at" not in row:
        raise ValueError("unknown expiry")
    expiry = row["expires_at"]
    if expiry is not None and (type(expiry) not in (int, float) or not math.isfinite(expiry) or expiry < 0 or expiry > (1 << 53) - 1 or now >= expiry):
        raise ValueError("expiry")


def permitted(**changes):
    return {"id": "s1", "tenant_id": "t1", "permissions": {"read": True, "export": True, "capture": False, "control": False},
            "completed": True, "state": "completed", "version": 1, "expires_at": None, **changes}


def payload(fmt, headers, chunks):
    if fmt not in MIME or headers.get("Content-Encoding", "identity").lower() != "identity":
        raise ValueError("encoding")
    parts = [p.strip(" 	").lower() for p in headers.get("Content-Type", "").split(";")]
    if not 1 <= len(parts) <= 2 or parts[0] != MIME[fmt]:
        raise ValueError("MIME")
    if len(parts) == 2:
        parameter = [p.strip(" 	") for p in parts[1].split("=")]
        if len(parameter) != 2 or parameter[0] != "charset" or parameter[1] not in {"utf-8", '"utf-8"'}:
            raise ValueError("charset")
    if not re.fullmatch(r"[0-9a-f]{64}", headers.get("X-Result-Version", "")):
        raise ValueError("version")
    length = headers.get("Content-Length")
    if length is not None and (not re.fullmatch(r"[0-9]+", length) or int(length) > MAX_BYTES):
        raise ValueError("length")
    result = bytearray()
    for chunk in chunks:
        if len(result) + len(chunk) > MAX_BYTES:
            raise ValueError("actual size")
        result.extend(chunk)
    if length is not None and int(length) != len(result):
        raise ValueError("actual length")
    result.decode("utf-8", errors="strict")
    return hashlib.sha256(result).hexdigest(), len(result)


class ExportOracle:
    """Requirements state machine only, not a port/execution of Swift actors or UI."""
    def __init__(self):
        self.identity = ("A", "s1", "t1")
        self.nonce = 0
        self.receipt = None
        self.busy = None
        self.owned = None
        self.handed_off = False
        self.external_copies = []

    def begin(self):
        self.cancel()
        ticket = (self.identity, self.nonce)
        self.busy = ticket
        return ticket

    def cancel(self):
        self.nonce += 1
        self.receipt = self.busy = self.owned = None

    def receive(self, ticket, status=200):
        if ticket[0] != self.identity:
            return "stale"
        if status == 401:
            self.cancel()
            self.identity = None
            return "login_required"
        if ticket[1] != self.nonce:
            return "cancelled"
        if status != 200:
            self.cancel()
            return "denied"
        self.receipt = ticket
        return "prepared"

    def release(self, ticket):
        if self.busy == ticket:
            self.busy = None

    def save(self, ticket, row, gesture=False):
        if not gesture or self.receipt != ticket or ticket != (self.identity, self.nonce):
            return False
        authorize(row)
        self.owned = ("app-cache-uuid", ticket)
        return True

    def handoff(self, ticket, row):
        authorize(row)
        if self.owned != ("app-cache-uuid", ticket) or ticket != (self.identity, self.nonce):
            return False
        self.handed_off = True
        self.external_copies.append(ticket)
        return True

    def complete(self, ticket):
        if self.receipt == ticket:
            self.cancel()


class IOSExportSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = (IOS / "NativeAPI.swift").read_text(encoding="utf-8")
        cls.app = (IOS / "App.swift").read_text(encoding="utf-8")
        cls.export = (IOS / "TranscriptExport.swift").read_text(encoding="utf-8")

    def ordered(self, text, *parts):
        position = 0
        for part in parts:
            found = text.find(part, position)
            self.assertGreaterEqual(found, 0, part)
            position = found + len(part)

    def test_01_closed_eight_combinations_app_owned_no_body_metadata(self):
        self.assertIn("case txt, json, srt, vtt", self.export)
        self.assertIn("case machine, reviewed", self.export)
        for value in MIME.values():
            self.assertIn('"' + value + '"', self.export)
        self.assertIn("sources: [Sources]", (IOS.parent / "project.yml").read_text(encoding="utf-8"))
        review = block(self.export, "struct TranscriptExportReview:")
        self.assertNotRegex(masked(review), r"\b(?:Data|SessionSnapshot|CaptionSegment)\b")
        self.assertNotRegex(self.api + self.app + self.export, r"apps/macos|apps/windows|import .*Desktop|UserDefaults\.|Keychain\.|print\(|NSLog\(")
        self.assertNotIn("Date()", self.api)

    def test_02_query_builder_is_strict_and_generic_request_not_loosened(self):
        url = block(self.api, "private func exportURL(")
        for value in ("try validID(session)", "URLComponents(url: origin", 'components.path = "/v1/sessions/"',
                      'URLQueryItem(name: "format", value: format.rawValue)', 'URLQueryItem(name: "edition", value: edition.rawValue)',
                      "components.user == nil", "components.password == nil", "components.fragment == nil", "url.host == origin.host"):
            self.assertIn(value, url)
        self.assertNotIn("token", url)
        generic = block(self.api, "private func request<")
        self.assertIn('!path.contains("?")', generic)
        self.assertNotIn("queryItems", generic)
        self.assertNotIn("403", masked(generic))
        self.assertIn("guard authenticated, body != nil, createPath", generic)
        self.assertEqual(generic.count(".data(for: r)"), 1)

    def test_03_ephemeral_no_redirect_cookie_cache_or_url_bearer(self):
        for value in ("URLSessionConfiguration.ephemeral", "c.httpShouldSetCookies = false", "c.httpCookieStorage = nil", "c.urlCache = nil", "c.urlCredentialStorage = nil", "completionHandler(nil)"):
            self.assertIn(value, self.api)
        download = block(self.api, "private func downloadTranscriptExport(")
        for value in ('request.httpMethod = "GET"', 'forHTTPHeaderField: "Authorization"', 'request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")',
                      "request.httpShouldHandleCookies = false", ".reloadIgnoringLocalCacheData"):
            self.assertIn(value, download)
        self.assertNotRegex(download, r"Idempotency|Content-Disposition|downloadTask|download\(for:")

    def test_04_incremental_actual_bound_utf8_and_length(self):
        download = block(self.api, "private func downloadTranscriptExport(")
        self.ordered(download, "await transport!.bytes(for: request)", "for try await byte in stream", "try requireExport(identity", "bytes.count < TranscriptExportValidation.maximumBytes", "bytes.append(byte)")
        for value in ("header.length == bytes.count", "String(data: bytes, encoding: .utf8) != nil"):
            self.assertIn(value, download)
        self.assertNotIn("String(decoding:", download)
        self.assertIn("maximumBytes = 8 * 1024 * 1024", self.export)
        self.assertEqual(download.count(".bytes(for:"), 1)

    def test_05_selected_mime_single_hex_length_and_local_digest(self):
        header = block(self.export, "static func headers(")
        for value in ("parts[0] == format.mediaType", "parameter[0] == \"charset\"", "version.utf8.count == 64",
                      "(48...57).contains($0) || (97...102).contains($0)", "Int(rawLength)", "parsed <= maximumBytes", 'encoding.lowercased() == "identity"'):
            self.assertIn(value.replace('\"', '"'), header)
        self.assertIn("SHA256.hash(data: data)", self.export)
        self.assertIn("resultVersion: header.version", self.api)
        self.assertIn("payloadSHA256: TranscriptExportValidation.digest(bytes)", self.api)
        self.assertNotRegex(self.api, r"resultVersion\s*==\s*.*SHA|payloadSHA256\s*==")

    def test_06_authority_positive_read_export_explicit_expiry_not_capture(self):
        authority = block(self.export, "static func authorize(")
        for value in ("value.validateSelection(id: session, tenant: tenant)", "value.permissions?.read == true", "value.permissions?.export == true", "value.expiryKnown", "TranscriptExportClock.now < value.expires_at!"):
            self.assertIn(value, authority)
        self.assertNotRegex(masked(authority), r"capture|control|providerReady|completed\s*==\s*false")
        download = block(self.api, "private func downloadTranscriptExport(")
        self.ordered(download, "let before = try await snapshot()", "try requireExport(identity", "authorize(before", "await transport!.bytes(for: request)", "let after = try await snapshot()", "try requireExport(identity", "authorize(after", "exportReceipt =")

    def test_07_private_one_receipt_retag_and_stale_catch_guard(self):
        receipt = block(self.api, "private struct ExportReceipt")
        self.assertIn("let bytes: Data", receipt)
        self.assertIn("private var exportRequestNonce = UUID()", self.api)
        self.assertIn("private var exportReceipt: ExportReceipt?", self.api)
        clear = block(self.api, "private func revokeExport()")
        self.ordered(clear, "exportRequestNonce = UUID()", "exportWorker?.cancel()", "exportReceipt = nil", "exportTemporaryCopy = nil", "TranscriptExportTemporaryStore.remove(owned)")
        self.assertNotIn("await", masked(clear))
        for marker in ("private func downloadTranscriptExport(", "func prepareTranscriptSave("):
            self.assertIn("if isCurrent(identity), exportRequestNonce == nonce", block(self.api, marker))
        self.assertIn("if exportRequestNonce == nonce { exportWorker = nil }", self.api)

    def test_08_old_identity_then_current_401_then_cancel_operation_nonce(self):
        download = block(self.api, "private func downloadTranscriptExport(")
        received = download[download.index("await transport!.bytes(for: request)"):]
        self.ordered(received, "guard isCurrent(identity)", "response.statusCode == 401", "invalidateIdentity()", "try requireExport(identity")
        generic = block(self.api, "private func request<")
        self.ordered(generic, "await transport!.data(for: r)", "identityGeneration == ticket", "response.statusCode == 401", "invalidateIdentity()", "guard !Task.isCancelled")
        failed = block(self.export, "private func failed(")
        self.ordered(failed, "guard scope()", "case .loginRequired, .rejected(401)", "clear(); await onFailure", "guard current(api")

    def test_09_all_scope_transitions_cancel_receipt_before_await(self):
        for marker in ("func invalidateDirectory()", "func invalidateSessionSelection()", "func sessions()", "func createSession(", "func createTrack(", "private func invalidateIdentity()"):
            self.assertIn("revokeExport()", block(self.api, marker), marker)
        for marker in ("private func invalidateIdentity()", "private func beforeSwitch(", "func refreshSessions()", "func createSession()", "func start(", "func obscured()"):
            value = block(self.app, marker)
            self.assertIn("transcriptExport.clear()", value, marker)
            self.assertNotIn("await", masked(value[:value.index("transcriptExport.clear()")]))
        self.assertIn("transcriptExport.clear()", block(self.app, "private func snapshotFailed("))
        self.assertIn("transcriptExport.clear()", block(self.app, "private func readSnapshot("))

    def test_10_save_fresh_get_before_only_protected_cache_write(self):
        save = block(self.api, "func prepareTranscriptSave(")
        self.ordered(save, "exportOwnerTicket == ticket", "let fresh = try await snapshot()", "try requireExport(identity", "authorize(fresh", "let receipt = exportReceipt", "TranscriptExportTemporaryStore.create(data: receipt.bytes")
        after = save[save.index("authorize(fresh"):save.index("return copy")]
        self.assertNotIn("await", masked(after))
        self.assertNotIn("TranscriptExportTemporaryStore.create(", block(self.api, "private func downloadTranscriptExport("))
        store = block(self.export, "static func create(data:")
        for value in ("data.count <= TranscriptExportValidation.maximumBytes", "id = UUID()", "!fm.fileExists(atPath: folder.path)", "withIntermediateDirectories: false", "FileProtectionType.complete", ".posixPermissions: 0o700", ".posixPermissions: 0o600", ".withoutOverwriting", ".completeFileProtection", "catch { remove(copy); throw error }"):
            self.assertIn(value, store)

    def test_11_owned_uuid_size_symlink_cleanup_and_lazy_ttl(self):
        store = block(self.export, "enum TranscriptExportTemporaryStore")
        for value in (".cachesDirectory", "copy.id.uuidString.lowercased()", "copy.directoryInode", "copy.device", "values.isSymbolicLink == false", "values.isRegularFile == true", "attributes[.size]", "children.count <= 1", "children.allSatisfy", "remaining.isEmpty", "children.prefix(200)", "static let ttl: TimeInterval = 15 * 60"):
            self.assertIn(value, store)
        self.assertNotRegex(masked(store), r"Timer|Task|Thread|DispatchQueue")
        remove = block(self.export, "static func remove(")
        self.ordered(remove, "guard owns(copy)", "children.allSatisfy", "values.isSymbolicLink == false", "fm.removeItem(at: child)", "remaining.isEmpty", "fm.removeItem(at: copy.directoryURL)")
        self.assertNotIn("urls", masked(remove))

    def test_12_explicit_format_edition_prepare_save_cancel_no_body_preview(self):
        ui = block(self.export, "struct TranscriptExportSection:")
        for value in ('Picker("Export format"', 'Picker("Export edition"', 'Button("Export · prepare")', 'Button("Save copy…")', 'Button("Cancel export"', "if model.canCancel", "ProgressView", "minHeight: 44", "Server result version", "Downloaded-byte SHA-256"):
            self.assertIn(value, ui)
        self.assertIn("!handedOff", block(self.export, "final class TranscriptExportModel:"))
        self.assertNotRegex(masked(ui), r"\.bytes\b|\.payload\b|String\(data:|Data\(|Clipboard|UIPasteboard")
        self.assertIn("TranscriptExportSection(model: model.transcriptExport", self.app)
        self.assertIn("api === owner", self.app)

    def test_13_picker_handoff_fresh_authority_original_actor_and_late_callback_fences(self):
        gate = block(self.api, "func transcriptCopyIsCurrent(")
        self.ordered(gate, "isCurrent(receipt.identity)", "let fresh = try await snapshot()", "try requireExport(identity", "authorize(fresh", "TranscriptExportTemporaryStore.ready(copy)")
        picker = block(self.export, "struct TranscriptExportPicker:")
        self.ordered(picker, "await original.api.transcriptCopyIsCurrent", "!Task.isCancelled, original.isCurrent()", "original.beginHandoff()", "UIDocumentPickerViewController(forExporting: [original.copy.fileURL], asCopy: true)")
        for value in ("UIDocumentPickerDelegate", "documentPickerWasCancelled", "dismantleUIViewController", "captured.api.finishTranscriptCopy(captured.copy, ticket: captured.ticket)"):
            self.assertIn(value, picker)
        self.assertNotIn("UIActivityViewController", self.export)
        self.assertNotRegex(masked(picker), r"urls\.|urls\[|URL\(fileURLWithPath")
        complete = block(self.export, "private func completed(")
        self.ordered(complete, "owner === api, operationTicket == ticket, serial == attempt", "clear()")
        finish = block(self.api, "func finishTranscriptCopy(")
        self.ordered(finish, "TranscriptExportTemporaryStore.remove(copy)", "exportOwnerTicket == ticket, exportTemporaryCopy?.id == copy.id", "revokeExport()")

    def test_14_sync_cancellation_counter_and_honest_provider_boundary(self):
        clear = block(self.export, "func clear()")
        self.ordered(clear, "serial &+= 1; cancellationCounter &+= 1", "task?.cancel()", "review = nil", "presentation = nil", "TranscriptExportTemporaryStore.remove(copy)", "await oldAPI.cancelTranscriptExport(ticket: oldTicket)")
        self.assertIn("guard exportOwnerTicket == ticket", block(self.api, "func cancelTranscriptExport("))
        for value in ("not local-only", "cannot be atomically revoked", "no guaranteed no-overwrite", "best-effort", "lazy TTL", "not compiled or tested", "explicit Save"):
            self.assertIn(value.lower(), self.export.lower())
        self.assertIn("!handedOff", self.export)
        self.assertIn("if value != .active { model.obscured() }", self.app)


    def test_22_expiry_and_scope_rechecked_after_final_actor_hop_before_picker(self):
        authorization = block(self.export, "struct TranscriptHandoffAuthorization:")
        for value in ("receiptNonce == review.receiptNonce", "operationTicket == ticket", "copyID == copy.id", "sessionID == review.sessionID", "tenantID == review.tenantID", "expiryKnown"):
            self.assertIn(value, authorization)
        picker = block(self.export, "struct TranscriptExportPicker:")
        self.ordered(picker, "await original.api.transcriptCopyIsCurrent", "authorization.matches(copy:", "authorization.expiryKnown", "TranscriptExportClock.now < authorization.expiresAt!", "original.beginHandoff()", "UIDocumentPickerViewController(forExporting:")
        final = picker[picker.index("authorization.matches(copy:"):picker.index("host.present(picker")]
        self.assertNotRegex(masked(final), r"\bawait\b")
        gate = block(self.api, "func transcriptCopyIsCurrent(")
        self.assertIn("expiryKnown: fresh.expiryKnown, expiresAt: fresh.expires_at", gate)
        # Finite oracle: actor received just before E, UI resumes at/after E.
        receipt = ("nonce", "copy", "ticket", "session", "tenant")
        def may_handoff(authority, expected, known, expiry, now):
            return authority == expected and known and (expiry is None or now < expiry)
        self.assertTrue(may_handoff(receipt, receipt, True, 100, 99.99))
        for resumed_at in (100, 100.01, 101):
            self.assertFalse(may_handoff(receipt, receipt, True, 100, resumed_at))
        self.assertTrue(may_handoff(receipt, receipt, True, None, 101))
        self.assertFalse(may_handoff(receipt, receipt, False, None, 101))
        for field in range(len(receipt)):
            changed = list(receipt); changed[field] = "replaced"
            self.assertFalse(may_handoff(tuple(changed), receipt, True, None, 99))


class IOSExportFiniteReferenceTests(unittest.TestCase):
    def test_15_all_eight_urls_utf8_and_distinct_payload_digest(self):
        combinations = list(itertools.product(MIME, EDITIONS))
        self.assertEqual(len(combinations), 8)
        for fmt, edition in combinations:
            url = endpoint("s1", fmt, edition)
            self.assertEqual(parse_qs(urlsplit(url).query), {"format": [fmt], "edition": [edition]})
            body = ("廣東話 · " + fmt + " · " + edition).encode("utf-8")
            digest, size = payload(fmt, {"Content-Type": MIME[fmt] + "; charset=UTF-8", "X-Result-Version": VERSION, "Content-Length": str(len(body))}, [body[:2], body[2:]])
            self.assertEqual(size, len(body))
            self.assertNotEqual(digest, VERSION)
        for session, fmt, edition in (("../s1", "txt", "machine"), ("s?token=x", "txt", "reviewed"), ("s1", "pdf", "machine"), ("s1", "txt", "latest")):
            with self.assertRaises(ValueError):
                endpoint(session, fmt, edition)

    def test_16_finite_headers_reject_duplicate_values_charset_encoding_and_bad_hex(self):
        good = {"Content-Type": MIME["txt"], "X-Result-Version": VERSION}
        for change in ({"Content-Type": "application/json"}, {"Content-Type": "text/plain, text/plain"}, {"Content-Type": "text/plain;charset=latin1"}, {"Content-Type": "text/plain;charset=utf-8;charset=utf-8"},
                       {"X-Result-Version": "A" * 64}, {"X-Result-Version": VERSION + "," + VERSION}, {"X-Result-Version": "a" * 63}, {"Content-Length": "1, 1"}, {"Content-Length": "+1"}, {"Content-Length": str(MAX_BYTES + 1)}, {"Content-Encoding": "gzip"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                payload("txt", {**good, **change}, [b"a"])
        payload("txt", {**good, "Content-Type": 'text/plain; charset="utf-8"'}, [b"a"])

    def test_17_incremental_exact_budget_length_and_strict_utf8(self):
        headers = {"Content-Type": MIME["txt"], "X-Result-Version": VERSION}
        self.assertEqual(payload("txt", headers, [b"a" * MAX_BYTES])[1], MAX_BYTES)
        for chunks in ([b"a" * MAX_BYTES, b"b"], [b"\xff"], [b"\xed\xa0\x80"], [b"\xc3"]):
            with self.assertRaises(ValueError):
                payload("txt", headers, chunks)
        with self.assertRaises(ValueError):
            payload("txt", {**headers, "Content-Length": "2"}, [b"a"])
        self.assertEqual(payload("txt", {**headers, "Content-Length": "0"}, [b""])[1], 0)

    def test_18_completed_export_without_capture_and_legacy_fail_closed(self):
        row = permitted()
        authorize(row)
        authorize(permitted(expires_at=101))
        for key in ("expires_at", "permissions", "completed", "state", "version"):
            bad = row.copy(); bad.pop(key)
            with self.assertRaises(ValueError):
                authorize(bad)
        for patch in ({"expires_at": 100}, {"expires_at": 99}, {"expires_at": False}, {"expires_at": float("inf")}, {"id": "other"}, {"tenant_id": "other"}, {"version": True}, {"permissions": {"read": True, "export": False}}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                authorize({**row, **patch})

    def test_19_current_401_beats_cancel_but_old_identity_cannot_logout_new(self):
        state = ExportOracle(); old = state.begin(); state.cancel()
        self.assertEqual(state.receive(old, 401), "login_required")
        self.assertIsNone(state.identity)
        state = ExportOracle(); old = state.begin(); state.identity = ("B", "s2", "t2"); newer = state.begin()
        self.assertEqual(state.receive(old, 401), "stale")
        self.assertEqual(state.identity, ("B", "s2", "t2"))
        self.assertEqual(state.busy, newer)

    def test_20_stale_success_catch_release_and_callback_never_clear_new_receipt(self):
        state = ExportOracle(); old = state.begin(); new = state.begin()
        self.assertEqual(state.receive(new), "prepared")
        self.assertEqual(state.receive(old), "cancelled")
        state.release(old); state.complete(old)
        self.assertEqual(state.receipt, new)
        self.assertEqual(state.busy, new)
        state.cancel()
        self.assertEqual(state.receive(new), "cancelled")
        self.assertIsNone(state.receipt)

    def test_21_explicit_save_fresh_rights_temp_cleanup_and_irreversible_provider_copy(self):
        state = ExportOracle(); ticket = state.begin(); state.receive(ticket)
        self.assertIsNone(state.owned)  # Prepare never materializes a file.
        self.assertFalse(state.save(ticket, permitted(), gesture=False))
        with self.assertRaises(ValueError):
            state.save(ticket, permitted(permissions={"read": True, "export": False}), gesture=True)
        self.assertIsNone(state.owned)
        self.assertTrue(state.save(ticket, permitted(), gesture=True))
        with self.assertRaises(ValueError):
            state.handoff(ticket, permitted(expires_at=100))
        self.assertTrue(state.handoff(ticket, permitted()))
        state.complete(ticket)
        self.assertIsNone(state.owned)
        self.assertEqual(state.external_copies, [ticket])  # Outside app TTL/retention; no recall claim.


if __name__ == "__main__":
    unittest.main()
