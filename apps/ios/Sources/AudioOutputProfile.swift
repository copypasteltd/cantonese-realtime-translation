import Foundation
import CoreFoundation

/// Output-format negotiation only; not capture attestation or a DSP/quality guarantee.
/// Pure source helpers: no audio, transport, timers, storage or device inspection.
enum AudioOutputProfile {
    static let id = "cav1-pcm16le-mono16k-v1"
    static let scope = "output_format_only_not_capture_attestation"
    enum ValidationFailure: Error { case audioProfileMismatch }

    /// A new detached, closed seven-field descriptor; no remote metadata is retained.
    static func descriptor() -> [String: Any] {
        ["id": id, "schema_version": 1, "sample_rate": 16000, "channels": 1,
         "sample_format": "s16le", "max_frame_samples": 3200, "scope": scope]
    }

    static func validateReady(_ ready: [String: Any]) throws {
        guard let profile = ready["audio_profile"] as? [String: Any],
              Set(profile.keys) == Set(["id", "schema_version", "sample_rate", "channels",
                                        "sample_format", "max_frame_samples", "scope"]),
              let receivedID = profile["id"] as? String, receivedID == id,
              let format = profile["sample_format"] as? String, format == "s16le",
              let receivedScope = profile["scope"] as? String, receivedScope == scope,
              exactInteger(profile["schema_version"], equals: 1),
              exactInteger(profile["sample_rate"], equals: 16000),
              exactInteger(profile["channels"], equals: 1),
              exactInteger(profile["max_frame_samples"], equals: 3200) else {
            throw ValidationFailure.audioProfileMismatch
        }
    }

    // Existing JSONSerialization parsing is unchanged, NOT compiled/verified here.
    // Reject CFBoolean and floating NSNumber storage; require finite integral equality.
    // Duplicate keys or numeric spellings (1.0/1e0) may already be normalized by that
    // parser. This source-only check does not claim raw lexical JSON enforcement.
    private static func exactInteger(_ value: Any?, equals expected: Int) -> Bool {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(),
              ["c", "s", "i", "l", "q", "C", "S", "I", "L", "Q"].contains(String(cString: number.objCType)) else { return false }
        let numeric = number.doubleValue
        return numeric.isFinite && numeric.rounded(.towardZero) == numeric && numeric == Double(expected)
    }

    static let processingSummary = """
    Output profile: cav1-pcm16le-mono16k-v1 · PCM16LE mono 16 kHz output only.
    Local source chain (source-only, not runtime verified): AVAudioSession .record / .measurement, preferred 16000 Hz; not proof of the hardware rate. AVAudioConverter downmix=true, primeMethod=.none → mono 16 kHz Int16 with explicit little-endian PCM output.
    Platform enhancement is unknown; no app neural VAD or denoise is implemented or guaranteed. Output format is not capture attestation or an acoustic-quality guarantee. Native target not compiled or device tested. Local-only diagnostic still discards PCM without a track.
    """
}
