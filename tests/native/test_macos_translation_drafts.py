"""20 macOS SOURCE + independent Python finite-reference checks, NOT native execution.

No Swift/Foundation decoder, SDK/compiler/App/UI, service/listener, browser, audio,
provider/model, install, container or network runs. The parent-owned reference is
read-only. Source assertions do not establish raw JSON lexical or decoder parity.
"""
from copy import deepcopy
import json
from pathlib import Path
import random
import re
import unittest

from desktop_event_reference import ChangeDetector
from translation_draft_reference import FIELDS, MAX_SAFE, DraftProjectionReference, draft, project

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "apps/macos"
SOURCES = MAC / "Sources"
DRAFT = (SOURCES / "TranslationDraft.swift").read_text(encoding="utf-8")
PROJECTION = (SOURCES / "CaptionProjection.swift").read_text(encoding="utf-8")
API = (SOURCES / "NativeAPI.swift").read_text(encoding="utf-8")
MODEL = (SOURCES / "WorkspaceModel.swift").read_text(encoding="utf-8")
APP = (SOURCES / "App.swift").read_text(encoding="utf-8")
FEED = (SOURCES / "CaptionChangeFeed.swift").read_text(encoding="utf-8")


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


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
    return {"id": "session", "tracks": [{"id": "track", "source_type": "mic", "state": "active"}],
            "segments": [], "partial_segments": [source()], "translation_drafts": [candidate()], **patch}


SNAPSHOT = section(API, "struct NativeSnapshot:", "@MainActor final class NativeAPI")
PROJECT = PROJECTION[PROJECTION.index("struct CaptionProjection {"):]
FETCH = section(MODEL, "private func fetchSnapshot(", "private func startPolling()")


class MacOSTranslationDraftTests(unittest.TestCase):
    def has(self, text, *values):
        for value in values:
            self.assertIn(value, text)

    def ordered(self, text, *values):
        offset = 0
        for value in values:
            found = text.find(value, offset)
            self.assertGreaterEqual(found, 0, value)
            offset = found + len(value)

    def test_01_independent_typed_snapshot_decode_and_legacy_default(self):
        self.has(DRAFT, "struct TranslationDraft: Decodable, Identifiable", "let translatedText: String",
                 "let sourceRevision: Int", "let revision: Int")
        self.has(SNAPSHOT, "var translationDrafts: [TranslationDraft] { projection.drafts }",
                 'case translationDrafts = "translation_drafts"', "translationDrafts: [TranslationDraft] = []",
                 "c.contains(.translationDrafts) ? CaptionValidation.array(TranslationDraft.self",
                 "maximum: CaptionProjection.maximumDrafts) : []", "translationDrafts: drafts)")
        self.assertNotIn("decodeIfPresent([TranslationDraft]", SNAPSHOT)
        self.ordered(SNAPSHOT, "let drafts = try", "try self.init(")
        self.ordered(SNAPSHOT, "let projection = try CaptionProjection", "self.projection = projection")
        legacy = snapshot(); del legacy["translation_drafts"]
        self.assertEqual(project(legacy), [])
        self.assertEqual(project(snapshot(translation_drafts=[])), [])

    def test_02_exact_thirteen_required_keys_optional_type_and_no_aliases(self):
        keys = section(DRAFT, "private static let requiredKeys", "enum CodingKeys:")
        self.assertEqual(set(re.findall(r'"([a-z_]+)"', keys)), FIELDS)
        self.assertEqual(len(FIELDS), 13)
        self.has(DRAFT, "container(keyedBy: DraftCodingKey.self)", "all.allKeys.map",
                 "Self.requiredKeys.isSubset(of: keys)", 'Self.requiredKeys.union(["type"])',
                 'c.decode(String.self, forKey: .type), "translation.partial"')
        for key in FIELDS:
            row = candidate(); del row[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                project(snapshot(translation_drafts=[row]))
        for key in ("id", "event_id", "cursor", "epoch", "human_edit", "owner", "tenant_id", "unexpected"):
            with self.subTest(extra=key), self.assertRaises(ValueError):
                project(snapshot(translation_drafts=[candidate(**{key: "bad"})]))
        for basis in ("observed-prefix", "max-wait"):
            row = candidate(type="translation.partial", source_basis=basis)
            self.assertEqual(project(snapshot(translation_drafts=[row])), [row])
        for patch in ({"source_basis": "stable"}, {"kind": "translation-final"}, {"kind": "translation-draft "}):
            with self.assertRaises(ValueError):
                project(snapshot(translation_drafts=[candidate(**patch)]))
        for invalid in (None, False, 1, "asr.partial", "translation.partial "):
            with self.assertRaises(ValueError):
                project(snapshot(translation_drafts=[candidate(type=invalid)]))

    def test_03_actual_scalar_types_not_boolean_or_string_coercion(self):
        self.has(DRAFT, "decode(Bool.self, forKey: .isFinal)", "!isFinal")
        for key in ("revision", "sourceRevision", "startMS", "endMS"):
            self.assertIn(f"decode(Int.self, forKey: .{key})", DRAFT)
        for forbidden in ("NSNumber", "Int(Double", "as? Int", "decodeIfPresent"):
            self.assertNotIn(forbidden, DRAFT)
        for key in ("source_revision", "revision", "start_ms", "end_ms"):
            for invalid in (True, False, "7", 7.0, 7.5, None):
                with self.subTest(key=key, invalid=invalid), self.assertRaises(ValueError):
                    project(snapshot(translation_drafts=[candidate(**{key: invalid})]))
        for invalid in (None, 0, 1, True, "false"):
            with self.assertRaises(ValueError):
                project(snapshot(translation_drafts=[candidate(is_final=invalid)]))
        for key in ("source_text", "translated_text", "model_profile_version", "source_basis", "kind"):
            for invalid in (None, False, 123, []):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    project(snapshot(translation_drafts=[candidate(**{key: invalid})]))

    def test_04_all_identifiers_bounded_ascii_including_profile(self):
        self.has(DRAFT, "CaptionValidation.identifier(sessionID)", "CaptionValidation.identifier(trackID)",
                 "CaptionValidation.identifier(segmentID)", "CaptionValidation.identifier(modelProfileVersion)")
        self.has(PROJECTION, "(1...128).contains(value.utf8.count)", "(65...90).contains(scalar.value)")
        for key in ("session_id", "track_id", "segment_id", "model_profile_version"):
            for invalid in ("", "a" * 129, "bad/id", "bad\n", "é", "x.y", "x y"):
                with self.subTest(key=key, invalid=invalid), self.assertRaises(ValueError):
                    project(snapshot(translation_drafts=[candidate(**{key: invalid})]))
        row = candidate(model_profile_version="A_" + "x" * 125 + "-")
        self.assertEqual(project(snapshot(translation_drafts=[row])), [row])
        maximum = "A" * 128
        value = snapshot(id=maximum, tracks=[{"id": maximum}],
                         partial_segments=[source(session_id=maximum, track_id=maximum, segment_id=maximum)],
                         translation_drafts=[candidate(session_id=maximum, track_id=maximum, segment_id=maximum)])
        self.assertEqual(len(project(value)), 1)

    def test_05_safe_positive_independent_publication_and_source_versions(self):
        self.has(DRAFT, "CaptionValidation.integer(sourceRevision, minimum: 1)", "CaptionValidation.integer(revision, minimum: 1)")
        for forbidden in ("sourceRevision <= revision", "sourceRevision == revision", "revision <= sourceRevision"):
            self.assertNotIn(forbidden, DRAFT)
        for revision in (1, 2, 7, 8, MAX_SAFE):
            row = candidate(revision=revision)
            self.assertEqual(project(snapshot(translation_drafts=[row])), [row])
        for key in ("revision", "source_revision"):
            for invalid in (-1, 0, MAX_SAFE + 1):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    project(snapshot(translation_drafts=[candidate(**{key: invalid})]))
        row = candidate(source_revision=MAX_SAFE, revision=1)
        self.assertEqual(project(snapshot(partial_segments=[source(source_revision=MAX_SAFE, revision=MAX_SAFE)],
                                          translation_drafts=[row])), [row])

    def test_06_actual_integer_two_hour_time_bounds_and_order(self):
        self.has(DRAFT, "(0...7_200_000).contains(startMS)", "(0...7_200_000).contains(endMS)", "endMS >= startMS")
        for start, end in ((0, 0), (0, 7_200_000), (7_200_000, 7_200_000)):
            row = candidate(start_ms=start, end_ms=end)
            self.assertEqual(project(snapshot(partial_segments=[source(start_ms=start, end_ms=end)],
                                              translation_drafts=[row])), [row])
        for patch in ({"start_ms": -1}, {"end_ms": -1}, {"start_ms": 7_200_001},
                      {"end_ms": 7_200_001}, {"start_ms": 501, "end_ms": 500}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                project(snapshot(translation_drafts=[candidate(**patch)]))

    def test_07_unicode_codepoint_limit_astral_and_nonblank(self):
        self.has(DRAFT, "(1...2000).contains(value.unicodeScalars.count)", "contains(where: { !whitespace($0) })")
        row = candidate(source_text="𠮷" * 2000, translated_text="😀" * 2000)
        value = snapshot(partial_segments=[source(source_text=row["source_text"])], translation_drafts=[row])
        self.assertEqual(project(value), [row])
        for key in ("source_text", "translated_text"):
            for invalid in ("", " " * 2000, "𠮷" * 2001, "e\u0301" * 1001):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    draft(candidate(**{key: invalid}), "session", {"track"})
        literal = "  <tag> & `code`\t\n𠮷  "
        row = candidate(translated_text=literal)
        self.assertEqual(project(snapshot(translation_drafts=[row]))[0]["translated_text"], literal)
        self.assertNotIn("trimmingCharacters", DRAFT)
        self.assertNotIn("precomposed", DRAFT)

    def test_08_exact_unicode_whitespace_and_unsafe_category_rejection(self):
        self.has(DRAFT, "case 0x09...0x0D, 0x20, 0x85, 0xA0, 0x1680, 0x2000...0x200A",
                 "0x2028, 0x2029, 0x202F, 0x205F, 0x3000: return true",
                 "category != .surrogate && category != .format && (category != .control || whitespace(scalar))")
        allowed = [*range(9, 14), 0x20, 0x85, 0xA0, 0x1680, *range(0x2000, 0x200B), 0x2028, 0x2029, 0x202F, 0x205F, 0x3000]
        for number in allowed:
            text = "a" + chr(number) + "b"
            for key in ("source_text", "translated_text"):
                self.assertEqual(draft(candidate(**{key: text}), "session", {"track"})[key], text)
            with self.assertRaises(ValueError):
                draft(candidate(translated_text=chr(number)), "session", {"track"})
        for number in (0, 8, 14, 0x1C, 0x1D, 0x1E, 0x1F, 0x7F, 0x200B, 0x202E, 0xFEFF, 0xD800, 0xDC00):
            for key in ("source_text", "translated_text"):
                with self.subTest(number=number, key=key), self.assertRaises(ValueError):
                    draft(candidate(**{key: "a" + chr(number)}), "session", {"track"})

    def test_09_separate_draft_budget_and_null_nonarray_oversize_rejection(self):
        self.has(PROJECT, "maximumDrafts = 64", "translationDrafts.count <= Self.maximumDrafts", "tracks.count <= 100")
        self.has(PROJECTION, "nestedUnkeyedContainer(forKey: key)", "result.count < maximum")
        value = snapshot(tracks=[{"id": f"t{i}"} for i in range(64)],
                         partial_segments=[source(track_id=f"t{i}") for i in range(64)],
                         translation_drafts=[candidate(track_id=f"t{i}") for i in range(64)])
        self.assertEqual(len(project(value)), 64)
        for invalid in (None, {}, "rows", True, [candidate()] * 65, [candidate(), None], [candidate(), []]):
            with self.subTest(value=type(invalid).__name__), self.assertRaises(ValueError):
                project(snapshot(translation_drafts=invalid))
        value["tracks"] = [{"id": f"t{i}"} for i in range(101)]
        with self.assertRaises(ValueError): project(value)

    def test_10_late_malformed_detached_row_rejects_before_atomic_publication(self):
        self.ordered(PROJECT, "for draft in translationDrafts", "try draft.validate()",
                     "draftTracks.insert(draft.trackID).inserted", "drafts = translationDrafts.filter")
        self.ordered(FETCH, "let value = try await api.snapshot()", "serial == requestSerial",
                     "value.id == sessionID", "snapshot = draining ? value.removingPartials() : value")
        state = DraftProjectionReference(); state.accept(state.ticket(), snapshot())
        before = deepcopy((state.durable, state.partials, state.drafts))
        invalid_rows = [candidate(track_id="unknown", segment_id="stale"),
                        candidate(segment_id="stale", translated_text="bad\x00"),
                        candidate(source_revision=6, event_id="unexpected")]
        for invalid in invalid_rows:
            with self.subTest(row=invalid), self.assertRaises(ValueError):
                state.accept(state.ticket(), snapshot(translation_drafts=[candidate(), invalid]))
            self.assertEqual((state.durable, state.partials, state.drafts), before)

    def test_11_known_tracks_same_session_and_duplicates_before_stale_filter(self):
        self.has(PROJECT, "TranslationDraft.sameLiteral(draft.sessionID, sessionID)", "known[draft.trackID] != nil",
                 "draftTracks.insert(draft.trackID).inserted", "known.updateValue(track.sourceType, forKey: track.id) == nil")
        for row in (candidate(session_id="foreign"), candidate(track_id="foreign")):
            with self.assertRaises(ValueError): project(snapshot(translation_drafts=[row], partial_segments=[]))
        for late in (candidate(revision=3), candidate(segment_id="detached", source_revision=1)):
            with self.assertRaises(ValueError): project(snapshot(translation_drafts=[candidate(), late]))
        with self.assertRaises(ValueError):
            project(snapshot(tracks=[{"id": "track"}, {"id": "track"}]))
        with self.assertRaises(ValueError):
            project(snapshot(tracks=[{"id": "track"}, {"id": "unsafe/id"}]))

    def test_12_current_partial_identity_revision_times_and_literal_prefix(self):
        match = section(DRAFT, "func matches(", "private static func whitespace")
        self.has(match, "Self.sameLiteral(sessionID, partial.sessionID)", "Self.sameLiteral(trackID, partial.trackID)",
                 "Self.sameLiteral(segmentID, partial.id)", "sourceRevision == partial.sourceRevision",
                 "startMS == partial.startMS && endMS == partial.endMS", "partial.sourceText.utf8.starts(with: sourceText.utf8)")
        self.has(DRAFT, "left.utf8.elementsEqual(right.utf8)")
        self.assertNotIn(".hasPrefix(", match)
        for patch in ({"segment_id": "other"}, {"source_revision": 8}, {"start_ms": 11},
                      {"end_ms": 499}, {"source_text": "别的前缀"}):
            self.assertEqual(project(snapshot(translation_drafts=[candidate(**patch)])), [])
        self.assertEqual(project(snapshot(partial_segments=[])), [])
        self.assertEqual(project(snapshot(partial_segments=[source(source_text="e\u0301 original")],
                                          translation_drafts=[candidate(source_text="é")])), [])
        exact = candidate(source_text="e\u0301")
        self.assertEqual(project(snapshot(partial_segments=[source(source_text="e\u0301 original")], translation_drafts=[exact])), [exact])
        rng = random.Random(20321203)
        for _ in range(80):
            text = "".join(rng.choice("甲乙𠮷é") for _ in range(rng.randrange(2, 35)))
            row = candidate(source_text=text[:rng.randrange(1, len(text) + 1)])
            value = snapshot(partial_segments=[source(source_text=text)], translation_drafts=[row])
            self.assertEqual(project(value), [row])
            value["partial_segments"][0]["source_revision"] += 1
            self.assertEqual(project(value), [])

    def test_13_final_precedence_uses_all_ten_thousand_not_last_two_hundred(self):
        self.ordered(PROJECT, "for segment in segments", 'finals.insert(segment.trackID + ":" + segment.id)',
                     "for draft in translationDrafts", "guard !finals.contains(key)", "ordered.suffix(Self.maximumRenderedFinals)")
        self.has(PROJECT, "maximumDurable = 10_000", "maximumRenderedFinals = 200")
        rows = [{"id": "segment", "track_id": "track"}] + [{"id": f"f{i}", "track_id": "track"} for i in range(9999)]
        value = snapshot(segments=rows, translation_drafts=[candidate(revision=MAX_SAFE)])
        before = deepcopy(value["segments"])
        self.assertEqual(project(value), [])
        self.assertEqual(value["segments"], before)
        self.assertEqual(len(project(snapshot(segments=rows[1:]))), 1)

    def test_14_durable_and_source_partial_models_are_unchanged_and_untranslated(self):
        partial = section(PROJECTION, "struct PartialCaptionSegment:", "struct CaptionRow:")
        stored = partial[:partial.index("enum CodingKeys:")]
        self.assertNotIn("translatedText", stored)
        self.assertNotIn("TranslationDraft", partial)
        durable = section(API, "struct CaptionSegment:", "struct SnapshotTrack:")
        self.assertNotIn("TranslationDraft", durable)
        self.has(PROJECT, "let drafts: [TranslationDraft]", "rows = finalRows + partialRows",
                 "translatedText: nil, translationState: nil, temporary: true")
        self.assertNotIn("rows = finalRows + partialRows +", PROJECT)
        self.has(APP, "Temporary · untranslated · may be replaced")
        value = snapshot(segments=[{"id": "other", "track_id": "track", "translated_text": "durable"}])
        before = deepcopy(value); self.assertEqual(project(value), [candidate()])
        self.assertEqual(value, before)
        self.assertIsNone(value["partial_segments"][0]["translated_text"])

    def test_15_omission_empty_and_new_revision_replace_without_previous_candidate_cache(self):
        state = DraftProjectionReference(); ticket = state.ticket()
        self.assertTrue(state.accept(ticket, snapshot()))
        omitted = snapshot(); del omitted["translation_drafts"]
        self.assertTrue(state.accept(ticket, omitted)); self.assertEqual(state.drafts, [])
        state.accept(ticket, snapshot()); state.accept(ticket, snapshot(translation_drafts=[]))
        self.assertEqual(state.drafts, [])
        state.accept(ticket, snapshot()); state.accept(ticket, snapshot(partial_segments=[source(revision=8, source_revision=8)]))
        self.assertEqual(state.drafts, [])
        original = snapshot(); result = project(original); original["translation_drafts"][0]["translated_text"] = "mutated"
        self.assertEqual(result[0]["translated_text"], "合成候选译文")
        self.assertNotIn("static var", DRAFT + PROJECTION)
        self.assertNotIn("previousDraft", DRAFT + PROJECTION + MODEL)

    def test_16_stop_failure_clear_and_completed_status_validate_then_suppress(self):
        self.has(PROJECT, "CaptionProjection(partialSegments: [], rows: rows.filter { !$0.temporary }, drafts: [])",
                 "func removingDrafts()", "CaptionProjection(partialSegments: partialSegments, rows: rows, drafts: [])")
        self.ordered(SNAPSHOT, "let projection = try CaptionProjection", "self.projection = projection",
                     'if completed || !["idle", "live"].contains(state)', "projection.removingDrafts()")
        stop = section(MODEL, "func stop(reason:", "func completeSession()")
        self.ordered(stop, "requestSerial &+= 1; snapshot = snapshot?.removingPartials()", "stopTask = Task", "await startup?.value")
        failures = section(MODEL, "private func handleFailure(", "func login()")
        self.has(failures, "snapshot = snapshot?.removingPartials()", "clearPrivateSnapshot(); stopOwnSources()")
        clear = section(MODEL, "private func clearPrivateSnapshot()", "private func stopOwnSources()")
        self.has(clear, "snapshot = nil", "identityGeneration = UUID()")
        state = DraftProjectionReference(); state.accept(state.ticket(), snapshot(segments=[{"id": "other", "track_id": "track"}]))
        durable = deepcopy(state.durable); state.drop_live()
        self.assertEqual((state.partials, state.drafts), ([], [])); self.assertEqual(state.durable, durable)
        for patch in ({"completed": True}, {"state": "draining"}, {"state": "ended"}):
            self.assertEqual(project(snapshot(**patch)), [])
            with self.assertRaises(ValueError):
                project(snapshot(translation_drafts=[candidate(), candidate(track_id="unknown")], **patch))
        for patch in ({}, {"state": "idle"}, {"state": "live", "completed": False}):
            self.assertEqual(project(snapshot(**patch)), [candidate()])
        for patch in ({"completed": 0}, {"completed": None}, {"completed": "false"}, {"state": False}, {"state": None}):
            with self.assertRaises(ValueError): project(snapshot(**patch))

    def test_17_existing_account_resource_and_serial_fences_cover_drafts(self):
        owns = section(MODEL, "private func owns(", "private func ownsDirectory(")
        self.has(owns, "api === owner", "identityGeneration == identity", "selectedSessionID == sessionID")
        self.ordered(FETCH, "requestSerial &+= 1", "let value = try await api.snapshot()",
                     "owns(api, identity: identity, sessionID: sessionID)", "serial == requestSerial", "snapshot = draining ?")
        authority = section(MODEL, "private func parentSnapshotAuthorityFailure(", "private func fetchSnapshot(")
        self.ordered(authority, "api === owner", "recognizesSnapshotCredential", "case .loginRequired, .rejected(401",
                     "case .rejected(403", "guard owns(owner")
        state = DraftProjectionReference(); old = state.ticket(); state.accept(old, snapshot())
        state.replace(); self.assertFalse(state.accept(old, snapshot()))
        self.assertEqual((state.durable, state.partials, state.drafts), ([], [], []))
        self.assertTrue(state.accept(state.ticket(), snapshot()))

    def test_18_readonly_separate_plaintext_ui_fixed_heuristic_labels(self):
        self.has(MODEL, "var captionDraftRows: [TranslationDraft] { snapshot?.translationDrafts ?? [] }")
        self.has(APP, "ForEach(model.captionRows)", "ForEach(model.captionDraftRows)",
                 'Text("机器快译 · 草稿 · 可修订")', 'Text(draft.translatedText)',
                 '"观察前缀候选" : "最大等待候选"', "非稳定含义或质量保证", "数字、否定与后续定稿可能改变")
        render = section(APP, "ForEach(model.captionDraftRows)", "}.frame(minHeight: 130)")
        self.has(render, ".textSelection(.enabled)")
        for forbidden in ("TextEditor", "TextField", "Binding", "Button(", "AttributedString", "WKWebView",
                          ".onChange", "model.content", "model.management", "translatedText ="):
            self.assertNotIn(forbidden, render)
        row = candidate(translated_text="<script>not executable</script>\n**literal**")
        self.assertEqual(project(snapshot(translation_drafts=[row]))[0]["translated_text"], row["translated_text"])

    def test_19_actual_accepted_snapshot_volatile_includes_drafts_late_then_empty_clear(self):
        select = section(MODEL, "func selectSession(", "func createSession()")
        self.has(select, "snapshotHasVolatile: !value.partialSegments.isEmpty || !value.translationDrafts.isEmpty")
        self.has(FETCH, "let publishedHasVolatile = !(snapshot?.partialSegments.isEmpty ?? true) || !(snapshot?.translationDrafts.isEmpty ?? true)")
        self.ordered(FETCH, "snapshot = draining ? value.removingPartials() : value", "let publishedHasVolatile",
                     "changeFeed.commit(proposal, snapshotAccepted: true, snapshotHasVolatile: publishedHasVolatile")
        self.has(FETCH, "recordActualSnapshot(now: acceptedAt, snapshotHasVolatile: publishedHasVolatile)")
        self.has(FEED, "hasVolatile: !partials.isEmpty || !drafts.isEmpty", "snapshotAccepted && snapshotHasVolatile")
        detector = ChangeDetector()
        initial = {"events": [], "cursor": "5", "resync_required": False,
                   "snapshot": {"id": "session", "permissions": {"read": True}}}
        proposal = detector.prepare(initial, now=0); detector.commit(proposal, snapshot_accepted=True)
        event = {"type": "session.state", "session_id": "session", "event_id": "evt_6",
                 "cursor": "6", "created": 0, "state": "live", "version": 1, "completed": False}
        proposal = detector.prepare({"events": [event], "cursor": "6", "resync_required": False}, now=1)
        self.assertFalse(proposal.summary.volatile)
        detector.commit(proposal, snapshot_accepted=True, snapshot_volatile=bool(project(snapshot())))
        empty = {"events": [], "cursor": "6", "resync_required": False}
        clear = detector.prepare(empty, now=2); self.assertTrue(clear.needs_snapshot)
        detector.commit(clear, snapshot_accepted=True, snapshot_volatile=False)
        self.assertFalse(detector.prepare(empty, now=3).needs_snapshot)
        detector.remember_snapshot(now=4, volatile=True)
        self.assertTrue(detector.prepare(empty, now=5).needs_snapshot)
        self.assertEqual(detector.cursor, "6")

    def test_20_no_history_export_search_human_usage_provider_or_event_write_path(self):
        for name in ("TranscriptContent.swift", "TranscriptContentModel.swift", "TranscriptExport.swift",
                     "NativeStream.swift", "Cav1.swift", "PCMConverter.swift"):
            text = (SOURCES / name).read_text(encoding="utf-8")
            for forbidden in ("TranslationDraft", "translationDrafts", "translation_drafts", "captionDraftRows"):
                self.assertNotIn(forbidden, text, name)
        for forbidden in ("URLSession", "Task {", "await ", "Timer", "UserDefaults", "FileManager",
                          "NSPasteboard", "event_id", "cursor", "human_edit", "usage"):
            self.assertNotIn(forbidden, DRAFT)
        self.has(PROJECT, "rows = finalRows + partialRows")
        caps = json.loads((MAC / "capabilities.json").read_text(encoding="utf-8"))
        self.assertEqual(caps["build"]["status"], "not_built")
        self.assertFalse(caps["build"]["compiled"])
        package = (MAC / "Package.swift").read_text(encoding="utf-8")
        self.assertIn('.executableTarget(name: "CantoneseCaptionMac", path: "Sources")', package)


if __name__ == "__main__":
    unittest.main(verbosity=2)
