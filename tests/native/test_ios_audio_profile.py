"""iOS output-profile SOURCE assertions + the parent's independent Python oracle.

No Foundation/Swift parser execution, compiler, SDK, Xcode, app, audio, browser,
service, provider, model, container or real network. These 20 tests do not prove
native JSON numeric spelling/duplicate-key behavior, capture or acoustic quality.
"""
import json
from pathlib import Path
import re
import unittest

from audio_profile_reference import (
    AudioProfileReference, PROFILE, PROFILE_ID, descriptor, ready_profile,
)

ROOT = Path(__file__).resolve().parents[2]
IOS = ROOT / "apps/ios"
NUMBERS = ("schema_version", "sample_rate", "channels", "max_frame_samples")


def source(name):
    return (IOS / "Sources" / (name + ".swift")).read_text(encoding="utf-8")


def block(text, marker):
    # Bounded source delimiter inspection, NOT a Swift parser.
    masked = re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"',
                    lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)
    opening = masked.index("{", text.index(marker))
    depth = 1
    for end in range(opening + 1, len(masked)):
        depth += (masked[end] == "{") - (masked[end] == "}")
        if not depth:
            return text[opening + 1:end]
    raise AssertionError("Unbalanced source block: " + marker)


def ready(value=None):
    return {"type": "stream.ready", "epoch": 7,
            "audio_profile": descriptor() if value is None else value}


class IOSAudioProfileSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = source("AudioOutputProfile")
        cls.track = source("NativeTrack")
        cls.app = source("App")
        cls.capture = source("NativeCapture")

    def ordered(self, text, *values):
        position = 0
        for value in values:
            found = text.find(value, position)
            self.assertGreaterEqual(found, 0, value)
            position = found + len(value)

    def test_01_frozen_descriptor_exact_seven_fields(self):
        self.assertIn('static let id = "' + PROFILE_ID + '"', self.profile)
        self.assertIn('static let scope = "' + PROFILE["scope"] + '"', self.profile)
        body = block(self.profile, "static func descriptor()")
        pairs = re.findall(r'"([a-z_]+)":\s*("[^"\n]*"|[0-9]+|id|scope)', body)
        values = {key: PROFILE_ID if value == "id" else PROFILE["scope"] if value == "scope"
                  else json.loads(value) for key, value in pairs}
        self.assertEqual(len(pairs), 7)
        self.assertEqual(values, PROFILE)
        self.assertTrue(all(type(values[key]) is int for key in NUMBERS))
        self.assertNotIn("static var", self.profile)

    def test_02_validator_requires_dictionary_closed_keys_and_exact_strings(self):
        body = block(self.profile, "static func validateReady(")
        self.assertIn('ready["audio_profile"] as? [String: Any]', body)
        keys = re.search(r'Set\(profile.keys\) == Set\(\[([^]]+)\]\)', body, re.S)
        self.assertIsNotNone(keys)
        self.assertEqual(set(re.findall(r'"([a-z_]+)"', keys[1])), set(PROFILE))
        for text in ('receivedID == id', 'format == "s16le"', 'receivedScope == scope',
                     'throw ValidationFailure.audioProfileMismatch'):
            self.assertIn(text, body)
        for key in NUMBERS:
            self.assertIn('exactInteger(profile["' + key + '"], equals: ' + str(PROFILE[key]) + ')', body)

    def test_03_boolean_exclusion_and_finite_exact_integer_storage(self):
        body = block(self.profile, "private static func exactInteger(")
        for text in ('value as? NSNumber', 'CFGetTypeID(number) != CFBooleanGetTypeID()',
                     'String(cString: number.objCType)', 'numeric.isFinite',
                     'numeric.rounded(.towardZero) == numeric', 'numeric == Double(expected)'):
            self.assertIn(text, body)
        self.assertNotRegex(body, r'"(?:f|d|B)"')
        self.assertNotIn("intValue", body)
        self.assertIn("numeric spellings (1.0/1e0)", self.profile)
        self.assertIn("does not claim raw lexical JSON enforcement", self.profile)
        self.assertIn("NOT compiled/verified here", self.profile)

    def test_04_profile_helpers_are_pure_source_and_auto_included(self):
        self.assertIn("sources: [Sources]", (IOS / "project.yml").read_text(encoding="utf-8"))
        code = self.profile.split('static let processingSummary', 1)[0]
        code = re.sub(r'//[^\n]*', "", code)
        self.assertNotRegex(code, r'\b(?:URLSession|Task|Timer|AVAudioSession|AVAudioConverter|FileManager|UserDefaults|NotificationCenter|Date|print|NSLog)\b')
        self.assertIn("import CoreFoundation", self.profile)
        self.assertNotIn("JSONSerialization.jsonObject", self.profile)
        self.assertNotIn("JSONDecoder()", self.profile)

    def test_05_first_authenticate_opts_in_without_renewal_negotiation(self):
        auth = block(self.track, "private func authenticateAndReceive()")
        self.ordered(auth, 'authToken = nil', '"type": "authenticate"',
                     '"audio_profile": AudioOutputProfile.id', 'socket.receive()')
        renew = block(self.track, "private func renew()")
        self.assertIn('sendJSON(["type": "reauthenticate", "token": token])', renew)
        self.assertNotIn("audio_profile", renew)
        self.assertEqual(self.track.count('"audio_profile": AudioOutputProfile.id'), 1)

    def test_06_profile_gate_precedes_event_ready_continuation_tasks_and_pump(self):
        auth = block(self.track, "private func authenticateAndReceive()")
        self.ordered(auth, 'JSONSerialization.jsonObject(with: data)',
                     'if object["type"] as? String == "stream.ready"',
                     'try AudioOutputProfile.validateReady(object)',
                     'JSONDecoder().decode(StreamEvent.self, from: data)', 'try await event(value)')
        event = block(self.track, "private func event(")
        self.ordered(event, 'case "stream.ready":', 'guard !ready', 'creditSamples = try credit(value)',
                     'ready = true', 'waiter?.resume()', 'heartbeat = Task', 'renewal = Task', 'try await pump()')
        self.assertEqual(self.track.count("ready = true"), 1)
        self.assertEqual(self.track.count("try await event(value)"), 1)
        self.assertIn("guard ready, !terminal, !pumping", block(self.track, "private func pump()"))

    def test_07_mismatch_fixed_failure_uses_existing_terminal_cleanup(self):
        auth = block(self.track, "private func authenticateAndReceive()")
        self.ordered(auth, 'catch AudioOutputProfile.ValidationFailure.audioProfileMismatch',
                     'await fail("audio_profile_mismatch")')
        fail = block(self.track, "private func fail(")
        self.ordered(fail, 'terminal = true', 'ingress.abort()', 'waiter?.resume(throwing:',
                     'cleanup(success: false)', 'await onFailure()', 'await onStatus(')
        cleanup = block(self.track, "private func cleanup(")
        for text in ('readyDeadline?.cancel()', 'heartbeat?.cancel()', 'renewal?.cancel()',
                     'pending.removeAll()', 'flight.removeAll()', 'ingress.abort()',
                     'socket?.cancel(', 'session?.invalidateAndCancel()'):
            self.assertIn(text, cleanup)
        self.assertNotIn("connect()", fail)
        self.assertNotIn("descriptor()", auth)

    def test_08_capture_start_and_release_barrier_keep_existing_order(self):
        start = block(self.app, "func start(diagnostic:")
        self.ordered(start, 'owner.freshSelectedSnapshot()', 'snapshot.access.captureAllowed',
                     'capture.permission()', 'owner.createTrack()', 'connection.connect()',
                     'currentRun(ticket, identity: identity)', 'capture.start(ingress: mailbox)')
        self.assertIn("capture.start(ingress: nil)", start)
        self.ordered(block(self.app, "private func drain("), 'await buffer.finish()', 'await track.endAfterSourceReleased()')
        self.ordered(block(self.capture, "@discardableResult func stop("),
                     'engine.stop()', 'removeTap', 'setActive(false', 'old?.finish(flush: flush)')
        self.assertIn("nil ingress is deliberately local-only diagnostic", self.capture)

    def test_09_readonly_processing_label_precedes_start_and_matches_source(self):
        self.ordered(self.app, 'Section("Microphone track")', 'Text(AudioOutputProfile.processingSummary)',
                     '.accessibilityLabel("Output format and local processing chain, source only:',
                     'Button("Start microphone → captions")')
        self.assertEqual(self.app.count("Text(AudioOutputProfile.processingSummary)"), 1)
        for text in ('AVAudioSession .record / .measurement', 'preferred 16000 Hz',
                     'not proof of the hardware rate', 'AVAudioConverter downmix=true',
                     'primeMethod=.none', 'explicit little-endian PCM',
                     'Platform enhancement is unknown', 'no app neural VAD or denoise',
                     'not capture attestation', 'not runtime verified', 'not compiled or device tested'):
            self.assertIn(text, self.profile)
        for text in ('setCategory(.record, mode: .measurement', 'setPreferredSampleRate(16000)',
                     'converter.primeMethod = .none; converter.downmix = true', 'value >> 8'):
            self.assertIn(text, self.capture)
        self.assertNotIn("@Published", self.profile)
        self.assertNotIn("@State", self.profile)

    def test_10_format_ceiling_is_not_batch_or_native_verification_upgrade(self):
        self.assertIn('"max_frame_samples": 3200', self.profile)
        self.assertIn('private var maxBatchSamples = 1600', self.track)
        self.assertIn('maxBatchSamples = min(1600, batch * 16)', self.track)
        self.assertIn('carry.count == 3200', self.capture)  # bytes = 1600 samples, not 3200.
        self.assertIn('retainedSamples + pcm.count / 2 <= 16000 * 12', source("PCMIngress"))
        self.assertIn('x.bigEndian', source("Cav1"))
        caps = json.loads((IOS / "capabilities.json").read_text(encoding="utf-8"))
        for key in ("compiled", "tested", "device_tested"):
            self.assertIs(caps["verification"][key], False)
        self.assertEqual(caps["build"]["status"], "not_built")


class IOSAudioProfileReferenceTests(unittest.TestCase):
    """Parent-owned independent Python model only; no native decoder is executed."""
    def test_11_canonical_descriptor_accepted_and_return_is_detached(self):
        value = ready()
        result = ready_profile(value, PROFILE_ID)
        self.assertEqual(result, PROFILE)
        self.assertIsNot(result, value["audio_profile"])
        result["sample_rate"] = 48000
        self.assertEqual(value["audio_profile"]["sample_rate"], 16000)
        self.assertEqual(descriptor(), PROFILE)

    def test_12_requested_missing_and_nonobject_descriptors_reject(self):
        candidates = [{"type": "stream.ready"}, None, False, [], "stream.ready"]
        candidates += [{"audio_profile": value} for value in (None, True, 1, "profile", [], [descriptor()])]
        for value in candidates:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                ready_profile(value, PROFILE_ID)

    def test_13_every_missing_field_rejects(self):
        for key in PROFILE:
            value = descriptor()
            value.pop(key)
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                ready_profile(ready(value), PROFILE_ID)

    def test_14_extra_and_alias_fields_reject(self):
        for key in ("notes", "sampleRate", "schemaVersion", "device_id", "capture_attested", "quality", "vad"):
            value = descriptor()
            value[key] = "must not be accepted"
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                ready_profile(ready(value), PROFILE_ID)

    def test_15_unsupported_id_spelling_has_no_alias_or_fallback(self):
        for wrong in ("unknown", PROFILE_ID.upper(), " " + PROFILE_ID, PROFILE_ID + "\n",
                      PROFILE_ID + "\x00", PROFILE_ID.replace("-", "－"), PROFILE_ID + "-v2"):
            value = descriptor()
            value["id"] = wrong
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                ready_profile(ready(value), PROFILE_ID)

    def test_16_numeric_coercions_bool_float_string_null_nonfinite_reject(self):
        for key in NUMBERS:
            expected = PROFILE[key]
            for wrong in (True, False, str(expected), float(expected), expected + 0.5,
                          float("nan"), float("inf"), None, [], {"value": expected}):
                value = descriptor()
                value[key] = wrong
                with self.subTest(key=key, wrong=wrong), self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                    ready_profile(ready(value), PROFILE_ID)

    def test_17_actual_integers_must_have_exact_values(self):
        for key in NUMBERS:
            for wrong in (-1, 0, PROFILE[key] + 1, PROFILE[key] * 2, 2 ** 64):
                value = descriptor()
                value[key] = wrong
                with self.subTest(key=key, wrong=wrong), self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                    ready_profile(ready(value), PROFILE_ID)

    def test_18_text_fields_must_be_actual_exact_strings(self):
        for key in ("id", "sample_format", "scope"):
            for wrong in (None, True, 1, [], {"value": PROFILE[key]}, PROFILE[key] + " "):
                value = descriptor()
                value[key] = wrong
                with self.subTest(key=key, wrong=wrong), self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                    ready_profile(ready(value), PROFILE_ID)

    def test_19_mismatch_clears_queued_markers_before_ready_pump_and_epoch(self):
        for wrong in ({"type": "stream.ready"}, ready({"id": PROFILE_ID})):
            model = AudioProfileReference()
            self.assertEqual(model.authenticate()["audio_profile"], PROFILE_ID)
            self.assertTrue(model.enqueue("non-audio-fixture-marker"))
            with self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                model.accept(wrong)
            self.assertTrue(model.failed)
            self.assertFalse(model.ready)
            self.assertEqual(model.sent, [])
            self.assertEqual(model.queue, [])
            self.assertIsNone(model.epoch)
            self.assertIsNone(model.profile)
            self.assertFalse(model.enqueue("no-retry"))
            with self.assertRaisesRegex(ValueError, "terminal"):
                model.accept(ready())

    def test_20_legacy_is_oracle_only_new_client_requires_profile_then_pumps(self):
        legacy = AudioProfileReference(requested=None)
        self.assertNotIn("audio_profile", legacy.authenticate())
        legacy.accept({"type": "stream.ready", "epoch": 9})
        self.assertTrue(legacy.ready)
        self.assertIsNone(legacy.profile)
        with self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
            ready_profile(ready(), None)
        current = AudioProfileReference()
        current.enqueue("non-audio-fixture-marker")
        current.accept(ready())
        self.assertEqual(current.profile, PROFILE)
        self.assertEqual(current.sent, ["non-audio-fixture-marker"])
        current.close()
        self.assertFalse(current.ready)
        self.assertIsNone(current.profile)


if __name__ == "__main__":
    unittest.main()
