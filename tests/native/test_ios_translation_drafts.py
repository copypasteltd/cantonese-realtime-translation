"""Twenty iOS draft SOURCE assertions plus finite independent Python reference checks.

These checks do not execute Swift/Foundation decoding, an iOS app/UI, native compiler
or SDK. No service/listener/browser/audio/provider/model/network/container is used.
Lexical JSON/duplicate-key parity and real device quality remain unverified.
"""
from copy import deepcopy
from pathlib import Path
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from translation_draft_reference import FIELDS, MAX_SAFE, DraftProjectionReference, draft, project
from desktop_event_reference import ChangeDetector

ROOT = HERE.parents[1]
SRC = ROOT / "apps/ios/Sources"
DRAFT = (SRC / "TranslationDraft.swift").read_text(encoding="utf-8")
PROJECTION = (SRC / "CaptionProjection.swift").read_text(encoding="utf-8")
APP = (SRC / "App.swift").read_text(encoding="utf-8")
API = (SRC / "NativeAPI.swift").read_text(encoding="utf-8")
FEED = (SRC / "CaptionChangeFeed.swift").read_text(encoding="utf-8")


def masked(text):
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
    raise AssertionError("Bounded source inspection, not Swift parsing: " + marker)


def partial(**patch):
    return {"session_id": "session", "track_id": "track", "segment_id": "segment",
            "source_revision": 7, "revision": 7, "start_ms": 10, "end_ms": 500,
            "source_text": "甲乙丙丁原文尚在增加", "translated_text": None, "is_final": False,
            "type": "asr.partial", "model_profile_version": "fixture-profile", **patch}


def candidate(**patch):
    return {"session_id": "session", "track_id": "track", "segment_id": "segment",
            "source_revision": 7, "revision": 2, "start_ms": 10, "end_ms": 500,
            "source_text": "甲乙丙丁", "translated_text": "合成候选译文", "is_final": False,
            "kind": "translation-draft", "source_basis": "observed-prefix",
            "model_profile_version": "fixture-profile", **patch}


def snapshot(**patch):
    return {"id": "session", "tracks": [{"id": "track"}], "segments": [],
            "partial_segments": [partial()], "translation_drafts": [candidate()], **patch}


class IOSTranslationDraftTests(unittest.TestCase):
    def ordered(self, text, *parts):
        offset = 0
        for part in parts:
            found = text.find(part, offset)
            self.assertGreaterEqual(found, 0, part)
            offset = found + len(part)

    def test_01_independent_typed_readonly_value_and_exact_13_keys(self):
        self.assertIn("struct TranslationDraft: Decodable, Sendable", DRAFT)
        fields = set(re.findall(r"^    let ([a-z_]+):", DRAFT, flags=re.M))
        self.assertEqual(fields, FIELDS | {"type"})
        self.assertEqual(len(FIELDS), 13)
        for value in ("keyedBy: FieldKey.self", "fields.allKeys", "required.isSubset(of: actual)",
                      'actual.isSubset(of: required.union(["type"]))', '$0 != .type'):
            self.assertIn(value, DRAFT)
        self.assertNotRegex(masked(DRAFT), r"URLSession|Task|Timer|FileManager|UserDefaults|print\(")
        self.assertIn("sources: [Sources]", (SRC.parent / "project.yml").read_text(encoding="utf-8"))

    def test_02_valid_observed_prefix_and_max_wait_preserve_literal_fields(self):
        for basis in ("observed-prefix", "max-wait"):
            row = candidate(source_basis=basis, type="translation.partial")
            self.assertEqual(project(snapshot(translation_drafts=[row])), [row])
        original = snapshot(); projected = project(original)
        original["translation_drafts"][0]["translated_text"] = "changed"
        self.assertEqual(projected[0]["translated_text"], "合成候选译文")
        self.assertIn('basis == "observed-prefix" || basis == "max-wait"', DRAFT)
        self.assertIn('type == nil || type == "translation.partial"', DRAFT)

    def test_03_missing_field_unknown_fields_and_optional_type_are_strict(self):
        for field in FIELDS:
            row = candidate(); del row[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                project(snapshot(translation_drafts=[row]))
        for field in ("id", "event_id", "cursor", "epoch", "human_edit", "owner", "tenant", "extra"):
            with self.subTest(extra=field), self.assertRaises(ValueError):
                project(snapshot(translation_drafts=[candidate(**{field: "unexpected"})]))
        for value in (None, False, 1, "translation.final", ""):
            with self.subTest(type=value), self.assertRaises(ValueError):
                project(snapshot(translation_drafts=[candidate(type=value)]))
        self.assertIn("c.contains(.type) ? try c.decode(String.self, forKey: .type) : nil", DRAFT)
        self.assertNotIn("decodeIfPresent", DRAFT)
        for patch in ({"kind": "translation-final"}, {"kind": None}, {"source_basis": "stable"},
                      {"source_basis": False}, {"source_basis": "quality"}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                draft(candidate(**patch), "session", {"track"})

    def test_04_actual_scalar_types_and_independent_positive_safe_revisions(self):
        for field in ("source_revision", "revision"):
            for value in (True, False, "7", 7.0, 0, -1, MAX_SAFE + 1):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    project(snapshot(translation_drafts=[candidate(**{field: value})]))
        for revision in (1, 2, 7, 1000, MAX_SAFE):
            row = candidate(revision=revision)
            self.assertEqual(project(snapshot(translation_drafts=[row])), [row])
        for value in (True, 0, 1, None, "false"):
            with self.subTest(final=value), self.assertRaises(ValueError):
                project(snapshot(translation_drafts=[candidate(is_final=value)]))
        self.assertIn("c.decode(Bool.self, forKey: .is_final)", DRAFT)
        self.assertIn("sourceRevision >= 1, publicationRevision >= 1", DRAFT)
        self.assertIn("c.decode(Int64.self, forKey: key)", PROJECTION)
        self.assertNotRegex(masked(DRAFT), r"sourceRevision\s*(?:<=|==)\s*publicationRevision")

    def test_05_time_bounds_are_actual_2h_integers_and_ordered(self):
        for field in ("start_ms", "end_ms"):
            for value in (True, "10", 10.0, -1, 7_200_001):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    draft(candidate(**{field: value}), "session", {"track"})
        with self.assertRaises(ValueError):
            draft(candidate(start_ms=501, end_ms=500), "session", {"track"})
        for start, end in ((0, 0), (0, 7_200_000), (7_200_000, 7_200_000)):
            row = candidate(start_ms=start, end_ms=end)
            self.assertEqual(draft(row, "session", {"track"}), row)
        self.assertIn("start <= 7_200_000, end <= 7_200_000, end >= start", DRAFT)

    def test_06_ids_are_bounded_ascii_for_every_identity_and_profile(self):
        for field in ("session_id", "track_id", "segment_id", "model_profile_version"):
            for value in (None, 7, "", "x" * 129, "a/b", "x\n", "é", "ｅ"):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    draft(candidate(**{field: value}), "session", {"track"})
        row = candidate(segment_id="A_09-z", model_profile_version="x" * 128)
        self.assertEqual(draft(row, "session", {"track"}), row)
        self.assertIn("[session, track, segment, profile].allSatisfy(CaptionValidation.safeID)", DRAFT)
        self.assertIn("value.utf8.allSatisfy", block(PROJECTION, "static func safeID("))

    def test_07_unicode_scalar_text_limit_nonblank_and_hidden_categories(self):
        for field in ("source_text", "translated_text"):
            for value in (None, 1, "", " \t\n", "a" * 2001, "𠮷" * 2001, "x\u200b", "x\ufeff", "x\ud800", "x\x00"):
                with self.subTest(field=field, value=ascii(value)[:80]), self.assertRaises(ValueError):
                    draft(candidate(**{field: value}), "session", {"track"})
            row = candidate(**{field: "𠮷" * 2000})
            self.assertEqual(draft(row, "session", {"track"}), row)
        text = block(DRAFT, "private static func text(")
        self.assertIn("(1...2000).contains(value.unicodeScalars.count)", text)
        self.assertIn("case .surrogate, .format: return false", text)
        self.assertIn("case .control: return whitespace(scalar)", text)
        self.assertNotRegex(masked(text), r"trimmingCharacters|precomposed|decomposed|replacingOccurrences")

    def test_08_exact_unicode_whitespace_allows_0085_but_denies_001c(self):
        spaces = [*range(9, 14), 0x20, 0x85, 0xA0, 0x1680, *range(0x2000, 0x200B), 0x2028, 0x2029, 0x202F, 0x205F, 0x3000]
        for code in spaces:
            literal = "  字" + chr(code) + "𠮷  "
            row = candidate(translated_text=literal)
            self.assertEqual(draft(row, "session", {"track"})["translated_text"], literal)
            with self.subTest(blank=hex(code)), self.assertRaises(ValueError):
                draft(candidate(translated_text=chr(code)), "session", {"track"})
        for code in range(0x1C, 0x20):
            with self.subTest(forbidden=hex(code)), self.assertRaises(ValueError):
                draft(candidate(translated_text="字" + chr(code)), "session", {"track"})
        whitespace = block(DRAFT, "private static func whitespace(")
        for value in ("0x0009...0x000D", "0x0085", "0x2000...0x200A", "0x3000", "default: return false"):
            self.assertIn(value, whitespace)
        self.assertNotIn("isWhitespace", masked(DRAFT))

    def test_09_omission_and_empty_clear_null_nonarray_and_65_rows_reject(self):
        omitted = snapshot(); del omitted["translation_drafts"]
        self.assertEqual(project(omitted), [])
        self.assertEqual(project(snapshot(translation_drafts=[])), [])
        tracks = [{"id": "track_" + str(index)} for index in range(64)]
        live = [partial(track_id=track["id"]) for track in tracks]
        rows = [candidate(track_id=track["id"]) for track in tracks]
        self.assertEqual(project(snapshot(tracks=tracks, partial_segments=live, translation_drafts=rows)), rows)
        for value in (None, {}, "drafts", 1, [candidate()] * 65):
            with self.subTest(value=repr(value)[:80]), self.assertRaises(ValueError):
                project(snapshot(translation_drafts=value))
        model = block(PROJECTION, "struct SessionSnapshot:")
        self.assertIn("let translation_drafts: [TranslationDraft]", model)
        self.assertIn("c.contains(.translation_drafts) ? try CaptionValidation.rows(c, .translation_drafts, limit: 64) : []", model)
        self.assertIn("translation_drafts: [TranslationDraft] = []", model)
        self.assertNotIn("decodeIfPresent", model)

    def test_10_unknown_track_and_duplicates_reject_even_detached_or_finalized(self):
        for row in (candidate(track_id="unknown"), candidate(session_id="foreign")):
            with self.assertRaises(ValueError):
                project(snapshot(partial_segments=[], translation_drafts=[row]))
        with self.assertRaises(ValueError):
            project(snapshot(translation_drafts=[candidate(), candidate(segment_id="detached")]))
        with self.assertRaises(ValueError):
            project(snapshot(tracks=[{"id": "track"}, {"id": "track"}]))
        rows = [{"id": "segment", "track_id": "track"}]
        with self.assertRaises(ValueError):
            project(snapshot(segments=rows, translation_drafts=[candidate(), candidate(segment_id="detached")]))
        model = block(PROJECTION, "struct SessionSnapshot:")
        self.ordered(model, "for row in candidates", "trackIDs.contains(row.track_id)",
                     "draftTracks.insert(row.track_id).inserted", "translation_drafts = candidates.filter")

    def test_11_late_malformed_after_valid_prevents_atomic_publication(self):
        state = DraftProjectionReference(); state.accept(state.ticket(), snapshot())
        before = deepcopy((state.durable, state.partials, state.drafts))
        malformed = candidate(track_id="other", segment_id="detached", translated_text="x\u200b")
        invalid = snapshot(tracks=[{"id": "track"}, {"id": "other"}],
                           translation_drafts=[candidate(), malformed])
        with self.assertRaises(ValueError):
            state.accept(state.ticket(), invalid)
        self.assertEqual((state.durable, state.partials, state.drafts), before)
        model = block(PROJECTION, "struct SessionSnapshot:")
        self.ordered(model, "let candidates: [TranslationDraft]", "for row in durable", "for row in live",
                     "for row in candidates", "id = sid; segments = durable", "translation_drafts = candidates.filter")
        self.assertIn("result.append(try input.decode(T.self))", block(PROJECTION, "static func rows<"))

    def test_12_exact_current_revision_times_and_keys_bind_or_suppress(self):
        for patch in ({"segment_id": "other"}, {"source_revision": 8}, {"start_ms": 11},
                      {"end_ms": 499}, {"source_text": "nonprefix"}):
            self.assertEqual(project(snapshot(translation_drafts=[candidate(**patch)])), [])
        for patch in ({"is_final": True}, {"session_id": "foreign"}, {"track_id": "other"}):
            self.assertEqual(project(snapshot(partial_segments=[partial(**patch)])), [])
        self.assertEqual(project(snapshot(partial_segments=[])), [])
        binding = block(PROJECTION, "translation_drafts = candidates.filter")
        for value in ("!source.is_final", "sourceSID.utf8.elementsEqual(sid.utf8)",
                      "source.track_id.utf8.elementsEqual(row.track_id.utf8)",
                      "source.id.utf8.elementsEqual(row.segment_id.utf8)",
                      "source.source_revision == row.source_revision", "source.start_ms == row.start_ms",
                      "source.end_ms == row.end_ms"):
            self.assertIn(value, binding)

    def test_13_literal_utf8_prefix_not_swift_canonical_equivalence(self):
        nfd = partial(source_text="e\u0301 original")
        self.assertEqual(project(snapshot(partial_segments=[nfd], translation_drafts=[candidate(source_text="é")])), [])
        row = candidate(source_text="e\u0301")
        self.assertEqual(project(snapshot(partial_segments=[nfd], translation_drafts=[row])), [row])
        binding = block(PROJECTION, "translation_drafts = candidates.filter")
        self.assertIn("sourceText.utf8.starts(with: row.source_text.utf8)", binding)
        self.assertNotRegex(masked(binding), r"sourceText\.(?:hasPrefix|starts)|localized|caseInsensitive|precomposed|decomposed")

    def test_14_all_10000_durable_finals_win_even_highest_draft_revision(self):
        rows = [{"id": "segment", "track_id": "track"}]
        rows += [{"id": "final_" + str(index), "track_id": "track"} for index in range(9999)]
        self.assertEqual(project(snapshot(segments=rows, translation_drafts=[candidate(revision=MAX_SAFE)])), [])
        model = block(PROJECTION, "struct SessionSnapshot:")
        self.assertIn("CaptionValidation.rows(c, .segments, limit: 10000)", model)
        self.ordered(model, "for row in durable", "finalKeys.insert(row.key).inserted",
                     "translation_drafts = candidates.filter", "!finalKeys.contains(row.key)")
        self.assertNotIn("suffix(200)", model)
        self.assertIn("durable.suffix(200)", block(PROJECTION, "struct CaptionProjection:"))

    def test_15_replace_and_live_clear_keep_separate_durable_rows(self):
        state = DraftProjectionReference(); ticket = state.ticket()
        durable = [{"id": "retained", "track_id": "track"}]
        state.accept(ticket, snapshot(segments=durable)); state.drop_live()
        self.assertEqual(state.durable, durable); self.assertEqual(state.partials, []); self.assertEqual(state.drafts, [])
        state.accept(ticket, snapshot()); omitted = snapshot(); del omitted["translation_drafts"]
        state.accept(ticket, omitted); self.assertEqual(state.drafts, [])
        projection = block(PROJECTION, "struct CaptionProjection:")
        self.assertIn("private(set) var drafts: [TranslationDraft] = []", projection)
        self.assertIn("drafts = snapshot.translation_drafts", block(projection, "mutating func replace("))
        self.assertIn("live.removeAll(); drafts.removeAll()", block(projection, "mutating func clearLive()"))
        self.assertIn("drafts.removeAll()", block(projection, "mutating func reset()"))
        replace = block(projection, "mutating func replace(")
        self.assertIn('snapshot.completed == true || (snapshot.state != nil && snapshot.state != "idle" && snapshot.state != "live")', replace)
        self.assertIn("drafts.removeAll()", replace)
        self.assertNotIn("clearLive()", replace)
        self.assertIn("completed = c.contains(.completed) ? try c.decode(Bool.self, forKey: .completed) : nil", PROJECTION)
        self.assertIn("state = c.contains(.state) ? try c.decode(String.self, forKey: .state) : nil", PROJECTION)
        for completed, status in ((True, "live"), (False, "draining"), (False, "ended"), (False, "other")):
            value = snapshot(completed=completed, state=status)
            self.assertEqual(project(value), [])
        self.assertEqual(project(snapshot()), [candidate()])
        for patch in ({"completed": None}, {"completed": 1}, {"completed": "true"},
                      {"state": None}, {"state": False}, {"state": 7}):
            with self.subTest(status=patch), self.assertRaises(ValueError):
                project(snapshot(**patch))
        with self.assertRaises(ValueError):
            project(snapshot(completed=True, translation_drafts=[candidate(), candidate(segment_id="detached")]))

    def test_16_stop_failure_and_reset_clear_before_cleanup_await(self):
        drop = block(APP, "private func dropLiveCaptions()")
        self.assertIn("projection.clearLive(); captions = projection.captions", drop)
        self.assertNotIn("await", masked(drop))
        for marker in ("func stop()", "private func sourceInterrupted(", "private func trackFailed(", "private func trackEnded("):
            value = block(APP, marker)
            self.assertIn("dropLiveCaptions()", value)
            before_await = masked(value).find("await")
            if before_await >= 0:
                self.assertLess(value.index("dropLiveCaptions()"), before_await)
        failure = block(APP, "private func snapshotFailed(")
        self.assertIn("projection.clearLive(); captions = projection.captions", failure)
        identity = block(APP, "private func invalidateIdentity()")
        self.assertIn("resetCaptions()", identity); self.assertNotIn("await", masked(identity))
        self.assertIn("projection.reset()", block(APP, "private func resetCaptions()"))

    def test_17_existing_http_owner_scope_and_serial_fences_stay_before_publish(self):
        operation = block(APP, "private func snapshotOperationCurrent(")
        for value in ("accountGeneration == account", "current(owner, identity: identity, session: sid)",
                      "workspaceID == tenant", "serial == requestSerial", "snapshotOwner == slot", "generation == run"):
            self.assertIn(value, operation)
        read = block(APP, "private func readSnapshot(")
        self.ordered(read, "await owner.snapshot()", "serial == requestSerial, snapshot.id == sid",
                     "snapshotOperationCurrent(owner", "projection.replace(with: snapshot)")
        request = block(API, "func snapshot()")
        self.ordered(request, "strictSnapshot: true", "identityGeneration == ticket, bearer == expectedBearer, sessionID == id", "return value")
        state = DraftProjectionReference(); old = state.ticket(); state.accept(old, snapshot()); state.replace()
        self.assertFalse(state.accept(old, snapshot())); self.assertEqual(state.drafts, [])
        self.assertEqual(state.durable, [])

    def test_18_actual_accepted_volatile_or_drafts_and_late_empty_clear(self):
        read = block(APP, "private func readSnapshot(")
        self.ordered(read, "projection.replace(with: snapshot)",
                     "if track == nil || !active || stopping { projection.clearLive() }",
                     "let snapshotVolatile = !projection.live.isEmpty || !projection.drafts.isEmpty",
                     "snapshotVolatile: snapshotVolatile")
        for marker in ("func selectSession()", "func createSession()"):
            self.assertIn("volatile: !projection.live.isEmpty || !projection.drafts.isEmpty", block(APP, marker))
        self.assertIn("(!snapshot.partial_segments.isEmpty || !snapshot.translation_drafts.isEmpty)", block(APP, "func start("))
        detector = ChangeDetector()
        first = {"events": [], "cursor": "1", "resync_required": False,
                 "snapshot": {"id": "session", "permissions": {"read": True}}}
        detector.commit(detector.prepare(first, now=0), True)
        quiet = {"events": [], "cursor": "1", "resync_required": False}
        late = detector.prepare(quiet, now=15); detector.commit(late, True, snapshot_volatile=True)
        clearing = detector.prepare(quiet, now=16); self.assertTrue(clearing.needs_snapshot)
        detector.commit(clearing, True, snapshot_volatile=False)
        self.assertFalse(detector.prepare(quiet, now=17).needs_snapshot)
        self.assertIn("proposal.summary.volatile || (snapshotAccepted && snapshotVolatile)", FEED)

    def test_19_readonly_plain_render_fixed_draft_basis_and_untranslated_partial(self):
        render = block(PROJECTION, "var captions: String {\n        let history")
        for value in ("机器快译 · 草稿 · 可修订", "观察前缀候选", "最大等待候选",
                      "非稳定含义或质量保证", "数字与否定可能修订", "识别中 · 临时未翻译",
                      "drafts.map", "row.translated_text", "history + hypotheses + candidates"):
            self.assertIn(value, render)
        self.assertIn("Text(model.captions).textSelection(.enabled)", APP)
        self.assertNotRegex(masked(render), r"AttributedString|Markdown|NSAttributedString|HTML|String\(describing")
        segment = block(PROJECTION, "struct CaptionSegment:")
        self.assertIn("c.decodeNil(forKey: .translated_text)", segment)
        self.assertIn("final || sourceRevision == revision", segment)
        self.assertNotIn("TranslationDraft", segment)

    def test_20_no_draft_history_export_human_usage_or_ws_mutations(self):
        for name in ("TranscriptContent", "TranscriptContentModel", "TranscriptExport", "NativeTrack"):
            text = (SRC / (name + ".swift")).read_text(encoding="utf-8")
            self.assertNotRegex(masked(text), r"TranslationDraft|translation_drafts|\.drafts\b")
        self.assertIn("projection.durable.map { $0.id }", block(APP, "var contentSegmentIDs:"))
        for name in ("TranslationDraft.swift", "CaptionProjection.swift"):
            text = (SRC / name).read_text(encoding="utf-8")
            self.assertNotRegex(masked(text), r"URLSession|Task|Timer|UserDefaults|FileManager|\b(?:cursor|event_id|epoch|usage)\s*=")
        self.assertNotIn("TranslationDraft", API)
        self.assertNotIn(".onAppear", APP)


if __name__ == "__main__":
    unittest.main()
