import Foundation
import CoreFoundation

// Output-format contract only. Does not inspect capture devices or attest audio quality.
struct AudioOutputProfile: Equatable {
    static let requestedID = "cav1-pcm16le-mono16k-v1"
    static let processingSummary = "Local processing chain (source-only, not runtime-verified): ScreenCaptureKit system audio; microphone via AVAudioEngine or explicitly selected SCK15 microphone. App arithmetic-mean channel mix -> AVAudioConverter normal prime -> mono 16000 Hz output -> explicit PCM16LE. Platform enhancement/processing unknown; no app VAD/denoise. Output format only, not physical hardware sample-rate proof, capture attestation or calibrated quality. The 3200-sample/200ms profile ceiling does not change current frame batching."
    let id: String
    let schemaVersion: Int
    let sampleRate: Int
    let channels: Int
    let sampleFormat: String
    let maxFrameSamples: Int
    let scope: String

    private static let expected = AudioOutputProfile(
        id: requestedID, schemaVersion: 1, sampleRate: 16000, channels: 1,
        sampleFormat: "s16le", maxFrameSamples: 3200,
        scope: "output_format_only_not_capture_attestation"
    )

    // A fresh dictionary is returned; untrusted ready fields are never retained.
    static func descriptor() -> [String: Any] {
        ["id": expected.id, "schema_version": expected.schemaVersion,
         "sample_rate": expected.sampleRate, "channels": expected.channels,
         "sample_format": expected.sampleFormat, "max_frame_samples": expected.maxFrameSamples,
         "scope": expected.scope]
    }

    static func validateReady(_ ready: [String: Any]) throws -> AudioOutputProfile {
        guard let profile = ready["audio_profile"] as? [String: Any],
              Set(profile.keys) == Set(descriptor().keys),
              profile["id"] as? String == expected.id,
              profile["sample_format"] as? String == expected.sampleFormat,
              profile["scope"] as? String == expected.scope,
              exactInteger(profile["schema_version"], expected.schemaVersion),
              exactInteger(profile["sample_rate"], expected.sampleRate),
              exactInteger(profile["channels"], expected.channels),
              exactInteger(profile["max_frame_samples"], expected.maxFrameSamples) else {
            throw NativeFailure.protocolViolation("audio_profile_mismatch")
        }
        return expected
    }

    // Profile-local reader: do not relax/rewrite WireJSON or other stream fields.
    // NSNumber can bridge Bool and Double to Int. Reject both actual type families.
    // JSONSerialization lexical normalization/duplicate keys remain source-only, unverified.
    private static func exactInteger(_ value: Any?, _ expected: Int) -> Bool {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID() else { return false }
        let encoding = String(cString: number.objCType)
        guard ["c", "s", "i", "l", "q", "C", "S", "I", "L", "Q"].contains(encoding) else { return false }
        return number.int64Value == Int64(expected)
    }
}
