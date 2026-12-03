"""Windows output-profile source checks + independent Python reference only.

No C#/.NET/compiler/SDK/app, audio/device, socket/listener, browser, model,
provider, container, subprocess or real network execution. Synthetic JSON and
source ordering cannot establish native parser/runtime acceptance or quality.
"""
import json
from pathlib import Path
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from audio_profile_reference import (
    PROFILE_ID, PROFILE, AudioProfileReference, descriptor, ready_profile,
)

APP = ROOT / "apps/windows"
MODEL = (APP / "Native/AudioOutputProfile.cs").read_text(encoding="utf-8")
STREAM = (APP / "Native/AudioStream.cs").read_text(encoding="utf-8")
UI = (APP / "MainWindow.cs").read_text(encoding="utf-8")
CONVERTER = (APP / "Native/Pcm16kConverter.cs").read_text(encoding="utf-8")
SOURCE = (APP / "Native/WasapiSource.cs").read_text(encoding="utf-8")


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start + len(first))]


def strict_fixture_json(text):
    # Independent synthetic JSON helper, NOT execution of System.Text.Json.
    def pairs(items):
        if len({key for key, _ in items}) != len(items):
            raise ValueError("audio_profile_mismatch")
        return dict(items)
    return json.loads(text, object_pairs_hook=pairs)


class WindowsAudioProfileSourceTests(unittest.TestCase):
    def ordered(self, source, *needles):
        position = 0
        for needle in needles:
            found = source.find(needle, position)
            self.assertNotEqual(found, -1, "Missing/out-of-order source guard: " + needle)
            position = found + len(needle)

    def test_01_public_typed_descriptor_is_exactly_frozen_seven_fields(self):
        model = section(MODEL, "public sealed record AudioOutputDescriptor(", "public static class AudioOutputProfile")
        properties = re.findall(r'JsonPropertyName\("([^"]+)"\)\] (string|int) (\w+)', model)
        self.assertEqual([(key, kind) for key, kind, _ in properties], [
            ("id", "string"), ("schema_version", "int"), ("sample_rate", "int"),
            ("channels", "int"), ("sample_format", "string"),
            ("max_frame_samples", "int"), ("scope", "string"),
        ])
        self.assertIn('public const string Id = "' + PROFILE_ID + '";', MODEL)
        self.assertIn('public const string Scope = "' + PROFILE["scope"] + '";', MODEL)

    def test_02_descriptor_is_fresh_constant_values_not_untrusted_fields(self):
        self.assertIn('AudioOutputDescriptor Descriptor() => new(Id, 1, 16000, 1, "s16le", 3200, Scope)', MODEL)
        self.assertIn("return Descriptor();", MODEL)
        self.assertNotIn("JsonSerializer.Deserialize", MODEL)
        self.assertNotRegex(MODEL, r"(?:Account|Tenant|Track|Endpoint|Device)(?:Id|Name|Label)")

    def test_03_json_element_shape_and_exact_string_number_validation(self):
        for needle in ["RequireReady(JsonElement ready)", "ready.ValueKind != JsonValueKind.Object",
                       "descriptor.ValueKind != JsonValueKind.Object", "JsonValueKind.String",
                       "StringComparison.Ordinal", "JsonValueKind.Number",
                       "value.GetRawText() == expected.ToString(CultureInfo.InvariantCulture)"]:
            self.assertIn(needle, MODEL)
        for coercion in ["TryGetInt", "GetDouble", "GetDecimal", "Convert.To", "int.Parse", "GetBoolean"]:
            self.assertNotIn(coercion, MODEL)
        self.assertIn('public const string MismatchCode = "audio_profile_mismatch"', MODEL)

    def test_04_duplicate_properties_and_closed_count_are_rejected(self):
        for needle in ['property.NameEquals("audio_profile")', "profileCount++", "profileCount != 1",
                       "ready.EnumerateObject()", "descriptor.EnumerateObject()",
                       "HashSet<string>(StringComparer.Ordinal)", "!names.Add(property.Name)",
                       "count++", "count != 7", "_ => false"]:
            self.assertIn(needle, MODEL)
        self.assertNotRegex(MODEL, r"TryGetProperty\(")
        fixture = json.dumps({"audio_profile": descriptor()})
        duplicate_descriptor = fixture.replace('"schema_version": 1', '"schema_version": 1, "schema_version": 1')
        duplicate_root = fixture[:-1] + ', "audio_profile":' + json.dumps(descriptor()) + '}'
        for text in [duplicate_descriptor, duplicate_root]:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
                strict_fixture_json(text)

    def test_05_first_auth_requests_constant_and_renew_does_not_renegotiate(self):
        connect = section(STREAM, "public async Task ConnectAsync", "private static ulong ReadU64")
        self.assertIn('type = "authenticate"', connect)
        self.assertIn("audio_profile = AudioOutputProfile.Id", connect)
        self.assertEqual(STREAM.count("audio_profile ="), 1)
        maintenance = section(STREAM, "private async Task MaintainAsync", "private void Fail")
        self.assertIn('type = "reauthenticate"', maintenance)
        self.assertNotIn("audio_profile", maintenance)
        self.assertNotIn("audio_replay", STREAM)

    def test_06_descriptor_gate_precedes_ready_completion(self):
        ready = section(STREAM, 'case "stream.ready":', 'case "audio.ack":')
        self.ordered(ready, "AudioOutputProfile.RequireReady(m);", "ready.TrySetResult(m.Clone())")
        self.assertIn('throw new IOException("Duplicate ready")', ready)
        self.assertIn("catch (Exception e) { if (!cancel.IsCancellationRequested) Fail(e); }", STREAM)

    def test_07_connect_gate_precedes_accepting_send_and_maintenance(self):
        connect = section(STREAM, "public async Task ConnectAsync", "private static ulong ReadU64")
        self.ordered(connect, "await ready.Task.WaitAsync", "AudioOutputProfile.RequireReady(message);",
                     "epoch =", "ReadLifetime(message)", "ReadCredit(message)",
                     "Volatile.Write(ref profileValidated, 1); RequireReady();",
                     "Volatile.Write(ref accepting, 1)", "sendTask = SendAsync()", "maintenanceTask = MaintainAsync")
        self.assertIn('message.GetProperty("max_batch_ms").GetInt32() < 100', connect)
        self.assertIn('ReadU64(message, "next_seq") != 0', connect)

    def test_08_queue_pump_and_maintenance_require_validated_profile(self):
        enqueue = section(STREAM, "public bool TryEnqueue", "public async Task ConnectAsync")
        self.ordered(enqueue, "Volatile.Read(ref profileValidated) == 1", "Volatile.Read(ref accepting) == 1",
                     "pcm.Length is > 0 and <= 3200", "queue.Writer.TryWrite(pcm)")
        send = section(STREAM, "private async Task SendAsync", "private async Task MaintainAsync")
        self.ordered(send, "RequireReady();", "queue.Reader.ReadAllAsync", "Cav1.Encode(epoch, seq, pts, pcm)")
        maintenance = section(STREAM, "private async Task MaintainAsync", "private void Fail")
        self.ordered(maintenance, "RequireReady();", "Stopwatch.StartNew()", "Task.Delay")
        self.assertIn("Volatile.Read(ref failed) != 0", section(STREAM, "private void RequireReady()", "public bool TryEnqueue"))

    def test_09_physical_start_follows_await_connect_and_existing_failure_cleanup(self):
        start = section(UI, "private async Task Start(", "private Task Stop(")
        self.ordered(start, "await client.RefreshCapturePermissionAsync()", "await candidate.ConnectAsync(client, track)",
                     'throw new OperationCanceledException("Capture scope changed before physical start")',
                     "new WasapiSource(t.Type, selected.Id)", "source.Start(); timer.Start();")
        self.ordered(start, "} catch {", "t.Source = null; t.Stream = null",
                     "await source.DisposeAsync()", "await candidate.DisposeAsync()")
        failure = section(STREAM, "private void Fail(Exception e)", "public async Task EndAsync()")
        self.ordered(failure, "Volatile.Write(ref profileValidated, 0)", "Volatile.Write(ref accepting, 0)",
                     "ready.TrySetException(e)", "queue.Writer.TryComplete(e)", "cancel.Cancel()", "socket.Abort()")
        self.assertIn("Volatile.Write(ref profileValidated, 0)", STREAM[STREAM.index("public async ValueTask DisposeAsync()"):])

    def test_10_readonly_label_discloses_actual_unchanged_chain_not_capture_proof(self):
        add_track = section(UI, "private void AddTrack(", "private static void AddField(")
        self.ordered(add_track, "Text = AudioOutputProfile.ProcessingSummary", 'ActionButton("Start "')
        self.assertIn("new TextBlock", add_track)
        for text in ["16000 Hz output (not device sampling rate)", "WASAPI shared selected endpoint",
                     "mic or system render loopback", "arithmetic_mean", "windowed_sinc_radius16_v1",
                     "Platform enhancement unspecified", "no explicit app AEC/NS/AGC, VAD or denoise",
                     "not_built", "not runtime verified", "no hardware proof", "3200 samples / 200 ms",
                     "1600 samples / 100 ms"]:
            self.assertIn(text, MODEL)
        for forbidden in ["HttpClient", "ClientWebSocket", "File.Write", "Console.Write", "DateTimeOffset", "CaptureEndpoint"]:
            self.assertNotIn(forbidden, MODEL)
        self.assertIn("Radius = 16, BatchBytes = 3200", CONVERTER)
        self.assertIn("mono += Math.Clamp(value, -1, 1) / format.Channels", CONVERTER)
        self.assertIn("Math.Cos(Math.PI * d / Radius)", CONVERTER)
        self.assertIn("BinaryPrimitives.WriteInt16LittleEndian", CONVERTER)
        for needle in ["GetDevice(EndpointId)", "AudioClientShareMode.Shared", "new WasapiLoopbackCapture(device)"]:
            self.assertIn(needle, SOURCE)


class WindowsAudioProfileReferenceTests(unittest.TestCase):
    def reject(self, value):
        with self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
            ready_profile(value, PROFILE_ID)

    def test_11_canonical_json_fixture_is_valid_and_detached(self):
        fixture = strict_fixture_json(json.dumps({"type": "stream.ready", "audio_profile": descriptor(), "epoch": 3}))
        accepted = ready_profile(fixture, PROFILE_ID)
        self.assertEqual(accepted, PROFILE)
        self.assertIsNot(accepted, fixture["audio_profile"])
        accepted["sample_rate"] = 8000
        fixture["audio_profile"]["channels"] = 2
        self.assertEqual(descriptor(), PROFILE)

    def test_12_required_profile_cannot_use_legacy_missing_ready(self):
        self.reject({"type": "stream.ready"})
        self.assertIsNone(ready_profile({"type": "stream.ready"}))
        with self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
            ready_profile({"audio_profile": descriptor()})

    def test_13_malformed_ready_and_descriptor_containers_reject(self):
        for value in [None, True, False, 1, "ready", [], [descriptor()]]:
            with self.subTest(value=value):
                self.reject(value)
                self.reject({"audio_profile": value})

    def test_14_every_missing_descriptor_key_rejects(self):
        for key in PROFILE:
            with self.subTest(key=key):
                value = descriptor()
                del value[key]
                self.reject({"audio_profile": value})

    def test_15_extra_keys_and_aliases_reject(self):
        for key in ["sampleRate", "maxBatchMs", "device_label", "notes", "schemaVersion"]:
            with self.subTest(key=key):
                value = descriptor()
                value[key] = 1
                self.reject({"audio_profile": value})
        value = descriptor()
        value["sampleRate"] = value.pop("sample_rate")
        self.reject({"audio_profile": value})

    def test_16_id_scope_and_sample_format_require_exact_strings(self):
        for key in ["id", "scope", "sample_format"]:
            for wrong in [None, False, 1, {}, [], PROFILE[key] + " ", PROFILE[key].upper(), PROFILE[key] + "\n"]:
                with self.subTest(key=key, wrong=wrong):
                    value = descriptor()
                    value[key] = wrong
                    self.reject({"audio_profile": value})
        for wrong in ["cav1-pcm16le-mono16k-v2", PROFILE_ID + "\0", "ｃ" + PROFILE_ID[1:]]:
            value = descriptor()
            value["id"] = wrong
            self.reject({"audio_profile": value})

    def test_17_integer_fields_reject_boolean_float_and_string_coercion(self):
        for key in ["schema_version", "sample_rate", "channels", "max_frame_samples"]:
            for wrong in [True, False, float(PROFILE[key]), str(PROFILE[key]), None, {}, []]:
                with self.subTest(key=key, wrong=wrong):
                    value = descriptor()
                    value[key] = wrong
                    self.reject({"audio_profile": value})
        fixture = json.dumps({"audio_profile": descriptor()})
        for encoding in ["1.0", "1e0"]:
            self.reject(strict_fixture_json(fixture.replace('"schema_version": 1', '"schema_version": ' + encoding)))

    def test_18_wrong_integer_values_and_nominal_batch_confusion_reject(self):
        for key in ["schema_version", "sample_rate", "channels", "max_frame_samples"]:
            for wrong in [0, -1, PROFILE[key] + 1, 2**63]:
                with self.subTest(key=key, wrong=wrong):
                    value = descriptor()
                    value[key] = wrong
                    self.reject({"audio_profile": value})
        value = descriptor()
        value["max_frame_samples"] = 1600
        self.reject({"audio_profile": value})
        self.assertEqual(PROFILE["max_frame_samples"], 3200)

    def test_19_reference_no_pump_before_valid_profile_and_close_clears(self):
        client = AudioProfileReference()
        self.assertEqual(client.authenticate()["audio_profile"], PROFILE_ID)
        client.enqueue("synthetic-pcm-marker-not-audio")
        self.assertEqual(client.sent, [])
        self.assertFalse(client.ready)
        client.accept({"audio_profile": descriptor(), "epoch": 3})
        self.assertTrue(client.ready)
        self.assertEqual(client.sent, ["synthetic-pcm-marker-not-audio"])
        client.close()
        self.assertFalse(client.ready)
        self.assertIsNone(client.profile)
        self.assertEqual(client.queue, [])

    def test_20_reference_failure_discards_queue_no_fallback_or_scope_leak(self):
        client = AudioProfileReference()
        client.enqueue("queued-marker")
        with self.assertRaisesRegex(ValueError, "audio_profile_mismatch"):
            client.accept({"epoch": 3})
        self.assertTrue(client.failed)
        self.assertFalse(client.ready)
        self.assertEqual(client.queue, [])
        self.assertEqual(client.sent, [])
        self.assertFalse(client.enqueue("late-marker"))
        with self.assertRaisesRegex(ValueError, "terminal"):
            client.accept({"audio_profile": descriptor(), "epoch": 3})
        fresh = AudioProfileReference()
        self.assertFalse(fresh.ready)
        self.assertIsNone(fresh.profile)
        self.assertIsNone(fresh.epoch)
        self.assertEqual(fresh.queue, [])


if __name__ == "__main__":
    unittest.main()
