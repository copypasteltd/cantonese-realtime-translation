package local.cantonese.caption

import org.json.JSONArray
import org.json.JSONObject

/** Immutable, app-owned snapshot projection. Live hypotheses never enter durable history. */
data class DurableCaption(val trackId: String, val segmentId: String, val revision: Long,
    val sourceRevision: Long, val startMs: Long, val endMs: Long, val sourceText: String, val translatedText: String?)
data class PartialCaption(val trackId: String, val segmentId: String, val revision: Long,
    val sourceRevision: Long, val startMs: Long, val endMs: Long, val sourceText: String)

class CaptionProjection private constructor(val sessionId: String,
    val durable: List<DurableCaption>, val partials: List<PartialCaption>,
    val drafts: List<TranslationDraft> = emptyList()) {
    fun withoutPartials() = CaptionProjection(sessionId, durable, emptyList())

    fun render(): String {
        val confirmed = durable.takeLast(200).map { row ->
            listOfNotNull(row.sourceText, row.translatedText).filter { it.isNotBlank() }.joinToString("\n")
        }
        val live = partials.map { "识别中 · 临时 · 未翻译\n" + it.sourceText }
        val candidates = drafts.map { draft ->
            val basis = if (draft.sourceBasis == "observed-prefix") "观察前缀候选" else "最大等待候选"
            "机器快译 · 草稿 · 可修订\n" + basis + " · 启发式候选，非稳定或质量确认\n" +
                draft.sourceText + "\n" + draft.translatedText
        }
        return (confirmed + live + candidates).filter { it.isNotBlank() }.joinToString("\n\n")
            .ifBlank { "No server captions yet" }
    }

    companion object {
        private const val MAX_SAFE_INTEGER = 9007199254740991L
        private val SAFE_ID = Regex("[A-Za-z0-9_-]{1,128}")
        private fun id(value: Any?): String {
            require(value is String && SAFE_ID.matches(value)) { "Invalid caption projection" }
            return value
        }
        // org.json getInt/getLong coerce strings and truncate fractions. Inspect the actual Number first.
        private fun integer(value: Any?, minimum: Long = 0, maximum: Long = MAX_SAFE_INTEGER): Long {
            require(value is Number && (value is Byte || value is Short || value is Int || value is Long)) { "Invalid caption projection" }
            val number = value.toLong()
            require(number in minimum..maximum) { "Invalid caption projection" }
            return number
        }
        private fun text(value: Any?, maximum: Int): String {
            require(value is String && value.codePointCount(0, value.length) <= maximum) { "Invalid caption projection" }
            var offset = 0
            while (offset < value.length) {
                val point = value.codePointAt(offset)
                val kind = Character.getType(point)
                require(kind != Character.CONTROL.toInt() && kind != Character.FORMAT.toInt() && kind != Character.SURROGATE.toInt()) { "Invalid caption projection" }
                offset += Character.charCount(point)
            }
            return value
        }
        private fun source(value: Any?): String = text(value, 2000).also { require(it.isNotBlank()) { "Invalid caption projection" } }
        private fun array(value: Any?, maximum: Int): JSONArray {
            require(value is JSONArray && value.length() <= maximum) { "Invalid caption projection" }
            return value
        }
        private fun row(value: Any?): JSONObject {
            require(value is JSONObject) { "Invalid caption projection" }; return value
        }
        private fun segmentId(value: JSONObject): String {
            val key = id(if (value.has("segment_id")) value.opt("segment_id") else value.opt("id"))
            if (value.has("id")) require(id(value.opt("id")) == key) { "Invalid caption projection" }
            return key
        }
        private fun finalFlag(value: JSONObject, expected: Boolean) {
            val flag = value.opt("is_final")
            require(flag is Boolean && flag == expected) { "Invalid caption projection" }
        }
        private fun session(value: JSONObject, expectedSid: String, required: Boolean) {
            if (required || value.has("session_id")) require(id(value.opt("session_id")) == expectedSid) { "Invalid caption projection" }
        }
        private fun metadata(value: JSONObject) {
            if (value.has("epoch")) integer(value.opt("epoch"), maximum = 0xffffffffL)
            if (value.has("model_profile_version")) id(value.opt("model_profile_version"))
        }

        /** Validate every row before constructing any replacement, including rows suppressed by finals. */
        fun parse(snapshot: JSONObject, expectedSid: String): CaptionProjection {
            require(id(snapshot.opt("id")) == id(expectedSid)) { "Invalid caption projection" }
            val tracks = array(snapshot.opt("tracks"), 100)
            val knownTracks = mutableSetOf<String>()
            for (i in 0 until tracks.length()) {
                val track = row(tracks.opt(i)); session(track, expectedSid, false)
                require(knownTracks.add(id(track.opt("id")))) { "Invalid caption projection" }
            }
            val segments = array(snapshot.opt("segments"), 10000)
            val durableKeys = mutableSetOf<String>()
            val durable = ArrayList<DurableCaption>()
            for (i in 0 until segments.length()) {
                val value = row(segments.opt(i)); session(value, expectedSid, false); finalFlag(value, true); metadata(value)
                val trackId = id(value.opt("track_id")); val key = segmentId(value)
                require(trackId in knownTracks && durableKeys.add(trackId + ":" + key)) { "Invalid caption projection" }
                val revision = integer(value.opt("revision"), 1); val sourceRevision = integer(value.opt("source_revision"), 1)
                val start = integer(value.opt("start_ms")); val end = integer(value.opt("end_ms"))
                require(end >= start) { "Invalid caption projection" }
                require(sourceRevision <= revision) { "Invalid caption projection" }
                val source = source(value.opt("source_text"))
                val translation = if (!value.has("translated_text") || value.isNull("translated_text")) null else text(value.opt("translated_text"), 4000)
                durable.add(DurableCaption(trackId, key, revision, sourceRevision, start, end, source, translation))
            }
            // Missing is a legacy empty projection; present null is malformed, not an empty array.
            val live = if (snapshot.has("partial_segments")) array(snapshot.opt("partial_segments"), 64) else JSONArray()
            val partialTracks = mutableSetOf<String>()
            val partials = ArrayList<PartialCaption>()
            for (i in 0 until live.length()) {
                val value = row(live.opt(i)); session(value, expectedSid, true); finalFlag(value, false); metadata(value)
                val trackId = id(value.opt("track_id")); val key = segmentId(value)
                require(trackId in knownTracks && partialTracks.add(trackId)) { "Invalid caption projection" }
                require(!value.has("cursor") && !value.has("event_id") &&
                    (!value.has("translated_text") || value.isNull("translated_text")) &&
                    (!value.has("type") || value.opt("type") == "asr.partial")) { "Invalid caption projection" }
                val revision = integer(value.opt("revision"), 1); val sourceRevision = integer(value.opt("source_revision"), 1)
                val start = integer(value.opt("start_ms")); val end = integer(value.opt("end_ms"))
                require(end >= start) { "Invalid caption projection" }
                require(revision == sourceRevision) { "Invalid caption projection" }
                partials.add(PartialCaption(trackId, key, revision, sourceRevision, start, end, source(value.opt("source_text"))))
            }
            val draftRows = if (snapshot.has("translation_drafts")) array(snapshot.opt("translation_drafts"), 64) else JSONArray()
            val draftTracks = mutableSetOf<String>()
            val validatedDrafts = ArrayList<TranslationDraft>()
            for (i in 0 until draftRows.length()) {
                val draft = TranslationDraft.parse(draftRows.opt(i), expectedSid, knownTracks)
                require(draftTracks.add(draft.trackId)) { "Invalid caption projection" }
                validatedDrafts.add(draft)
            }
            // Validate ALL candidates before filtering detached/old/finalized rows or publishing a replacement.
            val completed = snapshot.opt("completed")
            val state = snapshot.opt("state")
            if (snapshot.has("completed")) require(completed is Boolean) { "Invalid caption projection" }
            if (snapshot.has("state")) require(state is String) { "Invalid caption projection" }
            val draftsAllowed = completed != true && (!snapshot.has("state") || state == "idle" || state == "live")
            val drafts = validatedDrafts.filter { draft ->
                draftsAllowed && draft.trackId + ":" + draft.segmentId !in durableKeys && partials.any { source ->
                    source.trackId == draft.trackId && source.segmentId == draft.segmentId &&
                        source.sourceRevision == draft.sourceRevision && source.startMs == draft.startMs &&
                        source.endMs == draft.endMs && source.sourceText.startsWith(draft.sourceText)
                }
            }
            return CaptionProjection(expectedSid, durable.toList(),
                partials.filter { it.trackId + ":" + it.segmentId !in durableKeys }, drafts)
        }
    }
}

fun renderSegments(snapshot: JSONObject, expectedSid: String): String = CaptionProjection.parse(snapshot, expectedSid).render()
