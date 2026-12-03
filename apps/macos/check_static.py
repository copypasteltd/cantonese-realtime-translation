"""Source/plist assertions only. NOT a Swift compiler or runtime/device test."""
from pathlib import Path
import json
import plistlib
import unittest

ROOT = Path(__file__).resolve().parent

def source(name):
    return (ROOT / 'Sources' / name).read_text(encoding='utf-8')

class StaticMacSourceChecks(unittest.TestCase):
    def test_packaging_and_truthful_capabilities(self):
        caps = json.loads((ROOT / 'capabilities.json').read_text(encoding='utf-8'))
        self.assertEqual(caps['build']['status'], 'not_built')
        self.assertFalse(caps['build']['compiled'])
        self.assertFalse(caps['transport']['renewal']['unlimited_duration_verified'])
        self.assertEqual(caps['transport']['header_bytes'], 40)
        info = plistlib.loads((ROOT / 'Info.plist').read_bytes())
        self.assertEqual(info['LSMinimumSystemVersion'], '13.0')
        self.assertIn('Start', info['NSMicrophoneUsageDescription'])
        self.assertIn('Start', info['NSScreenCaptureUsageDescription'])
        entitlements = plistlib.loads((ROOT / 'permissions.entitlements').read_bytes())
        self.assertTrue(entitlements['com.apple.security.device.audio-input'])
        self.assertTrue(entitlements['com.apple.security.network.client'])
        build = (ROOT / 'build.sh').read_text(encoding='utf-8')
        self.assertIn('Contents/Info.plist', build)
        self.assertIn('codesign --verify', build)
        self.assertNotIn('swift run', build)
    def test_protocol_bounds_and_endian(self):
        wire = source('Cav1.swift')
        for text in ['x.bigEndian', '0x43, 0x41, 0x56, 0x31', 'frameSamples = 320', 'sampleRate * 12', 'bufferedSamples + count <= Cav1.queueSamples', 'inFlight.reduce', 'ACK PTS', 'creditMS * 16 - unseen']:
            self.assertIn(text, wire)
    def test_socket_auth_ready_renewal_deadlines(self):
        text = source('NativeStream.swift')
        for token in ['URLSessionWebSocketTask', 'authenticate', 'stream.ready', 'audio.ack', 'flow.credit', 'reauthenticate', 'stream.reauthenticated', '240_000_000_000', 'watchdogLoop', 'stream.ended', 'outbox.withLedger({ $0.isDrained })']:
            self.assertIn(token, text)
        self.assertNotIn('forHTTPHeaderField: "Authorization"', text)
    def test_api_memory_and_same_origin(self):
        text = source('NativeAPI.swift')
        for token in ['client-login', 'Bearer ', 'URLSessionConfiguration.ephemeral', 'completionHandler(nil)', '/renew', 'bearer = nil', 'c.query == nil', 'path == "/v1/streams"']:
            self.assertIn(token, text)
        self.assertNotIn('UserDefaults.', text)
    def test_capture_is_explicit_independent_and_guarded(self):
        text = source('NativeCapture.swift')
        for token in ['private var engine: AVAudioEngine?', 'configuration.capturesAudio', 'configuration.excludesCurrentProcessAudio = false', 'if #available(macOS 15.0, *)', 'type: .microphone', 'type: .audio', 'microphonePermission', 'systemPermission', 'releasePending', '$0.seal()']:
            self.assertIn(token, text)
        self.assertNotIn('type: .screen', text)
        self.assertLess(text.index('$0.seal()'), text.index('engine.stop()'))
    def test_stateful_conversion_and_tail(self):
        text = source('PCMConverter.swift')
        for token in ['private var converter: AVAudioConverter?', 'private var tail = Data()', 'status.pointee = final ? .endOfStream : .noDataNow', 'try output.append(tail)', 'bits >> 8', 'sum / Double(channels)', 'lastTime']:
            self.assertIn(token, text)
    def test_stop_order_and_caption_truth(self):
        text = source('WorkspaceModel.swift')
        stop = text[text.index('func stop(reason:'):text.index('func completeSession()')]
        self.assertLess(stop.index('capture.stopImmediately()'), stop.index('capture.flushTail()'))
        self.assertLess(stop.index('capture.flushTail()'), stop.index('stream.end()'))
        self.assertIn('streams: [NativeSource: NativeStream]', text)
        self.assertIn('api.snapshot()', text)
        self.assertIn('No placeholder or fixture text', source('App.swift'))

if __name__ == '__main__':
    unittest.main(verbosity=2)
