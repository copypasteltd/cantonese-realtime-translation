"""Windows T09 source assertions + independent Python requirements oracle ONLY.
No C#/.NET/SDK/compiler, native app, HTTP, audio, browser, service, model,
installation or container execution. Synthetic dictionaries are not device evidence.
The unchanged native suites/check_source remain separate regression requirements.
"""
from copy import deepcopy
from pathlib import Path
import unittest
from transcript_content_reference import (
    ContentReferenceError, TranscriptContentReference, edit_patch, effective_baseline,
)

ROOT = Path(__file__).resolve().parents[2]
API = (ROOT / 'apps/windows/Native/ApiClient.cs').read_text(encoding='utf-8')
UI = (ROOT / 'apps/windows/MainWindow.cs').read_text(encoding='utf-8')
MODEL = (ROOT / 'apps/windows/Native/TranscriptContent.cs').read_text(encoding='utf-8')
SERVER = (ROOT / 'services/api/content.py').read_text(encoding='utf-8')


def section(source, first, last):
    start = source.index(first)
    return source[start:source.index(last, start + len(first))]


def fixture(version=0):
    return dict(session_id='ses_a', segment_id='seg_a', edit_version=version,
                machine=dict(id='seg_a', source_text='機器原文', translated_text=None), human_edits=[])


class WindowsContentSourceTests(unittest.TestCase):
    def ordered(self, source, *parts):
        offset = 0
        for part in parts:
            index = source.find(part, offset)
            self.assertNotEqual(index, -1, part)
            offset = index + len(part)

    def test_01_exact_routes_and_preserved_legacy_transport(self):
        for route in ('/segments/{seg}/history', '/segments/{seg}/edits', '/search'):
            self.assertIn(route, SERVER)
        content = section(API, 'private enum ContentRoute', 'private async Task FreshContentSnapshotAsync')
        for text in ('/segments/{segment}/history', '/segments/{segment}/edits', '"/search?q="', '"&limit=50&offset="'):
            self.assertIn(text, content)
        self.assertEqual(content.count('Uri.EscapeDataString(query)'), 1)
        generic = section(API, 'private static HttpRequestMessage CreateRequest', '// No automatic retries')
        self.assertIn("path.Contains('?')", generic)
        core = section(API, 'private async Task<JsonElement> SendCoreAsync', 'private void CheckNotDisposed')
        self.assertEqual(core.count('await http.SendAsync(request)'), 1)
        self.assertNotIn('DateTimeOffset', API)

    def test_02_typed_immutable_models_do_not_retain_raw_auth(self):
        declarations = MODEL[MODEL.index('public sealed record TranscriptMachineSegment'):MODEL.index('public static class TranscriptContent')]
        for text in ('TranscriptMachineSegment', 'TranscriptMachineHistory(long RowId', 'TranscriptHumanEdit(long RowId', 'IReadOnlyList<TranscriptHumanEdit>', 'Array.AsReadOnly'):
            self.assertIn(text, declarations)
        for forbidden in ('JsonElement', 'Bearer', 'stream_token', 'lease', 'FullJson'):
            self.assertNotIn(forbidden, declarations)
        self.assertIn('private TranscriptHistory? contentHistory', API)

    def test_03_bounds_actual_numbers_bool_safe_ids_and_unicode(self):
        for text in ('MaxHistory = 200, MaxEdits = 200, SearchLimit = 50', 'MaxOffset = 1000000', 'MaxText = 20000', 'MaxReason = 1000', 'MaxQuery = 500', 'MaxTimestampMs = 359999999', 'JsonValueKind.Number', '!value.TryGetInt64', 'JsonValueKind.True', 'WorkspaceDirectory.IsIdentifier', 'Rune.TryGetRuneAt', '++count > maximum', 'rune.Value is not (9 or 10 or 13)'):
            self.assertIn(text, MODEL)
        self.assertIn('UnicodeCategory.Format', MODEL)  # format-only is not meaningful, but mixed Cf is preserved
        self.assertNotIn('.Normalize(', MODEL + UI)
        self.assertNotIn('.Replace(', MODEL)

    def test_04_history_numeric_database_ids_and_atomic_complete_validation(self):
        history = section(MODEL, 'public static TranscriptHistory ParseHistory', 'public static TranscriptSearchPage ParseSearch')
        self.ordered(history, 'Integer(row, "id", 1, MaxInteger)', 'rowId <= previousId', 'historyRow: true', 'edit.EditVersion <= previousVersion', 'version != previousVersion', 'return new TranscriptHistory')
        machine = section(MODEL, 'private static TranscriptMachineSegment ReadMachine', 'private static TranscriptHumanEdit ReadEdit')
        self.assertIn('historyRow ? "segment_id" : "id"', machine)
        self.assertIn('!historyRow &&', machine)
        self.assertIn('sourceRevision > revision', machine)
        self.assertIn('end < start', machine)

    def test_05_fresh_snapshot_owner_read_edit_and_explicit_expiry(self):
        fresh = section(API, 'private async Task FreshContentSnapshotAsync', 'public async Task<TranscriptHistory> GetTranscriptHistoryAsync')
        self.ordered(fresh, 'ContentRoute.Snapshot', 'TryGetProperty("expires_at"', 'WorkspaceDirectory.ParseSelectedSession', 'CheckContentScopeLocked', 'RequireContentRightsLocked(scope, edit)')
        rights = section(MODEL, 'internal static bool CanRead', 'public static string ValidateQuery')
        for text in ('Permissions.Read', 'Permissions.Owner', 'ExpiresAt.Value', 'Permissions.Edit'):
            self.assertIn(text, rights)
        for forbidden in ('Permissions.Capture', 'Permissions.Control', 'Metadata.Completed', 'Metadata.State'):
            self.assertNotIn(forbidden, rights)
        gate = section(API, 'private void RequireContentRightsLocked', 'private void CheckContentResponse')
        self.ordered(gate, 'TranscriptContent.CanEdit(selectedAccess)', 'ClearContentLocked()', 'throw new ApiHttpException(403')
        self.assertIn('TranscriptContent.KnownReadDenied(snapshot', fresh)
        self.assertIn('(contentHadEdit && !TranscriptContent.CanEdit(client.SelectedAccess))) CancelContent()', UI)
        for first, last in (('GetTranscriptHistoryAsync', 'SearchTranscriptAsync'), ('SearchTranscriptAsync', 'SaveTranscriptEditAsync'), ('SaveTranscriptEditAsync', 'private void CheckLoadedContentLocked')):
            self.assertIn('await FreshContentSnapshotAsync', section(API, 'public async Task<', 'private static bool IsIdentifier') if first == '' else API[API.index(first):API.index(last, API.index(first) + len(first))])

    def test_06_header401_identity_first_before_nonce_cancel_or_body(self):
        check = section(API, 'private void CheckContentResponse', 'private enum ContentRoute')
        self.ordered(check, 'CheckGeneration(scope.IdentityGeneration)', 'bearer != scope.Bearer', 'HttpStatusCode.Unauthorized', 'ClearCredentialsLocked()', 'throw new ApiHttpException(401', 'CheckContentScopeLocked(scope)', 'HttpStatusCode.Conflict', 'TranscriptContentStatus.EditConflict')
        send = section(API, 'private async Task<JsonElement> BoundedContentSendAsync', 'private async Task FreshContentSnapshotAsync')
        self.ordered(send, 'ResponseHeadersRead', 'CheckContentResponse(scope, response, route == ContentRoute.History)', 'timeout.Token.ThrowIfCancellationRequested()', 'ReadAsStreamAsync', 'memory.Length + count > TranscriptContent.MaxBytes', 'JsonDocument.Parse(payload)')
        for text in ('TimeSpan.FromSeconds(15)', '8 * 1024 * 1024', 'contentNonce != scope.Nonce'):
            self.assertIn(text, MODEL + API)
        self.assertEqual(send.count('await http.SendAsync('), 1)
        self.assertNotIn('Idempotency', send)

    def test_07_save_only_changed_fields_effective_baseline_and_no_retry(self):
        patch = section(MODEL, 'public static Dictionary<string, object> BuildEditPatch', 'public static string ValidateHumanText')
        for text in ('history.EffectiveSource', 'history.EffectiveTranslation', 'StringComparison.Ordinal', '["expected_edit_version"]', 'if (patch.Count == 1)', 'if (reason != "")'):
            self.assertIn(text, patch)
        self.assertIn('?.SourceText ?? Machine.SourceText', MODEL)
        self.assertIn('?.TranslatedText ?? Machine.TranslatedText ?? ""', MODEL)
        save = section(API, 'public async Task<TranscriptHistory> SaveTranscriptEditAsync', 'private void CheckLoadedContentLocked')
        self.ordered(save, 'BuildEditPatch', 'CheckLoadedContentLocked', 'FreshContentSnapshotAsync(scope, true', 'ContentRoute.Save', 'ParseSaved', 'contentHistory = next')
        self.assertEqual(save.count('ContentRoute.Save'), 1)
        self.assertNotIn('while', save)

    def test_08_saved_version_and_server_reply_not_request_installed(self):
        saved = section(MODEL, 'public static TranscriptHumanEdit ParseSaved', 'private static TranscriptMachineSegment ReadMachine')
        self.assertIn('version != expectedVersion + 1', saved)
        self.assertIn('saved.EditVersion != version', saved)
        self.assertIn('2147483646', MODEL)
        self.assertIn('Integer(root, "edit_version", 1, int.MaxValue)', saved)
        save = section(API, 'public async Task<TranscriptHistory> SaveTranscriptEditAsync', 'private void CheckLoadedContentLocked')
        self.assertIn('loadedHistory.HumanEdits.ToArray(), saved.EditVersion, saved', save)
        self.assertNotIn('.Append(saved)', save)
        self.assertIn('contentHistoryInvalid = true', save)
        self.assertIn('!ReferenceEquals(contentHistory, loaded)', API)
        self.assertIn('contentHistoryGeneration != scope.IdentityGeneration', API)

    def test_09_plain_text_explicit_controls_no_auto_history_or_search(self):
        content = section(UI, 'private static TextBox ContentTextBox', 'private bool TracksBusy')
        for label in ('Search', 'Prev', 'Next', 'Select segment', 'Load history', 'Reload (replace draft explicitly)', 'Save human edit', 'Clear content'):
            self.assertIn('"' + label + '"', content)
        self.assertIn('contentMachine = ContentTextBox(true)', UI)
        self.assertIn('contentHistoryText = ContentTextBox(true)', UI)
        self.assertIn('contentHumanHistory = ContentTextBox(true)', UI)
        for block in (section(UI, 'private async Task Login()', 'private async Task Logout()'), section(UI, 'private void MeterTick()', 'private void ClearDirectoryUi'), section(UI, 'private async Task RefreshSnapshot', 'private static TextBox ContentTextBox')):
            self.assertNotIn('GetTranscriptHistoryAsync', block)
            self.assertNotIn('SearchTranscriptAsync', block)
            self.assertNotIn('contentSource.Text =', block)
        for forbidden in ('WebView', 'WebBrowser', 'Process.Start(', 'File.Write', 'GetRawText()'):
            self.assertNotIn(forbidden, MODEL + UI + API)

    def test_10_ui_ticket_busy_owner_401_and_conflict_draft_retained(self):
        run = section(UI, 'private async Task RunContent', 'private Task LoadContentHistory')
        self.ordered(run, 'if (!MatchesContentIdentity(ticket)) return', 'error.StatusCode == 401', 'error.ClearedGeneration == client.ScopeGeneration', 'await InvalidateCaptionScope', 'if (!CurrentContent(ticket', 'error.StatusCode is 403 or 404 or 410')
        self.assertIn('ReferenceEquals(contentBusyOwner, owner)', run)
        self.assertIn('if (!CurrentContent(ticket)) return;', run)  # known 403 baseline cancellation must not swallow authority
        self.assertIn('CurrentContent(ContentTicket ticket) => MatchesContentIdentity(ticket)', UI)
        self.assertIn('contentSelectionSerial == ticket.SelectionSerial', UI)
        conflict = run[run.index('catch (TranscriptContentException)'):run.index('finally')]
        self.assertIn('contentConflict = true', conflict)
        for forbidden in ('loadedHistory = null', 'contentSource.Clear()', 'LoadContentHistory()', 'SaveContentEdit()'):
            self.assertNotIn(forbidden, conflict)

    def test_11_lifecycle_clear_synchronous_and_tracks_gate(self):
        for first, last in (('private void ClearCaptionState()', 'private void DropLiveCaptions'), ('private async Task Start(', 'private Task Stop('), ('private Task Stop(', 'private static async Task ClearStop')):
            block = section(UI, first, last)
            self.assertIn('CancelContent()', block)
            self.assertLess(block.index('CancelContent()'), block.index('await ') if 'await ' in block else len(block))
        self.assertIn('contentSource.IsReadOnly = contentTranslation.IsReadOnly = contentReason.IsReadOnly = true', UI)
        self.assertIn('loadedHistory = null; contentConflict = false', UI)
        self.assertIn('!token.IsCancellationRequested && !TracksBusy()', UI)
        for first in ('private void ResetDirectoryLocked()', 'private void ClearCredentialsLocked()'):
            self.assertIn('ClearContentLocked()', API[API.index(first):API.index(first) + 200])

    def test_12_literal_page_replacement_bounds_and_clear_no_http(self):
        search = section(UI, 'private Task SearchContent', 'private Task SaveContentEdit')
        self.assertIn('if (query == "") { CancelContent(false); return Task.CompletedTask; }', search)
        self.assertIn('contentSegments.ItemsSource = page.Segments.Select', search)
        self.assertNotIn('.Concat(', search)
        self.assertNotIn('.Append(', search)
        for text in ('Segments.Count == TranscriptContent.SearchLimit', 'Offset < TranscriptContent.MaxOffset', 'Math.Min(TranscriptContent.MaxOffset', 'Integer(root, "offset", 0, MaxOffset)', 'Array(root, "segments", SearchLimit)', '!ids.Add(machine.SegmentId)', 'page == null ? MaxHistory : HistoryPageSize'):
            self.assertIn(text, MODEL)


class WindowsContentRequirementReferenceTests(unittest.TestCase):
    def ready(self):
        state = TranscriptContentReference(); state.replace('ten_a', 'ses_a')
        ticket = state.select('seg_a'); self.assertTrue(state.load(ticket, fixture()))
        return state, ticket

    def test_13_effective_partial_baseline_keeps_machine_following_field_absent(self):
        payload = fixture(1); payload['human_edits'] = [dict(source_text=None, translated_text='人工作譯')]
        baseline = effective_baseline(payload)
        self.assertEqual(baseline['source_text'], '機器原文')
        patch = edit_patch(baseline, baseline['source_text'], '新作譯', '')
        self.assertEqual(patch, dict(expected_edit_version=1, translated_text='新作譯'))
        with self.assertRaises(ContentReferenceError): edit_patch(baseline, baseline['source_text'], baseline['translated_text'], 'reason alone')

    def test_14_supplementary_unicode_20k_exact_tabs_cf_and_literal_preserved(self):
        baseline = effective_baseline(fixture())
        literal = '𠀀' * 19995 + '\t\r\n\u200d%'
        self.assertEqual(len(literal), 20000)
        patch = edit_patch(baseline, literal, '', '')
        self.assertEqual(patch['source_text'], literal)
        with self.assertRaises(ContentReferenceError): edit_patch(baseline, literal + '字', '')
        for value in ('\ud800', '\udfff', '字\x00', '字\x1f', '\u200d', ' \t\r\n'):
            with self.subTest(value=repr(value)), self.assertRaises(ContentReferenceError): edit_patch(baseline, value, '')

    def test_15_reason_blank_control_and_exact_limit(self):
        baseline = effective_baseline(fixture())
        self.assertNotIn('reason', edit_patch(baseline, 'changed', '', ''))
        self.assertEqual(edit_patch(baseline, 'changed', '', '𠀀' * 1000)['reason'], '𠀀' * 1000)
        for reason in ('𠀀' * 1001, '   ', '\u200b', 'why\x7f', '\ud800'):
            with self.subTest(reason=repr(reason)), self.assertRaises(ContentReferenceError): edit_patch(baseline, 'changed', '', reason)

    def test_16_expected_version_actual_int_bounds_and_one_changed_field(self):
        baseline = effective_baseline(fixture())
        for version in (True, 1.0, '1', -1, 2147483647):
            invalid = dict(baseline, edit_version=version)
            with self.subTest(version=version), self.assertRaises(ContentReferenceError): edit_patch(invalid, 'changed', '')
        baseline['edit_version'] = 2147483646
        self.assertEqual(edit_patch(baseline, 'changed', '')['expected_edit_version'], 2147483646)

    def test_17_conflict_retains_draft_version_no_auto_retry(self):
        state, ticket = self.ready(); state.draft['translated_text'] = 'human edit'
        state.submit(ticket); draft = deepcopy(state.draft); baseline = deepcopy(state.baseline)
        self.assertTrue(state.rejected(ticket, 409)); self.assertEqual(state.draft, draft); self.assertEqual(state.baseline, baseline)
        with self.assertRaises(ContentReferenceError): state.submit(ticket)
        self.assertEqual(len(state.posts), 1)
        reloaded = state.select('seg_a'); payload = fixture(1); payload['human_edits'] = [dict(source_text='server edit', translated_text=None)]
        self.assertTrue(state.load(reloaded, payload)); self.assertFalse(state.conflict)

    def test_18_selection_cancel_late_result_busy_owner_and_identity401(self):
        state, old = self.ready(); current = state.select('seg_b')
        self.assertFalse(state.load(old, fixture())); self.assertEqual(state.busy_owner, current)
        self.assertFalse(state.rejected(old, 409)); self.assertTrue(state.rejected(old, 401)); self.assertIsNone(state.session)
        state, old = self.ready(); state.replace('ten_b', 'ses_b')
        self.assertFalse(state.rejected(old, 401)); self.assertEqual(state.session, 'ses_b')

    def test_19_active_permission_expiry_and_poll_do_not_change_editor(self):
        for kwargs in (dict(active=True), dict(allowed=False), dict(expired=True)):
            state, ticket = self.ready(); state.draft['source_text'] = 'draft'
            state.update_metadata(); self.assertEqual(state.draft['source_text'], 'draft')
            with self.subTest(kwargs=kwargs), self.assertRaises(ContentReferenceError): state.submit(ticket, **kwargs)
            self.assertEqual(state.posts, [])

    def test_20_search_replacement_literal_bounds_and_clear(self):
        state, ticket = self.ready(); query = ' \u200d%_!<script>字 '
        self.assertTrue(state.searched(ticket, query, 0, [{'id': 'seg_a'}] * 50))
        self.assertTrue(state.searched(ticket, query, 1000000, [{'id': 'seg_last'}]))
        self.assertEqual(state.rows, [{'id': 'seg_last'}]); self.assertEqual(state.query, query)
        for offset, rows in ((True, []), (1.0, []), (-1, []), (1000001, []), (0, [{}] * 51)):
            with self.subTest(offset=offset), self.assertRaises(ContentReferenceError): state.searched(ticket, query, offset, rows)
        posts = deepcopy(state.posts); state.clear()
        self.assertEqual(state.posts, posts); self.assertEqual(state.rows, []); self.assertIsNone(state.draft)


if __name__ == '__main__':
    unittest.main(verbosity=2)
