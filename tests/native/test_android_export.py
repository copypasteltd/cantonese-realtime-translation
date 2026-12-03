"""Android export source assertions and independent Python requirement examples only.
No Kotlin parser/compiler, Gradle/SDK/device/app, ContentResolver/DocumentsContract,
actual file save, HTTP/socket, service, browser, audio, model, install or container.
The finite Python model does NOT execute or substitute for Kotlin/native evidence.
"""
from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"
API = (SRC / "NativeApi.kt").read_text(encoding="utf-8")
UI = (SRC / "MainActivity.kt").read_text(encoding="utf-8")
MODULE = (SRC / "TranscriptExport.kt").read_text(encoding="utf-8")
LIMIT = 8 * 1024 * 1024
MIME = dict(txt="text/plain", json="application/json", srt="application/x-subrip", vtt="text/vtt")


def block(text, marker):
    """Bounded comment/string masking and braces, NOT a Kotlin parser."""
    pattern = r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'"""
    code = re.sub(pattern, lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)
    opening = code.index("{", text.index(marker)); depth = 1
    for end in range(opening + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0: return text[opening + 1:end]
    raise AssertionError("unbalanced source block")


def headers(fields, fmt):
    def one(name, maximum, required=True):
        values = [v for k, v in fields if k.lower() == name.lower()]
        if not values and not required: return None
        if len(values) != 1 or type(values[0]) is not str or len(values[0]) > maximum or any(c in values[0] for c in ",\r\n"):
            raise ValueError("header")
        return values[0]
    version = one("X-Result-Version", 64)
    if not re.fullmatch(r"[0-9a-f]{64}", version): raise ValueError("version")
    parts = [v.strip().lower() for v in one("Content-Type", 128).split(";")]
    if parts[0] != MIME[fmt] or len(parts) > 2 or len(parts) == 2 and parts[1] not in ('charset=utf-8', 'charset="utf-8"'):
        raise ValueError("mime")
    raw = one("Content-Length", 20, False)
    if raw is not None and (not re.fullmatch(r"[0-9]+", raw) or int(raw) > LIMIT): raise ValueError("length")
    return version, None if raw is None else int(raw)


def bounded(chunks, declared=None, still_current=lambda: True):
    result = bytearray()
    for chunk in chunks:
        if not still_current(): raise ValueError("superseded")
        if len(chunk) > LIMIT - len(result): raise ValueError("size")
        result.extend(chunk)
    if declared is not None and declared != len(result): raise ValueError("length")
    bytes(result).decode("utf-8", "strict")
    return result


@dataclass(frozen=True, repr=False)
class Ticket:
    identity: tuple
    nonce: int
    fmt: str
    edition: str


class ExportRequirementModel:
    """Finite memory-only requirements model. No native calls or real document IO."""
    def __init__(self):
        self.identity = (1, "account-A", "tenant-A", "session-A")
        self.access = dict(read=True, export=True, expires_at=100, capture=False, control=False, completed=True)
        self.nonce = 0
        self.current = self.owner = self.payload = self.picker = None
        self.active = False; self.source_idle = True
        self.calls = []; self.writes = []; self.deletes = []; self.snapshot_count = 0

    def allowed(self, now=1):
        expiry = self.access.get("expires_at", "missing") if self.access is not None else "missing"
        valid_expiry = expiry is None or type(expiry) in (int, float) and math.isfinite(expiry) and 0 <= expiry <= 9007199254740991 and now < expiry
        return self.access is not None and self.access.get("read") is True and self.access.get("export") is True and valid_expiry

    def cancel(self, ticket=None):
        if ticket is not None and ticket != self.current: return
        self.nonce += 1
        if self.payload is not None: self.payload[:] = bytes(len(self.payload))
        self.payload = self.current = self.owner = None

    def replace(self, tenant="tenant-B", sid="session-B"):
        self.cancel()
        self.identity = (self.identity[0] + 1, "account-B", tenant, sid)
        self.access = dict(read=True, export=True, expires_at=100)

    def begin(self, fmt="txt", edition="machine", now=1):
        if fmt not in MIME or edition not in ("machine", "reviewed") or self.active or not self.source_idle or not self.allowed(now): raise ValueError("gate")
        self.cancel(); self.current = self.owner = Ticket(self.identity, self.nonce, fmt, edition)
        self.snapshot_count += 1
        self.calls.append(("GET", "/v1/sessions/" + self.identity[3]))
        self.calls.append(("GET", "/v1/sessions/" + self.identity[3] + "/transcript/export?format=" + fmt + "&edition=" + edition))
        return self.current

    def current_ticket(self, ticket):
        return self.identity == ticket.identity and self.current == ticket and self.nonce == ticket.nonce

    def receive(self, ticket, status=200, chunks=(b"synthetic caption\n",), now=1):
        if self.identity != ticket.identity: return False
        if status == 401:
            self.cancel(); self.identity = (self.identity[0] + 1, None, None, None); self.access = None; return False
        if not self.current_ticket(ticket): return False
        if status != 200:
            self.cancel()
            if status == 403:
                self.identity = (*self.identity[:2], None, None); self.access = None
            elif status in (404, 410):
                self.identity = (*self.identity[:3], None); self.access = None
            return False
        payload = bounded(chunks, still_current=lambda: self.current_ticket(ticket))
        self.snapshot_count += 1
        if not self.allowed(now): return False
        self.payload = payload; return True

    def choose(self, ticket, request_code=40000):
        if not self.current_ticket(ticket) or self.payload is None: raise ValueError("receipt")
        self.picker = (request_code, ticket)
        return self.picker

    def result(self, original, uri="content://provider/document/new", *, ok=True, write_grant=True, document=True, now=1, fail_write=False):
        if original != self.picker: return False
        self.picker = None
        owned_new = ok and write_grant and document and uri.startswith("content://")
        if not owned_new: return False
        ticket = original[1]
        if not self.current_ticket(ticket): self.deletes.append(uri); return False
        self.snapshot_count += 1
        if not self.allowed(now) or self.active or not self.source_idle:
            self.deletes.append(uri); self.cancel(); return False
        if fail_write:
            self.deletes.append(uri); self.cancel(); return False
        self.writes.append((uri, bytes(self.payload))); self.cancel(); return True

    def release(self, ticket):
        if self.owner == ticket: self.owner = None


class AndroidExportTests(unittest.TestCase):
    def ordered(self, text, *parts):
        offset = 0
        for part in parts:
            found = text.find(part, offset)
            self.assertNotEqual(found, -1, "missing/out-of-order: " + part); offset = found + len(part)

    def test_01_eight_closed_enum_combinations_and_safe_query(self):
        for fmt, mime in MIME.items():
            self.assertIn('("' + fmt + '", "' + mime + '")', MODULE)
            for edition in ("machine", "reviewed"):
                model = ExportRequirementModel(); ticket = model.begin(fmt, edition)
                self.assertTrue(model.receive(ticket)); self.assertEqual(model.calls[1][1], "/v1/sessions/session-A/transcript/export?format=" + fmt + "&edition=" + edition)
        for bad in ("txt&token=x", "../txt", "TXT", ""):
            with self.assertRaises(ValueError): ExportRequirementModel().begin(bad)
        request = block(API, "private fun makeExportRequest(")
        for token in ('validId(operation.sessionId)', '"?format=" + operation.format.query + "&edition=" + operation.edition.query', '.get()', 'url.scheme == origin.scheme', 'url.host == origin.host', 'url.port == origin.port'):
            self.assertIn(token, request)
        self.assertNotIn('"Idempotency-Key"', request)

    def test_02_generic_request_and_creation_idempotency_are_not_export_transport(self):
        helper = block(API, "private fun performRequest(")
        for forbidden in ("403", "TranscriptExport", "transcript/export", "edition", "format="): self.assertNotIn(forbidden, helper)
        for token in ('path == "/v1/sessions"', 'validIdempotencyKey(idempotencyKey)', 'if (authenticated && response.code == 401)', 'if (bearer == token) logout()'): self.assertIn(token, helper)
        for marker in ("fun createSession(", "fun createTrack("):
            body = block(API, marker)
            for token in ('old.body == requestedBody', 'old.identity.token == bearer', 'requireReplayAvailable(operation)'): self.assertIn(token, body)
        for token in ('followRedirects(false)', 'followSslRedirects(false)', 'retryOnConnectionFailure(false)'): self.assertIn(token, API)

    def test_03_permission_explicit_expiry_not_capture_control_or_completed(self):
        requirement = API[API.index('private fun requireExportAccess('):API.index('fun exportTranscript(')]
        self.assertIn('value.has("expires_at")', requirement)
        self.assertIn('DirectoryMetadata.selected(value, context.operation.tenantId, context.operation.sessionId)', requirement)
        gate = MODULE[MODULE.index('fun mayExport('):MODULE.index('// Incremental byte cap')]
        for token in ('access.id == sid', 'access.tenantId == tenant', 'summary.permissions.read', 'summary.permissions.export', 'now < access.expiresAt'): self.assertIn(token, gate)
        for token in ('.capture', '.control', '.completed', 'capabilities'): self.assertNotIn(token, gate)
        for field in ('read', 'export'):
            model = ExportRequirementModel(); model.access[field] = False
            with self.assertRaises(ValueError): model.begin()
        for bad in ('missing', True, float('nan'), -1, 1):
            model = ExportRequirementModel()
            if bad == 'missing': del model.access['expires_at']
            else: model.access['expires_at'] = bad
            with self.assertRaises(ValueError): model.begin(now=1)
        model = ExportRequirementModel(); model.access['expires_at'] = None; model.begin()

    def test_04_fresh_snapshot_before_get_after_body_and_before_commit(self):
        export = block(API, 'fun exportTranscript(')
        self.ordered(export, 'val before = exportAuthorizationSnapshot(context)', 'performExportRead(context, makeExportRequest(context, snapshot = false)', 'TranscriptExport.validateUtf8(bytes)', 'val after = exportAuthorizationSnapshot(context)', 'requireExportCurrent(context)', 'exportReceipt = receipt')
        callback = block(UI, 'override fun onActivityResult(')
        self.ordered(callback, 'ticket.api.authorizeExportCopy(request.receipt)', 'check(NativeAccount.pickerCurrent(request))', 'NativeAccount.saveExportCopy(')
        model = ExportRequirementModel(); ticket = model.begin(); model.receive(ticket); chosen = model.choose(ticket)
        self.assertTrue(model.result(chosen)); self.assertEqual(model.snapshot_count, 3)
        model = ExportRequirementModel(); ticket = model.begin(); model.receive(ticket); chosen = model.choose(ticket); model.access['export'] = False
        self.assertFalse(model.result(chosen)); self.assertFalse(model.writes)

    def test_05_current_401_before_cancel_and_old_identity_cannot_clear_new(self):
        body = block(API, 'private fun performExportRead(')
        after = body[body.index('execute().use'):]
        self.ordered(after, 'requireExportIdentity(context)', 'response.code == 401', 'logout()', 'throw HTTPRejected(401)', 'requireExportCurrent(context)', 'response.code != 200')
        identity = block(API, 'private fun requireCurrent(')
        for token in ('identityGeneration == identity.generation', 'bearer == identity.token', 'sessionId == identity.session'): self.assertIn(token, identity)
        failure = block(API, 'fun exportFailure(')
        self.ordered(failure, 'if (!accountMatches(scope)) return false', 'rejected?.status == 401', 'exportClearedGeneration == scope.apiGeneration + 1', 'api = null', 'if (!exportCurrent(ticket)) return false')
        model = ExportRequirementModel(); old = model.begin(); model.cancel(); model.receive(old, 401); self.assertIsNone(model.access)
        model = ExportRequirementModel(); old = model.begin(); model.replace(); new_identity = model.identity; model.receive(old, 401); self.assertEqual(model.identity, new_identity)

    def test_06_independent_nonce_rechecked_execute_each_read_and_receipt(self):
        self.assertIn('internal val nonce: UUID = UUID.randomUUID()', MODULE)
        guard = block(API, 'private fun requireExportCurrent(')
        for token in ('requireExportIdentity(context)', 'exportContext === context', 'operation?.nonce == context.operation.nonce', '!context.operation.cancelled.get()'): self.assertIn(token, guard)
        read = block(MODULE, 'fun readBody(')
        self.ordered(read, 'val read = input.read(chunk)', 'checkCurrent()', 'require(read <= maximum - count)', 'System.arraycopy', 'checkCurrent()', 'return buffer.copyOf(count)')
        self.assertGreaterEqual(block(API, 'private fun performExportRead(').count('requireExportCurrent(context)'), 4)
        model = ExportRequirementModel(); old = model.begin(); model.cancel(); self.assertFalse(model.receive(old)); self.assertIsNone(model.payload)

    def test_07_exact_single_mime_charset_and_lowerhex_version(self):
        self.assertIn('val values = headers.values(name)', MODULE)
        self.assertIn('values.size <= 1 && (!required || values.size == 1)', MODULE)
        self.assertIn('Regex("[0-9a-f]{64}").matches(version)', MODULE)
        base = [('X-Result-Version', 'a' * 64), ('Content-Type', MIME['txt'])]
        headers(base, 'txt'); headers([base[0], ('Content-Type', 'TEXT/PLAIN; CHARSET="UTF-8"')], 'txt')
        for value in ('A'*64, 'a'*63, 'a'*65, ' '+ 'a'*64, 'a'*64 + ',b'):
            with self.assertRaises(ValueError): headers([(base[0][0], value), base[1]], 'txt')
        for fields in (base + [('x-result-version', 'a'*64)], base + [('Content-Type', MIME['txt'])], [base[0], ('Content-Type', 'text/plain;charset=latin1')], [base[0], ('Content-Type', 'text/plain;unknown=x')]):
            with self.assertRaises(ValueError): headers(fields, 'txt')

    def test_08_content_length_optional_actual_match_and_stream_cap(self):
        base = [('X-Result-Version', 'a'*64), ('Content-Type', MIME['txt'])]
        self.assertIsNone(headers(base, 'txt')[1]); self.assertEqual(headers(base + [('Content-Length', str(LIMIT))], 'txt')[1], LIMIT)
        for raw in ('-1', '1,2', '1 ', str(LIMIT+1), '9'*20):
            with self.assertRaises(ValueError): headers(base + [('Content-Length', raw)], 'txt')
        self.assertEqual(len(bounded((b'a'*LIMIT,), LIMIT)), LIMIT)
        for chunks, count in (((b'a'*LIMIT, b'b'), None), ((b'a',), 0), ((b'a',), 2)):
            with self.assertRaises(ValueError): bounded(chunks, count)
        for token in ('8 * 1024 * 1024', 'declaredLength == count.toLong()', 'reportedLength == count.toLong()', 'ByteArray(8192)', 'maximum - count'): self.assertIn(token, MODULE)
        self.assertIn('.header("Accept-Encoding", "identity")', API)

    def test_09_strict_utf8_decoder_report_without_raw_text_preview(self):
        body = block(MODULE, 'fun validateUtf8(')
        for token in ('Charsets.UTF_8.newDecoder()', 'onMalformedInput(CodingErrorAction.REPORT)', 'onUnmappableCharacter(CodingErrorAction.REPORT)', 'decoder.decode(input, chars, true)', 'throwExceptionIfError()', 'chars.array()'): self.assertIn(token, body)
        self.assertEqual(bounded(('粵語'.encode(),)), '粵語'.encode())
        for payload in (b'\xff', b'\xc0\xaf', b'\xed\xa0\x80', b'\xf4\x90\x80\x80', b'\xe2\x82'):
            with self.assertRaises(UnicodeError): bounded((payload,))
        for forbidden in ('receipt.bytes', 'Content-Disposition', '.readBytes(', '.bytes()', 'Log.', 'println(', 'SharedPreferences', 'takePersistableUriPermission'):
            self.assertNotIn(forbidden, UI + MODULE)

    def test_10_receipt_single_bounded_payload_separate_sha_and_disposal(self):
        for token in ('private var bytes: ByteArray? = payload', 'payload.size <= TranscriptExport.MAX_BYTES', 'val resultVersion: String', 'val payloadSha256: String', 'MessageDigest.getInstance("SHA-256")', 'bytes = null; owned?.fill(0)'):
            self.assertIn(token, MODULE)
        model = ExportRequirementModel(); ticket = model.begin(); model.receive(ticket); owned = model.payload
        self.assertNotEqual(hashlib.sha256(owned).hexdigest(), 'a'*64); model.cancel(); self.assertTrue(all(b == 0 for b in owned))
        self.assertIn('Best-effort wipe', MODULE); self.assertIn('cannot be guaranteed zeroed', MODULE)

    def test_11_active_account_source_release_and_start_ticket_gates(self):
        self.assertIn('!active && !NativeState.active && NativeState.sourceIdle', API)
        begin = block(API, '@Synchronized fun beginExport(format: TranscriptFormat, edition: TranscriptEdition): NativeExportTicket')
        self.ordered(begin, 'NativeStartGate.cancel()', 'check(sourceIdleForExport())', 'clearAccountExportLocked()', 'value.beginExport(')
        start = block(UI, 'private fun permissionThenStart(')
        self.ordered(start, 'exportBusyOwner != null', '!NativeState.sourceIdle', 'cancelExport()', 'NativeStartGate.begin()')
        for field, value in (('active', True), ('source_idle', False)):
            model = ExportRequirementModel(); setattr(model, field, value)
            with self.assertRaises(ValueError): model.begin()
        self.assertIn('sourceIdleForExport()', block(API, 'fun saveExportCopy('))

    def test_12_synchronous_identity_switch_cancel_wipe_and_owned_busy_release(self):
        for marker in ('fun resetDirectory(', 'fun invalidateSession(', '@Synchronized fun logout('): self.assertIn('clearExportLocked()', block(API, marker))
        self.assertIn('clearAccountExportLocked()', block(API, 'private fun clearDirectory('))
        self.assertIn('clearAccountExportLocked()', block(API, 'fun claim('))
        self.ordered(block(UI, 'private fun request('), 'cancelExport()', 'val scope = try { begin() }', 'network.execute')
        self.assertIn('cancelExport()', block(UI, 'override fun onDestroy('))
        self.assertIn('if (exportBusyOwner === ticket) exportBusyOwner = null', UI)
        model = ExportRequirementModel(); old = model.begin(); new = model.begin('vtt', 'reviewed'); model.release(old)
        self.assertEqual(model.owner, new); model.cancel(old); self.assertEqual(model.current, new)

    def test_13_explicit_ui_no_background_export_or_autosave(self):
        for label in ('Pick format', 'Pick edition', 'Export', 'Save copy', 'Cancel export'): self.assertIn('exportControl("' + label + '")', UI)
        self.assertIn('private var exportFormat: TranscriptFormat? = null', UI)
        self.assertIn('private var exportEdition: TranscriptEdition? = null', UI)
        for token in ('metadata.byteCount', 'metadata.resultVersion', 'metadata.payloadSha256', 'Different digests'): self.assertIn(token, UI)
        for marker in ('override fun onResume(', 'override fun onPause(', 'private fun renderExport('):
            body = block(UI, marker)
            for forbidden in ('.exportTranscript(', '.authorizeExportCopy(', '.saveExportCopy('): self.assertNotIn(forbidden, body)

    def test_14_create_document_user_gesture_safe_extras_and_single_use_grant(self):
        picker = block(UI, 'private fun saveExportCopy(')
        for token in ('Intent(Intent.ACTION_CREATE_DOCUMENT)', 'Intent.CATEGORY_OPENABLE', 'request.metadata.format.mime', 'putExtra(Intent.EXTRA_TITLE, request.metadata.defaultFileName)', 'startActivityForResult(intent, code)'): self.assertIn(token, picker)
        self.assertEqual(picker.count('putExtra('), 1)
        for forbidden in ('ACTION_OPEN_DOCUMENT', 'takePersistableUriPermission', 'FLAG_GRANT_PERSISTABLE_URI_PERMISSION', 'MANAGE_EXTERNAL_STORAGE', 'WRITE_EXTERNAL_STORAGE', 'file://'):
            self.assertNotIn(forbidden, UI)
        self.assertIn('revokeUriPermission(uri,', MODULE)
        self.assertIn('"transcript-" + DirectoryMetadata.id(sid)', MODULE)

    def test_15_only_original_result_ok_document_capability_no_arbitrary_uri(self):
        callback = block(UI, 'override fun onActivityResult(')
        self.ordered(callback, 'pickerRequests.remove(code) ?: return', 'val ticket = request.ticket', 'fromCreateDocument(this, request, resultCode, data)', 'exportTicket !== ticket', '!NativeAccount.pickerCurrent(request)', 'return // Late activity result', 'network.execute', 'authorizeExportCopy(')
        capability = block(MODULE, 'fun fromCreateDocument(')
        for token in ('resultCode != Activity.RESULT_OK', 'request.consumed.compareAndSet(false, true)', 'uri.scheme != "content"', 'DocumentsContract.isDocumentUri', 'DocumentsContract.isTreeUri', 'Intent.FLAG_GRANT_WRITE_URI_PERMISSION'): self.assertIn(token, capability)
        for ok, grant, uri in ((False, True, 'content://p/document/n'), (True, False, 'content://p/document/n'), (True, True, 'file:///x')):
            model = ExportRequirementModel(); ticket = model.begin(); model.receive(ticket); picker = model.choose(ticket)
            self.assertFalse(model.result(picker, uri, ok=ok, write_grant=grant)); self.assertFalse(model.writes); self.assertFalse(model.deletes)

    def test_16_late_picker_identity_nonce_cancel_cannot_write_new_receipt(self):
        for change in ('cancel', 'replace', 'new'):
            model = ExportRequirementModel(); old = model.begin(); model.receive(old); picker = model.choose(old)
            if change == 'cancel': model.cancel()
            elif change == 'replace': model.replace()
            else: model.begin('vtt', 'reviewed')
            current = model.current; self.assertFalse(model.result(picker)); self.assertFalse(model.writes); self.assertEqual(model.current, current)
        self.assertIn('Preserve pending request-code -> ORIGINAL ticket mappings', UI)
        self.assertIn('exportContext?.operation?.nonce == context.operation.nonce', API)

    def test_17_provider_selected_not_local_only_and_outside_ttl_truthful(self):
        for token in ('OS documents provider', 'remote/cloud', 'outside server TTL', 'atomicity', 'unconfirmed'):
            self.assertIn(token, UI)
        self.assertIn('Provider-selected may include remote/cloud storage', MODULE)
        for forbidden in ('FileOutputStream', 'getExternalStorageDirectory', 'getFilesDir()', 'uri.path', '.canonicalPath', 'java.io.File('): self.assertNotIn(forbidden, MODULE + UI)
        model = ExportRequirementModel(); ticket = model.begin(); model.receive(ticket); picker = model.choose(ticket)
        self.assertTrue(model.result(picker, 'content://cloud/document/new')); self.assertEqual(len(model.writes), 1)

    def test_18_final_monitor_same_owns_then_open_write_no_network(self):
        commit = block(API, 'fun saveExportCopy(')
        self.ordered(commit, 'pickerCurrent(request)', 'sourceIdleForExport()', 'document.belongsTo(request)', 'commitExportCopy(')
        api_commit = block(API, 'fun commitExportCopy(')
        self.ordered(api_commit, 'validateExportReceiptLocked(receipt)', 'authorization.receipt === receipt', 'requireExportAccess(operation, authorization.access)', 'document.writeNewCopy(context, request)')
        for token in ('.execute(', 'performExportRead(', 'exportAuthorizationSnapshot(', 'network.', 'await '): self.assertNotIn(token, commit + api_commit)
        account = block(API, 'object NativeAccount')
        self.assertNotRegex(account, r'\.execute\(|execute\(\)\.use|\.snapshot\(\)|\.workspaces\(|\.selectSession\(')
        document = block(MODULE, 'internal fun writeNewCopy(')
        self.ordered(document, 'belongsTo(expected)', 'openOutputStream(uri, "w")', 'request.receipt.writeTo(it)', 'complete = true', 'finish(context, deleteOwnNewDocument = !complete)')
        self.assertNotIn('"wt"', MODULE)
        cancel = block(API, 'fun cancelExport(ticket: NativeExportTicket?')
        self.ordered(cancel, 'cancelled?.set(true)', 'synchronized(this)')

    def test_19_failure_cleanup_only_generated_document_and_revocation_scope(self):
        self.assertIn('class TranscriptCreatedDocument private constructor', MODULE)
        self.assertEqual(MODULE.count('DocumentsContract.deleteDocument('), 1)
        cleanup = block(MODULE, 'private fun finish(')
        self.ordered(cleanup, 'finished.compareAndSet(false, true)', 'if (deleteOwnNewDocument)', 'DocumentsContract.deleteDocument(context.contentResolver, uri)')
        for status in (403, 404, 410, 500):
            model = ExportRequirementModel(); ticket = model.begin(); self.assertFalse(model.receive(ticket, status)); self.assertFalse(model.writes)
            if status == 403: self.assertIsNone(model.identity[2])
            if status in (404, 410): self.assertEqual(model.identity[2], 'tenant-A'); self.assertIsNone(model.identity[3])
        model = ExportRequirementModel(); ticket = model.begin(); model.receive(ticket); picker = model.choose(ticket)
        self.assertFalse(model.result(picker, fail_write=True)); self.assertFalse(model.writes); self.assertEqual(model.deletes, ['content://provider/document/new'])

    def test_20_postdownload_expiry_source_revocation_and_fake_python_boundary(self):
        for change in ('expiry', 'source', 'read', 'export'):
            model = ExportRequirementModel(); ticket = model.begin(); model.receive(ticket); picker = model.choose(ticket)
            if change == 'expiry': model.access['expires_at'] = 1
            elif change == 'source': model.source_idle = False
            else: model.access[change] = False
            self.assertFalse(model.result(picker)); self.assertFalse(model.writes)
        for token in ('best-effort', 'No persisted grant', 'OS copies', 'new-document contract'):
            self.assertIn(token.lower(), MODULE.lower())
        for forbidden in ('apps/windows', 'apps/macos', 'apps/ios', 'apps/web', 'HttpLoggingInterceptor', '?token='):
            self.assertNotIn(forbidden, MODULE + API + UI)


if __name__ == '__main__': unittest.main(verbosity=2)
