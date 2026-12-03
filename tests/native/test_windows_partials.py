"""Windows source assertions + independent Python oracle only, NOT C# execution.

No .NET/NAudio/native SDK/compiler/app, service, socket, browser, audio, model,
container, subprocess or package installation. Reference JSON is synthetic and
never evidence of native caption recognition or runtime acceptance.
"""
import copy
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from caption_reference import ProjectionRejected, ScopedProjection, project

APP = ROOT / "apps/windows"
API = (APP / "Native/ApiClient.cs").read_text(encoding="utf-8")
UI = (APP / "MainWindow.cs").read_text(encoding="utf-8")
PROJECTION = (APP / "Native/CaptionProjection.cs").read_text(encoding="utf-8")


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


def row(segment="seg", track="tr1", *, final=False, revision=1):
    return {"id": segment, "segment_id": segment, "session_id": "s1", "track_id": track,
            "revision": revision, "source_revision": revision, "start_ms": 0, "end_ms": 20,
            "source_text": "synthetic source", "translated_text": "synthetic translation" if final else None,
            "is_final": final, "model_profile_version": "fixture-online-profile"}


def snapshot(durable=(), partials=()):
    return {"id": "s1", "tracks": [{"id": "tr1"}, {"id": "tr2"}],
            "segments": list(durable), "partial_segments": list(partials)}


class WindowsPartialSourceTests(unittest.TestCase):
    def ordered(self, source, *pieces):
        position = 0
        for piece in pieces:
            index = source.find(piece, position)
            self.assertNotEqual(index, -1, f"Missing/out-of-order source guard: {piece}")
            position = index + len(piece)

    def test_full_snapshot_has_bounded_separate_durable_and_live_validation(self):
        for needle in ["MaxDurableSegments = 10000", "MaxPartialSegments = 64", "MaxRenderedDurable = 200",
                       'RequiredArray(snapshot, "tracks", 100)', 'RequiredArray(snapshot, "segments", MaxDurableSegments)',
                       'snapshot.TryGetProperty("partial_segments", out var live)',
                       "live.ValueKind != JsonValueKind.Array", "live.GetArrayLength() > MaxPartialSegments"]:
            self.assertIn(needle, PROJECTION)
        self.ordered(PROJECTION, 'ReadString(snapshot, "id") != expectedSid',
                     'RequiredArray(snapshot, "segments", MaxDurableSegments)',
                     'snapshot.TryGetProperty("partial_segments", out var live)', "Interlocked.Exchange(ref current, next)")

    def test_track_id_keys_final_precedence_and_duplicates_reject_not_last_wins(self):
        for needle in ['TrackId + ":" + Id', "!knownTracks.Add(id)", "!tracks.Contains(track)",
                       "!finalKeys.Add(parsed.Key)", "!partialKeys.Add(parsed.Key)", "!partialTracks.Add(parsed.TrackId)",
                       "if (!finalKeys.Contains(parsed.Key)) partials.Add(parsed)"]:
            self.assertIn(needle, PROJECTION)
        self.assertNotIn("current.Durable.Concat", PROJECTION)
        self.assertNotIn("finalKeys[", PROJECTION)

    def test_strict_numbers_ids_and_literal_final_flags(self):
        for needle in ["9007199254740991", "value.ValueKind != JsonValueKind.Number", "!value.TryGetInt64(out var number)",
                       "number < minimum || number > MaxSafeInteger", "sourceRevision > revision", 'ReadInteger(row, "revision", 1)',
                       'ReadInteger(row, "source_revision", 1)', 'ReadInteger(row, "start_ms", 0)',
                       'ReadInteger(row, "end_ms", 0)', "end < start", "JsonValueKind.False : JsonValueKind.True",
                       "value.Length is >= 1 and <= 128", "!names.Add(property.Name)"]:
            self.assertIn(needle, PROJECTION)
        for coercion in ["Convert.ToInt", "GetDouble", "long.Parse", "bool.Parse"]:
            self.assertNotIn(coercion, PROJECTION)

    def test_unicode_scalar_text_limits_and_unsafe_category_rejection(self):
        for needle in ['ReadText(row, "source_text", 2000)', 'ReadText(row, "translated_text", 4000)',
                       "Rune.TryGetRuneAt", "++count > maximum", "rune.Utf16SequenceLength",
                       "UnicodeCategory.Control", "UnicodeCategory.Format", "UnicodeCategory.Surrogate"]:
            self.assertIn(needle, PROJECTION)
        self.assertNotIn("text.Length > maximum", PROJECTION)

    def test_partial_scope_null_translation_equal_revision_and_no_cursor(self):
        for needle in ['partial ? "segment_id" : "id"', 'partial ? "id" : "segment_id"',
                       "CheckSession(row, expectedSid, partial)", "if (partial) throw Invalid()",
                       "sourceRevision != revision", "string.IsNullOrWhiteSpace(source)",
                       'row.TryGetProperty("cursor", out _)', 'row.TryGetProperty("event_id", out _)',
                       'kind.GetString() != "asr.partial"', "or '_' or '-' or '.' or ':'",
                       'ReadInteger(row, "epoch", 0) > uint.MaxValue']:
            self.assertIn(needle, PROJECTION)

    def test_immutable_atomic_swap_and_render_only_public_caption_text(self):
        accept = section(PROJECTION, "public CaptionView Accept", "public void Clear()")
        self.assertEqual(accept.count("Interlocked.Exchange(ref current, next)"), 1)
        self.ordered(accept, "foreach (var row in live.EnumerateArray())",
                     "TranslationDraft.Parse(row, expectedSid, knownTracks)", "candidates.Add(parsed)",
                     "new CaptionView(durable.ToArray(), partials.ToArray(), drafts.ToArray())", "Interlocked.Exchange(ref current, next)")
        for needle in ["Array.AsReadOnly", "IReadOnlyList<CaptionRow>", "sealed record CaptionRow",
                       "Durable.TakeLast(CaptionProjection.MaxRenderedDurable)", "识别中·临时原文/未翻译",
                       "row.SourceText", "row.TranslatedText"]:
            self.assertIn(needle, PROJECTION)
        for forbidden in ["JsonSerializer.Serialize", "reviewed_source_text", "reviewed_translated_text", "human_edit_version",
                          "No server subtitle segments", "GetRawText"]:
            self.assertNotIn(forbidden, PROJECTION + UI)

    def test_api_snapshot_is_validated_and_typed_http_preserves_fixed_401(self):
        helper = section(API, "private async Task<JsonElement> SnapshotValidatedAsync", "private static void ValidateTrackGrant")
        self.ordered(helper, "sid = SessionId", "ticket = generation", "await SendCoreAsync(HttpMethod.Get",
                     "new CaptionProjection().Accept(snapshot, sid)", "CheckGeneration(ticket)", "SessionId != sid", "return snapshot")
        self.assertIn("public Task<JsonElement> SnapshotAsync() => SnapshotValidatedAsync()", API)
        self.assertIn("public int StatusCode", API)
        self.assertIn("throw new ApiHttpException(401, error.Message", helper)
        core = section(API, "private async Task<JsonElement> SendCoreAsync", "private void CheckNotDisposed")
        self.ordered(core, "CheckGeneration(ticket)", "if (bearer != token)", "ClearCredentialsLocked()",
                     'throw new InvalidOperationException("Login required; in-memory credentials cleared")',
                     "if (!response.IsSuccessStatusCode) throw new ApiHttpException", "response.Content.ReadAsStreamAsync()")
        self.assertEqual(core.count("await http.SendAsync(request)"), 1)

    def test_ui_ticket_is_captured_before_await_and_checked_before_atomic_apply(self):
        refresh = section(UI, "private async Task RefreshSnapshot", "private async Task Start(")
        self.ordered(refresh, "var client = api; var sid = selectedSessionId",
                     "new SnapshotTicket(client, sid, uiIdentity, ++snapshotSerial, client.ScopeGeneration, automatic)",
                     "await client.SnapshotAsync()", "if (!IsCurrentSnapshot(ticket)) return",
                     "captions.Accept(snapshot, ticket.Sid)", "transcript.Text = next.Render()")
        current = section(UI, "private bool MatchesUiScope", "private Task InvalidateCaptionScope")
        for needle in ["!closing", "ReferenceEquals(api, ticket.Client)", "uiIdentity == ticket.UiIdentity",
                       "snapshotSerial == ticket.Serial", "selectedSessionId == ticket.Sid",
                       "ticket.Client.SessionId == ticket.Sid", "ticket.Client.ScopeGeneration == ticket.ApiGeneration",
                       "error.ClearedGeneration == ticket.Client.ScopeGeneration"]:
            self.assertIn(needle, current)

    def test_identity_transitions_clear_captions_before_any_await(self):
        for first, last in [("private async Task Login()", "private async Task Logout()"),
                            ("private async Task Logout()", "private async Task CreateSession()"),
                            ("private async Task CreateSession()", "private Task Snapshot()")]:
            lifecycle = section(UI, first, last)
            self.ordered(lifecycle, "ClearCaptionState(); selectedSessionId = null", "await")
        closing = section(UI, "Closing +=", "private void AddTrack")
        self.ordered(closing, "closing = true", "ClearCaptionState()", "timer.Stop()", "api = null", "ClearCredentials()", "await StopAll()")
        clear = section(UI, "private void ClearCaptionState", "private void DropLiveCaptions")
        self.ordered(clear, "uiIdentity = Guid.NewGuid()", "snapshotSerial++", "captions.Clear()", "transcript.Clear()")

    def test_polling_is_single_flight_one_second_and_upload_only_manual_same_path(self):
        refresh = section(UI, "private async Task RefreshSnapshot", "private async Task Start(")
        self.ordered(refresh, "closing || snapshotPending", "!HasUploadingTrack()",
                     "Stopwatch.GetElapsedTime(lastSnapshotAt) < TimeSpan.FromSeconds(1)",
                     "snapshotPending = true", "await client.ReadCaptionEventsAsync(after, cancellation.Token)",
                     "captionChanges.Prepare(after, page, CaptionNow())", "if (!proposal.RequiresRefresh)",
                     "captionChanges.Commit(proposal, false, CaptionNow())", "await client.SnapshotAsync()",
                     "if (ReferenceEquals(snapshotBusyOwner, owner)) { snapshotBusyOwner = null; snapshotPending = false; }")
        self.assertIn("if (ReferenceEquals(snapshotCancellation, cancellation)) snapshotCancellation = null", refresh)
        self.assertIn("private Task Snapshot() => RefreshSnapshot(false)", UI)
        self.assertIn("if (!busy && HasUploadingTrack()) _ = RefreshSnapshot(true)", UI)
        self.assertIn("t.Source != null && t.Stream != null && t.StopTask == null", UI)
        for first, last in [("public MainWindow()", "private void AddTrack"),
                            ("private async Task Login()", "private async Task Logout()"),
                            ("private async Task CreateSession()", "private Task Snapshot()"),
                            ("private async Task Start(", "private Task Stop(")]:
            self.assertNotIn("SnapshotAsync()", section(UI, first, last))

    def test_current_scope_denials_clear_caption_session_and_stop_both_not_bearer(self):
        refresh = section(UI, "private async Task RefreshSnapshot", "private async Task Start(")
        self.ordered(refresh, "error.StatusCode is 401 or 403 or 404 or 410",
                     "if (!IsCurrentRejection(ticket, error)) return", "await InvalidateCaptionScope")
        invalidate = section(UI, "private Task InvalidateCaptionScope", "private async Task RefreshSnapshot")
        self.ordered(invalidate, "ClearCaptionState()", "selectedSessionId = null", "client.ClearSessionSelection()",
                     "track.Starting?.Cancel()", "track.Source?.RequestStopForFailure", "return StopAll()")
        selection = section(API, "public void ClearSessionSelection()", "public ApiClient(")
        for value in ["generation = Guid.NewGuid()", "SessionId = null", "pendingSession = null", "pendingTracks.Clear()"]:
            self.assertIn(value, selection)
        self.assertNotIn("bearer =", selection)
        self.assertNotIn("ClearCredentials", invalidate)

    def test_fresh_read_failure_and_stop_drop_live_while_stale_result_cannot_populate(self):
        refresh = section(UI, "private async Task RefreshSnapshot", "private async Task Start(")
        self.ordered(refresh, "if (IsCurrentSnapshot(ticket))", "DropLiveCaptions()", "MatchesUiScope(ticket)",
                     "client.ScopeGeneration != ticket.ApiGeneration", "await InvalidateCaptionScope")
        drop = section(UI, "private void DropLiveCaptions()", "private bool HasUploadingTrack()")
        self.ordered(drop, "ResetCaptionChangeFeed()", "snapshotSerial++", "captions.DropPartials()", "transcript.Text = captions.Current.Render()")
        stop = section(UI, "private Task Stop(", "private static async Task ClearStop")
        self.ordered(stop, "DropLiveCaptions()", "t.Starting?.Cancel()")
        start = section(UI, "private async Task Start(", "private Task Stop(")
        self.assertNotIn("uiIdentity =", start)
        self.assertNotIn("ClearCaptionState()", start)

    def test_stop_only_serial_change_cannot_suppress_current_authorization_wipe(self):
        identity = section(UI, "private bool MatchesUiScope", "private bool MatchesUiTicket")
        for guard in ["!closing", "ReferenceEquals(api, ticket.Client)", "uiIdentity == ticket.UiIdentity",
                      "selectedSessionId == ticket.Sid"]:
            self.assertIn(guard, identity)
        self.assertNotIn("snapshotSerial", identity)
        render = section(UI, "private bool MatchesUiTicket", "private bool IsCurrentRejection")
        self.assertIn("MatchesUiScope(ticket) && snapshotSerial == ticket.Serial", render)
        rejection = section(UI, "private bool IsCurrentRejection", "private Task InvalidateCaptionScope")
        self.assertIn("MatchesUiScope(ticket)", rejection)
        self.assertNotIn("MatchesUiTicket", rejection)
        self.assertNotIn("HasUploadingTrack", rejection)
        self.assertIn("error.ClearedGeneration == ticket.Client.ScopeGeneration", rejection)
        self.assertIn("ticket.Client.ScopeGeneration == ticket.ApiGeneration", rejection)
        self.assertIn(": snapshotSerial == ticket.Serial && ticket.Client.SessionId == ticket.Sid", rejection)


class WindowsPartialReferenceTests(unittest.TestCase):
    def test_shared_synthetic_vectors_have_declared_oracle_outcomes(self):
        fixture = json.loads((HERE / "caption-vectors.json").read_text(encoding="utf-8"))
        self.assertEqual(len(fixture["vectors"]), 29)
        for vector in fixture["vectors"]:
            with self.subTest(vector=vector["name"]):
                if not vector["expected"]["accept"]:
                    with self.assertRaises(ProjectionRejected):
                        project(vector["snapshot"], fixture["expected_session_id"])
                else:
                    value = project(vector["snapshot"], fixture["expected_session_id"])
                    self.assertEqual(len(value["segments"]), vector["expected"]["durable_count"])
                    self.assertEqual(len(value["partial_segments"]), vector["expected"]["partial_count"])

    def test_reference_replaces_live_and_final_keys_include_nonrendered_durable(self):
        state = ScopedProjection(); state.reset("account", "s1")
        for revision in range(1, 101):
            self.assertTrue(state.accept(state.begin(), snapshot(partials=[row(revision=revision)])))
            self.assertEqual(len(state.value["partial_segments"]), 1)
            self.assertEqual(state.value["segments"], [])
        finals = [row(f"d{i}", final=True) for i in range(201)]
        state.accept(state.begin(), snapshot(finals, [row("d0", revision=999)]))
        self.assertEqual(len(state.value["segments"]), 201)
        self.assertEqual(state.value["partial_segments"], [])
        legacy = snapshot(finals); del legacy["partial_segments"]
        state.accept(state.begin(), legacy)
        self.assertEqual(state.value["partial_segments"], [])
        state.accept(state.begin(), snapshot())
        self.assertEqual(state.value, {"segments": [], "partial_segments": []})

    def test_reference_invalid_whole_snapshot_and_stale_identity_serial_are_atomic(self):
        state = ScopedProjection(); state.reset("account", "s1")
        state.accept(state.begin(), snapshot([row("durable", final=True)], [row()]))
        before = copy.deepcopy(state.value)
        bad = snapshot([row("valid", final=True)], [dict(row(), revision=True)])
        with self.assertRaises(ProjectionRejected):
            state.accept(state.begin(), bad)
        self.assertEqual(state.value, before)
        old = state.begin(); new = state.begin()
        self.assertTrue(state.accept(new, snapshot([row("new", final=True)])))
        self.assertFalse(state.accept(old, snapshot(partials=[row()])))
        self.assertFalse(state.failed(old, 401))
        replacement = copy.deepcopy(state.value)
        previous_account = state.begin(); state.reset("other-account", "s1")
        state.accept(state.begin(), snapshot([row("other", final=True)]))
        self.assertFalse(state.accept(previous_account, snapshot()))
        self.assertFalse(state.failed(previous_account, 403))
        self.assertNotEqual(state.value, replacement)
        old = state.begin(); state.reset()
        self.assertFalse(state.accept(old, snapshot(partials=[row()])))
        self.assertEqual(state.value, {"segments": [], "partial_segments": []})

    def test_reference_sensitive_http_clears_all_but_network_only_live(self):
        for code in (401, 403, 404, 410, 500, None):
            with self.subTest(status=code):
                state = ScopedProjection(); state.reset("account", "s1")
                state.accept(state.begin(), snapshot([row("durable", final=True)], [row()]))
                state.failed(state.begin(), code)
                self.assertEqual(state.value["partial_segments"], [])
                self.assertEqual(len(state.value["segments"]), 0 if code in (401, 403, 404, 410) else 1)
                self.assertEqual(state.owner, None if code == 401 else "account")
                self.assertEqual(state.session, None if code in (401, 403, 404, 410) else "s1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
