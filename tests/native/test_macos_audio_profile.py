"""macOS profile SOURCE assertions + independent Python reference tests only.

Never imports/executes Swift or Foundation, runs a compiler/SDK/app, opens a socket,
audio device, browser, model/provider or container. These are not native parser or
capture evidence; JSONSerialization lexical/duplicate-key behavior is unverified.
"""
import json
from pathlib import Path
import re
import unittest

from audio_profile_reference import (
    AudioProfileReference, PROFILE, PROFILE_ID, descriptor, ready_profile,
)

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "apps" / "macos"


def source(name):
    return (MAC / "Sources" / name).read_text(encoding="utf-8")


PROFILE_SOURCE = source("AudioOutputProfile.swift")
STREAM = source("NativeStream.swift")
APP = source("App.swift")
MODEL = source("WorkspaceModel.swift")
CONVERTER = source("PCMConverter.swift")
CAPTURE = source("NativeCapture.swift")


def section(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start))]


def ready(**fields):
    return {"type": "stream.ready", "epoch": 7, "audio_profile": descriptor(), **fields}


class MacOSAudioProfileSourceTests(unittest.TestCase):
    def ordered(self, text, *parts):
        position = 0
        for part in parts:
            found = text.find(part, position)
            self.assertNotEqual(found, -1, f"Missing/out-of-order source: {part}")
            position = found + len(part)

    def test_01_frozen_id_and_seven_typed_descriptor_fields(self):
        self.assertIn('static let requestedID = "' + PROFILE_ID + '"', PROFILE_SOURCE)
        stored = section(PROFILE_SOURCE, "    let id:", "    private static let expected")
        self.assertEqual(re.findall(r"let ([a-zA-Z]+): (String|Int)", stored), [
            ("id", "String"), ("schemaVersion", "Int"), ("sampleRate", "Int"),
            ("channels", "Int"), ("sampleFormat", "String"),
            ("maxFrameSamples", "Int"), ("scope", "String"),
        ])
        for value in ('schemaVersion: 1, sampleRate: 16000, channels: 1',
                      'sampleFormat: "s16le", maxFrameSamples: 3200',
                      'scope: "output_format_only_not_capture_attestation"'):
            self.assertIn(value, PROFILE_SOURCE)
        body = section(PROFILE_SOURCE, "static func descriptor()", "static func validateReady")
        self.assertEqual(set(re.findall(r'"([a-z_]+)": expected[.]', body)), set(PROFILE))
        self.assertNotIn("1600", body)

    def test_02_exact_closed_keys_strings_and_detached_return(self):
        validate = section(PROFILE_SOURCE, "static func validateReady", "// Profile-local reader")
        for token in ('ready["audio_profile"] as? [String: Any]',
                      'Set(profile.keys) == Set(descriptor().keys)',
                      'profile["id"] as? String == expected.id',
                      'profile["sample_format"] as? String == expected.sampleFormat',
                      'profile["scope"] as? String == expected.scope',
                      'NativeFailure.protocolViolation("audio_profile_mismatch")', 'return expected'):
            self.assertIn(token, validate)
        self.assertNotIn("return profile", validate)
        self.assertNotIn("??", validate)
        self.assertNotIn("decodeIfPresent", validate)

    def test_03_profile_local_actual_integer_and_cfboolean_rejection(self):
        reader = PROFILE_SOURCE[PROFILE_SOURCE.index("private static func exactInteger"):]
        self.assertIn("CFGetTypeID(number) != CFBooleanGetTypeID()", reader)
        self.assertIn("String(cString: number.objCType)", reader)
        self.assertIn('["c", "s", "i", "l", "q", "C", "S", "I", "L", "Q"].contains(encoding)', reader)
        self.assertIn("number.int64Value == Int64(expected)", reader)
        for key, field in (("schema_version", "schemaVersion"), ("sample_rate", "sampleRate"),
                           ("channels", "channels"), ("max_frame_samples", "maxFrameSamples")):
            self.assertIn(f'exactInteger(profile["{key}"], expected.{field})', PROFILE_SOURCE)
        for token in ("doubleValue", ".rounded()", "Int(value", "WireJSON.integer"):
            self.assertNotIn(token, reader)
        self.assertIn("JSONSerialization lexical normalization/duplicate keys remain source-only, unverified", PROFILE_SOURCE)

    def test_04_first_authentication_always_requests_known_profile(self):
        connect = section(STREAM, "func connect(grant:", "private func sendControl")
        self.assertIn('sendControl(["type": "authenticate", "token": grant.token, "protocol": 1, "audio_profile": AudioOutputProfile.requestedID])', connect)
        self.assertEqual(connect.count("sendControl("), 1)
        self.assertIn("This is the FIRST application message", connect)
        self.assertNotIn('forHTTPHeaderField: "Authorization"', STREAM)
        self.assertNotIn("audioProfile:", section(STREAM, "init(source:", "func connect(grant:"))
        self.assertNotIn("audio_replay", connect)

    def test_05_profile_gate_precedes_outbox_ready_resume_and_timers(self):
        gate = section(STREAM, "        if !ready {", "        switch type {")
        self.ordered(gate, "AudioOutputProfile.validateReady(event)",
                     'guard type == "stream.ready"', 'WireJSON.integer(event, "credit_ms"',
                     'WireJSON.integer(event, "expires_in"', "markReady(creditMS: credit)",
                     "ready = true", "expiresAt =", "authTimeout?.cancel()", "connectWaiter?.resume()",
                     'onState?("ready', "pumpTask = Task", "watchdogTask = Task", "renewTask = Task")
        self.assertEqual(STREAM.count("AudioOutputProfile.validateReady(event)"), 1)

    def test_06_profile_throw_uses_existing_terminal_cleanup_no_fallback(self):
        receive = section(STREAM, "private func receiveLoop()", "private func handle(")
        self.assertIn("try handle(event, type: type)", receive)
        self.assertIn("fail(error is NativeFailure ? error", receive)
        failure = section(STREAM, "private func fail(", "private func cleanup()")
        self.ordered(failure, "failure = error", "connectWaiter?.resume(throwing: error)", "cleanup()", "onFailure?")
        cleanup = STREAM[STREAM.index("private func cleanup()"):]
        for token in ("closed = true; outbox.close()", "authTimeout?.cancel()", "pumpTask?.cancel()",
                      "watchdogTask?.cancel()", "renewTask?.cancel()", "socket?.cancel", "invalidateAndCancel()"):
            self.assertIn(token, cleanup)
        self.assertIn('NativeFailure.protocolViolation("stream cannot reconnect")', STREAM)
        self.assertNotIn("try? AudioOutputProfile", STREAM)

    def test_07_capture_start_still_awaits_all_stream_connects(self):
        start = section(MODEL, "func start()", "func stop(reason:")
        self.ordered(start, "snapshot?.capabilities.ready == true", "capture.prepare(",
                     "let grant = try await api.createTrack(", "let stream = NativeStream(",
                     "try await stream.connect(grant: grant)", "ticket == generation",
                     "try await capture.start(prepared:", "capturing = true")
        self.assertIn("self.owns(api, identity: identity, sessionID: sessionID)", start)
        self.assertIn("stream.onFailure =", start)
        self.assertIn("self.stop(reason:", start)
        self.assertNotIn("AudioOutputProfile", CAPTURE + CONVERTER)

    def test_08_no_profile_renegotiation_replay_or_wirejson_global_change(self):
        renew = section(STREAM, "private func renewLoop()", "// Caller MUST already")
        self.assertIn('sendControl(["type": "reauthenticate", "token": value.token])', renew)
        self.assertIn("240_000_000_000", renew)
        self.assertNotIn("AudioOutputProfile", renew)
        self.assertNotIn("audio_profile", renew)
        self.assertIn('case "stream.ready": throw NativeFailure.protocolViolation("duplicate ready")', STREAM)
        wire = section(STREAM, "enum WireJSON {", "@MainActor final class NativeStream")
        self.assertIn("number.doubleValue.rounded() == number.doubleValue", wire)
        self.assertNotIn("audio_profile", wire)
        self.assertIn("No automatic replay.", STREAM)

    def test_09_static_readonly_disclosure_under_sources_before_start(self):
        sources = section(APP, 'Section("3 · Explicit source selection")', 'Button("Start selected sources")')
        self.assertIn('Text("Output format · " + AudioOutputProfile.requestedID)', sources)
        self.assertIn("Text(AudioOutputProfile.processingSummary)", sources)
        self.assertEqual(APP.count("AudioOutputProfile.processingSummary"), 1)
        self.assertNotIn(".onChange", APP)
        self.assertNotIn("$model.audioProfile", APP)
        summary = section(PROFILE_SOURCE, "static let processingSummary", "    let id:")
        for text in ("source-only, not runtime-verified", "Platform enhancement/processing unknown",
                     "no app VAD/denoise", "not physical hardware sample-rate proof", "capture attestation",
                     "3200-sample/200ms profile ceiling does not change current frame batching"):
            self.assertIn(text, summary)

    def test_10_disclosure_matches_existing_converter_and_remains_inert(self):
        for token in ("sum / Double(channels)", "candidate.primeMethod = .normal",
                      "sampleRate: 16000, channels: 1", "bits >> 8"):
            self.assertIn(token, CONVERTER)
        for token in ("arithmetic-mean channel mix -> AVAudioConverter normal prime",
                      "explicit PCM16LE", "ScreenCaptureKit system audio", "microphone via AVAudioEngine"):
            self.assertIn(token, PROFILE_SOURCE)
        for token in ("import AVFoundation", "import ScreenCaptureKit", "import SwiftUI", "Task {",
                      "Task.sleep", "Timer", "URLSession", "UserDefaults", "FileManager", "AVAudioEngine("):
            self.assertNotIn(token, PROFILE_SOURCE)
        caps = json.loads((MAC / "capabilities.json").read_text(encoding="utf-8"))
        self.assertEqual(caps["build"]["status"], "not_built")
        self.assertFalse(caps["build"]["compiled"])
        self.assertIn('.executableTarget(name: "CantoneseCaptionMac", path: "Sources")',
                      (MAC / "Package.swift").read_text(encoding="utf-8"))


class MacOSAudioProfileReferenceTests(unittest.TestCase):
    """These exercise the independent Python oracle, never native Swift parsing."""
    def reject(self, value):
        with self.assertRaisesRegex(ValueError, "^audio_profile_mismatch$"):
            ready_profile(value, PROFILE_ID)

    def test_11_canonical_descriptor_detached_and_format_only(self):
        value = ready()
        accepted = ready_profile(value, PROFILE_ID)
        self.assertEqual(accepted, PROFILE)
        self.assertEqual(len(accepted), 7)
        self.assertEqual(accepted["max_frame_samples"], 3200)
        self.assertEqual(accepted["scope"], "output_format_only_not_capture_attestation")
        accepted["channels"] = 2
        self.assertEqual(value["audio_profile"]["channels"], 1)
        self.assertEqual(descriptor()["channels"], 1)
        for key in ("schema_version", "sample_rate", "channels", "max_frame_samples"):
            self.assertIs(type(value["audio_profile"][key]), int)

    def test_12_missing_null_and_nonobject_descriptor_rejected(self):
        self.reject({"type": "stream.ready"})
        for value in (None, False, True, 1, "profile", [], [descriptor()]):
            with self.subTest(value=value):
                self.reject(ready(audio_profile=value))

    def test_13_all_missing_extra_and_alias_keys_rejected(self):
        for key in PROFILE:
            with self.subTest(missing=key):
                value = descriptor(); del value[key]
                self.reject(ready(audio_profile=value))
        for key in ("notes", "sampleRate", "speech_detection", "diagnostics"):
            with self.subTest(extra=key):
                self.reject(ready(audio_profile={**descriptor(), key: "untrusted"}))

    def test_14_bool_is_never_an_integer_field(self):
        for key in ("schema_version", "sample_rate", "channels", "max_frame_samples"):
            for value in (True, False):
                with self.subTest(field=key, value=value):
                    self.reject(ready(audio_profile={**descriptor(), key: value}))

    def test_15_float_string_and_null_integer_coercion_rejected(self):
        for key in ("schema_version", "sample_rate", "channels", "max_frame_samples"):
            for value in (float(PROFILE[key]), str(PROFILE[key]), None, [], {}):
                with self.subTest(field=key, value=value):
                    self.reject(ready(audio_profile={**descriptor(), key: value}))

    def test_16_wrong_numeric_format_and_scope_values_rejected(self):
        cases = {"schema_version": 2, "sample_rate": 48000, "channels": 2,
                 "max_frame_samples": 1600, "sample_format": "pcm16", "scope": "capture_attested"}
        for key, value in cases.items():
            with self.subTest(field=key):
                self.reject(ready(audio_profile={**descriptor(), key: value}))
        for value in ("S16LE", None, True, {"value": "s16le"}):
            self.reject(ready(audio_profile={**descriptor(), "sample_format": value}))

    def test_17_profile_id_is_exact_not_trimmed_or_coerced(self):
        for value in (PROFILE_ID + "\n", " " + PROFILE_ID, PROFILE_ID.upper(), PROFILE_ID + "\u200b",
                      "cav1-pcm16le-mono16k-v2", "x" * 1024, None, True, 1, {"id": PROFILE_ID}):
            with self.subTest(value=value):
                self.reject(ready(audio_profile={**descriptor(), "id": value}))

    def test_18_valid_reference_ready_releases_queued_marker_only_after_gate(self):
        client = AudioProfileReference()
        self.assertEqual(client.authenticate()["audio_profile"], PROFILE_ID)
        client.enqueue("fixture-marker-not-pcm")
        self.assertFalse(client.ready)
        self.assertEqual(client.sent, [])
        value = ready()
        client.accept(value)
        self.assertTrue(client.ready)
        self.assertEqual(client.epoch, 7)
        self.assertEqual(client.sent, ["fixture-marker-not-pcm"])
        value["audio_profile"]["channels"] = 2
        self.assertEqual(client.profile, descriptor())

    def test_19_reference_mismatch_is_terminal_no_queue_send_or_fallback(self):
        for invalid in ({}, ready(audio_profile=None), ready(audio_profile={**descriptor(), "channels": True})):
            with self.subTest(invalid=invalid):
                client = AudioProfileReference()
                client.enqueue("fixture-marker-not-pcm")
                with self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                    client.accept(invalid)
                self.assertTrue(client.failed)
                self.assertFalse(client.ready)
                self.assertIsNone(client.profile)
                self.assertEqual(client.queue, [])
                self.assertEqual(client.sent, [])
                self.assertFalse(client.enqueue("later-marker"))
                with self.assertRaisesRegex(ValueError, "terminal"):
                    client.accept(ready())

    def test_20_legacy_reference_optout_not_native_optout_and_close_clears(self):
        legacy = AudioProfileReference(requested=None)
        self.assertNotIn("audio_profile", legacy.authenticate())
        self.assertIsNone(ready_profile({"type": "stream.ready"}, None))
        with self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
            ready_profile(ready(), None)
        client = AudioProfileReference()
        with self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
            client.accept({"type": "stream.ready"})
        current = AudioProfileReference(); current.accept(ready()); current.close()
        self.assertFalse(current.ready)
        self.assertIsNone(current.profile)
        self.assertEqual(current.queue, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
