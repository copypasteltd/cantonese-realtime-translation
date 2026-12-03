"""Windows source assertions plus independent Python requirement model, NOT C# execution.
No .NET, compiler, native dialog/filesystem, HTTP, audio, browser, model or service runs.
"""
from pathlib import Path
import re
import unittest
from export_reference import ExportReference, MIMES

ROOT = Path(__file__).resolve().parents[2]
API = (ROOT / "apps/windows/Native/ApiClient.cs").read_text(encoding="utf-8")
UI = (ROOT / "apps/windows/MainWindow.cs").read_text(encoding="utf-8")
MODEL = (ROOT / "apps/windows/Native/TranscriptExport.cs").read_text(encoding="utf-8")
SERVER = (ROOT / "services/api/content.py").read_text(encoding="utf-8")


def section(source, first, last):
    start = source.index(first)
    return source[start:source.index(last, start + len(first))]


class WindowsExportSourceTests(unittest.TestCase):
    def ordered(self, source, *parts):
        offset = 0
        for part in parts:
            index = source.find(part, offset)
            self.assertNotEqual(index, -1, part)
            offset = index + len(part)

    def test_01_eight_combinations_actual_endpoint_and_mimes(self):
        self.assertIn('/v1/sessions/{sid}/transcript/export', SERVER)
        for key, mime in MIMES.items():
            self.assertIn('"' + key + '"', MODEL)
            self.assertIn('"' + mime + '"', MODEL)
        for value in ('"machine"', '"reviewed"', 'Enum.GetValues<TranscriptFormat>()', 'Enum.GetValues<TranscriptEdition>()'):
            self.assertIn(value, MODEL + UI)
        self.assertIn('/transcript/export?format={formatName}&edition={editionName}', API)

    def test_02_generic_request_still_query_free_and_401_legacy_unchanged(self):
        generic = section(API, 'private static HttpRequestMessage CreateRequest', '// No automatic retries')
        self.assertIn("path.Contains('?')", generic)
        core = section(API, 'private async Task<JsonElement> SendCoreAsync', 'private void CheckNotDisposed')
        self.ordered(core, 'CheckGeneration(ticket)', 'if (bearer != token)', 'ClearCredentialsLocked()', 'throw new InvalidOperationException("Login required; in-memory credentials cleared")')
        self.assertEqual(core.count('await http.SendAsync(request)'), 1)

    def test_03_fresh_read_export_only_rights_and_scope_capture(self):
        fresh = section(API, 'private async Task FreshSnapshotAsync', 'public async Task<TranscriptExportReceipt> ExportTranscriptAsync')
        self.assertIn('WorkspaceDirectory.ParseSelectedSession(document.RootElement, scope.Sid, scope.Tenant)', fresh)
        self.assertIn('TryGetProperty("expires_at"', fresh)
        gate = section(API, 'private void RequireExportRightsLocked', 'private void CheckExportResponse')
        self.assertIn('CheckExportScopeLocked(scope)', gate)
        self.assertIn('TranscriptExport.CanExport(selectedAccess)', gate)
        for value in ('Permissions.Read', 'Permissions.Export', 'ExpiresAt.Value'):
            self.assertIn(value, MODEL)
        self.ordered(fresh, 'body.Length + count > TranscriptExport.MaxBytes', 'JsonDocument.Parse(payload)')
        self.assertIn('scope.Serial != exportOperation', API)
        self.assertNotIn('Permissions.Capture', gate)
        self.assertNotIn('Permissions.Control', gate)
        self.assertNotIn('Metadata.Completed', gate)
        export = section(API, 'public async Task<TranscriptExportReceipt> ExportTranscriptAsync', 'public void RevalidateExportReceipt')
        self.ordered(export, 'CaptureExportScopeLocked()', 'await FreshSnapshotAsync(scope, cancellationToken)', 'new HttpRequestMessage(HttpMethod.Get', 'ResponseHeadersRead')
        self.assertIn('record ExportScope(Guid Generation, string Bearer, string Sid, string Tenant, long Serial)', API)

    def test_04_header_authority_precedes_cancel_status_and_body(self):
        check = section(API, 'private void CheckExportResponse', 'public async Task FreshSnapshotAsync')
        self.ordered(check, 'lock (stateGate)', 'CheckGeneration(scope.Generation)', 'bearer != scope.Bearer', 'HttpStatusCode.Unauthorized', 'ClearCredentialsLocked()', 'throw new ApiHttpException(401', 'if (!response.IsSuccessStatusCode)')
        export = section(API, 'public async Task<TranscriptExportReceipt> ExportTranscriptAsync', 'public void RevalidateExportReceipt')
        self.ordered(export, 'CreateLinkedTokenSource(cancellationToken)', 'CancelAfter(TimeSpan.FromSeconds(15))', 'ResponseHeadersRead, timeout.Token', 'CheckExportResponse(scope, response)', 'timeout.Token.ThrowIfCancellationRequested()', 'ValidateHeaders', 'ReadAsStreamAsync', 'ReadAsync', 'body.Length + count > TranscriptExport.MaxBytes', 'body.Write')

    def test_05_headers_utf8_and_private_receipt_distinct_hash(self):
        for value in ('MaxBytes = 8 * 1024 * 1024', 'UTF8Encoding StrictUtf8 = new(false, true)', 'StrictUtf8.GetCharCount(bytes)', 'DecoderFallbackException', 'Array.IndexOf(bytes, (byte)0)', 'charsets.Length > 1', 'StringComparison.OrdinalIgnoreCase', 'values.Length != 1', 'values[0].Length != 64', 'NumberStyles.None', 'parsed > MaxBytes'):
            self.assertIn(value, MODEL)
        for value in ('private byte[]? bytes', '(byte[])payload.Clone()', 'SHA256.HashData(bytes)', 'ResultVersion { get; }', 'PayloadSha256 { get; }', 'CryptographicOperations.ZeroMemory'):
            self.assertIn(value, MODEL)
        self.assertNotIn('Encoding.UTF8.GetString', MODEL + UI)
        self.assertNotIn('ContentDisposition', MODEL + API)

    def test_06_explicit_ui_cancel_no_auto_export_or_track_activity(self):
        self.assertIn('ActionButton("Export (save copy)", ExportTranscript)', UI)
        self.assertIn('ActionButton("Cancel export", () => { CancelExport();', UI)
        self.assertIn('!closing && !busy && !TracksBusy()', UI)
        gate = section(UI, 'private bool TracksBusy()', 'private async Task ExportTranscript()')
        self.assertIn('t.Source != null || t.Starting != null || t.StopTask != null', gate)
        cancel = section(UI, 'private void CancelExport()', 'private bool MatchesExportIdentity')
        self.ordered(cancel, 'exportSerial++', 'pending?.Cancel()', 'exportReceipt?.Dispose()', 'api?.DiscardExport()')
        self.assertNotIn('await ', cancel)
        clear = section(UI, 'private void ClearCaptionState()', 'private void DropLiveCaptions')
        self.ordered(clear, 'CancelExport()', 'uiIdentity = Guid.NewGuid()')
        self.assertIn('CancelExport();', section(UI, 'private async Task Start(', 'private Task Stop('))
        constructor = section(UI, 'public MainWindow()', 'private void AddTrack')
        self.assertNotIn('ExportTranscriptAsync(', constructor)

    def test_07_each_download_dialog_refresh_has_current_guard_before_write(self):
        export = section(UI, 'private async Task ExportTranscript()', 'private async Task Start(')
        self.ordered(export, 'new ExportTicket(client, uiIdentity, client.ScopeGeneration, tenant, sid, ++exportSerial, directorySerial)', 'await client.ExportTranscriptAsync', 'if (!CurrentExport', 'await client.RevalidateExportReceiptAsync', 'if (!CurrentExport', 'new SaveFileDialog', 'dialog.ShowDialog(this)', '!CurrentExport', 'await client.RevalidateExportReceiptAsync', 'if (!CurrentExport', 'client.RevalidateExportReceipt(receipt)', 'client.SaveExportNewFile')
        commit = section(API, 'public void SaveExportNewFile', 'public void DiscardExport')
        self.ordered(commit, 'lock (stateGate)', 'RevalidateExportReceipt(receipt)', 'receipt.WriteNewFile(path)')
        self.assertNotIn('await ', commit)

    def test_08_current401_wins_cancel_but_new_identity_guard_first(self):
        export = section(UI, 'private async Task ExportTranscript()', 'private async Task Start(')
        catch = export[export.index('catch (ApiHttpException error)'):]
        self.ordered(catch, '!MatchesExportIdentity(ticket)', 'error.StatusCode == 401', 'error.ClearedGeneration == client.ScopeGeneration', 'await InvalidateCaptionScope', '!CurrentExport', 'error.StatusCode is 403 or 404 or 410', 'error.StatusCode == 403) client.InvalidateDirectory()')
        self.assertIn('finally { if (!stop && busyTicket == owner) busy = false; }', UI)
        for marker in ('private void ResetDirectoryLocked()', 'private void ClearCredentialsLocked()'):
            self.assertIn('ClearExportLocked()', API[API.index(marker):API.index(marker)+180])

    def test_09_save_new_local_path_no_server_name_no_absolute_status(self):
        for value in ('FileMode.CreateNew', 'FileShare.None', 'File.Exists(full) || Directory.Exists(full)', 'Path.GetExtension(full)', 'path.Any(char.IsControl)', "path[3..].Contains(':')", 'DriveType.Network', 'FileAttributes.ReparsePoint', 'ancestor.LinkTarget != null', 'ancestor = ancestor.Parent'):
            self.assertIn(value, MODEL)
        cleanup = section(MODEL, 'internal void WriteNewFile', 'private static string ValidateLocalNewPath')
        self.ordered(cleanup, 'new FileStream', 'catch', 'if (output != null)', 'File.Delete(path)')
        self.assertEqual(MODEL.count('File.Delete('), 1)
        self.assertIn('FileName = receipt.DefaultFileName', UI)
        self.assertIn('Path.GetFileName(dialog.FileName)', UI)
        self.assertNotIn('status.Text = dialog.FileName', UI)
        self.assertNotIn('GetTemp', MODEL + API)

    def test_10_truthful_limits_and_no_native_or_cross_app_imports(self):
        self.assertIn('filesystem races, hard links', MODEL)
        self.assertIn('cannot be guaranteed zeroed', MODEL)
        self.assertIn('different digests', UI)
        for forbidden in ('apps/macos', 'apps/web', 'Process.Start(', 'File.WriteAll', 'GetRawText()', 'ReadAsByteArrayAsync'):
            self.assertNotIn(forbidden, MODEL + API + UI)


class WindowsExportRequirementReferenceTests(unittest.TestCase):
    def ready(self, **rights):
        state = ExportReference()
        state.replace('ten_a', 'ses_a', dict(read=True, export=True, capture=False, control=False, completed=True, expires_at=100, **rights))
        return state

    def receive(self, state, ticket, status=200, body=b'caption\t\r\n', format='txt', version='a'*64, now=1):
        return state.response(ticket, status, body, mime=MIMES[format], version=version, now=now, format=format)

    def test_11_all_eight_and_completed_read_export_without_capture_control(self):
        for format in MIMES:
            for edition in ('machine', 'reviewed'):
                state = self.ready(); ticket = state.begin(format, edition, 1)
                self.assertTrue(self.receive(state, ticket, format=format))
                self.assertTrue(state.commit(ticket, confirmed=True, exists=False, local_regular_path=True, now=1))

    def test_12_read_export_and_expiry_required_not_role(self):
        for field in ('read', 'export'):
            state = self.ready(); state.authority[field] = False
            with self.assertRaises(ValueError): state.begin('txt', 'machine', 1)
        state = self.ready()
        with self.assertRaises(ValueError): state.begin('txt', 'machine', 100)
        state.authority.pop('expires_at')
        with self.assertRaises(ValueError): state.begin('txt', 'machine', 1)

    def test_13_cancel_and_late_success_cannot_retain_or_commit(self):
        state = self.ready(); ticket = state.begin('txt', 'machine', 1); state.cancel()
        self.assertFalse(self.receive(state, ticket)); self.assertIsNone(state.payload)
        self.assertFalse(state.commit(ticket, confirmed=True, exists=False, local_regular_path=True, now=1))

    def test_14_current401_after_cancel_wipes_authority_new_identity401_does_not(self):
        state = self.ready(); ticket = state.begin('txt', 'machine', 1); state.cancel()
        self.assertFalse(self.receive(state, ticket, 401)); self.assertIsNone(state.authority)
        state = self.ready(); old = state.begin('txt', 'machine', 1)
        state.replace('ten_b', 'ses_b', dict(read=True, export=True, expires_at=100))
        self.assertFalse(self.receive(state, old, 401)); self.assertEqual(state.session, 'ses_b')

    def test_15_denials_no_write_and403_drops_workspace(self):
        for status in (403, 404, 410, 500):
            state = self.ready(); ticket = state.begin('txt', 'machine', 1)
            self.assertFalse(self.receive(state, ticket, status)); self.assertFalse(state.saved)
            if status == 403: self.assertIsNone(state.workspace)
            if status in (404, 410): self.assertEqual(state.workspace, 'ten_a'); self.assertIsNone(state.session)

    def test_16_utf8_limit_bad_version_and_independent_digest(self):
        for body in (b'\xed\xa0\x80', b'\xc0\xaf', b'\xf4\x90\x80\x80'):
            state = self.ready(); ticket = state.begin('txt', 'machine', 1)
            with self.assertRaises(UnicodeError): self.receive(state, ticket, body=body)
        state = self.ready(); ticket = state.begin('txt', 'machine', 1)
        self.assertFalse(self.receive(state, ticket, body=b'x'*(8*1024*1024+1)))
        self.assertFalse(self.receive(state, ticket, version='A'*64))
        self.assertTrue(self.receive(state, ticket)); self.assertNotEqual(state.local_hash, state.result_version)

    def test_17_save_confirmation_existing_path_and_postdownload_expiry(self):
        for confirmed, exists, local in ((False, False, True), (True, True, True), (True, False, False)):
            state = self.ready(); ticket = state.begin('txt', 'machine', 1); self.receive(state, ticket)
            self.assertFalse(state.commit(ticket, confirmed=confirmed, exists=exists, local_regular_path=local, now=1))
        state = self.ready(); ticket = state.begin('txt', 'machine', 1); self.receive(state, ticket)
        self.assertFalse(state.commit(ticket, confirmed=True, exists=False, local_regular_path=True, now=100))

    def test_18_old_busy_release_and_scope_change_no_commit(self):
        state = self.ready(); old = state.begin('txt', 'machine', 1)
        new = state.begin('vtt', 'reviewed', 1); state.release(old)
        self.assertEqual(state.busy_owner, new)
        self.receive(state, new, format='vtt'); state.replace('ten_b', 'ses_a', dict(read=True, export=True, expires_at=100))
        self.assertFalse(state.commit(new, confirmed=True, exists=False, local_regular_path=True, now=1))


if __name__ == '__main__':
    unittest.main(verbosity=2)
