"""Source/reference assertions only: no dotnet, network, audio or app execution."""
import json
import pathlib
import re
import struct
import unittest
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
def source(name):
    return (HERE / name).read_text(encoding="utf-8")

class WindowsSourceChecks(unittest.TestCase):
    def test_dependency_and_truth(self):
        project = ET.fromstring(source("CantoneseCaption.Windows.csproj"))
        self.assertEqual(project.find("ItemGroup/PackageReference").attrib, {"Include": "NAudio", "Version": "[2.2.1]"})
        c = json.loads(source("capabilities.json"))
        self.assertEqual(c["build"]["status"], "not_built")
        self.assertEqual(c["runtime_validation"], "unverified")
        self.assertFalse(c["production_ready"])
        self.assertTrue(c["capture"]["system_audio"]["enabled"])
        self.assertFalse(c["capture"]["local_diagnostic_uploads"])

    def test_concrete_shared_render_source(self):
        s = source("Native/WasapiSource.cs")
        for text in ["GetDevice(EndpointId)", "DataFlow.Render", "new WasapiLoopbackCapture(device)", "AudioClientShareMode.Shared", "new Pcm16kConverter", "CheckEndpoint", "StopRecording()"]:
            self.assertIn(text, s)
        self.assertNotIn("GetDefaultAudioEndpoint", s)
        ui = source("MainWindow.cs")
        self.assertIn("t.Devices.SelectedIndex = -1", ui)
        self.assertIn("consent.IsChecked != true", ui)
        self.assertNotIn("new WinMmMicrophone", ui)
        self.assertNotIn("new WasapiSource", ui[:ui.index("private async Task Start(")])
        self.assertNotIn("WaveOut", s + ui)

    def test_stop_then_converter_and_transport_tail(self):
        s = source("Native/WasapiSource.cs")
        stop = s[s.index("public async Task StopAsync"):]
        self.assertLess(stop.index("StopRecording()"), stop.index("await stopped.Task"))
        self.assertLess(stop.index("await stopped.Task"), stop.index("converter?.Finish"))
        ui = source("MainWindow.cs")[source("MainWindow.cs").index("private async Task StopCore"):]
        self.assertLess(ui.index("source.StopAsync()"), ui.index("stream.EndAsync()"))
        self.assertIn("start.Token.ThrowIfCancellationRequested()", source("MainWindow.cs"))

    def test_bounded_credit_renewal_and_drain(self):
        s = source("Native/AudioStream.cs")
        for text in ["CreateBounded<byte[]>", "SingleReader = true", "case \"flow.credit\"", "highest_contiguous_seq", "accepted_pts_end", "outstanding.TryGetValue", "RenewalDelay(initialLifetime)", "RenewTrackAsync(trackId)", "reauthenticate", "stream.reauthenticated", "stream.ended", "sendGate", "ReadCredit"]:
            self.assertIn(text.replace('\\"', '"'), s)
        self.assertIn('expires_in', s)
        self.assertIn('Volatile.Write(ref accepting, 0)', s)

    def test_final_ack_before_end_and_nonfatal_warning(self):
        s = source("Native/AudioStream.cs")
        send = s[s.index("private async Task SendAsync"):s.index("private async Task MaintainAsync")]
        self.assertLess(send.index("allAccepted = accepted == pts"), send.index('type = "end"'))
        warning = s[s.index('case "warning":'):s.index('case "asr.final":')]
        self.assertIn("Status?.Invoke", warning)
        self.assertNotIn("throw", warning)
        self.assertNotIn("Fail(", warning)

    def test_remaining_ttl_reference(self):
        # Remaining TTL is not the originally issued TTL; 299 is a normal valid response.
        s = source("Native/AudioStream.cs")
        self.assertIn("seconds <= 0 || seconds > 300", s)
        self.assertIn("Math.Min(240.0, remainingSeconds * 0.8)", s)
        self.assertIn("RenewalDelay(actualRemaining)", s)
        self.assertNotIn("GetInt32() < 300", s)
        for ttl in [1, 5, 60, 299, 300]:
            delay = min(240.0, ttl * 0.8)
            self.assertGreater(delay, 0)
            self.assertLess(delay, ttl)
            self.assertLessEqual(delay, 240)
        self.assertAlmostEqual(min(240.0, 299 * 0.8), 239.2)

    def test_memory_bearer_and_no_url_secrets(self):
        s = source("Native/ApiClient.cs") + source("Native/AudioStream.cs")
        for text in ["Bearer", "UseCookies = false", "AllowAutoRedirect = false", "Query = \"\"", "Fragment = \"\""]:
            self.assertIn(text.replace('\\"', '"'), s)
        for text in ["?token=", "?password=", "File.Write", "localStorage", "Process.Start", "HttpListener"]:
            self.assertNotIn(text, s)

    def test_golden_reference_and_csharp_offsets(self):
        vectors = json.loads((ROOT / "tests/native/protocol-vectors.json").read_text())["vectors"]
        for v in vectors:
            pcm = bytes.fromhex(v["pcm_hex"])
            result = struct.pack("!4sBBHIQQIII", b"CAV1", 1, 0, 40, v["epoch"], int(v["sequence"]), int(v["pts_samples"]), len(pcm)//2, len(pcm), 0) + pcm
            self.assertEqual(result.hex(), v["expected_hex"])
        s = source("Native/Cav1.cs")
        for offset in [12, 20, 28, 32, 36]:
            self.assertIn(f"AsSpan({offset})", s)
        self.assertIn("WriteUInt64BigEndian", s)
        self.assertIn("pcm.CopyTo(frame.AsSpan(40))", s)

    def test_resample_rational_count_reference(self):
        # Mathematical continuity contract only, NOT execution of the C# converter.
        for rate in [8000, 16000, 44100, 48000, 96000, 192000]:
            total = 0
            out = 0
            for size in [1, 7, 441, 3, 100, 997, 8192, 5]:
                total += size
                while out * rate < total * 16000:
                    out += 1
            self.assertEqual(out, (total * 16000 + rate - 1) // rate)
        s = source("Native/Pcm16kConverter.cs")
        self.assertIn("outputFrames * (long)format.SampleRate < inputFrames * Rate", s)
        self.assertIn("WriteInt16LittleEndian", s)
        self.assertIn("history.RemoveRange", s)
        self.assertIn("Produce(true, emit)", s)
        self.assertIn("Math.Sin(x) / x", s)

if __name__ == "__main__":
    unittest.main(verbosity=2)
