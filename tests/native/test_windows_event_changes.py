"""Twenty baseline plus one race source/Python finite-reference checks, NOT C# execution.

No native SDK/compiler/app, sockets, services, audio, models, providers, subprocesses
or dependency installation. Synthetic reference rows are not real caption evidence.
"""
import copy
from dataclasses import replace
from pathlib import Path
import random
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from desktop_event_reference import ChangeDetector, cursor, page

APP = ROOT / 'apps/windows'
FEED = (APP / 'Native/CaptionChangeFeed.cs').read_text(encoding='utf-8')
API = (APP / 'Native/ApiClient.cs').read_text(encoding='utf-8')
UI = (APP / 'MainWindow.cs').read_text(encoding='utf-8')


def section(source, first, last):
    start = source.index(first)
    return source[start:source.index(last, start + len(first))]


def initial(at='1'):
    return {'cursor': at, 'resync_required': False, 'events': [],
            'snapshot': {'id': 'session', 'permissions': {'read': True}}}


def delta(at='1', events=(), partials=()):
    return {'cursor': at, 'resync_required': False, 'events': list(events), 'partial_segments': list(partials)}


def state(at='2'):
    return {'type': 'session.state', 'session_id': 'session', 'event_id': 'evt_' + at,
            'cursor': at, 'created': 1.5, 'state': 'live', 'version': 2, 'completed': False}


def segment(at='2', kind='asr.final'):
    return {'type': kind, 'session_id': 'session', 'track_id': 'track', 'segment_id': 'segment',
            'event_id': 'evt_' + at, 'cursor': at, 'created': 1, 'revision': 2, 'source_revision': 1,
            'start_ms': 0, 'end_ms': 100, 'source_text': 'synthetic source', 'translated_text': None,
            'is_final': True, 'model_profile_version': 'profile-1', 'translation_state': 'pending'}


def partial(track='new-track'):
    return {'session_id': 'session', 'track_id': track, 'segment_id': 'live', 'revision': 1,
            'source_revision': 1, 'start_ms': 0, 'end_ms': 50, 'source_text': 'synthetic live',
            'translated_text': None, 'is_final': False}


def ready(now=0):
    detector = ChangeDetector()
    detector.commit(detector.prepare(initial(), now=now), True)
    return detector


class WindowsEventSourceTests(unittest.TestCase):
    def ordered(self, source, *pieces):
        position = 0
        for piece in pieces:
            found = source.find(piece, position)
            self.assertNotEqual(found, -1, 'Missing/out-of-order source guard: ' + piece)
            position = found + len(piece)

    def test_01_pure_feed_has_opaque_owned_single_proposal_and_no_private_row_cache(self):
        detector = section(FEED, 'public sealed class CaptionChangeFeed', 'public sealed class CaptionEventPage')
        for needle in ('private readonly object owner = new()', 'private Proposal? pending',
                       'private bool initialized, hadVolatile', 'private string cursor = "0"',
                       'ReferenceEquals(pending, proposal)', 'ReferenceEquals(proposal.Owner, owner)',
                       'proposal.Generation != generation', 'proposal.After != cursor', 'public sealed record Proposal'):
            self.assertIn(needle, detector)
        for forbidden in ('JsonElement ', 'HttpClient', 'DateTime', 'Timer', 'File.', 'List<', 'Dictionary<'):
            self.assertNotIn(forbidden, detector)
        self.assertIn('private CaptionEventPage(', FEED)
        self.assertNotIn('JsonElement { get;', FEED)

    def test_02_cursor_int64_scalar_unicode_and_safe_integer_helpers_are_strict(self):
        scalar = section(FEED, 'private static long CursorNumber', 'public static CaptionEventPage Parse')
        for needle in ('text.Length is < 1 or > 19', "text[0] == '0'", "c is >= '0' and <= '9'",
                       'long.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture', 'number < 0'):
            self.assertIn(needle, scalar)
        self.assertNotIn('GetDouble', scalar)
        for needle in ('9007199254740991', 'value.ValueKind != JsonValueKind.Number', '!value.TryGetInt64',
                       'number > MaxSafeInteger', 'Rune.TryGetRuneAt', '++count > maximum',
                       'UnicodeCategory.Control', 'UnicodeCategory.Format', 'UnicodeCategory.Surrogate',
                       "or '_' or '-' or '.' or ':'"):
            self.assertIn(needle, FEED)

    def test_03_page_is_fully_validated_bounded_and_closed_before_summary(self):
        parse = section(FEED, 'public static CaptionEventPage Parse', 'private static string Segment')
        for needle in ('MaxEvents = 100', 'MaxPartials = 64', 'resync_required', 'partial_segments', 'translation_drafts',
                       'case "asr.final"', 'case "translation.final"', 'case "warning"', 'case "session.state"',
                       'default: throw Invalid()', 'previous != nextNumber', 'nextNumber != requested',
                       'value <= previous || value > nextNumber', '!partialTracks.Add(track)'):
            self.assertIn(needle, FEED)
        self.ordered(parse, 'foreach (var row in events.EnumerateArray())',
                     'foreach (var row in partials.EnumerateArray())', 'validateEmbedded(embedded)', 'return new CaptionEventPage')
        for forbidden in ('OrderBy', 'Distinct(', 'Sort(', 'Clone('):
            self.assertNotIn(forbidden, parse)

    def test_04_embedded_snapshot_is_private_strict_validation_not_capture_refresh(self):
        event = section(API, 'public async Task<CaptionEventPage> ReadCaptionEventsAsync', '// Dedicated capture gate:')
        self.ordered(event, 'CaptionEventPage.Parse(', 'TranscriptContent.KnownReadDenied(embedded, scope.Sid, scope.Tenant)',
                     'DenyCaptionEventLocked(scope, 403)', 'new CaptionProjection().Accept(embedded, scope.Sid)',
                     'WorkspaceDirectory.ParseSelectedSession(embedded, scope.Sid, scope.Tenant)', 'return page')
        for forbidden in ('selectedAccess =', 'RememberCaptureGateSnapshotLocked(embedded)', 'RootElement.Clone()', 'captions.Accept('):
            self.assertNotIn(forbidden, event)
        row = section(FEED, 'private static string Segment', '// Small app-owned')
        self.assertNotIn('knownTracks', row)

    def test_05_dedicated_fixed_get_keeps_generic_query_and_idempotency_unchanged(self):
        event = section(API, 'public async Task<CaptionEventPage> ReadCaptionEventsAsync', '// Dedicated capture gate:')
        for needle in ('CaptionEventPage.ValidateCursor(after)', 'IsIdentifier(sid)',
                       '"/events?after=" + after + "&limit=100"',
                       'new HttpRequestMessage(HttpMethod.Get, new Uri(Origin, path))',
                       'new AuthenticationHeaderValue("Bearer", scope.Bearer)'):
            self.assertIn(needle, event)
        self.assertEqual(event.count('await http.SendAsync('), 1)
        for forbidden in ('CreateRequest(', 'Idempotency-Key', 'SendCoreAsync(', 'Task.Delay', '?token=', 'HttpMethod.Post'):
            self.assertNotIn(forbidden, event)
        generic = section(API, 'private static HttpRequestMessage CreateRequest', '// No automatic retries')
        self.assertIn("path.Contains('?')", generic)
        self.assertIn('method != HttpMethod.Post || !authenticated || body == null || !IsCreationPath(path)', generic)

    def test_06_stream_is_eight_mib_fifteen_seconds_strict_headers_utf8_and_wiped(self):
        event = section(API, 'public async Task<CaptionEventPage> ReadCaptionEventsAsync', '// Dedicated capture gate:')
        for needle in ('TimeSpan.FromSeconds(15)', 'HttpCompletionOption.ResponseHeadersRead',
                       'ValidateHeaders(response.Headers, response.Content.Headers)', 'memory.Length + count > CaptionEventPage.MaxBytes',
                       'length.Value != memory.Length', 'CaptionEventPage.ValidatePayload(payload)', 'Array.Clear(memory.GetBuffer())'):
            self.assertIn(needle, event)
        self.assertIn('MaxBytes = 8 * 1024 * 1024', FEED)
        for needle in ('new(false, true)', 'application/json', 'charset', 'utf-8', 'identity', 'StrictUtf8.GetCharCount(payload)',
                       'mime.Parameters.Count != charsets.Length', 'CursorNumber(raw[0])'):
            self.assertIn(needle, FEED)

    def test_07_current_authority_precedes_cancel_and_parent_render_serial(self):
        response = section(API, 'private void CheckCaptionEventResponse', 'internal bool TakeCaptionEventClearance')
        self.ordered(response, 'CheckCaptionEventCredentialLocked(scope)', 'HttpStatusCode.Unauthorized',
                     'DenyCaptionEventLocked(scope, 401)', 'CheckCaptionEventScopeLocked(scope)',
                     'is 403 or 404 or 410', 'if (!response.IsSuccessStatusCode)')
        request = section(API, 'public async Task<CaptionEventPage> ReadCaptionEventsAsync', '// Dedicated capture gate:')
        self.ordered(request, 'await http.SendAsync(', 'CheckCaptionEventResponse(scope, response)',
                     'timeout.Token.ThrowIfCancellationRequested()', 'CaptionEventPage.ValidateHeaders')
        proof = section(API, 'internal bool TakeCaptionEventClearance', 'public async Task<CaptionEventPage>')
        for needle in ('ReferenceEquals(proof.Error, error)', 'proof.Request.Credential != credential',
                       'proof.ResultCredential != credentialGeneration', 'proof.ResultGeneration != generation',
                       'error.StatusCode != 401', 'proof.Request.Tenant != tenant', 'proof.Request.Sid != sid'):
            self.assertIn(needle, proof)
        parent = section(UI, 'catch (CaptionEventAuthorityException error)', 'catch (ApiHttpException error) when')
        self.ordered(parent, '!ReferenceEquals(api, client)', 'error.StatusCode == 401', 'TakeCaptionEventClearance',
                     'MatchesUiScope(ticket)', 'TakeCaptionEventClearance')
        for forbidden in ('MatchesUiTicket', 'snapshotSerial', 'IsCurrentSnapshot(', 'IsCancellationRequested'):
            self.assertNotIn(forbidden, parent)

    def test_08_only_automatic_path_gets_one_event_page_before_existing_full_get(self):
        refresh = section(UI, 'private async Task RefreshSnapshot', 'private static TextBox ContentTextBox')
        self.ordered(refresh, 'if (automatic)', 'await client.ReadCaptionEventsAsync(after, cancellation.Token)',
                     'if (!IsCurrentSnapshot(ticket)', 'captionChanges.Prepare(', 'if (!proposal.RequiresRefresh)',
                     'captionChanges.Commit(proposal, false', 'return;', 'await client.SnapshotAsync()')
        self.assertEqual(refresh.count('await client.ReadCaptionEventsAsync'), 1)
        self.assertEqual(refresh.count('await client.SnapshotAsync()'), 1)
        self.assertNotIn('while (', refresh)
        quiet = section(refresh, 'if (!proposal.RequiresRefresh)', '// Manual, preflight')
        for forbidden in ('captions.', 'SelectedAccess =', 'RememberFullSnapshot', 'ObserveCaptureGateAuthority', 'RememberCaptureGateSnapshotLocked'):
            self.assertNotIn(forbidden, quiet)
        self.assertIn('private Task Snapshot() => RefreshSnapshot(false)', UI)
        self.assertIn('await client.RefreshCapturePermissionAsync()', UI)

    def test_09_full_get_commits_only_after_publish_current_guard_and_stop_reset(self):
        refresh = section(UI, 'private async Task RefreshSnapshot', 'private static TextBox ContentTextBox')
        self.ordered(refresh, 'await client.SnapshotAsync()', 'if (!IsCurrentSnapshot(ticket)) return',
                     'ObserveManagementAuthority(); ObserveCaptureGateAuthority()', 'captions.Accept(snapshot, ticket.Sid)',
                     'transcript.Text = next.Render()', 'DropLiveCaptions()', 'await stopping',
                     'if (!IsCurrentSnapshot(ticket) || cancellation.IsCancellationRequested) return',
                     'captionChanges.Commit(proposal, true', 'captionChanges.RememberFullSnapshot')
        commit = section(FEED, 'public bool Commit(', 'public void Abandon(')
        self.ordered(commit, 'proposal.RequiresRefresh && !fullSnapshotAccepted', 'cursor = proposal.Cursor',
                     'if (fullSnapshotAccepted) RememberFullSnapshot(now, acceptedSnapshotHasVolatile)')
        self.assertNotIn('snapshot.Cursor', refresh + commit)
        failure = section(refresh, '        catch' + chr(10), '        finally' + chr(10))
        self.assertIn('DropLiveCaptions()', failure)
        self.assertNotIn('Commit(', failure)

    def test_10_resets_precede_await_and_old_finally_cannot_unlock_new_busy_owner(self):
        for first, last in [('private void ClearCaptionState', 'private void DropLiveCaptions'),
                            ('private void DropLiveCaptions', 'private bool HasUploadingTrack'),
                            ('private async Task Start(', 'private Task Stop(')]:
            self.assertIn('ResetCaptionChangeFeed()', section(UI, first, last))
        start = section(UI, 'private async Task Start(', 'private Task Stop(')
        self.ordered(start, 'ResetCaptionChangeFeed()', 'await client.RefreshCapturePermissionAsync()')
        reset = section(UI, 'private void ResetCaptionChangeFeed', 'private string? selectedSessionId')
        self.ordered(reset, 'captionChanges.Reset()', 'snapshotCancellation?.Cancel()')
        for needle in ('ReferenceEquals(snapshotBusyOwner, owner)', 'ReferenceEquals(snapshotCancellation, cancellation)',
                       'captionChanges.Abandon(proposal)', 'managementBusyOwner != null', 'contentBusyOwner != null',
                       'loginBusyOwner != null', 'exportCancellation != null',
                       'Stopwatch.GetElapsedTime(lastSnapshotAt) < TimeSpan.FromSeconds(1)'):
            self.assertIn(needle, UI)
        for hook in ('origin.TextChanged +=', 'Deactivated +='):
            line = next(line for line in UI.splitlines() if hook in line and 'ResetCaptionChangeFeed()' in line)
            self.ordered(line, 'ResetCaptionChangeFeed()', 'snapshotSerial++', 'CancelCaptureGate()')
        pure_reset = section(FEED, 'public void Reset()', 'public bool MetadataDue')
        for needle in ('cursor = "0"', 'initialized = false', 'hadVolatile = false', 'pending = null', 'metadataRefreshedAt = null'):
            self.assertIn(needle, pure_reset)


class WindowsEventFiniteReferenceTests(unittest.TestCase):
    def test_11_signed64_canonical_values_and_noncanonical_candidates(self):
        rng = random.Random(151501)
        for number in [0, 1, 9007199254740993, 9223372036854775807] + [rng.randrange(2**63) for _ in range(200)]:
            self.assertEqual(cursor(str(number)), number)
        for bad in ('', True, 0, 1.0, '00', '01', '-1', '+1', '1e3', '1E3', '1.0', '1' + chr(10), ' 1', '１２', '9223372036854775808'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cursor(bad)

    def test_12_initial_zero_and_lower_resync_always_need_real_snapshot(self):
        detector = ChangeDetector()
        for second in range(3):
            proposal = detector.prepare(initial('0'), now=second)
            self.assertTrue(proposal.needs_snapshot)
            detector.commit(proposal, True)
            self.assertTrue(detector.initialized)
        detector = ready()
        payload = {**initial('0'), 'resync_required': True}
        proposal = detector.prepare(payload, now=1)
        detector.commit(proposal, True)
        self.assertEqual(detector.cursor, '0')
        for invalid in ({**delta(), 'resync_required': True}, delta('0'), {**initial(), 'events': [state()]}):
            with self.assertRaises(ValueError):
                page(invalid, 'session', '0')

    def test_13_quiet_delta_never_renews_metadata_and_fifteen_seconds_forces_full(self):
        detector = ready()
        capture_authority = {'age': 0, 'permission': 'unchanged'}
        for second in range(1, 15):
            proposal = detector.prepare(delta(), now=second)
            self.assertFalse(proposal.needs_snapshot)
            detector.commit(proposal)
            self.assertEqual(detector.metadata_at, 0)
            self.assertEqual(capture_authority, {'age': 0, 'permission': 'unchanged'})
        proposal = detector.prepare(delta(), now=15)
        self.assertTrue(proposal.needs_snapshot)
        detector.commit(proposal, True)
        self.assertEqual(detector.metadata_at, 15)

    def test_14_current_and_previous_partials_and_drafts_force_clear_refresh(self):
        detector = ready()
        for payload in (delta(partials=[partial()]), delta(), {**delta(), 'translation_drafts': [{}]}, delta()):
            proposal = detector.prepare(payload, now=(detector.clock or 0) + 1)
            self.assertTrue(proposal.needs_snapshot)
            detector.commit(proposal, True)
        self.assertFalse(detector.prepare(delta(), now=5).needs_snapshot)
        for bad in (None, 'rows', [partial()] * 65, [partial(), partial()], [{**partial(), 'cursor': '1'}],
                    [{**partial(), 'source_revision': 2}], [{**partial(), 'translated_text': 'not partial'}]):
            with self.assertRaises(ValueError):
                page({**delta(), 'partial_segments': bad}, 'session', '1')

    def test_15_failed_full_snapshot_never_advances_and_same_event_can_retry(self):
        detector = ready()
        for second in (1, 2, 3):
            proposal = detector.prepare(delta('2', [state()]), now=second)
            self.assertTrue(proposal.needs_snapshot)
            with self.assertRaises(ValueError):
                detector.commit(proposal, False)
            self.assertEqual((detector.cursor, detector.metadata_at), ('1', 0))
            detector.abort(proposal)
        detector.commit(detector.prepare(delta('2', [state()]), now=4), True)
        self.assertEqual((detector.cursor, detector.metadata_at), ('2', 4))

    def test_16_reset_forged_or_old_proposal_cannot_commit_or_abort_new_work(self):
        detector = ready()
        old = detector.prepare(delta('2', [state()]), now=1)
        for fake in (replace(old), copy.deepcopy(old)):
            with self.assertRaises(ValueError):
                detector.commit(fake, True)
        detector.reset()
        fresh = detector.prepare(initial('3'), now=2)
        detector.abort(old)
        with self.assertRaises(ValueError):
            detector.commit(old, True)
        self.assertIs(detector.pending, fresh)
        detector.commit(fresh, True)
        self.assertEqual(detector.cursor, '3')

    def test_17_bad_last_event_scope_order_or_cursor_rejects_whole_page(self):
        detector = ready()
        before = (detector.cursor, detector.had_volatile, detector.metadata_at, detector.pending)
        candidates = [delta('3', [state('2'), {**state('3'), 'session_id': 'foreign'}]),
                      delta('3', [state('3'), state('2')]), delta('2', [state('2'), state('2')]),
                      delta('3', [state('2')]), delta('3'), delta('2', [{**state(), 'type': 'usage'}]),
                      delta('2', [{**state(), 'event_id': 'evt_other'}]), {**delta(), 'resync_required': 0}]
        for invalid in candidates:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                detector.prepare(invalid, now=1)
            self.assertEqual((detector.cursor, detector.had_volatile, detector.metadata_at, detector.pending), before)

    def test_18_closed_event_family_actual_flags_numbers_timestamps_and_text_bounds(self):
        for kind in ('asr.final', 'translation.final', 'warning'):
            row = segment(kind=kind)
            if kind == 'warning':
                row.update(code='translation_failed', retryable=True)
            self.assertEqual(page(delta('2', [row]), 'session', '1').count, 1)
        invalids = [
            {**state(), 'completed': 1}, {**state(), 'version': True}, {**state(), 'state': 'complete'},
            *[{**state(), 'created': value} for value in (True, -1, float('nan'), float('inf'), 253402300800)],
            *[{**segment(), field: value} for field, value in [('revision', True), ('source_revision', 3),
                ('start_ms', -1), ('end_ms', 2**53), ('end_ms', -1), ('is_final', 1),
                ('source_text', ' '), ('source_text', 'x' * 2001), ('source_text', chr(0xD800)), ('translated_text', 'x' * 4001)]],
            {**segment(kind='warning'), 'code': 'unknown', 'retryable': True},
            {**segment(kind='warning'), 'code': 'translation_queue_full', 'retryable': 1},
        ]
        for invalid in invalids:
            with self.subTest(invalid=repr(invalid)), self.assertRaises(ValueError):
                page(delta('2', [invalid]), 'session', '1')

    def test_19_bounded_pages_global_cursor_gaps_and_volatile_arrays(self):
        events = [state(str(10 + index * 7)) for index in range(100)]
        response = delta(events[-1]['cursor'], events)
        detector = ready()
        proposal = detector.prepare(response, now=1)
        self.assertEqual(proposal.summary.count, 100)
        self.assertEqual(detector.cursor, '1')
        detector.commit(proposal, True)
        self.assertEqual(detector.cursor, events[-1]['cursor'])
        self.assertEqual(page(delta(partials=[partial('t' + str(index)) for index in range(64)]), 'session', '1').volatile, True)
        for bad in (delta('1000', events + [state('1000')]), {**delta(), 'translation_drafts': [{}] * 65},
                    {**delta(), 'translation_drafts': False}, {**delta(), 'partial_segments': [partial('t' + str(i)) for i in range(65)]}):
            with self.assertRaises(ValueError):
                page(bad, 'session', '1')

    def test_20_seeded_two_phase_invariants_and_clock_rewind(self):
        rng = random.Random(151520)
        detector = ready()
        accepted_cursor = 1
        for second in range(1, 151):
            changed = bool(rng.randrange(3) == 0)
            candidate = accepted_cursor + rng.randrange(1, 8) if changed else accepted_cursor
            payload = delta(str(candidate), [state(str(candidate))] if changed else ())
            before = detector.cursor
            proposal = detector.prepare(payload, now=second)
            self.assertEqual(detector.cursor, before)
            self.assertFalse(hasattr(proposal.summary, 'events'))
            if proposal.needs_snapshot and rng.randrange(5) == 0:
                detector.abort(proposal)
                self.assertEqual(detector.cursor, before)
            else:
                detector.commit(proposal, proposal.needs_snapshot)
                accepted_cursor = candidate
                self.assertEqual(detector.cursor, str(accepted_cursor))
        for bad_clock in (-1, True, float('nan'), 149):
            with self.assertRaises(ValueError):
                detector.prepare(delta(detector.cursor), now=bad_clock)
        self.assertIn('lastClock.HasValue && now < lastClock.Value', FEED)
        self.assertNotIn('DateTimeOffset', API)

    def test_21_later_accepted_snapshot_partial_forces_next_empty_clear_get(self):
        # Event read may be empty before the later, real full GET observes a new partial.
        detector = ready()
        proposal = detector.prepare(delta(), now=15)
        self.assertFalse(proposal.summary.volatile)
        self.assertTrue(proposal.needs_snapshot)
        detector.commit(proposal, True, snapshot_volatile=True)
        self.assertEqual(detector.cursor, '1')
        self.assertTrue(detector.had_volatile)
        clear = detector.prepare(delta(), now=16)
        self.assertTrue(clear.needs_snapshot)
        detector.commit(clear, True, snapshot_volatile=False)
        self.assertFalse(detector.had_volatile)
        quiet = detector.prepare(delta(), now=17)
        self.assertFalse(quiet.needs_snapshot)
        detector.commit(quiet)
        # An explicit manual full GET must remember the trusted rendered partial flag too.
        detector.remember_snapshot(18, True)
        self.assertEqual(detector.cursor, '1')
        clear = detector.prepare(delta(), now=19)
        self.assertTrue(clear.needs_snapshot)
        detector.commit(clear, True, snapshot_volatile=False)
        self.assertFalse(detector.had_volatile)
        self.assertIn('proposal.HasVolatile || (fullSnapshotAccepted && acceptedSnapshotHasVolatile)', FEED)
        self.assertIn('metadataRefreshedAt = now; hadVolatile = acceptedSnapshotHasVolatile', FEED)
        self.assertIn('captionChanges.Commit(proposal, true, CaptionNow(), next.Partials.Count > 0 || next.Drafts.Count > 0)', UI)
        self.assertIn('captionChanges.RememberFullSnapshot(CaptionNow(), next.Partials.Count > 0 || next.Drafts.Count > 0)', UI)


if __name__ == '__main__':
    unittest.main()
