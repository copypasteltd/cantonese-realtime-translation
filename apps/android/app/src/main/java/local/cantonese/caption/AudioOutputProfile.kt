package local.cantonese.caption

import org.json.JSONObject

/** Output-format negotiation only; not capture attestation or runtime/device evidence. */
object AudioOutputProfile {
    const val ID = "cav1-pcm16le-mono16k-v1"
    const val MISMATCH = "audio_profile_mismatch"
    private const val SCOPE = "output_format_only_not_capture_attestation"
    private val KEYS = setOf("id", "schema_version", "sample_rate", "channels", "sample_format", "max_frame_samples", "scope")

    // Fresh primitive-only value: never retain or reuse a server-supplied JSONObject.
    fun descriptor(): JSONObject = JSONObject()
        .put("id", ID).put("schema_version", 1).put("sample_rate", 16000)
        .put("channels", 1).put("sample_format", "s16le").put("max_frame_samples", 3200).put("scope", SCOPE)

    fun matchesReady(ready: JSONObject): Boolean {
        val profile = ready.opt("audio_profile")
        if (profile !is JSONObject || profile.length() != KEYS.size) return false
        val keys = profile.keys()
        while (keys.hasNext()) if (keys.next() !in KEYS) return false
        return exactString(profile.opt("id"), ID) &&
            exactInteger(profile.opt("schema_version"), 1) &&
            exactInteger(profile.opt("sample_rate"), 16000) &&
            exactInteger(profile.opt("channels"), 1) &&
            exactString(profile.opt("sample_format"), "s16le") &&
            exactInteger(profile.opt("max_frame_samples"), 3200) &&
            exactString(profile.opt("scope"), SCOPE)
    }

    private fun exactString(value: Any?, expected: String): Boolean = value is String && value == expected

    // JSONObject numeric accessors coerce strings/floats. Accept actual Int/Long only, never Boolean/Double.
    private fun exactInteger(value: Any?, expected: Long): Boolean =
        (value is Int || value is Long) && (value as Number).toLong() == expected

    const val processingSummary =
        "Audio output profile: cav1-pcm16le-mono16k-v1 · mono 16000 Hz PCM16LE output request only. " +
        "Local processing chain (read-only): AudioRecord MIC requests mono 16000 Hz PCM16; direct little-endian serialization. " +
        "Platform processing unknown; no explicit app AEC/NS/AGC, no app resampler/VAD/denoise. " +
        "Requested format is not physical hardware sample-rate proof or capture attestation; no quality guarantee. " +
        "Source-only disclosure; Android not built or device tested."
}
