package local.cantonese.caption

import org.json.JSONArray
import org.json.JSONObject

/** Detached trigger facts only. No event, partial, draft or embedded snapshot survives parsing. */
internal class CaptionEventSummary private constructor(val after: String, val cursor: String, val count: Int,
    val resync: Boolean, val snapshot: Boolean, val volatile: Boolean) {
    companion object {
        private const val MAX_SAFE = 9007199254740991L
        private val ID = Regex("[A-Za-z0-9_-]{1,128}")
        private val PROFILE = Regex("[A-Za-z0-9_.:-]{1,128}")
        fun cursor(value: Any?): String {
            require(value is String && Regex("0|[1-9][0-9]{0,18}").matches(value) &&
                value.toLongOrNull() != null) { "Invalid event cursor" }
            return value
        }
        private fun id(value: Any?): String {
            require(value is String && ID.matches(value)) { "Invalid caption events" }; return value
        }
        private fun integer(value: Any?, minimum: Long = 0, maximum: Long = MAX_SAFE): Long {
            require(value is Byte || value is Short || value is Int || value is Long) { "Invalid caption events" }
            val number = (value as Number).toLong()
            require(number in minimum..maximum) { "Invalid caption events" }; return number
        }
        private fun text(value: Any?, maximum: Int, nonblank: Boolean = false) {
            require(value is String && value.codePointCount(0, value.length) <= maximum &&
                (!nonblank || value.isNotBlank())) { "Invalid caption events" }
            var offset = 0
            while (offset < value.length) {
                val point = value.codePointAt(offset); val kind = Character.getType(point)
                require(kind != Character.CONTROL.toInt() && kind != Character.FORMAT.toInt() &&
                    kind != Character.SURROGATE.toInt()) { "Invalid caption events" }
                offset += Character.charCount(point)
            }
        }
        private fun row(value: Any?): JSONObject {
            require(value is JSONObject) { "Invalid caption events" }; return value
        }
        private fun array(value: Any?, maximum: Int): JSONArray {
            require(value is JSONArray && value.length() <= maximum) { "Invalid caption events" }; return value
        }
        private fun segment(value: JSONObject, sid: String, partial: Boolean) {
            require(id(value.opt("session_id")) == sid) { "Invalid caption events" }
            val key = id(if (value.has("segment_id")) value.opt("segment_id") else value.opt("id"))
            if (value.has("id")) require(id(value.opt("id")) == key) { "Invalid caption events" }
            id(value.opt("track_id"))
            val revision = integer(value.opt("revision"), 1); val source = integer(value.opt("source_revision"), 1)
            require(source <= revision && (!partial || source == revision)) { "Invalid caption events" }
            require(integer(value.opt("end_ms")) >= integer(value.opt("start_ms"))) { "Invalid caption events" }
            text(value.opt("source_text"), 2000, true)
            val finalFlag = value.opt("is_final")
            require(finalFlag is Boolean && finalFlag == !partial) { "Invalid caption events" }
            if (partial) {
                require(!value.has("event_id") && !value.has("cursor") &&
                    (!value.has("type") || value.opt("type") == "asr.partial") &&
                    (!value.has("translated_text") || value.isNull("translated_text"))) { "Invalid caption events" }
                if (value.has("epoch")) integer(value.opt("epoch"), maximum = 0xffffffffL)
                if (value.has("model_profile_version")) {
                    val profile = value.opt("model_profile_version")
                    require(profile is String && PROFILE.matches(profile)) { "Invalid caption events" }
                }
            } else {
                require(value.has("translated_text")) { "Invalid caption events" }
                if (!value.isNull("translated_text")) text(value.opt("translated_text"), 4000)
                val profile = value.opt("model_profile_version")
                require(profile is String && PROFILE.matches(profile)) { "Invalid caption events" }
                id(value.opt("translation_state"))
            }
        }
        fun parse(value: JSONObject, sid: String, after: String, validateSnapshot: (JSONObject) -> Unit): CaptionEventSummary {
            id(sid); cursor(after)
            val next = cursor(value.opt("cursor")); val resync = value.opt("resync_required")
            require(resync is Boolean) { "Invalid caption events" }
            val events = array(value.opt("events"), 100); val snapshot = value.has("snapshot")
            if (snapshot) {
                require(events.length() == 0) { "Invalid caption events" }
                validateSnapshot(row(value.opt("snapshot")))
            } else require(after != "0" && !resync) { "Event snapshot required" }
            require(next.toLong() >= after.toLong() || (resync && snapshot)) { "Invalid caption events" }
            var previous = after.toLong()
            for (i in 0 until events.length()) {
                val event = row(events.opt(i)); require(id(event.opt("session_id")) == sid) { "Invalid caption events" }
                val current = cursor(event.opt("cursor"))
                require(current.toLong() > previous && current.toLong() <= next.toLong() &&
                    event.opt("event_id") == "evt_" + current) { "Invalid caption events" }
                val created = event.opt("created")
                require(created is Number && created.toDouble().isFinite() &&
                    created.toDouble() in 0.0..253402300799.0) { "Invalid caption events" }
                when (event.opt("type")) {
                    "session.state" -> {
                        require(event.opt("state") in setOf("idle", "live", "draining") &&
                            event.opt("completed") is Boolean) { "Invalid caption events" }
                        integer(event.opt("version"), 1)
                    }
                    "asr.final", "translation.final", "warning" -> {
                        segment(event, sid, false)
                        if (event.opt("type") == "warning") require(event.opt("code") in
                            setOf("translation_failed", "translation_queue_full") && event.opt("retryable") == true) { "Invalid caption events" }
                    }
                    else -> throw IllegalArgumentException("Invalid caption event type")
                }
                previous = current.toLong()
            }
            if (!snapshot) require(previous == next.toLong()) { "Invalid caption events" }
            val partials = if (value.has("partial_segments")) array(value.opt("partial_segments"), 64) else JSONArray()
            val drafts = if (value.has("translation_drafts")) array(value.opt("translation_drafts"), 64) else JSONArray()
            val tracks = mutableSetOf<String>()
            for (i in 0 until partials.length()) {
                val partial = row(partials.opt(i)); segment(partial, sid, true)
                // New tracks need not appear in the previously cached directory.
                require(tracks.add(id(partial.opt("track_id")))) { "Invalid caption events" }
            }
            return CaptionEventSummary(after, next, events.length(), resync, snapshot,
                partials.length() != 0 || drafts.length() != 0)
        }
    }
}

/** Pure synchronized state; serial owns prepare/commit, lifecycle may reset before any await. */
internal class CaptionChangeFeed {
    internal class ReadMark internal constructor(internal val generation: Long, val after: String)
    internal class Proposal internal constructor(internal val generation: Long, internal val summary: CaptionEventSummary,
        val needsSnapshot: Boolean, internal val preparedAt: Long)
    private var generation = 0L
    private var cursor = "0"
    private var initialized = false
    private var hadVolatile = false
    private var metadataActualGETAt: Long? = null
    private var lastMonotonic: Long? = null
    private var pending: Proposal? = null
    @Synchronized fun reset() {
        generation += 1; cursor = "0"; initialized = false; hadVolatile = false
        metadataActualGETAt = null; lastMonotonic = null; pending = null
    }
    @Synchronized fun after(): String = cursor
    @Synchronized fun readMark(): ReadMark = ReadMark(generation, cursor)
    @Synchronized fun prepareIfCurrent(mark: ReadMark, summary: CaptionEventSummary, now: Long): Proposal? {
        if (mark.generation != generation || mark.after != cursor || summary.after != mark.after) return null
        return prepare(summary, now)
    }
    private fun time(now: Long) { require(now >= 0 && (lastMonotonic == null || now >= lastMonotonic!!)) }
    @Synchronized fun prepare(summary: CaptionEventSummary, now: Long): Proposal {
        time(now); check(summary.after == cursor) { "Event page superseded" }
        val due = metadataActualGETAt == null || now - metadataActualGETAt!! >= 15_000L
        val needed = !initialized || summary.snapshot || summary.resync || summary.count > 0 ||
            summary.volatile || hadVolatile || due
        return Proposal(generation, summary, needed, now).also { pending = it; lastMonotonic = now }
    }
    @Synchronized fun owns(proposal: Proposal): Boolean = pending === proposal && proposal.generation == generation
    @Synchronized fun commit(proposal: Proposal, snapshotAccepted: Boolean = false,
        snapshotVolatile: Boolean = false, now: Long = proposal.preparedAt) {
        check(owns(proposal)) { "Event proposal superseded" }; time(now)
        check(!proposal.needsSnapshot || snapshotAccepted); check(!snapshotVolatile || snapshotAccepted)
        cursor = proposal.summary.cursor // Original event page cursor, never a later actual snapshot head.
        hadVolatile = proposal.summary.volatile || (snapshotAccepted && snapshotVolatile); initialized = true
        if (snapshotAccepted) metadataActualGETAt = now
        lastMonotonic = now; pending = null
    }
    @Synchronized fun commitIfOwned(proposal: Proposal, snapshotAccepted: Boolean, snapshotVolatile: Boolean, now: Long): Boolean {
        if (!owns(proposal)) return false
        commit(proposal, snapshotAccepted, snapshotVolatile, now); return true
    }
    @Synchronized fun rememberSnapshot(now: Long, volatile: Boolean) {
        time(now); metadataActualGETAt = now; lastMonotonic = now; hadVolatile = volatile
    }
    @Synchronized fun abort(proposal: Proposal) { if (pending === proposal) pending = null }
}
