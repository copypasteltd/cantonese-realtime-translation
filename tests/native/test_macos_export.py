"""Offline source assertions and independent Python examples, not Swift execution.
No Swift/JSONDecoder/compiler/native SDK, services, browser, audio, models, app,
container or installation is exercised. References do not establish native runtime.
"""
from pathlib import Path
import hashlib
import plistlib
import re
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "apps/macos/Sources"
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
MODEL = (SRC / "WorkspaceModel.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")
EXPORT = (SRC / "TranscriptExport.swift").read_text(encoding="utf-8")
LIMIT = 8 * 1024 * 1024
MIME = dict(txt="text/plain", json="application/json", srt="application/x-subrip", vtt="text/vtt")


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


def headers(fields, fmt):
    def one(name, maximum, required=True):
        values = [v for k, v in fields if k.lower() == name.lower()]
        if not values and not required:
            return None
        if len(values) != 1 or type(values[0]) is not str or len(values[0].encode()) > maximum or any(c in values[0] for c in ",\r\n"):
            raise ValueError("header")
        return values[0]
    version = one("X-Result-Version", 64)
    if re.fullmatch(r"[a-f0-9]{64}", version) is None:
        raise ValueError("version")
    kind = [s.strip().lower() for s in one("Content-Type", 128).split(";")]
    if kind[0] != MIME[fmt] or len(kind) > 2 or len(kind) == 2 and kind[1] not in ('charset=utf-8', 'charset="utf-8"'):
        raise ValueError("type")
    length = one("Content-Length", 20, False)
    if length is not None and (re.fullmatch(r"[0-9]+", length) is None or int(length) > LIMIT):
        raise ValueError("length")
    return version


def bounded(chunks):
    data = bytearray()
    for chunk in chunks:
        if len(chunk) > LIMIT - len(data):
            raise ValueError("size")
        data.extend(chunk)
    bytes(data).decode("utf-8", "strict")
    return bytes(data)


def local_path(path, fmt):
    if not path.startswith("/") or path.startswith("//") or any(c in path for c in "\\:") or len(path.encode()) > 4096:
        raise ValueError("path")
    if any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in path) or any(c in {".", ".."} for c in path.split("/")):
        raise ValueError("path")
    if not path.endswith("." + fmt) or path.startswith("/dev/"):
        raise ValueError("extension")
    return path


class MacExportTests(unittest.TestCase):
    def ordered(self, text, *parts):
        cursor = 0
        for part in parts:
            found = text.find(part, cursor)
            self.assertNotEqual(found, -1, part)
            cursor = found + len(part)

    def test_01_eight_whitelisted_combinations(self):
        self.assertIn("case txt, json, srt, vtt", EXPORT)
        self.assertIn("case machine, reviewed", EXPORT)
        for fmt in MIME:
            for edition in ("machine", "reviewed"):
                self.assertEqual(headers([("X-Result-Version", "a" * 64), ("Content-Type", MIME[fmt])], fmt), "a" * 64)
        for value in MIME.values():
            self.assertIn(value, EXPORT)

    def test_02_export_has_dedicated_same_origin_query(self):
        request = section(API, "private func makeExportRequest", "@available(macOS 12.0")
        for item in ('URLComponents(url: origin.url', 'URLQueryItem(name: "format"', 'URLQueryItem(name: "edition"', 'url.scheme == origin.url.scheme', 'url.host == origin.url.host', 'url.port == origin.url.port', 'request.httpMethod = "GET"'):
            self.assertIn(item, request)
        self.assertNotIn('"Idempotency-Key"', request)
        self.assertIn('!path.contains("?")', section(API, "private func makeRequest", "// One HTTP attempt only"))

    def test_03_streaming_bound_and_no_retry(self):
        operation = section(API, "func exportTranscript(format:", "func validateExportReceipt")
        self.assertEqual(operation.count("transport.bytes(for: request)"), 1)
        self.assertNotIn("data(for:", operation)
        self.ordered(operation, "for try await byte in bytes", "checkExportIdentity", "data.count < TranscriptExportValidation.maximumBytes", "data.append(byte)")
        self.assertIn("data.reserveCapacity", operation)
        self.assertIn("8 * 1024 * 1024", EXPORT)
        self.assertNotIn("Task.sleep", operation)

    def test_04_shared_ephemeral_transport(self):
        for item in ("URLSessionConfiguration.ephemeral", "c.httpShouldSetCookies = false", "c.httpCookieStorage = nil", "c.urlCache = nil", "c.timeoutIntervalForResource = 20", "completionHandler(nil)"):
            self.assertIn(item, API)
        self.assertEqual(API.count("URLSession(configuration:"), 1)

    def test_05_fresh_snapshot_before_get_and_publication(self):
        operation = section(API, "func exportTranscript(format:", "func validateExportReceipt")
        self.ordered(operation, "let before = try await snapshot()", "requireExport(before", "transport.bytes(for:", "let after = try await snapshot()", "requireExport(after", "exportReceipt = receipt")
        permission = section(API, "private func requireExport", "private func makeExportRequest")
        for item in ("snapshot.expiryKnown", "permissions?.read == true", "permissions?.export == true", "!snapshot.expired", "validateScope"):
            self.assertIn(item, permission)
        for forbidden in (".capture", ".control", ".completed", ".partial", "capabilities"):
            self.assertNotIn(forbidden, permission)

    def test_06_current_401_before_cancel_old_identity_first(self):
        operation = section(API, "let (bytes, response)", "let version = try TranscriptExportValidation.headers")
        self.ordered(operation, "ticket == generation", "bearer == token", "response.statusCode == 401", "resetCredentials()", "throw NativeFailure.loginRequired", "Task.checkCancellation()", "serial == exportRequestSerial")
        for status, code in ((403, "export_forbidden"), (404, "export_not_found"), (410, "export_gone")):
            self.assertIn(f'NativeFailure.rejected({status}, "{code}")', operation)
        self.assertNotIn("JSON", operation)

    def test_07_cancel_result_nonce_and_scope_cleanup(self):
        self.assertIn("exportRequestSerial = UUID()", API)
        self.assertIn("if ticket == generation, serial == exportRequestSerial", API)
        self.assertGreaterEqual(API.count("guard serial == exportRequestSerial"), 5)
        reset = section(API, "private func resetCredentials()", "func clearCredentials()")
        clear = section(API, "func clearSelectedSession()", "func invalidateDirectory()")
        self.assertIn("clearExportReceipt()", reset + clear)
        self.assertIn("case .rejected(403, _): invalidateDirectory()", API)
        self.assertIn("case .rejected(404, _), .rejected(410, _): clearSelectedSession()", API)

    def test_08_single_exact_version_header(self):
        valid = [("X-Result-Version", "a" * 64), ("Content-Type", MIME["txt"])]
        for bad in ("A" * 64, "a" * 63, "a" * 65, " " + "a" * 64, "a" * 64 + "," + "b" * 64):
            with self.assertRaises(ValueError): headers([(valid[0][0], bad), valid[1]], "txt")
        with self.assertRaises(ValueError): headers(valid + [("x-result-version", "a" * 64)], "txt")
        self.assertIn("response.allHeaderFields.filter", EXPORT)
        self.assertIn("fields.count <= 1", EXPORT)

    def test_09_case_insensitive_utf8_charset_and_exact_mime(self):
        for fmt, mime in MIME.items():
            headers([("X-Result-Version", "0" * 64), ("Content-Type", mime.upper() + "; CHARSET=UTF-8")], fmt)
            for bad in (mime + ";charset=latin1", "application/octet-stream", mime + ";charset=utf-8;extra=x"):
                with self.assertRaises(ValueError): headers([("X-Result-Version", "0" * 64), ("Content-Type", bad)], fmt)

    def test_10_optional_content_length_and_actual_length(self):
        base = [("X-Result-Version", "1" * 64), ("Content-Type", MIME["json"])]
        headers(base, "json")
        headers(base + [("Content-Length", str(LIMIT))], "json")
        for bad in (str(LIMIT + 1), "-1", "1,2", "1 "):
            with self.assertRaises(ValueError): headers(base + [("Content-Length", bad)], "json")
        self.assertIn("declaredLength == nil || declaredLength == data.count", API)
        self.assertIn("response.expectedContentLength <= Int64(maximumBytes)", EXPORT)

    def test_11_strict_actual_utf8_and_bounded_bytes(self):
        self.assertEqual(bounded(["粵".encode(), "語".encode()]), "粵語".encode())
        for bad in (b"\xff", b"\xc0\xaf", b"\xed\xa0\x80", b"\xe2\x82"):
            with self.assertRaises(UnicodeError): bounded([bad])
        self.assertEqual(len(bounded([b"a" * LIMIT])), LIMIT)
        with self.assertRaises(ValueError): bounded([b"a" * LIMIT, b"b"])
        self.assertIn("String(data: data, encoding: .utf8) != nil", API + EXPORT)

    def test_12_server_version_is_not_payload_digest(self):
        payload = b"hello\n"
        self.assertNotEqual(hashlib.sha256(payload).hexdigest(), "a" * 64)
        for item in ("import CryptoKit", "SHA256.hash(data: data)", "let serverVersion: String", "let localSHA256: String", "let byteCount: Int", "let data: Data"):
            self.assertIn(item, EXPORT)
        self.assertNotIn("Codable", EXPORT)

    def test_13_metadata_only_ui_and_no_background_export(self):
        view = section(APP, 'Section("Transcript export', 'Section("3 ·')
        for item in ('Picker("Format"', 'Picker("Edition"', 'Button("Export")', 'Button("Save copy")', 'Button("Cancel export")', "receipt.serverVersion", "receipt.localSHA256", "receipt.byteCount"):
            self.assertIn(item, view)
        for forbidden in ("receipt.data", "receipt.title", "receipt.path", "Content-Disposition"):
            self.assertNotIn(forbidden, APP + EXPORT)
        polling = section(MODEL, "private func startPolling", "func cancelExport")
        self.assertNotIn("exportTranscript", polling)

    def test_14_busy_capture_release_gates_not_control(self):
        gate = section(MODEL, "var canExport:", "var canCompleteSession:")
        for item in ("permissions?.read == true", "permissions?.export == true", "!busy", "!active", "!capture.releasePending"):
            self.assertIn(item, gate)
        for item in (".completed", ".control", ".capture =="):
            self.assertNotIn(item, gate)
        self.assertIn("exportBusyOwner == busyTicket", MODEL)
        self.assertIn("identity == identityGeneration, api === owner, exportBusyOwner", MODEL)
        self.ordered(section(MODEL, "func start()", "func stop(reason:"), "guard canStart", "cancelExport()", "starting = true", "startupTask = Task")

    def test_15_scope_clear_cancels_synchronously(self):
        clear = section(MODEL, "private func clearPrivateSnapshot", "private func stopOwnSources")
        self.ordered(clear, "cancelExport()", "identityGeneration = UUID()", "snapshot = nil")
        cancel = section(MODEL, "func cancelExport()", "private func ownsExport")
        self.ordered(cancel, "exportSerial &+= 1", "exportTask?.cancel()", "cancelExportPanel?()", "clearExportReceipt()", "exportMetadata = nil")
        for first, last in (("func logout()", "func close()"), ("func close()", "// Window/app termination")):
            self.assertIn("clearPrivateSnapshot()", section(MODEL, first, last))

    def test_16_authority_ui_precedes_result_serial(self):
        failure = section(MODEL, "private func exportFailure", "func exportTranscript()")
        self.ordered(failure, "guard owns(owner", "case .loginRequired, .rejected(401", "handleFailure", "guard ownsExport")
        operation = section(MODEL, "func saveExportCopy(choose:", "func start()")
        self.ordered(operation, "validateExportReceipt", "await choose(metadata)", "guard ownsExport", "await owner.authorizeExportCopy", "guard ownsExport", "try owner.saveExportCopy")

    def test_17_explicit_panel_safe_basename_cancel_no_file(self):
        panel = section(APP, "private func saveExportCopy()", "var body: some View")
        self.assertIn("NSSavePanel()", panel)
        self.assertIn("metadata.safeBasename", panel)
        self.assertIn("response == .OK ? panel.url : nil", panel)
        self.assertIn("panel.cancel(nil)", panel)
        self.assertIn('"transcript-" + sessionID + "-" + edition.rawValue', EXPORT)
        self.assertNotIn("write(", panel)

    def test_18_final_exclusive_commit_no_await(self):
        commit = section(API, "func saveExportCopy(to", "func logout() async")
        self.ordered(commit, "defer { clearExportReceipt() }", "validateExportReceipt", "exportCopyAuthorization?.receiptID", "requireExport(authorization", "TranscriptExportValidation.destination", "Task.checkCancellation", ".write(to: destination, options: [.withoutOverwriting])")
        self.assertNotIn("await", commit)
        self.assertNotIn(".atomic", commit)
        self.assertIn("@MainActor final class NativeAPI", API)

    def test_19_local_paths_extension_and_ancestors(self):
        self.assertEqual(local_path("/Users/person/transcript.txt", "txt"), "/Users/person/transcript.txt")
        for bad in ("relative.txt", "//host/x.txt", "C:\\x.txt", "/tmp/a.txt:stream", "/tmp/../a.txt", "/tmp/a\x00.txt", "/tmp/a\u202e.txt", "/tmp/a.json", "/dev/nul.txt"):
            with self.assertRaises(ValueError): local_path(bad, "txt")
        for item in ("url.isFileURL", "url.host == nil", ".isSymbolicLinkKey", ".isAliasFileKey", ".volumeIsLocalKey", "values.volumeIsLocal == true", "while true", "parent.deletingLastPathComponent()", "FileManager.default.fileExists", 'url.pathExtension == format.rawValue'):
            self.assertIn(item, EXPORT)
        self.assertIn("Ancestor replacement races remain possible", EXPORT)

    def test_20_receipt_lifecycle_before_panel_after_save(self):
        save = section(MODEL, "func saveExportCopy(choose:", "func start()")
        self.assertIn("owner.clearExportReceipt(); exportMetadata = nil", save)
        self.assertIn('guard let destination else { exportStatus = "Save cancelled', save)
        validation = section(API, "func validateExportReceipt", "func authorizeExportCopy")
        for item in ("receipt.generation == generation", "receipt.metadata.sessionID == sessionID", "receipt.metadata.tenantID == selectedWorkspaceID", "Date() < bearerExpires", "digest(receipt.data) == receipt.metadata.localSHA256"):
            self.assertIn(item, validation)
        for forbidden in ("print(", "UserDefaults", "JSONDecoder", "FileHandle"):
            self.assertNotIn(forbidden, EXPORT)

    def test_21_save_panel_has_only_user_selected_file_permission(self):
        entitlements = plistlib.loads((ROOT / "apps/macos/permissions.entitlements").read_bytes())
        self.assertIs(entitlements["com.apple.security.app-sandbox"], True)
        self.assertIs(entitlements["com.apple.security.files.user-selected.read-write"], True)
        for key in ("com.apple.security.files.all", "com.apple.security.files.downloads.read-write", "com.apple.security.files.home-relative-path.read-write"):
            self.assertNotIn(key, entitlements)
        build = (ROOT / "apps/macos/build.sh").read_text(encoding="utf-8")
        self.assertIn("--entitlements permissions.entitlements", build)


if __name__ == "__main__":
    unittest.main(verbosity=2)
