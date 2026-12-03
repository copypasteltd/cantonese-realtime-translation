"""20 Android SOURCE checks and finite Python reference cases only.

This does not execute Kotlin/org.json/OkHttp, native rendering, an Android SDK,
a compiler/app, a browser, a service/socket, audio, a model/provider or a container.
The independent parent-owned oracle is not an Android decoder implementation.
"""
from copy import deepcopy
from pathlib import Path
import random
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from translation_draft_reference import draft, project, DraftProjectionReference
from desktop_event_reference import ChangeDetector

ROOT = HERE.parents[1]
ANDROID = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"
MAX_SAFE = 9007199254740991
FIELDS = {"session_id", "track_id", "segment_id", "source_revision", "revision", "start_ms",
          "end_ms", "source_text", "translated_text", "is_final", "kind", "source_basis", "model_profile_version"}


def source(**patch):
    return {"session_id": "session", "track_id": "track", "segment_id": "segment",
            "revision": 7, "source_revision": 7, "start_ms": 10, "end_ms": 500,
            "source_text": "甲乙丙丁原文尚在增加", "translated_text": None, "is_final": False, **patch}


def candidate(**patch):
    return {"session_id": "session", "track_id": "track", "segment_id": "segment",
            "source_revision": 7, "revision": 2, "start_ms": 10, "end_ms": 500,
            "source_text": "甲乙丙丁", "translated_text": "合成候选译文", "is_final": False,
            "kind": "translation-draft", "source_basis": "observed-prefix",
            "model_profile_version": "fixture-profile", **patch}


def snapshot(**patch):
    return {"id": "session", "tracks": [{"id": "track"}], "segments": [],
            "partial_segments": [source()], "translation_drafts": [candidate()], **patch}


def block(text, marker):
    # Balanced SOURCE scan only, not a Kotlin parser or compilation substitute.
    pattern = r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    code = re.sub(pattern, lambda match: re.sub(r"[^\n]", " ", match.group()), text, flags=re.S)
    start = code.index("{", text.index(marker))
    depth = 1
    for end in range(start + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            return text[start + 1:end]
    raise AssertionError("Unbalanced source block")


class AndroidTranslationDraftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = (ANDROID / "TranslationDraft.kt").read_text(encoding="utf-8")
        cls.projection = (ANDROID / "CaptionProjection.kt").read_text(encoding="utf-8")
        cls.api = (ANDROID / "NativeApi.kt").read_text(encoding="utf-8")
        cls.stream = (ANDROID / "NativeStream.kt").read_text(encoding="utf-8")
        cls.service = (ANDROID / "MicrophoneService.kt").read_text(encoding="utf-8")
        cls.activity = (ANDROID / "MainActivity.kt").read_text(encoding="utf-8")
        cls.feed = (ANDROID / "CaptionChangeFeed.kt").read_text(encoding="utf-8")

    def order(self, text, *parts):
        at = 0
        for part in parts:
            index = text.find(part, at)
            self.assertGreaterEqual(index, 0, "Missing/out-of-order source guard: " + part)
            at = index + len(part)

    def test_01_separate_readonly_record_and_plain_rendered_warning(self):
        self.assertIn("data class TranslationDraft private constructor", self.model)
        fields = self.model.split(") {", 1)[0]
        self.assertNotRegex(fields, r"\bvar\b")
        self.assertIn("val drafts: List<TranslationDraft> = emptyList()", self.projection)
        partial = self.projection.split("data class PartialCaption", 1)[1].split("class CaptionProjection", 1)[0]
        self.assertNotIn("translatedText", partial)
        rendered = block(self.projection, "fun render(")
        for literal in ("识别中 · 临时 · 未翻译", "机器快译 · 草稿 · 可修订", "观察前缀候选",
                        "最大等待候选", "启发式候选，非稳定或质量确认", "confirmed + live + candidates"):
            self.assertIn(literal, rendered)
        self.assertNotRegex(rendered, r"Html\.|fromHtml|WebView|Spanned|replace\(")
        original = snapshot(); before = deepcopy(original)
        for basis in ("observed-prefix", "max-wait"):
            row = candidate(source_basis=basis)
            self.assertEqual(project(snapshot(translation_drafts=[row])), [row])
        project(original); self.assertEqual(original, before)

    def test_02_exact_thirteen_fields_and_only_optional_literal_type(self):
        required = self.model.split("REQUIRED_FIELDS = setOf(", 1)[1].split(")", 1)[0]
        self.assertEqual(set(re.findall(r'"([a-z_]+)"', required)), FIELDS)
        self.assertIn('ALLOWED_FIELDS = REQUIRED_FIELDS + "type"', self.model)
        self.assertIn("fields.containsAll(REQUIRED_FIELDS) && fields.all { it in ALLOWED_FIELDS }", self.model)
        self.assertIn('raw.opt("type") is String && raw.opt("type") == "translation.partial"', self.model)
        for key in FIELDS:
            row = candidate(); del row[key]
            with self.subTest(missing=key), self.assertRaises(ValueError): draft(row, "session", {"track"})
        for key in ("id", "event_id", "cursor", "epoch", "human_edit", "owner", "tenant", "arbitrary"):
            with self.subTest(extra=key), self.assertRaises(ValueError): draft(candidate(**{key: "x"}), "session", {"track"})
        self.assertEqual(draft(candidate(type="translation.partial"), "session", {"track"})["type"], "translation.partial")
        for patch in ({"type": None}, {"type": True}, {"type": "asr.partial"}, {"is_final": 0},
                      {"kind": "final"}, {"source_basis": "stable"}):
            with self.subTest(patch=patch), self.assertRaises(ValueError): draft(candidate(**patch), "session", {"track"})

    def test_03_actual_safe_positive_independent_versions(self):
        integer = block(self.model, "private fun integer(")
        self.order(integer, "value is Int || value is Long", "(value as Number).toLong()", "number in minimum..maximum")
        self.assertIn("9007199254740991L", self.model)
        self.assertNotRegex(self.model, r"\.(?:getInt|getLong|optInt|optLong|optString|optBoolean|getBoolean|toDouble)\(")
        self.assertNotRegex(self.model, r"sourceRevision\s*(?:<=|==)\s*revision")
        for revision in (1, 2, 7, MAX_SAFE):
            self.assertEqual(project(snapshot(translation_drafts=[candidate(revision=revision)]))[0]["revision"], revision)
        self.assertEqual(draft(candidate(source_revision=MAX_SAFE, revision=1), "session", {"track"})["source_revision"], MAX_SAFE)
        for key in ("source_revision", "revision"):
            for bad in (None, True, False, "2", 2.0, 0, -1, MAX_SAFE + 1):
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError): draft(candidate(**{key: bad}), "session", {"track"})

    def test_04_all_ids_use_bounded_ascii_and_same_session(self):
        self.assertIn('Regex("[A-Za-z0-9_-]{1,128}")', self.model)
        self.assertIn("value is String && SAFE_ID.matches(value)", self.model)
        self.assertIn("sessionId == expectedSid && trackId in knownTracks", self.model)
        for field in ("session_id", "track_id", "segment_id", "model_profile_version"):
            self.assertIn('id(raw.opt("' + field + '"))', self.model)
            for bad in (None, 1, True, "", "a" * 129, "a\n", "é", "with.dot", "x:y", "x/y"):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError): draft(candidate(**{field: bad}), "session", {"track"})
        self.assertEqual(draft(candidate(model_profile_version="a" * 128), "session", {"track"})["model_profile_version"], "a" * 128)
        with self.assertRaises(ValueError): draft(candidate(session_id="other"), "session", {"track"})

    def test_05_two_hour_actual_integer_time_bounds(self):
        self.assertIn("MAX_TIME_MS = 7200000L", self.model)
        self.assertIn('integer(raw.opt("start_ms"), maximum = MAX_TIME_MS)', self.model)
        self.assertIn('integer(raw.opt("end_ms"), maximum = MAX_TIME_MS)', self.model)
        self.assertIn("require(endMs >= startMs)", self.model)
        for start, end in ((0, 0), (0, 7200000), (7200000, 7200000)):
            self.assertEqual(draft(candidate(start_ms=start, end_ms=end), "session", {"track"})["end_ms"], end)
        for patch in ({"start_ms": -1}, {"end_ms": 7200001}, {"start_ms": 501}, {"start_ms": True},
                      {"end_ms": "500"}, {"end_ms": 500.0}, {"start_ms": None}):
            with self.subTest(patch=patch), self.assertRaises(ValueError): draft(candidate(**patch), "session", {"track"})

    def test_06_two_thousand_scalar_limit_and_literal_preservation(self):
        text = block(self.model, "private fun text(")
        for literal in ("value is String", "value.codePointCount(0, value.length) in 1..2000",
                        "value.codePointAt(offset)", "Character.charCount(point)", "return value"):
            self.assertIn(literal, text)
        self.assertNotRegex(text, r"trim\(|normalize\(|replace\(")
        for key in ("source_text", "translated_text"):
            literal = "𠮷" * 2000
            self.assertEqual(draft(candidate(**{key: literal}), "session", {"track"})[key], literal)
            for bad in (None, 5, True, "", "𠮷" * 2001, "x\ud800", "\udfff"):
                with self.subTest(key=key, bad=repr(bad)[:40]), self.assertRaises(ValueError): draft(candidate(**{key: bad}), "session", {"track"})
        literal = "  e\u0301\t換行\n𠮷  "
        self.assertEqual(draft(candidate(translated_text=literal), "session", {"track"})["translated_text"], literal)

    def test_07_exact_unicode_whitespace_controls_and_no_format_surrogates(self):
        self.assertIn("point !in 0x001c..0x001f", self.model)
        self.assertIn("Character.isWhitespace(point) || Character.isSpaceChar(point) || point == 0x0085", self.model)
        text = block(self.model, "private fun text(")
        for literal in ("category != Character.FORMAT", "category != Character.SURROGATE",
                        "category != Character.CONTROL.toInt() || whitespace", "require(nonWhitespace)"):
            self.assertIn(literal, text)
        whitespace = "".join(chr(x) for x in (*range(9, 14), 0x20, 0x85, 0xA0, 0x1680,
                          *range(0x2000, 0x200B), 0x2028, 0x2029, 0x202F, 0x205F, 0x3000))
        for character in whitespace:
            value = "text" + character
            self.assertEqual(draft(candidate(translated_text=value), "session", {"track"})["translated_text"], value)
        for value in (whitespace, "\t\n", " \u00a0"):
            with self.assertRaises(ValueError): draft(candidate(translated_text=value), "session", {"track"})
        for bad in (*range(0x1C, 0x20), 0, 7, 0x7F, 0x200B, 0x200D, 0x202E, 0x2066, 0xFEFF, 0xD800):
            with self.subTest(point=hex(bad)), self.assertRaises(ValueError): draft(candidate(translated_text="text" + chr(bad)), "session", {"track"})

    def test_08_optional_missing_is_empty_present_null_invalid_and_max_sixty_four(self):
        self.assertIn('if (snapshot.has("translation_drafts")) array(snapshot.opt("translation_drafts"), 64) else JSONArray()', self.projection)
        self.assertIn("value is JSONArray && value.length() <= maximum", self.projection)
        missing = snapshot(); del missing["translation_drafts"]
        self.assertEqual(project(missing), [])
        for bad in (None, "rows", {}, True, [candidate()] * 65):
            with self.subTest(bad=type(bad).__name__), self.assertRaises(ValueError): project(snapshot(translation_drafts=bad))
        tracks = [{"id": "t" + str(i)} for i in range(64)]
        live = [source(track_id=t["id"]) for t in tracks]
        rows = [candidate(track_id=t["id"]) for t in tracks]
        self.assertEqual(project(snapshot(tracks=tracks, partial_segments=live, translation_drafts=rows)), rows)

    def test_09_known_track_and_duplicate_validation_precede_stale_final_filter(self):
        body = block(self.projection, "fun parse(")
        self.order(body, 'knownTracks.add(id(track.opt("id")))', "val draftRows", "TranslationDraft.parse(",
                   "require(draftTracks.add(draft.trackId))", "validatedDrafts.add(draft)", "val drafts = validatedDrafts.filter")
        for rows in ([candidate(), candidate(track_id="unknown", source_revision=1)],
                     [candidate(source_revision=1), candidate(revision=3)],
                     [candidate(segment_id="detached"), candidate(segment_id="other")]):
            with self.assertRaises(ValueError): project(snapshot(translation_drafts=rows))
        with self.assertRaises(ValueError): project(snapshot(tracks=[{"id": "track"}, {"id": "track"}]))

    def test_10_late_invalid_row_prevents_any_whole_snapshot_publication(self):
        body = block(self.projection, "fun parse(")
        self.order(body, "for (i in 0 until draftRows.length())", "TranslationDraft.parse(", "validatedDrafts.add(draft)",
                   "val drafts = validatedDrafts.filter", "return CaptionProjection")
        state = DraftProjectionReference(); ticket = state.ticket(); state.accept(ticket, snapshot())
        before = deepcopy((state.durable, state.partials, state.drafts))
        malformed = candidate(track_id="other", segment_id="finalized", source_revision=1, translated_text="unsafe\u200b")
        value = snapshot(tracks=[{"id": "track"}, {"id": "other"}], translation_drafts=[candidate(), malformed],
                         segments=[{"id": "finalized", "track_id": "other"}])
        with self.assertRaises(ValueError): state.accept(ticket, value)
        self.assertEqual((state.durable, state.partials, state.drafts), before)
        self.assertNotIn("NativeState", self.projection + self.model)

    def test_11_current_partial_key_revision_times_prefix_and_scope_binding(self):
        body = block(self.projection, "fun parse(")
        for literal in ("session(value, expectedSid, true)", "finalFlag(value, false)",
                        "source.trackId == draft.trackId", "source.segmentId == draft.segmentId",
                        "source.sourceRevision == draft.sourceRevision", "source.startMs == draft.startMs",
                        "source.endMs == draft.endMs", "source.sourceText.startsWith(draft.sourceText)"):
            self.assertIn(literal, body)
        for patch in ({"segment_id": "detached"}, {"source_revision": 8}, {"start_ms": 11},
                      {"end_ms": 499}, {"source_text": "different prefix"}):
            self.assertEqual(project(snapshot(translation_drafts=[candidate(**patch)])), [])
        self.assertEqual(project(snapshot(partial_segments=[])), [])
        self.assertEqual(project(snapshot(partial_segments=[source(is_final=True)])), [])
        self.assertEqual(project(snapshot(partial_segments=[source(session_id="other")])), [])

    def test_12_literal_nfd_nfc_prefix_and_generated_revision_replacement(self):
        self.assertIn("source.sourceText.startsWith(draft.sourceText)", self.projection)
        self.assertNotRegex(self.projection + self.model, r"Normalizer|normalize\(|Collator|ignoreCase\s*=")
        original = source(source_text="e\u0301 literal")
        self.assertEqual(project(snapshot(partial_segments=[original], translation_drafts=[candidate(source_text="é")])), [])
        exact = candidate(source_text="e\u0301")
        self.assertEqual(project(snapshot(partial_segments=[original], translation_drafts=[exact])), [exact])
        rng = random.Random(314159)
        for _ in range(80):
            literal = "".join(rng.choice("甲乙丙丁𠮷ée\u0301") for _ in range(rng.randrange(3, 40)))
            cut = rng.randrange(1, len(literal) + 1); row = candidate(source_text=literal[:cut])
            value = snapshot(partial_segments=[source(source_text=literal)], translation_drafts=[row])
            self.assertEqual(project(value), [row])
            value["partial_segments"][0]["source_revision"] += 1
            self.assertEqual(project(value), [])

    def test_13_all_ten_thousand_durable_keys_final_always_wins(self):
        body = block(self.projection, "fun parse(")
        self.order(body, 'array(snapshot.opt("segments"), 10000)', "for (i in 0 until segments.length())",
                   'durableKeys.add(trackId + ":" + key)', "val drafts = validatedDrafts.filter", "!in durableKeys")
        self.assertNotIn("takeLast", body)
        self.assertIn("durable.takeLast(200)", block(self.projection, "fun render("))
        finals = [{"id": "segment", "track_id": "track"}] + [{"id": "s" + str(i), "track_id": "track"} for i in range(9999)]
        self.assertEqual(project(snapshot(segments=finals, translation_drafts=[candidate(revision=MAX_SAFE)])), [])

    def test_14_empty_or_omitted_replaces_without_previous_draft_merge(self):
        state = DraftProjectionReference(); ticket = state.ticket(); state.accept(ticket, snapshot())
        self.assertEqual(len(state.drafts), 1)
        empty = snapshot(translation_drafts=[]); state.accept(ticket, empty)
        self.assertEqual(state.drafts, [])
        state.accept(ticket, snapshot()); missing = snapshot(); del missing["translation_drafts"]
        state.accept(ticket, missing); self.assertEqual(state.drafts, [])
        body = block(self.projection, "fun parse(")
        self.assertIn("val validatedDrafts = ArrayList<TranslationDraft>()", body)
        self.assertIn('partials.filter { it.trackId + ":" + it.segmentId !in durableKeys }, drafts)', body)
        self.assertNotRegex(body, r"previous|putAll|addAll|cachedDraft|epochDraft")

    def test_15_stop_network_failures_clear_drafts_with_partials_before_async_cleanup(self):
        self.assertIn("CaptionProjection(sessionId, durable, emptyList())", self.projection)
        self.assertIn("val drafts: List<TranslationDraft> = emptyList()", self.projection)
        self.assertIn("captionProjection = captionProjection?.withoutPartials()", block(self.service, "fun dropPartials("))
        stop = block(self.stream, "fun stopCaptions(")
        self.order(stop, "captionLive.getAndSet(false)", "NativeAccount.dropPartials(runScope)")
        end = block(self.stream, "fun endAfterSourceReleased("); self.order(end, "stopCaptions()", "post {")
        failure = block(self.stream, "private fun fail(")
        self.order(failure, "stopCaptions()", "NativeAccount.dropPartials(runScope,", "onError(code)", "finish(false)")
        self.assertIn("NativeState.dropPartials(", block(self.api, "fun snapshotFailure("))
        state = DraftProjectionReference(); state.accept(state.ticket(), snapshot(segments=[{"id": "kept", "track_id": "track"}]))
        durable = deepcopy(state.durable); state.drop_live()
        self.assertEqual((state.partials, state.drafts), ([], [])); self.assertEqual(state.durable, durable)

    def test_16_old_account_tenant_session_and_serial_fences_are_still_authoritative(self):
        apply = block(self.api, "fun applySnapshot(")
        self.order(apply, "!current(scope) || projection.sessionId != scope.sessionId", "return false", "NativeState.applyCaptions(accepted)")
        for literal in ("api === scope.api && epoch == scope.epoch && runOwner === scope.owner",
                        "accountMatches(scope) && scope.serial == requestSerial && scope.api.current(scope.apiGeneration, scope.sessionId)"):
            self.assertIn(literal, self.api)
        self.order(block(self.api, "fun dropPartials("), "if (!owns(run)) return", "requestSerial += 1", "NativeState.dropPartials(notice)")
        request = block(self.api, "private fun performRequest(")
        self.order(request, "transport.newCall(builder.build()).execute()", "requireCurrent(identity)", "JSONObject(output.toString", "requireCurrent(identity)", "return value")
        self.assertIn("NativeState.clearCaptions()", block(self.api, "fun snapshotFailure("))
        state = DraftProjectionReference(); old = state.ticket(); state.accept(old, snapshot()); state.replace()
        self.assertFalse(state.accept(old, snapshot())); self.assertEqual((state.durable, state.partials, state.drafts), ([], [], []))

    def test_17_drain_filter_uses_same_without_partials_for_both_collections(self):
        apply = block(self.api, "fun applySnapshot(")
        self.order(apply, "val accepted = if (allowPartials) projection else projection.withoutPartials()",
                   "NativeState.applyCaptions(accepted)", "rememberSnapshot(")
        final = block(self.stream, "private fun refreshFinalSnapshot(")
        self.assertIn("CaptionProjection.parse(api.snapshot(), lease.sessionId).withoutPartials()", final)
        self.assertIn("applySnapshot(scope, projection, false)", final)
        self.assertNotIn("TranslationDraft", self.activity)
        body = block(self.projection, "fun parse(")
        self.order(body, "validatedDrafts.add(draft)", 'val completed = snapshot.opt("completed")',
                   'require(completed is Boolean)', 'require(state is String)', "val draftsAllowed",
                   "val drafts = validatedDrafts.filter", "draftsAllowed &&")
        self.assertIn('completed != true && (!snapshot.has("state") || state == "idle" || state == "live")', body)
        for patch in ({"completed": True}, {"state": "draining"}, {"state": "ended"}, {"state": "unknown"}):
            self.assertEqual(project(snapshot(**patch)), [])
        for patch in ({"state": "idle"}, {"state": "live", "completed": False}):
            self.assertEqual(project(snapshot(**patch)), [candidate()])
        for patch in ({"completed": 1}, {"completed": None}, {"state": None}, {"state": False}):
            with self.subTest(patch=patch), self.assertRaises(ValueError): project(snapshot(**patch))
        malformed = candidate(translated_text="unsafe\u200b")
        with self.assertRaises(ValueError):
            project(snapshot(completed=True, state="draining", translation_drafts=[malformed]))

    def test_18_no_history_export_search_human_usage_cursor_or_provider_writes(self):
        for name in ("TranscriptContent.kt", "TranscriptExport.kt", "TranscriptContentPanel.kt"):
            self.assertNotRegex((ANDROID / name).read_text(encoding="utf-8"), r"TranslationDraft|translation_drafts|\.drafts\b")
        for forbidden in ("okhttp", "NativeApi", "NativeAccount", "/v1/", "WebSocket", "usage", "billing", "human_edit", "cursor", "event_id", "Timer(", "Thread("):
            self.assertNotIn(forbidden, self.model)
        self.assertNotIn("translatedText =", block(self.projection, "fun parse("))
        value = snapshot(); before = deepcopy(value); project(value)
        self.assertEqual(value["segments"], before["segments"]); self.assertIsNone(value["partial_segments"][0]["translated_text"])

    def test_19_late_actual_snapshot_draft_marks_volatile_and_next_empty_clears_once(self):
        apply = block(self.api, "fun applySnapshot(")
        self.assertIn("accepted.partials.isNotEmpty() || accepted.drafts.isNotEmpty()", apply)
        actual = block(self.stream, "private fun enqueueActualSnapshot(")
        self.order(actual, "snapshotReadCurrent(read)", "CaptionProjection.parse(api.snapshot(), lease.sessionId)",
                   "NativeAccount.applySnapshot(scope, projection, allowPartials)", "if (applied)", "NativeAccount.commitCaptionEvents")
        self.assertIn("snapshotVolatile = allowPartials && (projection.partials.isNotEmpty() || projection.drafts.isNotEmpty())", actual)
        flow = ChangeDetector()
        initial = {"cursor": "1", "resync_required": False, "events": [],
                   "snapshot": {"id": "session", "permissions": {"read": True}}}
        proposal = flow.prepare(initial, now=0)
        # A quiet event page cannot know a candidate that first appears in its later actual GET.
        self.assertFalse(proposal.summary.volatile); flow.commit(proposal, True, True)
        quiet = {"cursor": "1", "resync_required": False, "events": [], "partial_segments": [], "translation_drafts": []}
        clear = flow.prepare(quiet, now=1); self.assertTrue(clear.needs_snapshot); flow.commit(clear, True, False)
        self.assertFalse(flow.prepare(quiet, now=2).needs_snapshot)
        state = DraftProjectionReference(); state.drafts = [candidate()]; self.assertTrue(state.volatile())
        state.drop_live(); self.assertFalse(state.volatile())

    def test_20_event_read_markers_remain_bounded_triggers_no_direct_draft_apply(self):
        marker = block(self.feed, "fun parse(")
        self.assertIn('array(value.opt("translation_drafts"), 64)', marker)
        self.assertIn("partials.length() != 0 || drafts.length() != 0", marker)
        self.assertNotIn("TranslationDraft.parse", self.feed)
        events = block(self.stream, "private fun event(")
        self.assertNotIn("translation.partial", events)
        self.assertNotIn("TranslationDraft", self.stream)
        self.assertNotIn("translation_drafts", self.stream)
        quiet = block(self.stream, "private fun pollSnapshot(").split("if (!proposal.needsSnapshot)", 1)[1].split("else if", 1)[0]
        for forbidden in ("applySnapshot", "api.snapshot", "rememberSnapshot", "mayCapture"):
            self.assertNotIn(forbidden, quiet)
        self.assertIn("not compiled/device tested", self.activity)


if __name__ == "__main__":
    unittest.main()
