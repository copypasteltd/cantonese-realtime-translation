"""Windows history-page source checks plus independent finite Python oracle only.
No C# execution, SDK/compiler/restore, app, browser, service, model, audio or install.
Synthetic >200-row cases are requirements evidence, not native runtime evidence.
"""
from copy import deepcopy
from pathlib import Path
import unittest
from history_page_reference import cursor, validate_page, effective_baseline, keyset_page, HistoryPageReference
from transcript_content_reference import edit_patch, ContentReferenceError, TranscriptContentReference

ROOT = Path(__file__).resolve().parents[2]
API = (ROOT / 'apps/windows/Native/ApiClient.cs').read_text(encoding='utf-8')
MODEL = (ROOT / 'apps/windows/Native/TranscriptContent.cs').read_text(encoding='utf-8')
UI = (ROOT / 'apps/windows/MainWindow.cs').read_text(encoding='utf-8')
PIN = 'a' * 64


def section(source, first, last):
    start = source.index(first)
    return source[start:source.index(last, start + len(first))]


def response(machine_after='0', human_after='0', count=245):
    machine_rows = [dict(id=100 + n * 3, session_id='ses_a', segment_id='seg_a', revision=n,
                         source_revision=n, source_text='machine') for n in range(1, count + 1)]
    humans = [dict(id=1000 + n * 5, session_id='ses_a', segment_id='seg_a', edit_version=n,
                   machine_revision=1, source_revision=1, source_text=None, translated_text='human ' + str(n), reason=None)
              for n in range(1, count + 1)]
    history, machine_next, machine_previous = keyset_page(machine_rows, machine_after)
    edits, human_next, human_previous = keyset_page(humans, human_after)
    return dict(session_id='ses_a', segment_id='seg_a', edit_version=count,
                machine=dict(id='seg_a', segment_id='seg_a', source_text='機器原文', translated_text='機器譯文'),
                history=history, human_edits=edits, latest_human_edit=humans[-1] if humans else None,
                history_page=dict(version=PIN, page_size=20, machine_after=machine_after, human_after=human_after,
                                  machine_next=machine_next, human_next=human_next,
                                  machine_previous=machine_previous, human_previous=human_previous))


def request(machine='0', human='0'):
    return dict(page_size=20, machine_after=machine, human_after=human, history_version=PIN)


class WindowsHistoryPageSourceTests(unittest.TestCase):
    def test_01_fixed_initial_query_whitelist_encoding_generic_stays_strict(self):
        route = section(API, 'private enum ContentRoute', 'private async Task FreshContentSnapshotAsync')
        for text in ('history?page_size=20&machine_after=', '"&human_after="', '"&history_version="',
                     'Uri.EscapeDataString(pageRequest.MachineAfter)', 'Uri.EscapeDataString(pageRequest.HumanAfter)',
                     'Uri.EscapeDataString(pageRequest.HistoryVersion)', 'destination.Authority != Origin.Authority'):
            self.assertIn(text, route)
        initial = section(API, 'public async Task<TranscriptHistory> GetTranscriptHistoryAsync', 'public async Task<TranscriptHistory> GetTranscriptHistoryPageAsync')
        self.assertIn('new TranscriptHistoryPageRequest("0", "0")', initial)
        self.assertIn("path.Contains('?')", section(API, 'private static HttpRequestMessage CreateRequest', '// No automatic retries'))
        self.assertNotIn('DateTimeOffset', API)

    def test_02_exact_metadata_pin_cursor_size_validation(self):
        page = section(MODEL, 'public static string ValidateHistoryVersion', 'public static TranscriptHistory ParseHistory')
        for text in ('value.Length != 64', "<= 'f'", 'NumberStyles.None', "value[0] == '0'", 'cursor > MaxInteger',
                     'row.EnumerateObject().Count() != names.Length', 'version != request.HistoryVersion',
                     'HistoryPageSize, HistoryPageSize', 'String(row, "machine_after") != request.MachineAfter',
                     'String(row, "human_after") != request.HumanAfter', 'ValidateCursor(previous) >= cursor',
                     'count != HistoryPageSize', 'ValidateCursor(next) != lastId'):
            self.assertIn(text, page)

    def test_03_legacy_only_initial_keeps_200_but_pinned_must_have_page(self):
        parse = section(MODEL, 'public static TranscriptHistory ParseHistory', 'public static TranscriptSearchPage ParseSearch')
        self.assertIn('page == null && (request.HistoryVersion != null', parse)
        self.assertIn('page == null ? MaxHistory : HistoryPageSize', parse)
        self.assertIn('page == null ? MaxEdits : HistoryPageSize', parse)
        self.assertIn('version != previousVersion', parse)
        self.assertIn('MaxHistory = 200, MaxEdits = 200', MODEL)

    def test_04_numeric_database_ids_and_page_contiguous_not_always_from_one(self):
        parse = section(MODEL, 'public static TranscriptHistory ParseHistory', 'public static TranscriptSearchPage ParseSearch')
        for text in ('Integer(row, "id", 1, MaxInteger)', 'rowId <= previousId', 'edit.RowId <= previousHumanId',
                     'edit.EditVersion != previousVersion + 1', '(page == null || page.HumanAfter == "0")',
                     'edit.EditVersion != 1', 'edit.RowId > latest.RowId', 'edits[^1] != latest'):
            self.assertIn(text, parse)
        self.assertIn('!value.TryGetInt64', MODEL)
        self.assertIn('9007199254740991', MODEL)

    def test_05_latest_full_edit_independent_effective_baseline_and_max_save(self):
        self.assertIn('Required(root, "latest_human_edit")', MODEL)
        self.assertIn('ReadEdit(wireLatest, sid, seg)', MODEL)
        self.assertIn('(latest?.EditVersion ?? 0) != version', MODEL)
        self.assertIn('LatestHumanEdit?.SourceText ?? Machine.SourceText', MODEL)
        self.assertIn('LatestHumanEdit?.TranslatedText ?? Machine.TranslatedText', MODEL)
        patch = section(MODEL, 'public static Dictionary<string, object> BuildEditPatch', 'public static string ValidateHumanText')
        self.assertNotIn('MaxEdits', patch)
        self.assertIn('history.EditVersion > MaxExpectedVersion', patch)
        self.assertIn('2147483646', MODEL)
        self.assertIn('Integer(root, "edit_version", 0, int.MaxValue)', MODEL)

    def test_06_named_page_requires_loaded_identity_pin_machine_and_other_cursor(self):
        page = section(API, 'public async Task<TranscriptHistory> GetTranscriptHistoryPageAsync', 'public async Task<TranscriptSearchPage> SearchTranscriptAsync')
        for text in ('TranscriptContent.ValidateHistoryVersion(page.Version)', 'machineChanged == humanChanged',
                     'machineAfter != page.MachineNext && machineAfter != page.MachinePrevious',
                     'humanAfter != page.HumanNext && humanAfter != page.HumanPrevious',
                     'CheckLoadedContentLocked(scope, loadedHistory)', 'FreshContentSnapshotAsync(scope, false',
                     'next.Machine != loadedHistory.Machine', 'next.LatestHumanEdit != loadedHistory.LatestHumanEdit',
                     'next.EditVersion != loadedHistory.EditVersion', 'contentHistory = next'):
            self.assertIn(text, page)
        self.assertNotIn('.Append(', page)
        self.assertNotIn('while', page)
        self.assertIn('!ReferenceEquals(contentHistory, loaded)', API)

    def test_07_independent_four_buttons_draft_preserving_replacement(self):
        for label in ('Prev machine history', 'Next machine history', 'Prev human history', 'Next human history'):
            self.assertIn('"' + label + '"', UI)
        navigate = section(UI, 'private Task NavigateContentHistory', 'private Task SearchContent')
        self.assertIn('machine ? cursor : page.MachineAfter', navigate)
        self.assertIn('machine ? page.HumanAfter : cursor', navigate)
        self.assertIn('ApplyContentHistory(next, preserveDraft: true)', navigate)
        self.assertIn('!ReferenceEquals(loadedHistory, loaded)', navigate)
        apply = section(UI, 'private void ApplyContentHistory', 'private Task NavigateContentHistory')
        self.assertIn('loadedHistory = next', apply)
        self.assertIn('if (!preserveDraft)', apply)
        self.assertNotIn('.Append(', apply)

    def test_08_history409_typed_retains_draft_no_retry_and_blocks_save_page(self):
        self.assertIn('history ? TranscriptContentStatus.HistoryChanged : TranscriptContentStatus.EditConflict', API)
        conflict = section(UI, 'catch (TranscriptContentException error)', 'catch (TranscriptContentException)')
        self.assertIn('contentConflict = true', conflict)
        for forbidden in ('GetTranscript', 'loadedHistory = null', '.Clear()', 'RunContent('):
            self.assertNotIn(forbidden, conflict)
        controls = section(UI, 'private void UpdateContentControls', 'private Task UseDurableContentChoices')
        self.assertIn('editable && !contentConflict && !contentReloadRequired', controls)
        self.assertIn('idle && !contentConflict && !contentReloadRequired', controls)

    def test_09_reload_clears_before_await_save_invalidates_no_fake_append(self):
        load = section(UI, 'private Task LoadContentHistory', 'private void ApplyContentHistory')
        self.assertLess(load.index('CancelContentRequest(); ClearContentEditor();'), load.index('await '))
        save = section(API, 'public async Task<TranscriptHistory> SaveTranscriptEditAsync', 'private void CheckLoadedContentLocked')
        self.assertIn('loadedHistory.HumanEdits.ToArray(), saved.EditVersion, saved', save)
        self.assertIn('contentHistory = next; contentHistoryInvalid = true', save)
        self.assertNotIn('.Append(', save)
        self.assertIn('ApplyContentHistory(next); contentReloadRequired = true', UI)

    def test_10_identity401_authority_before_nonce_cancel_and_busy_fences(self):
        check = section(API, 'private void CheckContentResponse', 'private enum ContentRoute')
        ordered = ('CheckGeneration(scope.IdentityGeneration)', 'bearer != scope.Bearer', 'HttpStatusCode.Unauthorized',
                   'ClearCredentialsLocked()', 'CheckContentScopeLocked(scope)')
        offsets = [check.index(text) for text in ordered]
        self.assertEqual(offsets, sorted(offsets))
        send = section(API, 'private async Task<JsonElement> BoundedContentSendAsync', 'private async Task FreshContentSnapshotAsync')
        self.assertLess(send.index('CheckContentResponse(scope, response,'), send.index('timeout.Token.ThrowIfCancellationRequested()'))
        run = section(UI, 'private async Task RunContent', 'private Task LoadContentHistory')
        self.assertIn('if (!CurrentContent(ticket)) return;', run)
        self.assertIn('ReferenceEquals(contentBusyOwner, owner)', run)
        self.assertIn('contentSelectionSerial == ticket.SelectionSerial', UI)
        self.assertIn('!token.IsCancellationRequested && !TracksBusy()', UI)


class WindowsHistoryPageReferenceTests(unittest.TestCase):
    def test_11_more_than_200_middle_pages_keep_latest_baseline(self):
        page = response('700', '2000')
        parsed = validate_page(page, 'ses_a', 'seg_a', request('700', '2000'))
        self.assertEqual(parsed['human_edits'][0]['edit_version'], 201)
        self.assertEqual(effective_baseline(parsed), dict(edit_version=245, source_text='機器原文', translated_text='human 245'))
        self.assertEqual(len(parsed['history']), 20)
        self.assertEqual(len(parsed['human_edits']), 20)

    def test_12_canonical_cursor_actual_string_and_max_safe(self):
        self.assertEqual(cursor('9007199254740991'), 9007199254740991)
        for invalid in ('00', '01', '-1', '+1', ' 1', '1 ', '1.0', '1e2', '9007199254740992', '', True, 1, None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError): cursor(invalid)

    def test_13_whole_invalid_pin_echo_size_metadata_and_ids(self):
        base = response()
        cases = []
        for field, value in (('version', 'b'*64), ('version', 'A'*64), ('page_size', 21), ('page_size', True),
                             ('machine_after', '1'), ('human_after', '00'), ('machine_next', '103'), ('machine_previous', '0')):
            bad = deepcopy(base); bad['history_page'][field] = value; cases.append(bad)
        bad = deepcopy(base); bad['history_page']['unknown'] = 1; cases.append(bad)
        bad = deepcopy(base); bad['history'].append(deepcopy(bad['history'][-1])); cases.append(bad)
        for value in (True, '103', 1.5, 9007199254740992):
            bad = deepcopy(base); bad['history'][0]['id'] = value; cases.append(bad)
        for bad in cases:
            with self.subTest(bad=bad['history_page']), self.assertRaises(ValueError): validate_page(bad, 'ses_a', 'seg_a', request())

    def test_14_gap_or_scope_or_latest_version_rejects(self):
        for change in ('gap', 'segment', 'latest'):
            bad = response('700', '2000')
            if change == 'gap': bad['human_edits'][1]['edit_version'] += 1
            if change == 'segment': bad['history'][0]['segment_id'] = 'seg_b'
            if change == 'latest': bad['latest_human_edit']['edit_version'] -= 1
            with self.subTest(change=change), self.assertRaises(ValueError): validate_page(bad, 'ses_a', 'seg_a', request('700', '2000'))

    def test_15_next_prev_machine_human_independent_and_no_accumulation(self):
        state = HistoryPageReference(); state.select('ses_a', 'seg_a'); state.load(response())
        state.draft.update(source_text='typed source', translated_text='typed translation', reason='typed reason')
        draft = deepcopy(state.draft); baseline = deepcopy(state.baseline)
        for after in ('160', '220', '280', '340', '400', '460', '520', '580', '640', '700'):
            self.assertTrue(state.navigate(response(after), request(after), state.ticket()))
            self.assertLessEqual(len(state.page['history']), 20)
            self.assertEqual(state.page['history_page']['human_after'], '0')
        self.assertTrue(state.navigate(response('700', '1100'), request('700', '1100'), state.ticket()))
        self.assertEqual(state.page['history_page']['human_previous'], '0')
        self.assertEqual(state.draft, draft); self.assertEqual(state.baseline, baseline)
        self.assertTrue(state.navigate(response('700', '0'), request('700', '0'), state.ticket()))
        self.assertEqual(state.draft, draft)

    def test_16_keyset_previous_exact_sparse_ids_partial_final(self):
        rows = [dict(id=100+n*3) for n in range(1, 246)]
        first, following, previous = keyset_page(rows)
        self.assertEqual((len(first), following, previous), (20, '160', None))
        middle, following, previous = keyset_page(rows, '220')
        self.assertEqual((len(middle), following, previous), (20, '280', '160'))
        last, following, previous = keyset_page(rows, '820')
        self.assertEqual((len(last), following, previous), (5, None, '760'))

    def test_17_history409_preserves_copyable_draft_page_until_explicit_load(self):
        state = HistoryPageReference(); state.select('ses_a', 'seg_a'); state.load(response())
        state.draft['source_text'] = 'copyable draft'; page = deepcopy(state.page); draft = deepcopy(state.draft)
        self.assertTrue(state.rejected(409, state.ticket()))
        self.assertEqual(state.page, page); self.assertEqual(state.draft, draft)
        with self.assertRaises(ValueError): state.navigate(response('160'), request('160'))
        state.load(response()); self.assertFalse(state.requires_reload)
        self.assertEqual(state.page['history_page']['machine_after'], '0')

    def test_18_old_reply_cannot_replace_new_scope_busy_or_401_identity(self):
        state = TranscriptContentReference(); state.replace('ten_a', 'ses_a')
        old = state.select('seg_a'); newer = state.select('seg_b')
        self.assertFalse(state.load(old, dict(session_id='ses_a', segment_id='seg_a')))
        self.assertEqual(state.busy_owner, newer)
        self.assertTrue(state.rejected(old, 401)); self.assertIsNone(state.session)
        state.replace('ten_b', 'ses_b'); self.assertFalse(state.rejected(old, 401))
        page_state = HistoryPageReference(); page_state.select('ses_a', 'seg_a'); page_state.load(response())
        old_page = page_state.ticket(); page_state.select('ses_b', 'seg_b')
        self.assertFalse(page_state.navigate(response('160'), request('160'), old_page))
        self.assertFalse(page_state.rejected(409, old_page))

    def test_19_save_above_200_changes_only_human_field_expected_bounds_unicode(self):
        baseline = effective_baseline(response())
        self.assertEqual(edit_patch(baseline, baseline['source_text'], '新譯文', ''), dict(expected_edit_version=245, translated_text='新譯文'))
        baseline['edit_version'] = 2147483646
        self.assertEqual(edit_patch(baseline, '𠀀'*20000, baseline['translated_text'])['expected_edit_version'], 2147483646)
        baseline['edit_version'] = 2147483647
        with self.assertRaises(ContentReferenceError): edit_patch(baseline, 'change', '')
        for value in ('\ud800', '字\x00', '\u200d', '   '):
            with self.subTest(value=repr(value)), self.assertRaises(ContentReferenceError): edit_patch(dict(baseline, edit_version=245), value, '')

    def test_20_empty_latest_machine_following_and_numeric_read_max(self):
        empty = response(count=0); parsed = validate_page(empty, 'ses_a', 'seg_a', request())
        self.assertEqual(effective_baseline(parsed), dict(edit_version=0, source_text='機器原文', translated_text='機器譯文'))
        page = response(); page['edit_version'] = 2147483647; page['latest_human_edit']['edit_version'] = 2147483647
        self.assertEqual(validate_page(page, 'ses_a', 'seg_a', request())['edit_version'], 2147483647)


if __name__ == '__main__':
    unittest.main(verbosity=2)
