"""Twenty baseline + one local-drain Windows source/Python finite-reference checks, NOT C# execution.

No native compiler/SDK/app, listener, sockets, browser, capture, audio, model/provider,
installation or container is used. Source checks do not execute JsonElement decoding,
Unicode handling or WPF rendering; synthetic reference results are not runtime evidence.
"""
import copy
from pathlib import Path
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from translation_draft_reference import FIELDS, DraftProjectionReference, draft, project
from desktop_event_reference import ChangeDetector

APP = ROOT / "apps/windows"
MODEL = (APP / "Native/TranslationDraft.cs").read_text(encoding="utf-8")
PROJECTION = (APP / "Native/CaptionProjection.cs").read_text(encoding="utf-8")
UI = (APP / "MainWindow.cs").read_text(encoding="utf-8")
API = (APP / "Native/ApiClient.cs").read_text(encoding="utf-8")
FEED = (APP / "Native/CaptionChangeFeed.cs").read_text(encoding="utf-8")
MAX_SAFE = 9007199254740991


def section(source, first, last):
    start = source.index(first)
    return source[start:source.index(last, start + len(first))]


def candidate(track="tr1", segment="seg", **changes):
    value = {"session_id": "s1", "track_id": track, "segment_id": segment,
             "source_revision": 5, "revision": 2, "start_ms": 20, "end_ms": 100,
             "source_text": "synthetic source", "translated_text": "候选译文",
             "is_final": False, "kind": "translation-draft", "source_basis": "observed-prefix",
             "model_profile_version": "draft-profile_1"}
    value.update(changes)
    return value


def source(track="tr1", segment="seg", final=False, **changes):
    value = {"id": segment, "segment_id": segment, "session_id": "s1", "track_id": track,
             "source_revision": 5, "revision": 5, "start_ms": 20, "end_ms": 100,
             "source_text": "synthetic source continues", "translated_text": None,
             "is_final": final, "model_profile_version": "asr-profile"}
    value.update(changes)
    return value


def snapshot(*, drafts=None, partials=None, durable=()):
    return {"id": "s1", "tracks": [{"id": "tr1"}, {"id": "tr2"}], "segments": list(durable),
            "partial_segments": [source()] if partials is None else list(partials),
            "translation_drafts": [candidate()] if drafts is None else list(drafts)}


class WindowsTranslationDraftTests(unittest.TestCase):
    def ordered(self, text, *pieces):
        offset = 0
        for piece in pieces:
            found = text.find(piece, offset)
            self.assertNotEqual(found, -1, "Missing/out-of-order source guard: " + piece)
            offset = found + len(piece)

    def test_01_independent_typed_collection_and_trailing_default(self):
        self.assertIn("public sealed record TranslationDraft(", MODEL)
        self.assertIn("public IReadOnlyList<TranslationDraft> Drafts { get; }", PROJECTION)
        self.assertIn("TranslationDraft[]? drafts = null", PROJECTION)
        self.assertIn("Drafts = Array.AsReadOnly(drafts ?? Array.Empty<TranslationDraft>())", PROJECTION)
        row = section(PROJECTION, "public sealed record CaptionRow", "public sealed class CaptionView")
        self.assertNotIn("TranslationDraft", row)
        self.assertNotIn("JsonElement { get;", MODEL)
        self.assertNotIn("CaptionRow(", MODEL)
        value = snapshot(durable=[source(segment="done", final=True)])
        before = copy.deepcopy(value)
        state = DraftProjectionReference()
        self.assertTrue(state.accept(state.ticket(), value))
        value["translation_drafts"][0]["translated_text"] = "changed outside"
        self.assertEqual(state.drafts, before["translation_drafts"])
        self.assertEqual(state.durable, before["segments"])
        self.assertIsNone(state.partials[0]["translated_text"])

    def test_02_exact_thirteen_fields_and_only_optional_event_type(self):
        fields = section(MODEL, "RequiredFields =", "public string Key")
        self.assertEqual(set(re.findall(r'"([a-z_]+)"', fields)), FIELDS)
        self.assertEqual(len(FIELDS), 13)
        self.assertIn("!names.Add(property.Name)", MODEL)
        self.assertIn('property.Name != "type"', MODEL)
        self.assertIn("!RequiredFields.IsSubsetOf(names)", MODEL)
        for field in FIELDS:
            value = candidate()
            del value[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                draft(value, "s1", {"tr1"})
        for extra in ("id", "event_id", "cursor", "epoch", "human_edit", "owner", "tenant", "usage"):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                draft(candidate(**{extra: "forbidden"}), "s1", {"tr1"})
        self.assertEqual(draft(candidate(type="translation.partial"), "s1", {"tr1"})["type"], "translation.partial")
        for bad in (None, True, 1, "asr.partial", "translation.final"):
            with self.subTest(type=bad), self.assertRaises(ValueError):
                draft(candidate(type=bad), "s1", {"tr1"})

    def test_03_actual_string_ids_bool_and_fixed_protocol_literals(self):
        self.assertIn("final.ValueKind != JsonValueKind.False", MODEL)
        self.assertIn("value.ValueKind != JsonValueKind.String", MODEL)
        self.assertIn("value.Length is < 1 or > 128", MODEL)
        self.assertNotIn("or '.' or ':'", MODEL)
        for field in ("session_id", "track_id", "segment_id", "model_profile_version"):
            for bad in (None, True, 5, "", "x" * 129, "tr.1", "tr:1", "tr\n", "轨道", "Ａ"):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    draft(candidate(**{field: bad}), "s1", {"tr1"})
        for field, values in {"is_final": (True, 0, 1, "false", None),
                              "kind": (None, 0, "asr.partial", "translation.final"),
                              "source_basis": (None, False, "stable", "max_wait")}.items():
            for bad in values:
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    draft(candidate(**{field: bad}), "s1", {"tr1"})

    def test_04_safe_positive_independent_versions_canonical_integer_and_two_hours(self):
        integer = section(MODEL, "private static long Integer", "private static string String")
        for needle in ("value.ValueKind != JsonValueKind.Number", "value.GetRawText()",
                       "raw.Length is < 1 or > 16", "!value.TryGetInt64(out var number)",
                       "number < minimum || number > maximum", "c is >= '0' and <= '9'"):
            self.assertIn(needle, integer)
        self.assertNotIn("sourceRevision > revision", MODEL)
        self.assertNotIn("SourceRevision == Revision", MODEL)
        for first, second in ((MAX_SAFE, 1), (1, MAX_SAFE), (7, 7)):
            value = draft(candidate(source_revision=first, revision=second), "s1", {"tr1"})
            self.assertEqual((value["source_revision"], value["revision"]), (first, second))
        for field in ("source_revision", "revision"):
            for bad in (None, True, False, 0, -1, 1.0, "1", MAX_SAFE + 1):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    draft(candidate(**{field: bad}), "s1", {"tr1"})
        self.assertEqual(draft(candidate(start_ms=0, end_ms=7200000), "s1", {"tr1"})["end_ms"], 7200000)
        for changes in ({"start_ms": -1}, {"end_ms": 7200001}, {"start_ms": 101},
                        {"start_ms": True}, {"end_ms": "100"}, {"end_ms": 100.0}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                draft(candidate(**changes), "s1", {"tr1"})

    def test_05_literal_text_astral_points_whitespace_and_local_raw_unicode_guard(self):
        self.assertIn("MaximumTextPoints = 2000", MODEL)
        self.assertIn("Rune.TryGetRuneAt(text, offset, out var rune)", MODEL)
        self.assertIn("rune.Utf16SequenceLength", MODEL)
        self.assertIn("++count > MaximumTextPoints", MODEL)
        string = section(MODEL, "private static string String", "private static string Text")
        self.ordered(string, "ValidateRawUnicode(value)", "value.GetString()")
        for needle in ("private static void ValidateRawUnicode", "0xd800", "0xdbff", "0xdc00", "0xdfff", "HexUnit"):
            self.assertIn(needle, MODEL)
        literal = "  原文 e\u0301😀\t\n\u0085\u2003"
        value = draft(candidate(source_text=literal, translated_text="😀" * 2000), "s1", {"tr1"})
        self.assertEqual(value["source_text"], literal)
        self.assertEqual(len(value["translated_text"]), 2000)
        self.assertEqual(draft(candidate(translated_text="\ufffd"), "s1", {"tr1"})["translated_text"], "\ufffd")
        with self.assertRaises(ValueError):
            draft(candidate(translated_text="😀" * 2001), "s1", {"tr1"})
        for method in (".Trim(", ".Normalize(", "HtmlDecode", "HtmlEncode"):
            self.assertNotIn(method, MODEL)

    def test_06_nonblank_fixed_unicode_whitespace_and_unsafe_categories(self):
        for needle in ("IsWhitespace(rune)", "0x0009 and <= 0x000d", "0x0085", "0x2000 and <= 0x200a",
                       "UnicodeCategory.Format", "UnicodeCategory.Surrogate", "UnicodeCategory.Control && !whitespace",
                       "if (!nonblank) throw Invalid()"):
            self.assertIn(needle, MODEL)
        allowed = "\t\n\v\f\r \u0085\u00a0\u1680" + "".join(map(chr, range(0x2000, 0x200b))) + "\u2028\u2029\u202f\u205f\u3000"
        self.assertEqual(draft(candidate(translated_text="x" + allowed), "s1", {"tr1"})["translated_text"], "x" + allowed)
        for field in ("source_text", "translated_text"):
            for bad in ("", allowed, None, 7, "x\x00", "x\x1b", "x\x1c", "x\x1f", "x\x7f",
                        "x\u200b", "x\ufeff", "x\u202e", "x\ud800", "x\udfff"):
                with self.subTest(field=field, bad=repr(bad)), self.assertRaises(ValueError):
                    draft(candidate(**{field: bad}), "s1", {"tr1"})

    def test_07_omitted_empty_null_and_array_budget(self):
        self.assertIn('snapshot.TryGetProperty("translation_drafts", out var draftRows)', PROJECTION)
        self.assertIn("draftRows.ValueKind != JsonValueKind.Array", PROJECTION)
        self.assertIn("draftRows.GetArrayLength() > TranslationDraft.MaximumCount", PROJECTION)
        self.assertIn("MaximumCount = 64", MODEL)
        value = snapshot()
        del value["translation_drafts"]
        self.assertEqual(project(value), [])
        self.assertEqual(project(snapshot(drafts=[])), [])
        for bad in (None, {}, "[]", True, 1):
            value = snapshot()
            value["translation_drafts"] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                project(value)
        value = snapshot(drafts=[], partials=[])
        value["tracks"] = [{"id": f"track_{i}"} for i in range(65)]
        value["partial_segments"] = [source(track=t["id"]) for t in value["tracks"][:64]]
        value["translation_drafts"] = [candidate(track=t["id"]) for t in value["tracks"][:64]]
        self.assertEqual(len(project(value)), 64)
        value["translation_drafts"].append(candidate(track="track_64"))
        with self.assertRaises(ValueError):
            project(value)

    def test_08_all_known_tracks_and_duplicate_rows_checked_before_filter(self):
        accept = section(PROJECTION, "public CaptionView Accept", "public void Clear()")
        self.ordered(accept, 'RequiredArray(snapshot, "tracks", 100)', "!knownTracks.Add(id)",
                     "TranslationDraft.Parse(row, expectedSid, knownTracks)", "!draftTracks.Add(parsed.TrackId)",
                     "candidates.Add(parsed)", "candidates.Where")
        self.assertIn("!knownTracks.Contains(track)", MODEL)
        for values in ([candidate(), candidate(track="unknown")],
                       [candidate(), candidate(segment="detached")],
                       [candidate(segment="detached"), candidate(segment="other")]):
            with self.subTest(rows=values), self.assertRaises(ValueError):
                project(snapshot(drafts=values))
        value = snapshot()
        value["tracks"].append({"id": "tr1"})
        with self.assertRaises(ValueError):
            project(value)
        value = snapshot()
        value["tracks"] = [{"id": f"tr{i}"} for i in range(101)]
        with self.assertRaises(ValueError):
            project(value)

    def test_09_late_malformed_after_valid_prevents_atomic_publication(self):
        accept = section(PROJECTION, "public CaptionView Accept", "public void Clear()")
        self.ordered(accept, "TranslationDraft.Parse(", "candidates.Add(parsed)", "candidates.Where",
                     "new CaptionView(durable.ToArray(), partials.ToArray(), drafts.ToArray())",
                     "Interlocked.Exchange(ref current, next)")
        self.assertEqual(accept.count("Interlocked.Exchange(ref current, next)"), 1)
        state = DraftProjectionReference()
        state.accept(state.ticket(), snapshot(durable=[source(segment="old", final=True)]))
        before = copy.deepcopy((state.durable, state.partials, state.drafts))
        malformed = candidate(track="tr2", source_basis="stable")
        with self.assertRaises(ValueError):
            state.accept(state.ticket(), snapshot(drafts=[candidate(), malformed], durable=[source(segment="new", final=True)]))
        self.assertEqual((state.durable, state.partials, state.drafts), before)
        self.assertIn('new("Invalid translation draft snapshot; no caption rows applied")', MODEL)
        self.assertNotIn("Invalid(" + "row.", MODEL)

    def test_10_current_session_track_segment_and_nonfinal_source_binding(self):
        for needle in ("SessionId == expectedSid", "!source.IsFinal", "source.TrackId == TrackId", "source.Id == SegmentId"):
            self.assertIn(needle, MODEL)
        self.assertEqual(project(snapshot()), [candidate()])
        self.assertEqual(project(snapshot(drafts=[candidate(track="tr2")])), [])
        self.assertEqual(project(snapshot(drafts=[candidate(segment="other")])), [])
        self.assertEqual(project(snapshot(partials=[])), [])
        self.assertEqual(project(snapshot(partials=[source(session_id="s2")])), [])
        self.assertEqual(project(snapshot(partials=[source(final=True)])), [])
        with self.assertRaises(ValueError):
            project(snapshot(drafts=[candidate(session_id="s2")]))

    def test_11_exact_source_revision_and_times_not_draft_version_order(self):
        for needle in ("source.SourceRevision == SourceRevision", "source.StartMs == StartMs", "source.EndMs == EndMs"):
            self.assertIn(needle, MODEL)
        for changes in ({"source_revision": 6}, {"start_ms": 21}, {"end_ms": 101}):
            self.assertEqual(project(snapshot(drafts=[candidate(**changes)])), [])
        for revision in (1, 5, 100, MAX_SAFE):
            self.assertEqual(project(snapshot(drafts=[candidate(revision=revision)]))[0]["revision"], revision)
        changed = snapshot(partials=[source(source_revision=6, revision=6)])
        self.assertEqual(project(changed), [])
        changed["translation_drafts"] = [candidate(source_revision=6, revision=1)]
        self.assertEqual(len(project(changed)), 1)

    def test_12_literal_ordinal_prefix_not_unicode_canonical_equivalence(self):
        self.assertIn("source.SourceText.StartsWith(SourceText, StringComparison.Ordinal)", MODEL)
        self.assertEqual(len(project(snapshot(drafts=[candidate(source_text="synthetic")]))), 1)
        self.assertEqual(project(snapshot(drafts=[candidate(source_text="Synthetic")])), [])
        for first, second in (("e\u0301", "é"), ("é", "e\u0301")):
            with self.subTest(first=first, second=second):
                self.assertEqual(project(snapshot(drafts=[candidate(source_text=first)], partials=[source(source_text=second + " suffix")])), [])
        literal = "e\u0301😀"
        self.assertEqual(project(snapshot(drafts=[candidate(source_text=literal)], partials=[source(source_text=literal + "続")]))[0]["source_text"], literal)
        self.assertNotIn("CurrentCulture", MODEL)
        self.assertNotIn("InvariantCulture", MODEL)

    def test_13_all_ten_thousand_durable_finals_win_beyond_rendered_tail(self):
        self.assertIn("MaxDurableSegments = 10000", PROJECTION)
        self.assertIn("MaxRenderedDurable = 200", PROJECTION)
        accept = section(PROJECTION, "public CaptionView Accept", "public void Clear()")
        self.ordered(accept, 'RequiredArray(snapshot, "segments", MaxDurableSegments)',
                     "!finalKeys.Add(parsed.Key)", "TranslationDraft.Parse(", "!finalKeys.Contains(candidate.Key)")
        self.assertNotIn("TakeLast", accept)
        finals = [source(final=True)] + [source(segment=f"done_{i}", final=True) for i in range(9999)]
        value = snapshot(durable=finals, drafts=[candidate(revision=MAX_SAFE)])
        self.assertEqual(project(value), [])
        value = snapshot(durable=[source(track="tr2", final=True)])
        self.assertEqual(len(project(value)), 1)

    def test_14_replace_only_omission_empty_and_new_source_revision_clear(self):
        state = DraftProjectionReference()
        ticket = state.ticket()
        for omission in (False, True):
            state.accept(ticket, snapshot())
            value = snapshot(drafts=[])
            if omission:
                del value["translation_drafts"]
            state.accept(ticket, value)
            self.assertEqual(state.drafts, [])
            self.assertEqual(len(state.partials), 1)
        state.accept(ticket, snapshot())
        state.accept(ticket, snapshot(partials=[source(source_revision=6, revision=6)]))
        self.assertEqual(state.drafts, [])
        self.assertNotIn("Current.Drafts", section(PROJECTION, "public CaptionView Accept", "public void Clear()"))
        self.assertNotIn("current.Drafts", PROJECTION)

    def test_15_terminal_state_filters_only_after_full_draft_validation(self):
        accept = section(PROJECTION, "public CaptionView Accept", "public void Clear()")
        self.ordered(accept, "TranslationDraft.Parse(", "candidates.Add(parsed)", "var draftsAllowed = true",
                     'snapshot.TryGetProperty("completed"', 'snapshot.TryGetProperty("state"', "candidates.Where")
        self.assertIn("completed.ValueKind is not (JsonValueKind.True or JsonValueKind.False)", accept)
        self.assertIn("state.ValueKind != JsonValueKind.String", accept)
        for status in ({}, {"state": "idle"}, {"state": "live", "completed": False}):
            value = snapshot()
            value.update(status)
            self.assertEqual(len(project(value)), 1)
        for status in ({"completed": True}, {"state": "draining"}, {"state": "ended"}, {"state": "completed"}):
            value = snapshot()
            value.update(status)
            self.assertEqual(project(value), [])
            value["translation_drafts"].append(candidate(track="tr2", kind="wrong"))
            with self.assertRaises(ValueError):
                project(value)
        for status in ({"completed": 1}, {"completed": "false"}, {"completed": None}, {"state": None}, {"state": 0}):
            value = snapshot()
            value.update(status)
            with self.assertRaises(ValueError):
                project(value)

    def test_16_drop_stop_and_failure_clear_both_synchronously_preserving_durable(self):
        drop = section(PROJECTION, "public void DropPartials()", "private static CaptionRow ReadRow")
        self.assertIn("previous.Durable.ToArray(), Array.Empty<CaptionRow>(), Array.Empty<TranslationDraft>()", drop)
        live = section(UI, "private void DropLiveCaptions()", "private bool HasUploadingTrack()")
        self.ordered(live, "ResetCaptionChangeFeed()", "snapshotSerial++", "captions.DropPartials()", "captions.Current.Render()")
        stop = section(UI, "private Task Stop(", "private static async Task ClearStop")
        self.ordered(stop, "DropLiveCaptions()", "t.Starting?.Cancel()", "StopCore(t, reason)")
        failure = section(UI, "        catch\n", "        finally\n")
        self.assertIn("DropLiveCaptions()", failure)
        self.assertNotIn("await", drop + live)
        state = DraftProjectionReference()
        state.accept(state.ticket(), snapshot(durable=[source(segment="done", final=True)]))
        durable = copy.deepcopy(state.durable)
        state.drop_live()
        self.assertEqual((state.partials, state.drafts), ([], []))
        self.assertEqual(state.durable, durable)
        state.clear()
        self.assertEqual((state.durable, state.partials, state.drafts), ([], [], []))
        self.assertIn("public void Clear() => Interlocked.Exchange(ref current, CaptionView.Empty)", PROJECTION)

    def test_17_old_account_resource_http_fences_still_precede_publication(self):
        refresh = section(UI, "private async Task RefreshSnapshot", "private static TextBox ContentTextBox")
        self.ordered(refresh, "new SnapshotTicket(client, sid, uiIdentity, ++snapshotSerial, client.ScopeGeneration, automatic)",
                     "await client.SnapshotAsync()", "if (!IsCurrentSnapshot(ticket)) return", "captions.Accept(snapshot, ticket.Sid)")
        for needle in ("ReferenceEquals(api, ticket.Client)", "uiIdentity == ticket.UiIdentity", "snapshotSerial == ticket.Serial",
                       "selectedSessionId == ticket.Sid", "selectedTenantId == ticket.Tenant", "directorySerial == ticket.DirectorySerial",
                       "ticket.Client.ScopeGeneration == ticket.ApiGeneration"):
            self.assertIn(needle, UI)
        helper = section(API, "private async Task<JsonElement> SnapshotValidatedAsync", "private static void ValidateTrackGrant")
        self.ordered(helper, "await SendCoreAsync", "new CaptionProjection().Accept(snapshot, sid)", "CheckGeneration(ticket)", "SessionId != sid")
        state = DraftProjectionReference()
        old = state.ticket()
        state.accept(old, snapshot())
        state.replace()
        self.assertFalse(state.accept(old, snapshot()))
        self.assertEqual((state.durable, state.partials, state.drafts), ([], [], []))
        self.assertTrue(state.accept(state.ticket(), snapshot()))
        wipe = section(UI, "private Task InvalidateCaptionScope", "private async Task RefreshSnapshot")
        self.ordered(wipe, "ClearCaptionState()", "selectedSessionId = null", "client.ClearSessionSelection()", "return StopAll()")

    def test_18_plaintext_fixed_draft_warning_basis_and_source_untranslated(self):
        render = section(PROJECTION, "public string Render()", "public sealed class CaptionProjection")
        for needle in ("foreach (var draft in Drafts)", "机器快译 · 草稿 · 可修订", "观察前缀候选", "最大等待候选",
                       "仅启发式候选，非稳定语义或质量保证", "数字及否定含义仍可能改变", "lines.Add(draft.TranslatedText)",
                       "识别中·临时原文/未翻译"):
            self.assertIn(needle, render)
        self.assertIn("transcript.Text = next.Render()", UI)
        self.assertIn("TextBox transcript = new() { IsReadOnly = true", UI)
        for forbidden in ("XamlReader", "WebBrowser", "NavigateToString", "InlineCollection", "MarkupExtension"):
            self.assertNotIn(forbidden, render + MODEL)
        for basis in ("observed-prefix", "max-wait"):
            literal = '<b>not markup</b>\t\nnot a quality pass'
            value = project(snapshot(drafts=[candidate(source_basis=basis, translated_text=literal)]))[0]
            self.assertEqual(value["translated_text"], literal)
        read = section(PROJECTION, "private static CaptionRow ReadRow", "private static void CheckObject")
        self.assertIn("if (partial) throw Invalid()", read)
        self.assertNotIn("TranslationDraft", read)

    def test_19_accepted_snapshot_volatile_includes_drafts_after_publish_and_fences(self):
        refresh = section(UI, "private async Task RefreshSnapshot", "private static TextBox ContentTextBox")
        self.ordered(refresh, "captions.Accept(snapshot, ticket.Sid)", "transcript.Text = next.Render()",
                     "if (!IsCurrentSnapshot(ticket) || cancellation.IsCancellationRequested) return",
                     "captionChanges.Commit(proposal, true, CaptionNow(), next.Partials.Count > 0 || next.Drafts.Count > 0)",
                     "captionChanges.RememberFullSnapshot(CaptionNow(), next.Partials.Count > 0 || next.Drafts.Count > 0)")
        marker = section(FEED, 'if (root.TryGetProperty("translation_drafts"', "return new CaptionEventPage")
        self.assertIn('Array(root, "translation_drafts", MaxPartials).GetArrayLength() > 0', marker)
        self.assertNotIn("TranslationDraft.Parse", FEED)
        # Detector seam only: a draft-only volatile flag is NOT proof an unbound snapshot row was accepted.
        initial = {"cursor": "1", "resync_required": False, "events": [], "snapshot": {"id": "session", "permissions": {"read": True}}}
        quiet = {"cursor": "1", "resync_required": False, "events": []}
        for manual in (False, True):
            detector = ChangeDetector()
            first = detector.prepare(initial, now=0)
            detector.commit(first, True)
            if manual:
                detector.remember_snapshot(1, volatile=bool([] or [candidate()]))
            else:
                proposal = detector.prepare(quiet, now=15)
                detector.commit(proposal, True, snapshot_volatile=bool([] or [candidate()]))
            now = 2 if manual else 16
            clearing = detector.prepare(quiet, now=now)
            self.assertTrue(clearing.needs_snapshot)
            detector.commit(clearing, True, snapshot_volatile=False)
            self.assertFalse(detector.prepare(quiet, now=now + 1).needs_snapshot)

    def test_20_no_draft_history_search_human_export_usage_cursor_or_provider_writes(self):
        choices = section(UI, "private Task UseDurableContentChoices()", "private Task SelectContentSegment()")
        self.assertIn("captions.Current.Durable.Select", choices)
        self.assertNotIn("Drafts", choices)
        for file in ("Native/TranscriptContent.cs", "Native/TranscriptExport.cs"):
            text = (APP / file).read_text(encoding="utf-8")
            self.assertNotIn("TranslationDraft", text)
            self.assertNotIn("translation_drafts", text)
        for forbidden in ("HttpClient", "HttpMethod", "File.", "Task.Run", "Timer", "Process.", "WebSocket",
                          "event_id", "cursor", "epoch", "human_edit", "usage", "billing", "provider_id"):
            self.assertNotIn(forbidden, MODEL)
        refresh = section(UI, "private async Task RefreshSnapshot", "private static TextBox ContentTextBox")
        self.assertEqual(refresh.count("await client.SnapshotAsync()"), 1)
        self.assertEqual(refresh.count("await client.ReadCaptionEventsAsync("), 1)
        self.assertNotIn("SaveHuman", refresh)
        self.assertNotIn("LoadHistory", refresh)
        self.assertIn("captionChanges.Abandon(proposal)", refresh)
        value = snapshot(durable=[source(segment="done", final=True)])
        before = copy.deepcopy((value["segments"], value["partial_segments"]))
        project(value)
        self.assertEqual((value["segments"], value["partial_segments"]), before)


    def test_21_manual_snapshot_while_local_stop_pending_validates_then_suppresses_before_render(self):
        refresh = section(UI, "private async Task RefreshSnapshot", "private static TextBox ContentTextBox")
        self.ordered(refresh, "var next = captions.Accept(snapshot, ticket.Sid)",
                     "if (new[] { mic, system }.Any(track => track.StopTask != null))",
                     "captions.DropPartials(); next = captions.Current", "transcript.Text = next.Render()",
                     "captionChanges.Commit(proposal, true, CaptionNow(), next.Partials.Count > 0 || next.Drafts.Count > 0)")
        self.assertEqual(refresh.count("await client.SnapshotAsync()"), 1)
        self.assertNotIn("if (automatic && new[]", refresh)
        state = DraftProjectionReference()
        ticket = state.ticket()
        state.accept(ticket, snapshot(durable=[source(segment="done", final=True)]))
        state.drop_live()  # Stop clears synchronously; a manual request is not blocked.
        self.assertFalse(state.volatile())
        pending_stop = True

        def finite_manual_accept(value):
            accepted = state.accept(ticket, value)  # Whole validation remains first.
            if accepted and pending_stop:
                state.drop_live()
            return accepted

        value = snapshot(durable=[source(segment="done", final=True)])
        value.update(state="live", completed=False)
        self.assertEqual(len(project(value)), 1)  # Server may not yet report draining.
        self.assertTrue(finite_manual_accept(value))
        self.assertEqual((state.partials, state.drafts), ([], []))
        self.assertFalse(state.volatile())
        self.assertEqual(len(state.durable), 1)
        invalid = copy.deepcopy(value)
        invalid["translation_drafts"].append(candidate(track="tr2", translated_text=None))
        before = copy.deepcopy((state.durable, state.partials, state.drafts))
        with self.assertRaises(ValueError):
            finite_manual_accept(invalid)
        self.assertEqual((state.durable, state.partials, state.drafts), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
