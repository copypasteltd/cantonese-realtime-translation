"""Android source assertions and Python reference cases ONLY.

No Kotlin compiler/parser, Gradle, Android SDK/device/app, socket, browser, audio,
model or container is invoked. The Python oracle/vectors do not execute Android.
"""
import copy
import json
from pathlib import Path
import re
import unittest

from caption_reference import ProjectionRejected, ScopedProjection, project

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"


def masked(text):
    # Bounded brace inspection, NOT a Kotlin parser or a compiler substitute.
    pattern = r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    return re.sub(pattern, lambda match: re.sub(r"[^\n]", " ", match.group()), text, flags=re.S)


def block(text, marker):
    code = masked(text)
    opening = code.index("{", text.index(marker))
    depth = 1
    for end in range(opening + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            return text[opening + 1:end]
    raise AssertionError("Unbalanced source block")


class AndroidCaptionSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.projection = (ANDROID / "CaptionProjection.kt").read_text(encoding="utf-8")
        cls.api = (ANDROID / "NativeApi.kt").read_text(encoding="utf-8")
        cls.stream = (ANDROID / "NativeStream.kt").read_text(encoding="utf-8")
        cls.activity = (ANDROID / "MainActivity.kt").read_text(encoding="utf-8")
        cls.service = (ANDROID / "MicrophoneService.kt").read_text(encoding="utf-8")

    def assert_order(self, text, *parts):
        position = 0
        for part in parts:
            found = text.find(part, position)
            self.assertNotEqual(found, -1, "Missing/out-of-order source guard: " + part)
            position = found + len(part)

    def test_projection_requires_expected_sid_and_separate_bounded_arrays(self):
        body = block(self.projection, "fun parse(")
        self.assertIn('id(snapshot.opt("id")) == id(expectedSid)', body)
        for text in ('array(snapshot.opt("tracks"), 100)', 'array(snapshot.opt("segments"), 10000)',
                     'array(snapshot.opt("partial_segments"), 64) else JSONArray()',
                     'val durable = ArrayList<DurableCaption>()', 'val partials = ArrayList<PartialCaption>()'):
            self.assertIn(text, body)
        self.assertIn('value is JSONArray && value.length() <= maximum', self.projection)

    def test_integer_is_actual_integral_number_not_coercion(self):
        body = block(self.projection, 'private fun integer(')
        self.assert_order(body, 'value is Number', 'value is Byte || value is Short || value is Int || value is Long',
                          'val number = value.toLong()', 'number in minimum..maximum')
        self.assertIn('9007199254740991L', self.projection)
        self.assertNotRegex(self.projection, r'\.(?:getInt|getLong|optInt|optLong|toDouble)\(')
        self.assertNotIn('.toInt(', body)
        self.assertIn('integer(value.opt("revision"), 1)', self.projection)
        self.assertIn('integer(value.opt("source_revision"), 1)', self.projection)

    def test_safe_ids_known_tracks_unique_keys_and_one_partial_per_track(self):
        self.assertIn('Regex("[A-Za-z0-9_-]{1,128}")', self.projection)
        self.assertIn('value is String && SAFE_ID.matches(value)', self.projection)
        self.assertIn('knownTracks.add(id(track.opt("id")))', self.projection)
        self.assertIn('trackId in knownTracks && durableKeys.add(trackId + ":" + key)', self.projection)
        self.assertIn('trackId in knownTracks && partialTracks.add(trackId)', self.projection)
        self.assertIn('id(value.opt("id")) == key', self.projection)

    def test_unicode_code_points_text_limits_and_unsafe_categories(self):
        body = block(self.projection, 'private fun text(')
        self.assertIn('value is String && value.codePointCount(0, value.length) <= maximum', body)
        for text in ('value.codePointAt(offset)', 'Character.charCount(point)',
                     'Character.CONTROL', 'Character.FORMAT', 'Character.SURROGATE'):
            self.assertIn(text, body)
        self.assertIn('text(value, 2000).also { require(it.isNotBlank())', self.projection)
        self.assertIn('text(value.opt("translated_text"), 4000)', self.projection)
        self.assertNotIn('optString(', self.projection)

    def test_literal_final_flags_and_partial_metadata_cannot_be_durable(self):
        self.assertIn('flag is Boolean && flag == expected', self.projection)
        self.assertIn('finalFlag(value, true)', self.projection)
        self.assertIn('finalFlag(value, false)', self.projection)
        self.assertIn('session(value, expectedSid, true)', self.projection)
        for text in ('!value.has("cursor")', '!value.has("event_id")',
                     '!value.has("translated_text") || value.isNull("translated_text")',
                     'value.opt("type") == "asr.partial"', 'require(revision == sourceRevision)', 'require(end >= start)'):
            self.assertIn(text, self.projection)

    def test_whole_validation_precedes_suppression_and_any_state_application(self):
        body = block(self.projection, 'fun parse(')
        self.assert_order(body, 'for (i in 0 until segments.length())', 'for (i in 0 until live.length())',
                          'partials.add(PartialCaption', 'return CaptionProjection', '!in durableKeys')
        self.assertNotIn('NativeState', self.projection)
        self.assertNotIn('NativeAccount', self.projection)

    def test_render_is_last_200_durable_plus_labeled_live_not_union_history(self):
        body = block(self.projection, 'fun render(')
        self.assertIn('durable.takeLast(200)', body)
        self.assertIn('val live = partials.map', body)
        self.assertIn('识别中 · 临时 · 未翻译', body)
        live_model = self.projection.split('data class PartialCaption', 1)[1].split('class CaptionProjection', 1)[0]
        self.assertNotIn('translatedText', live_model)
        self.assertIn('CaptionProjection(sessionId, durable, emptyList())', self.projection)

    def test_api_snapshot_captures_requests_validates_and_postguards_before_return(self):
        body = block(self.api, 'fun snapshot(')
        self.assert_order(body, 'captureIdentity()', 'val sid = validId(requireNotNull(identity.session))',
                          'performRequest(', 'CaptionProjection.parse(value, sid)',
                          'requireCurrent(identity); check(sessionId == sid)', 'return value')
        self.assertIn('class HTTPRejected(val status: Int) : IllegalStateException("API request rejected")', self.api)
        self.assertIn('if (bearer == token) logout()', self.api)

    def test_account_epoch_serial_api_session_and_run_owner_guard_application(self):
        body = block(self.api, 'object NativeAccount')
        for text in ('api === scope.api', 'epoch == scope.epoch', 'runOwner === scope.owner',
                     'scope.serial == requestSerial', 'scope.api.current(scope.apiGeneration, scope.sessionId)'):
            self.assertIn(text, body)
        apply = block(body, 'fun applySnapshot(')
        self.assert_order(apply, '!current(scope) || projection.sessionId != scope.sessionId', 'return false',
                          'NativeState.applyCaptions(')
        self.assertIn('@Synchronized fun applySnapshot', body)
        self.assertNotRegex(body, r'\.execute\(|execute\(\)\.use|\.snapshot\(\)|\.login\(|\.createSession\(')

    def test_login_create_logout_clear_before_async_request_and_old_activity_is_scoped(self):
        begin = block(self.activity, 'private fun request(')
        self.assert_order(begin, 'val scope = try { begin() }', 'network.execute', 'work(scope)')
        self.assertIn('NativeAccount.beginLogin(NativeApi(base))', self.activity)
        self.assertIn('NativeAccount.beginCreate()', self.activity)
        replace = block(self.api, 'fun replace(')
        self.assert_order(replace, 'epoch += 1', 'resetCaptions()', 'api?.logout()', 'api = value')
        self.assertIn('resetCaptions()', block(self.api, 'fun beginCreate('))
        self.assertIn('activityScope?.let { NativeAccount.logoutIfIdle(it) }', self.activity)
        self.assertIn('accountMatches(scope) && scope.serial == requestSerial', block(self.api, 'fun logoutIfIdle('))
        self.assertNotIn('NativeState.captions =', self.activity)

    def test_sensitive_failures_clear_both_domains_but_403_preserves_credentials(self):
        body = block(self.api, 'fun snapshotFailure(')
        self.assert_order(body, 'if (!accountMatches(scope)) return false', 'NativeApi.HTTPRejected',
                          'scope.api.current(scope.apiGeneration + 1, null)', 'NativeState.clearCaptions()')
        self.assertIn('status == 401 || status == 403 || status == 404 || status == 410', body)
        self.assertIn('if (status == 401) api = null', body)
        self.assertIn('scope.api.invalidateSession(scope.apiGeneration, scope.sessionId)', body)
        reset = block(self.api, 'fun invalidateSession(')
        self.assertIn('sessionId = null; pendingSession = null; pendingTrack = null', reset)
        self.assertNotIn('bearer =', reset)
        self.assertIn('Caption refresh failed; live cleared; confirmed captions may be stale', body)
        self.assertNotRegex(body, r'failure\.(?:message|toString)|printStackTrace|Log\.')

    def test_stream_poll_and_final_refresh_are_run_scoped_and_terminal_guarded(self):
        poll = block(self.stream, 'private fun pollSnapshot(')
        self.assert_order(poll, 'terminal', 'NativeAccount.snapshotScope(runScope)', 'changeFeed.readMark()',
                          'api.readCaptionEvents(after, lease.sessionId)', 'changeFeed.prepareIfCurrent',
                          'if (!proposal.needsSnapshot)', 'enqueueActualSnapshot(read)')
        self.assertIn('NativeAccount.snapshotFailure(scope, failure)', poll)
        actual = block(self.stream, 'private fun enqueueActualSnapshot(')
        self.assert_order(actual, 'snapshotReadCurrent(read)', 'CaptionProjection.parse(api.snapshot(), lease.sessionId)',
                          'NativeAccount.applySnapshot(scope, projection', 'if (applied)', 'NativeAccount.commitCaptionEvents')
        self.assertIn('NativeAccount.snapshotFailure(scope, failure)', actual)
        final_read = block(self.stream, 'private fun refreshFinalSnapshot(')
        self.assert_order(final_read, 'terminal', 'NativeAccount.snapshotScope(runScope)',
                          'CaptionProjection.parse(api.snapshot(), lease.sessionId)', 'NativeAccount.applySnapshot(scope, projection',
                          'if (!applied)', 'finish(true)')
        self.assertIn('NativeAccount.snapshotFailure(scope, failure)', final_read)
        final = block(self.stream, 'private fun refreshFinalSnapshot(')
        self.assertIn('.withoutPartials()', final)
        self.assertIn('applySnapshot(scope, projection, false)', final)
        self.assertNotIn('NativeState.captions =', self.stream)

    def test_stop_and_release_invalidate_old_live_without_clearing_new_owner(self):
        stop = block(self.stream, 'fun stopCaptions(')
        self.assertIn('captionLive.getAndSet(false)', stop)
        self.assertIn('NativeAccount.dropPartials(runScope)', stop)
        drop = block(self.api, 'fun dropPartials(')
        self.assert_order(drop, 'if (!owns(run)) return', 'requestSerial += 1', 'NativeState.dropPartials(notice)')
        release = block(self.api, 'fun release(')
        self.assertIn('runOwner === scope.owner && scope.owner != null', release)
        self.assertIn('NativeAccount.ownsRun(run)', self.service)
        self.assertIn('runScope?.let { NativeAccount.release(it) }', self.service)
        self.assertIn('stream?.stopCaptions()', block(self.service, 'private fun stopSource('))

    def test_source_files_do_not_add_events_clients_endpoints_or_native_verification(self):
        self.assertIn('val path = "/v1/sessions/" + context.sid + "/events"', self.api)
        self.assertIn('addQueryParameter("after", cursor).addQueryParameter("limit", "100")', self.api)
        self.assertNotIn('/events', self.projection)
        self.assertIn('!forceSnapshot && !captionLive.get()', self.stream)
        self.assertIn('not compiled/device tested', self.activity)
        state = block(self.service, 'object NativeState')
        self.assertIn('captionProjection: CaptionProjection? = null; private set', state)
        self.assertIn('captionProjection?.withoutPartials()', state)
        self.assertIn('if (notice != null) warning = notice', state)


class AndroidProjectionReferenceTests(unittest.TestCase):
    def test_shared_synthetic_vectors_reference_only(self):
        fixtures = json.loads((Path(__file__).with_name('caption-vectors.json')).read_text(encoding='utf-8'))
        for case in fixtures['vectors']:
            with self.subTest(case=case['name']):
                expected = case['expected']
                if expected['accept']:
                    value = project(case['snapshot'], fixtures['expected_session_id'])
                    self.assertEqual(len(value['segments']), expected['durable_count'])
                    self.assertEqual(len(value['partial_segments']), expected['partial_count'])
                else:
                    with self.assertRaises(ProjectionRejected):
                        project(case['snapshot'], fixtures['expected_session_id'])

    def test_finite_request_order_and_atomic_failure_reference_only(self):
        fixtures = json.loads((Path(__file__).with_name('caption-vectors.json')).read_text(encoding='utf-8'))
        live = next(case['snapshot'] for case in fixtures['vectors'] if case['name'] == 'live_only')
        state = ScopedProjection()
        state.reset('old-account', 's1')
        old_poll = state.begin()
        newer_poll = state.begin()
        self.assertTrue(state.accept(newer_poll, live))
        self.assertFalse(state.accept(old_poll, live))
        before = copy.deepcopy(state.value)
        invalid = copy.deepcopy(live)
        invalid['partial_segments'][0]['translated_text'] = 'not a partial translation'
        with self.assertRaises(ProjectionRejected):
            state.accept(newer_poll, invalid)
        self.assertEqual(state.value, before)
        state.reset('new-account', 's1')
        self.assertFalse(state.failed(newer_poll, 401))
        self.assertEqual(state.owner, 'new-account')
        current = state.begin()
        self.assertTrue(state.accept(current, live))
        self.assertTrue(state.failed(current, 403))
        self.assertEqual(state.owner, 'new-account')
        self.assertEqual(state.value['partial_segments'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
