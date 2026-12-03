"""Twenty Android source/Python-reference checks for output-format negotiation only.

Does NOT execute a Kotlin parser/compiler, Android SDK/Gradle/app/device, socket,
audio, provider, model, browser or container. The independently owned Python oracle
is not Android runtime evidence. JSONObject duplicate-key lexical behavior remains
unverified; source checks do not assert parser or physical hardware behavior.
"""
import copy
import json
from pathlib import Path
import re
import unittest

from audio_profile_reference import AudioProfileReference, PROFILE, PROFILE_ID, descriptor, ready_profile

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "apps/android/app/src/main/java/local/cantonese/caption"
INTEGER_KEYS = ("schema_version", "sample_rate", "channels", "max_frame_samples")
STRING_KEYS = ("id", "sample_format", "scope")


def masked(text):
    # Offset-preserving bounded brace inspection, NOT a Kotlin parser.
    pattern = r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"'
    return re.sub(pattern, lambda match: re.sub(r"[^\n]", " ", match.group()), text, flags=re.S)


def block(text, marker):
    code = masked(text)
    opening = code.index("{", text.index(marker))
    depth = 1
    for end in range(opening + 1, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            return text[opening + 1:end]
    raise AssertionError("Unbalanced source block: " + marker)


def wire(profile):
    return {"type": "stream.ready", "epoch": 7, "audio_profile": profile}


class AndroidAudioProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = (ANDROID / "AudioOutputProfile.kt").read_text(encoding="utf-8")
        cls.stream = (ANDROID / "NativeStream.kt").read_text(encoding="utf-8")
        cls.activity = (ANDROID / "MainActivity.kt").read_text(encoding="utf-8")
        cls.worker = (ANDROID / "AudioRecordWorker.kt").read_text(encoding="utf-8")
        cls.service = (ANDROID / "MicrophoneService.kt").read_text(encoding="utf-8")

    def ordered(self, text, *parts):
        position = 0
        for part in parts:
            found = text.find(part, position)
            self.assertGreaterEqual(found, 0, "Missing/out-of-order source guard: " + part)
            position = found + len(part)

    def rejects(self, ready):
        with self.assertRaisesRegex(ValueError, "^audio_profile_mismatch$"):
            ready_profile(ready, PROFILE_ID)

    def test_01_descriptor_has_exact_seven_frozen_primitive_fields(self):
        constants = dict(re.findall(r'const val (\w+) = "([^"\n]*)"', self.profile))
        self.assertEqual(constants["ID"], PROFILE_ID)
        body = self.profile.split("fun descriptor():", 1)[1].split("fun matchesReady", 1)[0]
        pairs = re.findall(r'\.put\("([^"\n]+)", ([^)]+)\)', body)
        self.assertEqual(len(pairs), 7)
        values = {key: constants[value] if value in constants else json.loads(value) for key, value in pairs}
        self.assertEqual(values, PROFILE)
        for key in INTEGER_KEYS:
            self.assertIs(type(values[key]), int)
        self.assertIn("JSONObject = JSONObject()", body)
        self.assertNotIn("ready", body)

    def test_02_validator_requires_object_and_closed_keys_without_mutation(self):
        body = block(self.profile, "fun matchesReady(")
        key_list = re.search(r'private val KEYS = setOf\(([^\n]+)\)', self.profile).group(1)
        self.assertEqual(set(re.findall(r'"([^"\n]+)"', key_list)), set(PROFILE))
        self.ordered(body, 'ready.opt("audio_profile")', "profile !is JSONObject",
                     "profile.length() != KEYS.size", "val keys = profile.keys()",
                     "while (keys.hasNext()) if (keys.next() !in KEYS) return false", "return exactString")
        self.assertNotRegex(body, r"\.(?:put|remove|getInt|getLong|getString|optInt|optLong|optString)\(")
        expected = dict(re.findall(r'exact(?:String|Integer)\(profile.opt\("([^"\n]+)"\), ([^)]+)\)', body))
        self.assertEqual(set(expected), set(PROFILE))
        constants = {"ID": PROFILE_ID, "SCOPE": PROFILE["scope"]}
        values = {key: constants[value] if value in constants else json.loads(value) for key, value in expected.items()}
        self.assertEqual(values, PROFILE)

    def test_03_actual_string_int_long_only_no_bool_double_or_coercion(self):
        string = self.profile.split("private fun exactString", 1)[1].split("// JSONObject", 1)[0]
        integer = self.profile.split("private fun exactInteger", 1)[1].split("const val processingSummary", 1)[0]
        self.assertIn("value is String && value == expected", string)
        self.assertIn("(value is Int || value is Long) && (value as Number).toLong() == expected", integer)
        self.assertNotRegex(self.profile, r"\.(?:getInt|getLong|getDouble|getString|optInt|optLong|optDouble|optString|toInt|toDouble)\(")
        self.assertNotRegex(integer, r"value is (?:Boolean|Double|Float|String|Byte|Short)")

    def test_04_first_auth_requests_id_and_renew_does_not_renegotiate(self):
        opening = block(self.stream, "override fun onOpen(")
        self.ordered(opening, "val token = requireNotNull(lease.token); lease.token = null",
                     '.put("type", "authenticate")', '.put("token", token)', '.put("protocol", 1)',
                     '.put("audio_profile", AudioOutputProfile.ID)')
        self.assertEqual(self.stream.count('.put("audio_profile",'), 1)
        renewal = block(self.stream, "private fun renew(")
        self.assertIn('.put("type", "reauthenticate").put("token", token)', renewal)
        self.assertNotIn("audio_profile", renewal)
        self.assertNotIn("AudioOutputProfile", renewal)
        self.assertEqual(AudioProfileReference().authenticate()["audio_profile"], PROFILE_ID)

    def test_05_exact_profile_validates_before_ready_acceptance_callbacks_and_periodic_work(self):
        ready = block(self.stream, '"stream.ready" ->')
        self.ordered(ready, "check(!ready)",
                     "if (!AudioOutputProfile.matchesReady(value)) { fail(AudioOutputProfile.MISMATCH); return }",
                     "checkEpoch(value)", "maxBatchSamples = minOf(1600, batch * 16)",
                     "ready = true", "if (!ending) accepting = true", "heartbeat =", "renewal =",
                     "snapshot =", 'NativeState.status = "Ready', "onReady(); pump()")
        self.assertEqual(ready.count("matchesReady("), 1)
        self.assertIn('const val MISMATCH = "audio_profile_mismatch"', self.profile)

    def test_06_no_pre_ready_acceptance_poll_or_capture_start(self):
        self.assertIn("private var accepting = false", self.stream)
        offer = block(self.stream, "fun offerPCM(")
        self.ordered(offer, "synchronized(gate)", "if (!accepting) return false", "inbox.offer(pcm)")
        event = block(self.stream, "private fun event(")
        self.ordered(event, 'if (!ready && value.opt("type") != "stream.ready")',
                     'fail("PROTOCOL_INVALID"); return', 'when (value.getString("type"))')
        self.assertIn("if (!ready || terminal) return", block(self.stream, "private fun pump("))
        self.assertIn("onReady =", self.service)
        self.assertIn("else startSource(stream)", self.service)
        self.assertNotIn("AudioRecordWorker(", self.stream)

    def test_07_mismatch_uses_existing_cleanup_without_retry_or_fallback(self):
        fail = block(self.stream, "private fun fail(")
        self.ordered(fail, "accepting = false", "stopCaptions()", "NativeAccount.dropPartials",
                     'NativeState.status = "Stopped: " + code', "onError(code)", "finish(false)")
        finish = block(self.stream, "private fun finish(")
        for guard in ("terminal = true; lease.token = null", "accepting = false; retainedSamples = 0; inbox.clear()",
                      "pending.clear(); flight.clear()", "authTimeout, endTimeout, renewTimeout, heartbeat, renewal, snapshot",
                      "it?.cancel(false)", "socket?.cancel()", "io.shutdownNow()", "serial.shutdown()"):
            self.assertIn(guard, finish)
        self.assertNotIn("connect()", fail + finish)
        self.assertNotIn("matchesReady", fail + finish)
        self.assertNotRegex(self.profile, r"fallback|retry|reauthenticate")

    def test_08_existing_frame_queue_credit_drain_and_renew_limits_stay_separate(self):
        for text in ("pcm.size <= 3200", "retainedSamples + count > 16000 * 12",
                     "maxBatchSamples = minOf(1600, batch * 16)", "credit(value) - flight.values.sumOf",
                     "flight.values.sumOf { it.samples } + frame.samples > 32000",
                     "ending && !endSent && flight.isEmpty() && inbox.isEmpty()",
                     "Cav1.encode(lease.epoch, frame.seq", "240, 240, TimeUnit.SECONDS"):
            self.assertIn(text, self.stream)
        for marker in ("private fun pump(", "private fun renew(", "private fun drainInbox("):
            self.assertNotIn("AudioOutputProfile", block(self.stream, marker))
        self.assertIn('AudioOutputProfile.MISMATCH', self.stream)
        self.assertNotIn("audio_replay", self.stream)

    def test_09_readonly_label_before_start_matches_requested_mic_chain_not_hardware_proof(self):
        self.ordered(self.activity, 'text("Audio / Capture', "text(AudioOutputProfile.processingSummary)",
                     'button("Start microphone')
        self.assertEqual(self.activity.count("AudioOutputProfile.processingSummary"), 1)
        summary = self.profile.split("const val processingSummary =", 1)[1]
        for phrase in ("AudioRecord MIC requests mono 16000 Hz PCM16", "direct little-endian serialization",
                       "Platform processing unknown", "no explicit app AEC/NS/AGC", "no app resampler/VAD/denoise",
                       "not physical hardware sample-rate proof or capture attestation", "no quality guarantee"):
            self.assertIn(phrase, summary)
        for fact in ("MediaRecorder.AudioSource.MIC", ".setSampleRate(16000)", "AudioFormat.CHANNEL_IN_MONO",
                     "AudioFormat.ENCODING_PCM_16BIT", "(sample and 255).toByte()", "((sample shr 8) and 255).toByte()"):
            self.assertIn(fact, self.worker)
        self.assertNotRegex(self.worker, r"AcousticEchoCanceler|NoiseSuppressor|AutomaticGainControl|resampl|VAD")

    def test_10_new_profile_is_pure_and_native_remains_not_built(self):
        imports = re.findall(r"^import (.+)$", self.profile, re.M)
        self.assertEqual(imports, ["org.json.JSONObject"])
        self.assertNotRegex(masked(self.profile), r"\b(?:AudioRecord|Timer|Handler|Thread|Executors|Log|SharedPreferences|File|URL|Socket)\b")
        self.assertNotRegex(self.profile, r"deviceId|deviceName|endpointId|bearer|password|https?://")
        self.assertIn("Android not built or device tested", self.profile)
        capabilities = json.loads((ROOT / "apps/android/capabilities.json").read_text(encoding="utf-8"))
        for key in ("compiled", "tested", "device_tested"):
            self.assertIs(capabilities["verification"][key], False)
        self.assertIs(capabilities["capture"]["local_diagnostic_uploads"], False)

    def test_11_reference_canonical_descriptor_is_exact_and_detached(self):
        first, second = descriptor(), descriptor()
        self.assertEqual(len(first), 7)
        self.assertEqual(first, PROFILE)
        self.assertIsNot(first, second)
        result = ready_profile(wire(first), PROFILE_ID)
        self.assertIsNot(result, first)
        first["id"] = "mutated"
        self.assertEqual(result, PROFILE)
        result["channels"] = 9
        self.assertEqual(second, PROFILE)

    def test_12_requested_missing_fails_but_legacy_is_only_explicit_optout(self):
        self.rejects({"type": "stream.ready", "sample_rate": 16000})
        self.assertIsNone(ready_profile({"type": "stream.ready"}, None))
        with self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
            ready_profile(wire(descriptor()), None)
        self.assertNotIn("audio_profile", AudioProfileReference(None).authenticate())
        legacy = AudioProfileReference(None)
        legacy.accept({"type": "stream.ready"})
        self.assertTrue(legacy.ready)
        self.assertNotIn("requestedId", self.stream)

    def test_13_reference_nonobject_descriptor_and_envelope_fail(self):
        for value in (None, True, False, 1, 1.0, PROFILE_ID, [], [descriptor()]):
            with self.subTest(value=value):
                self.rejects(wire(value))
                self.rejects(value)

    def test_14_reference_each_missing_key_fails(self):
        for key in PROFILE:
            with self.subTest(key=key):
                value = descriptor()
                del value[key]
                self.rejects(wire(value))

    def test_15_reference_extra_and_alias_keys_fail(self):
        for extra in ("note", "processing", "max_frame_ms", "schemaVersion", "capture_attested", ""):
            with self.subTest(extra=extra):
                value = descriptor()
                value[extra] = "untrusted"
                self.rejects(wire(value))
        value = descriptor()
        value["sampleRate"] = value.pop("sample_rate")
        self.rejects(wire(value))

    def test_16_reference_numeric_strings_bool_float_null_and_containers_fail(self):
        for key in INTEGER_KEYS:
            for invalid in (str(PROFILE[key]), True, False, float(PROFILE[key]), None, [], {}):
                with self.subTest(key=key, invalid=invalid):
                    value = descriptor()
                    value[key] = invalid
                    self.rejects(wire(value))

    def test_17_reference_wrong_actual_integer_values_fail_without_bounds_coercion(self):
        for key in INTEGER_KEYS:
            for invalid in (-1, 0, PROFILE[key] + 1, 2 ** 63, 2 ** 128):
                with self.subTest(key=key, invalid=invalid):
                    value = descriptor()
                    value[key] = invalid
                    self.rejects(wire(value))
        value = descriptor()
        value["max_frame_samples"] = 1600  # existing local 100 ms batches are not the profile ceiling.
        self.rejects(wire(value))

    def test_18_reference_exact_string_values_types_and_bounded_id_no_aliases(self):
        for key in STRING_KEYS:
            for invalid in (None, True, 1, [], {}, PROFILE[key] + "\n", PROFILE[key].upper(), "x" * 10000):
                with self.subTest(key=key, invalid=repr(invalid)[:40]):
                    value = descriptor()
                    value[key] = invalid
                    self.rejects(wire(value))
        for invalid in ("", PROFILE_ID + "\n", " " + PROFILE_ID, PROFILE_ID.replace("mono", "stereo"), {"id": PROFILE_ID}):
            with self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                ready_profile(wire(descriptor()), invalid)

    def test_19_reference_no_pcm_pump_until_valid_descriptor_and_no_second_ready(self):
        client = AudioProfileReference()
        client.enqueue("synthetic-pcm-marker-not-audio")
        self.assertFalse(client.ready)
        self.assertEqual(client.sent, [])
        client.accept(wire(descriptor()))
        self.assertTrue(client.ready)
        self.assertEqual(client.sent, ["synthetic-pcm-marker-not-audio"])
        self.assertEqual(client.epoch, 7)
        self.assertEqual(client.profile, PROFILE)
        with self.assertRaisesRegex(ValueError, "terminal"):
            client.accept(wire(descriptor()))

    def test_20_reference_mismatch_is_terminal_clears_queue_and_never_falls_back(self):
        invalids = [{}, wire(None), wire(dict(descriptor(), schema_version=True)),
                    wire(dict(descriptor(), sample_rate=16000.0)), wire(dict(descriptor(), note="untrusted"))]
        for invalid in invalids:
            with self.subTest(invalid=invalid):
                client = AudioProfileReference()
                client.enqueue("synthetic-pcm-marker-not-audio")
                with self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                    client.accept(copy.deepcopy(invalid))
                self.assertTrue(client.failed)
                self.assertFalse(client.ready)
                self.assertEqual(client.queue, [])
                self.assertEqual(client.sent, [])
                self.assertIsNone(client.profile)
                self.assertFalse(client.enqueue("later-marker"))
                with self.assertRaisesRegex(ValueError, "terminal"):
                    client.accept(wire(descriptor()))
                client.pump()
                self.assertEqual(client.sent, [])


if __name__ == "__main__":
    unittest.main()
