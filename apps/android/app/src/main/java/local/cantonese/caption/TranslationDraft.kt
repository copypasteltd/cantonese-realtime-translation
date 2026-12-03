package local.cantonese.caption

import org.json.JSONObject

/** Render-only full-snapshot candidate. It is neither a source partial nor durable history. */
data class TranslationDraft private constructor(
    val sessionId: String, val trackId: String, val segmentId: String,
    val sourceRevision: Long, val revision: Long, val startMs: Long, val endMs: Long,
    val sourceText: String, val translatedText: String, val isFinal: Boolean,
    val kind: String, val sourceBasis: String, val modelProfileVersion: String
) {
    companion object {
        private const val MAX_SAFE_INTEGER = 9007199254740991L
        private const val MAX_TIME_MS = 7200000L
        private val SAFE_ID = Regex("[A-Za-z0-9_-]{1,128}")
        private val REQUIRED_FIELDS = setOf("session_id", "track_id", "segment_id", "source_revision",
            "revision", "start_ms", "end_ms", "source_text", "translated_text", "is_final",
            "kind", "source_basis", "model_profile_version")
        private val ALLOWED_FIELDS = REQUIRED_FIELDS + "type"

        private fun id(value: Any?): String {
            require(value is String && SAFE_ID.matches(value)) { "Invalid translation draft" }
            return value
        }
        private fun integer(value: Any?, minimum: Long = 0, maximum: Long = MAX_SAFE_INTEGER): Long {
            require(value is Int || value is Long) { "Invalid translation draft" }
            val number = (value as Number).toLong()
            require(number in minimum..maximum) { "Invalid translation draft" }
            return number
        }
        // Unicode White_Space: Java adds U+001C..001F and omits U+0085; constrain those differences.
        private fun isWhitespace(point: Int): Boolean = point !in 0x001c..0x001f &&
            (Character.isWhitespace(point) || Character.isSpaceChar(point) || point == 0x0085)

        private fun text(value: Any?): String {
            require(value is String && value.codePointCount(0, value.length) in 1..2000) { "Invalid translation draft" }
            var offset = 0
            var nonWhitespace = false
            while (offset < value.length) {
                val point = value.codePointAt(offset)
                val category = Character.getType(point)
                val whitespace = isWhitespace(point)
                require(category != Character.FORMAT.toInt() && category != Character.SURROGATE.toInt() &&
                    (category != Character.CONTROL.toInt() || whitespace)) { "Invalid translation draft" }
                if (!whitespace) nonWhitespace = true
                offset += Character.charCount(point)
            }
            require(nonWhitespace) { "Invalid translation draft" }
            return value // Keep the validated literal, including leading/trailing whitespace and decomposed scalars.
        }

        fun parse(raw: Any?, expectedSid: String, knownTracks: Set<String>): TranslationDraft {
            require(raw is JSONObject) { "Invalid translation draft" }
            val fields = mutableSetOf<String>()
            val keys = raw.keys()
            while (keys.hasNext()) fields.add(keys.next())
            require(fields.containsAll(REQUIRED_FIELDS) && fields.all { it in ALLOWED_FIELDS }) { "Invalid translation draft" }
            if (raw.has("type")) require(raw.opt("type") is String && raw.opt("type") == "translation.partial") { "Invalid translation draft" }
            val sessionId = id(raw.opt("session_id"))
            val trackId = id(raw.opt("track_id"))
            val segmentId = id(raw.opt("segment_id"))
            require(sessionId == expectedSid && trackId in knownTracks) { "Invalid translation draft" }
            val sourceRevision = integer(raw.opt("source_revision"), 1)
            val revision = integer(raw.opt("revision"), 1) // Independent publication counter, not a source/durable revision.
            val startMs = integer(raw.opt("start_ms"), maximum = MAX_TIME_MS)
            val endMs = integer(raw.opt("end_ms"), maximum = MAX_TIME_MS)
            require(endMs >= startMs) { "Invalid translation draft" }
            val sourceText = text(raw.opt("source_text"))
            val translatedText = text(raw.opt("translated_text"))
            val isFinal = raw.opt("is_final")
            val kind = raw.opt("kind")
            val sourceBasis = raw.opt("source_basis")
            require(isFinal is Boolean && !isFinal && kind is String && kind == "translation-draft" &&
                sourceBasis is String && sourceBasis in setOf("observed-prefix", "max-wait")) { "Invalid translation draft" }
            val modelProfileVersion = id(raw.opt("model_profile_version"))
            return TranslationDraft(sessionId, trackId, segmentId, sourceRevision, revision, startMs, endMs,
                sourceText, translatedText, isFinal, kind, sourceBasis, modelProfileVersion)
        }
    }
}
