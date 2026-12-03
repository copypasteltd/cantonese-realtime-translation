"""Android event-change SOURCE assertions + finite Python oracle ONLY (21 methods).

Does not execute Kotlin/org.json/OkHttp, Gradle, Android SDK/app, native compiler,
HTTP sockets, services, browser, microphone, model, provider or containers.
"""
import copy
from pathlib import Path
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from desktop_event_reference import ChangeDetector, cursor, page
from mobile_event_reference import MobileEventFlow

ROOT = HERE.parents[1]
ANDROID = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"


def block(text, marker):
    # Balanced SOURCE inspection only; not a Kotlin parser or compilation claim.
    pattern = r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    code = re.sub(pattern, lambda match: re.sub(r"[^\n]", " ", match.group()), text, flags=re.S)
    start = code.index("{", text.index(marker))
    depth = 1
    for end in range(start + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            return text[start + 1:end]
    raise AssertionError("Unbalanced source block")


def initial(at="1", resync=False):
    return {"cursor": at, "resync_required": resync, "events": [],
            "snapshot": {"id": "session", "permissions": {"read": True}}}


def delta(at="1", events=None, partials=None):
    return {"cursor": at, "resync_required": False, "events": events or [],
            "partial_segments": partials or []}


def state(at="2"):
    return {"type": "session.state", "session_id": "session", "cursor": at,
            "event_id": "evt_" + at, "created": 1.5, "state": "live", "version": 2, "completed": False}


def partial(track="new_track"):
    return {"segment_id": "partial", "id": "partial", "session_id": "session", "track_id": track,
            "revision": 1, "source_revision": 1, "start_ms": 0, "end_ms": 10,
            "source_text": "finite fixture", "translated_text": None, "is_final": False, "epoch": 0}


def ready():
    result = ChangeDetector()
    proposal = result.prepare(initial(), now=0)
    result.commit(proposal, True)
    return result


class AndroidEventChangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.feed = (ANDROID / "CaptionChangeFeed.kt").read_text(encoding="utf-8")
        cls.api = (ANDROID / "NativeApi.kt").read_text(encoding="utf-8")
        cls.stream = (ANDROID / "NativeStream.kt").read_text(encoding="utf-8")
        cls.activity = (ANDROID / "MainActivity.kt").read_text(encoding="utf-8")

    def order(self, text, *parts):
        position = 0
        for part in parts:
            found = text.find(part, position)
            self.assertGreaterEqual(found, 0, "Missing/out-of-order guard: " + part)
            position = found + len(part)

    def test_01_pure_feed_and_summary_retain_facts_not_rows_or_authority(self):
        model = self.feed.split("internal class CaptionChangeFeed", 1)[1]
        for forbidden in ("JSONObject", "JSONArray", "NativeState", "NativeAccount", "OkHttp", "SystemClock", "Timer", "Thread(", "SharedPreferences", "Log."):
            self.assertNotIn(forbidden, model)
        summary = self.feed.split("internal class CaptionEventSummary", 1)[1].split("companion object", 1)[0]
        self.assertIn("private constructor", summary)
        self.assertNotRegex(summary, r"(?:JSONObject|JSONArray|List<|sourceText|translatedText)")
        self.assertIn("pending === proposal && proposal.generation == generation", model)

    def test_02_exact_cursor_actual_integer_and_finite_created_guards(self):
        body = block(self.feed, "fun cursor(")
        self.assertIn('value is String && Regex("0|[1-9][0-9]{0,18}").matches(value)', body)
        self.assertIn("value.toLongOrNull() != null", body)
        self.assertIn("value is Byte || value is Short || value is Int || value is Long", self.feed)
        self.assertIn("9007199254740991L", self.feed)
        self.assertIn("created is Number && created.toDouble().isFinite()", self.feed)
        self.assertIn("253402300799.0", self.feed)
        self.assertNotRegex(self.feed, r"\.(?:getLong|optLong|getInt|optInt|optString|getBoolean)\(")

    def test_03_whole_page_closed_types_durable_fields_and_last_cursor(self):
        body = block(self.feed, "fun parse(")
        self.order(body, 'array(value.opt("events"), 100)', "for (i in 0 until events.length())",
                   "previous = current.toLong()", "if (!snapshot) require(previous == next.toLong())",
                   "for (i in 0 until partials.length())", "return CaptionEventSummary(")
        for token in ('"session.state"', '"asr.final", "translation.final", "warning"', '"translation_failed", "translation_queue_full"',
                      'event.opt("retryable") == true', 'event.opt("completed") is Boolean', 'else -> throw IllegalArgumentException'):
            self.assertIn(token, body)
        segment = block(self.feed, "private fun segment(")
        for token in ('value.has("translated_text")', 'finalFlag is Boolean', 'source <= revision', 'text(value.opt("source_text"), 2000, true)',
                      'text(value.opt("translated_text"), 4000)', 'PROFILE.matches(profile)', 'id(value.opt("translation_state"))'):
            self.assertIn(token, segment)

    def test_04_partials_and_drafts_are_strict_bounded_markers_not_old_inventory(self):
        for token in ('array(value.opt("partial_segments"), 64)', 'array(value.opt("translation_drafts"), 64)',
                      'tracks.add(id(partial.opt("track_id")))', '!value.has("event_id") && !value.has("cursor")',
                      'value.opt("type") == "asr.partial"', '!value.has("translated_text") || value.isNull("translated_text")',
                      'source == revision', 'maximum = 0xffffffffL'):
            self.assertIn(token, self.feed)
        self.assertNotIn("knownTracks", self.feed)
        for token in ("codePointCount", "Character.SURROGATE", "Character.CONTROL", "Character.FORMAT"):
            self.assertIn(token, self.feed)

    def test_05_dedicated_stream_is_8mib_utf8_json_identity_canonical_length(self):
        body = block(self.api, "private fun readCaptionEventJSON(")
        for token in ('8 * 1024 * 1024', 'response.headers.values(name)', 'values.size <= 1', 'it.length <= 128',
                      '"Content-Type", true', 'mime[0] == "application/json"', '"Content-Encoding"', 'listOf(null, "identity")',
                      'Regex("0|[1-9][0-9]{0,6}").matches(it)', 'body.byteStream()', 'size <= maxBytes - count',
                      'declared == count.toLong()', 'reported == count.toLong()', 'Charsets.UTF_8.newDecoder()',
                      'CodingErrorAction.REPORT', 'value is JSONObject', 'tokener.nextClean()', 'buffer.fill(0); chunk.fill(0)'):
            self.assertIn(token, body)
        self.assertIn("output.size() + n <= 1048576", block(self.api, "private fun performRequest("))
        self.assertIn("duplicate-key/numeric-spelling", body)

    def test_06_fixed_event_get_keeps_generic_transport_and_success_cache_untouched(self):
        body = block(self.api, "fun readCaptionEvents(")
        self.assertIn('"/v1/sessions/" + context.sid + "/events"', body)
        self.assertIn('addQueryParameter("after", cursor).addQueryParameter("limit", "100")', body)
        self.assertIn('.get().header("Authorization", "Bearer " + context.token)', body)
        self.assertIn('header("Accept-Encoding", "identity")', body)
        self.assertIn("CaptionEventContext(credentialGeneration", body)
        for forbidden in ("performRequest(", "selectedSessionAccess =", "acceptCaptureSnapshotLocked", "reconcileGateSnapshotLocked", "NativeState", "Idempotency-Key"):
            self.assertNotIn(forbidden, body)
        transport = self.api.split("private val eventTransport", 1)[1].split("private fun requireCaptionEventCredential", 1)[0]
        for token in ("readTimeout(15, TimeUnit.SECONDS)", "callTimeout(20, TimeUnit.SECONDS)", "retryOnConnectionFailure(false)"):
            self.assertIn(token, transport)

    def test_07_initial_resync_snapshot_is_private_selected_scope_and_known_denial_first(self):
        parse = block(self.feed, "fun parse(")
        self.assertIn('require(after != "0" && !resync)', parse)
        self.assertIn("resync && snapshot", parse)
        self.assertIn("require(events.length() == 0)", parse)
        body = block(self.api, "fun readCaptionEvents(")
        self.order(body, 'embedded.opt("id")', 'embedded.opt("tenant_id")', 'permissions.opt("read") is Boolean',
                   'captionEventRejectedLocked(context, 403)', 'CaptionProjection.parse(embedded, context.sid)',
                   'DirectoryMetadata.selected(embedded, context.tenant, context.sid)', 'return summary')
        self.assertNotIn("NativeAccount.applySnapshot", body)

    def test_08_private_producer_denial_authority_precedes_stop_serial(self):
        body = block(self.api, "fun readCaptionEvents(")
        self.order(body, "requireCaptionEventCredential(context)", "response.code == 401", "requireCaptionEventResource(context)",
                   "response.code in setOf(403, 404, 410)", "readCaptionEventJSON(response)")
        self.assertIn("private class CaptionEventAuthorityError", self.api)
        consume = block(self.api, "fun consumeCaptionEventFailure(")
        for token in ("failure as? CaptionEventAuthorityError", "proof.consumed", "proof.clearedCredential == proof.credential + 1",
                      "proof.generation == generation && proof.sid == sid", "proof.credential == credentialGeneration"):
            self.assertIn(token, consume)
        parent = block(self.api, "private fun captionEventFailure(")
        self.order(parent, "api !== scope.api || epoch != scope.epoch", "consumeCaptionEventFailure(", "resetCaptions()")
        self.assertNotIn("scope.serial", parent)
        self.order(block(self.api, "fun snapshotFailure("), "isCaptionEventFailure(failure)", "if (!accountMatches(scope))")

    def test_09_serial_preparation_quiet_scope_guards_and_existing_single_io(self):
        self.assertEqual(self.stream.count("Executors.newSingleThreadScheduledExecutor"), 1)
        self.assertEqual(self.stream.count("Executors.newSingleThreadExecutor"), 1)
        poll = block(self.stream, "private fun pollSnapshot(")
        self.order(poll, "!ready", "!captionLive.get()", "NativeAccount.snapshotScope(runScope)", "io.execute", "api.readCaptionEvents(",
                   "post {", "prepareIfCurrent(", "if (!proposal.needsSnapshot)", "NativeAccount.commitCaptionEvents(")
        self.assertIn("NativeAccount.scopeCurrent(scope) && NativeAccount.ownsRun(runScope) && captionLive.get()", poll)
        quiet = poll.split("if (!proposal.needsSnapshot)", 1)[1].split("} else if", 1)[0]
        for forbidden in ("applySnapshot", "api.snapshot", "rememberSnapshot", "mayCapture"):
            self.assertNotIn(forbidden, quiet)
        self.assertIn("snapshotOwner === read", self.stream)

    def test_10_actual_get_publication_true_precedes_original_cursor_commit_and_remembers_filtered_live(self):
        actual = block(self.stream, "private fun enqueueActualSnapshot(")
        self.order(actual, "io.execute", "snapshotReadCurrent(read)", "CaptionProjection.parse(api.snapshot(), lease.sessionId)",
                   "post {", "NativeAccount.applySnapshot(scope, projection, allowPartials)", "if (applied)", "NativeAccount.commitCaptionEvents(")
        self.assertIn("snapshotVolatile = allowPartials && (projection.partials.isNotEmpty() || projection.drafts.isNotEmpty())", actual)
        self.assertIn("cursor = proposal.summary.cursor", self.feed)
        self.assertIn("proposal.summary.volatile || (snapshotAccepted && snapshotVolatile)", self.feed)
        apply = block(self.api, "fun applySnapshot(")
        self.order(apply, "if (allowPartials) projection else projection.withoutPartials()", "NativeState.applyCaptions(accepted)",
                   "rememberSnapshot(", "accepted.partials.isNotEmpty() || accepted.drafts.isNotEmpty()")

    def test_11_ws_finals_force_actual_get_final_uses_same_io_and_old_slot_cannot_unlock(self):
        events = block(self.stream, "private fun event(")
        self.assertIn("pollSnapshot(forceSnapshot = true)", events)
        final = block(self.stream, "private fun refreshFinalSnapshot(")
        self.order(final, "finalRefreshing = true; stopCaptions()", "NativeAccount.snapshotScope(runScope)", "snapshotOwner = finalRead", "io.execute",
                   "api.snapshot()", ".withoutPartials()", "NativeAccount.applySnapshot(scope, projection, false)", "if (!applied)", "finish(true)")
        self.assertNotIn("readCaptionEvents", final)
        self.assertIn("!NativeAccount.scopeCurrent(scope)", final)
        self.order(block(self.stream, "private fun completeSnapshot("), "if (snapshotOwner !== read) return", "snapshotOwner = null")
        self.assertIn("forceSnapshotPending = true", block(self.stream, "private fun pollSnapshot("))

    def test_12_stop_start_failure_and_activity_reset_feed_before_drop_or_await(self):
        stop = block(self.stream, "fun stopCaptions(")
        self.order(stop, "captionLive.getAndSet(false)", "changeFeed.reset()", "snapshotOwner?.proposal = null", "NativeAccount.dropPartials(runScope)")
        self.assertIn("NativeAccount.bindCaptionFeed(runScope, changeFeed)", block(self.stream, "fun connect("))
        self.assertIn("stopCaptions()", block(self.stream, "private fun finish("))
        self.assertIn("captionFeed?.reset()", block(self.api, "private fun resetCaptions("))
        self.assertIn("requestSerial += 1", block(self.api, "fun resetCaptionChanges("))
        for marker in ("override fun onStart()", "override fun onPause()"):
            self.assertTrue(block(self.activity, marker).strip().startswith("NativeAccount.resetCaptionChanges()"))

    def test_13_finite_cursor_edges_after_zero_and_replay_resync(self):
        for number in (0, 1, 9007199254740993, 9223372036854775807):
            self.assertEqual(cursor(str(number)), number)
        for bad in ("", "01", "-1", "+1", "1.0", "1e2", "1\n", "１２", "9223372036854775808", 1, True):
            with self.assertRaises(ValueError):
                cursor(bad)
        feed = ChangeDetector()
        for now in (0, 1):
            proposal = feed.prepare(initial("0"), now=now)
            self.assertTrue(proposal.needs_snapshot)
            feed.commit(proposal, True)
        feed = ready()
        proposal = feed.prepare(initial("0", True), now=1)
        feed.commit(proposal, True)
        self.assertEqual(feed.cursor, "0")
        with self.assertRaises(ValueError):
            page(initial("0"), "session", "1")

    def test_14_finite_bad_last_event_whole_page_atomic_order_types_and_created(self):
        feed = ready()
        before = copy.deepcopy(feed.__dict__)
        mutations = ({"session_id": "foreign"}, {"completed": 0}, {"type": "usage"}, {"created": float("inf")},
                     {"version": True}, {"event_id": "evt_9"})
        for changed in mutations:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                feed.prepare(delta("3", [state("2"), {**state("3"), **changed}]), now=1)
            self.assertEqual(feed.__dict__, before)
        self.assertEqual(page(delta("9", [state("2"), state("9")]), "session", "1").cursor, "9")
        for invalid in (delta("2"), delta("3", [state("2")]), delta("2", [state("2"), state("2")])):
            with self.assertRaises(ValueError):
                page(invalid, "session", "1")

    def test_15_finite_bounded_partial_and_draft_markers_keep_new_tracks_valid(self):
        self.assertTrue(page(delta(partials=[partial()]), "session", "1").volatile)
        for rows in (None, [partial(), partial()], [{**partial(), "revision": True}], [{**partial(), "cursor": "2"}],
                     [{**partial(), "translated_text": "not allowed"}], [{**partial(), "source_revision": 2}], [partial(str(i)) for i in range(65)]):
            with self.assertRaises(ValueError):
                page({**delta(), "partial_segments": rows}, "session", "1")
        self.assertTrue(page({**delta(), "translation_drafts": [{}] * 64}, "session", "1").volatile)
        for drafts in (None, {}, [{}] * 65):
            with self.assertRaises(ValueError):
                page({**delta(), "translation_drafts": drafts}, "session", "1")
        with self.assertRaises(ValueError):
            page(delta("102", [state(str(i)) for i in range(2, 103)]), "session", "1")

    def test_16_finite_changed_snapshot_failure_no_advance_and_original_page_cursor(self):
        feed = ready()
        proposal = feed.prepare(delta("2", [state()]), now=1)
        with self.assertRaises(ValueError):
            feed.commit(proposal, False)
        self.assertEqual(feed.cursor, "1")
        feed.abort(proposal)
        repeated = feed.prepare(delta("2", [state()]), now=2)
        feed.commit(repeated, True)
        self.assertEqual(feed.cursor, "2")  # No later snapshot head can be supplied to commit.
        feed.reset()
        with self.assertRaises(ValueError):
            feed.commit(repeated, True)
        self.assertEqual(feed.cursor, "0")

    def test_17_finite_quiet_never_refreshes_metadata_capture_or_skips_15s_get(self):
        flow = MobileEventFlow(); flow.start()
        ticket = flow.begin(); proposal = flow.event_page(ticket, initial(), 0)
        self.assertTrue(flow.publish(ticket, proposal)); flow.settle(ticket)
        flow.capture_fresh = False
        for second in range(1, 15):
            ticket = flow.begin(); proposal = flow.event_page(ticket, delta(), second)
            self.assertFalse(proposal.needs_snapshot); flow.settle(ticket)
            self.assertEqual(flow.metadata_publications, 1); self.assertFalse(flow.capture_fresh)
            self.assertEqual(flow.detector.metadata_at, 0)
        ticket = flow.begin(); proposal = flow.event_page(ticket, delta(), 15)
        self.assertTrue(proposal.needs_snapshot)
        self.assertTrue(flow.publish(ticket, proposal)); self.assertEqual(flow.metadata_publications, 2)
        self.assertIn("now - metadataActualGETAt!! >= 15_000L", self.feed)

    def test_18_finite_late_actual_volatile_manual_memory_and_stop_filter(self):
        feed = ready(); proposal = feed.prepare(delta(), now=15)
        feed.commit(proposal, True, snapshot_volatile=True)
        clear = feed.prepare(delta(), now=16)
        self.assertTrue(clear.needs_snapshot); feed.commit(clear, True, snapshot_volatile=False)
        feed.remember_snapshot(17, True)
        self.assertTrue(feed.prepare(delta(), now=18).needs_snapshot)
        self.assertEqual(feed.cursor, "1")
        flow = MobileEventFlow(); flow.start(); flow.stop()
        final = flow.request_final()
        self.assertTrue(flow.publish(final, volatile=True, now=19))
        self.assertFalse(flow.rendered_partial); self.assertFalse(flow.detector.had_volatile)

    def test_19_finite_current401_survives_stop_but_new_account_and_new_resource_survive(self):
        flow = MobileEventFlow(); flow.start(); ticket = flow.begin(); flow.stop()
        self.assertTrue(flow.denied(ticket, 401)); self.assertFalse(flow.capture_fresh)
        flow = MobileEventFlow(); flow.start(); old = flow.begin(); flow.replace()
        self.assertFalse(flow.denied(old, 401))
        for status in (403, 404, 410):
            flow = MobileEventFlow(); flow.start(); old = flow.begin(); flow.stop()
            self.assertTrue(flow.denied(old, status))
            flow = MobileEventFlow(); flow.start(); old = flow.begin(); flow.select()
            self.assertFalse(flow.denied(old, status))
        self.assertNotIn("scope.serial", block(self.api, "private fun captionEventFailure("))

    def test_20_finite_single_io_final_waits_and_old_settle_cannot_unlock_successor(self):
        flow = MobileEventFlow(); flow.start(); old = flow.begin(); proposal = flow.event_page(old, initial(), 0)
        flow.stop(); self.assertIsNone(flow.request_final())
        self.assertFalse(flow.publish(old, proposal, volatile=True))
        final = flow.settle(old)
        self.assertEqual(final.kind, "final"); self.assertEqual(flow.final_gets, 1)
        self.assertIsNone(flow.settle(old)); self.assertIs(flow.slot, final)
        self.assertTrue(flow.publish(final, volatile=True, now=1)); self.assertFalse(flow.rendered_partial)
        flow.select(); self.assertFalse(flow.publish(final, now=2))
        final_source = block(self.stream, "private fun refreshFinalSnapshot(")
        self.order(final_source, "if (!applied)", "finish(true)")

    def test_21_stop_between_current_check_and_prepare_is_stale_not_protocol_failure(self):
        mark = block(self.feed, "fun prepareIfCurrent(")
        self.order(mark, "mark.generation != generation", "return null", "return prepare(summary, now)")
        self.assertIn("@Synchronized fun prepareIfCurrent", self.feed)
        poll = block(self.stream, "private fun pollSnapshot(")
        self.order(poll, "changeFeed.readMark()", "api.readCaptionEvents(", "snapshotReadCurrent(read)",
                   "changeFeed.prepareIfCurrent(", "if (proposal == null) { completeSnapshot(read); return@post }")
        # Finite interleaving: the check passed, Stop resets generation before serial preparation.
        flow = MobileEventFlow(); flow.start(); old = flow.begin()
        checked_current = flow.current(old)
        self.assertTrue(checked_current); flow.stop()
        self.assertIsNone(flow.event_page(old, initial(), 1)); self.assertEqual(flow.detector.cursor, "0")
        self.assertIsNone(flow.request_final()); final = flow.settle(old)
        self.assertEqual(final.kind, "final"); self.assertTrue(flow.publish(final, now=2))
        self.assertEqual(flow.final_gets, 1)


if __name__ == "__main__":
    unittest.main()
