package local.cantonese.caption

import okhttp3.Call
import okhttp3.Response
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.util.Collections
import java.util.UUID
import java.util.concurrent.atomic.AtomicBoolean

// Detached whitelist only: no raw JSON, author credentials, leases, or cross-app dependencies.
class ContentMachine(val segmentId: String, val trackId: String, val startMs: Long, val endMs: Long,
    val sourceText: String, val translatedText: String?, val revision: Long, val sourceRevision: Long,
    val modelProfileVersion: String, val translationState: String)
class ContentRevision(val rowId: Long, val machine: ContentMachine)
class ContentHuman(val rowId: Long, val segmentId: String, val editVersion: Int, val machineRevision: Long,
    val sourceRevision: Long, val sourceText: String?, val translatedText: String?, val reason: String?)
class ContentHistory internal constructor(val sessionId: String, val segmentId: String, val machine: ContentMachine,
    history: List<ContentRevision>, edits: List<ContentHuman>, val editVersion: Int,
    val historyPage: ContentHistoryPage? = null, val latestHumanEdit: ContentHuman? = edits.lastOrNull()) {
    val history: List<ContentRevision> = Collections.unmodifiableList(ArrayList(history))
    val humanEdits: List<ContentHuman> = Collections.unmodifiableList(ArrayList(edits))
    val effectiveSource get() = latestHumanEdit?.sourceText ?: machine.sourceText
    val effectiveTranslation get() = latestHumanEdit?.translatedText ?: machine.translatedText ?: ""
    internal fun saved(row: ContentHuman): ContentHistory {
        require(row.editVersion == editVersion + 1 && row.segmentId == segmentId && humanEdits.none { it.rowId == row.rowId })
        if (historyPage != null) {
            require(latestHumanEdit == null || row.rowId > latestHumanEdit.rowId)
            // A successful edit invalidates the old pin: retain this page, never fake-append a paged history.
            return ContentHistory(sessionId, segmentId, machine, history, humanEdits, row.editVersion, historyPage, row)
        }
        require(humanEdits.isEmpty() || row.rowId > humanEdits.last().rowId)
        return ContentHistory(sessionId, segmentId, machine, history, humanEdits + row, row.editVersion)
    }
}
class ContentHistoryRequest(val machineAfter: String = "0", val humanAfter: String = "0", val historyVersion: String? = null) {
    val pageSize = TranscriptContent.HISTORY_PAGE_SIZE
    init {
        TranscriptContent.cursor(machineAfter); TranscriptContent.cursor(humanAfter)
        historyVersion?.let { TranscriptContent.historyVersion(it) }
        require(historyVersion != null || (machineAfter == "0" && humanAfter == "0"))
    }
}
class ContentHistoryPage(val version: String, val pageSize: Int, val machineAfter: String, val humanAfter: String,
    val machineNext: String?, val humanNext: String?, val machinePrevious: String?, val humanPrevious: String?)
class ContentSearchPage(val query: String, val offset: Int, rows: List<ContentMachine>) {
    val rows: List<ContentMachine> = Collections.unmodifiableList(ArrayList(rows))
    val canNext get() = rows.size == TranscriptContent.SEARCH_LIMIT && offset < TranscriptContent.MAX_OFFSET
    val nextOffset get() = minOf(TranscriptContent.MAX_OFFSET, offset + TranscriptContent.SEARCH_LIMIT)
}
class ContentAccess(val tenantId: String, val sessionId: String, val read: Boolean, val owner: Boolean,
    val edit: Boolean, val expiresAt: Double?) {
    fun allowed(writing: Boolean = false, now: Double = System.currentTimeMillis() / 1000.0) =
        read && owner && (!writing || edit) && (expiresAt == null || now < expiresAt)
}
enum class ContentKind { LOAD, PAGE, SEARCH, SAVE }
class ContentOperation internal constructor(val kind: ContentKind, val tenantId: String, val sessionId: String,
    val segmentId: String?, internal var loaded: ContentHistory?) {
    internal val nonce: UUID = UUID.randomUUID()
    val cancelled = AtomicBoolean(false)
    private var call: Call? = null
    @Synchronized internal fun attach(value: Call) { check(!cancelled.get()); call = value }
    @Synchronized internal fun detach(value: Call) { if (call === value) call = null }
    fun cancel() { cancelled.set(true); synchronized(this) { call?.cancel(); call = null } }
}
class NativeContentTicket internal constructor(internal val scope: NativeScope, internal val serial: Long,
    val operation: ContentOperation) { val api get() = scope.api; internal var authorityStatus: Int? = null }
class NativeContentView internal constructor(internal val api: NativeApi?, val epoch: Long, val generation: Long?,
    val tenantId: String?, val sessionId: String?, val available: Boolean) {
    fun sameIdentity(other: NativeContentView) = api === other.api && epoch == other.epoch && generation == other.generation &&
        tenantId == other.tenantId && sessionId == other.sessionId
}

object TranscriptContent {
    const val MAX_BYTES = 8 * 1024 * 1024
    const val MAX_REQUEST_BYTES = 65536
    const val MAX_TEXT = 20000
    const val MAX_REASON = 1000
    const val MAX_QUERY = 500
    const val HISTORY_PAGE_SIZE = 20
    const val MAX_HISTORY = 200
    const val MAX_EDITS = 200
    const val SEARCH_LIMIT = 50
    const val MAX_OFFSET = 1000000
    const val MAX_EXPECTED_VERSION = 2147483646
    private const val MAX_INTEGER = 9007199254740991L
    private const val MAX_TIMESTAMP_MS = 359999999L
    fun id(value: Any?): String {
        require(value is String && Regex("[A-Za-z0-9_-]{1,128}").matches(value)) { "Invalid content identifier" }; return value
    }
    fun cursor(value: Any?): String {
        require(value is String && Regex("0|[1-9][0-9]{0,15}").matches(value)) { "Canonical cursor required" }
        require(value.toLongOrNull()?.let { it <= MAX_INTEGER } == true); return value
    }
    fun historyVersion(value: Any?): String {
        require(value is String && Regex("[0-9a-f]{64}").matches(value)); return value
    }
    private fun row(value: Any?): JSONObject { require(value is JSONObject) { "Invalid content object" }; return value }
    private fun required(value: JSONObject, key: String): Any { require(value.has(key)); return value.get(key) }
    private fun string(value: JSONObject, key: String): String {
        val raw = required(value, key); require(raw is String) { "Invalid content string" }; return raw
    }
    private fun integer(value: Any?, minimum: Long = 0, maximum: Long = MAX_INTEGER): Long {
        require(value is Int || value is Long) { "Actual integer required" }
        val number = (value as Number).toLong(); require(number in minimum..maximum); return number
    }
    private fun flag(value: Any?): Boolean { require(value is Boolean); return value }
    private fun rows(value: Any?, maximum: Int): JSONArray {
        require(value is JSONArray && value.length() <= maximum) { "Content row limit exceeded" }; return value
    }
    private fun unicode(value: String, maximum: Int, restrictControls: Boolean = true): String {
        var offset = 0; var count = 0
        while (offset < value.length) {
            val point = value.codePointAt(offset); val kind = Character.getType(point)
            require(kind != Character.SURROGATE.toInt() && ++count <= maximum) { "Invalid Unicode or text length" }
            require(!restrictControls || kind != Character.CONTROL.toInt() || point == 9 || point == 10 || point == 13) { "Invalid text control" }
            offset += Character.charCount(point)
        }
        return value // No trim, normalization, case folding, or deletion of Cf characters.
    }
    fun humanText(value: String, maximum: Int = MAX_TEXT): String {
        unicode(value, maximum)
        var offset = 0; var meaningful = false
        while (offset < value.length) {
            val point = value.codePointAt(offset); val kind = Character.getType(point)
            if (!Character.isWhitespace(point) && !Character.isSpaceChar(point) && kind !in setOf(
                    Character.CONTROL.toInt(), Character.FORMAT.toInt(), Character.SURROGATE.toInt(),
                    Character.PRIVATE_USE.toInt(), Character.UNASSIGNED.toInt(), Character.SPACE_SEPARATOR.toInt(),
                    Character.LINE_SEPARATOR.toInt(), Character.PARAGRAPH_SEPARATOR.toInt())) meaningful = true
            offset += Character.charCount(point)
        }
        require(meaningful) { "Visible meaningful text required" }; return value
    }
    fun query(value: String): String {
        unicode(value, MAX_QUERY, restrictControls = false)
        require(value.isNotEmpty() && value.codePoints().anyMatch { !Character.isWhitespace(it) && !Character.isSpaceChar(it) }) { "Literal query required" }
        return value
    }
    fun offset(value: Int): Int { require(value in 0..MAX_OFFSET); return value }
    private fun nullableText(value: JSONObject, key: String, maximum: Int): String? {
        val raw = required(value, key); if (raw === JSONObject.NULL) return null
        require(raw is String); return unicode(raw, maximum)
    }
    private fun session(value: JSONObject, sid: String, mandatory: Boolean = false) {
        id(sid); if (mandatory || value.has("session_id")) require(id(value.opt("session_id")) == sid)
    }
    private fun envelope(value: JSONObject, sid: String, seg: String) {
        session(value, sid, true); require(id(value.opt("segment_id")) == id(seg))
    }
    // Check known false flags before generic caption/metadata parsers (which throw on read=false).
    fun accessDenied(value: JSONObject, tenant: String, sid: String, writing: Boolean): Boolean {
        require(id(value.opt("id")) == id(sid))
        if (value.has("tenant_id")) require(id(value.opt("tenant_id")) == id(tenant))
        val permissions = row(value.opt("permissions"))
        for (key in listOf("read", "capture", "control", "owner", "export", "edit")) flag(permissions.opt(key))
        return !flag(permissions.opt("read")) || !flag(permissions.opt("owner")) || (writing && !flag(permissions.opt("edit")))
    }
    fun access(value: JSONObject, tenant: String, sid: String): ContentAccess {
        accessDenied(value, tenant, sid, false)
        val permissions = row(value.opt("permissions")); val raw = required(value, "expires_at")
        val expires = if (raw === JSONObject.NULL) null else {
            require(raw is Int || raw is Long || raw is Double)
            (raw as Number).toDouble().also { require(it.isFinite() && it >= 0 && it <= MAX_INTEGER.toDouble()) }
        }
        return ContentAccess(tenant, sid, flag(permissions.opt("read")), flag(permissions.opt("owner")), flag(permissions.opt("edit")), expires)
    }
    fun machine(value: JSONObject, sid: String, expectedSeg: String? = null, historyRow: Boolean = false): ContentMachine {
        session(value, sid)
        val seg = id(value.opt(if (historyRow) "segment_id" else "id"))
        if (expectedSeg != null) require(seg == expectedSeg)
        if (!historyRow && value.has("segment_id")) require(id(value.opt("segment_id")) == seg)
        val start = integer(value.opt("start_ms"), 0, MAX_TIMESTAMP_MS); val end = integer(value.opt("end_ms"), start, MAX_TIMESTAMP_MS)
        val revision = integer(value.opt("revision"), 1); val sourceRevision = integer(value.opt("source_revision"), 1, revision)
        require(flag(value.opt("is_final"))) { "Durable final required" }
        val profile = string(value, "model_profile_version"); val state = string(value, "translation_state")
        require(Regex("[A-Za-z0-9_.:-]{1,128}").matches(profile) && Regex("[A-Za-z0-9_-]{1,64}").matches(state))
        return ContentMachine(seg, id(value.opt("track_id")), start, end, unicode(string(value, "source_text"), MAX_TEXT),
            nullableText(value, "translated_text", MAX_TEXT), revision, sourceRevision, profile, state)
    }
    private fun human(value: JSONObject, sid: String, seg: String): ContentHuman {
        session(value, sid); require(id(value.opt("segment_id")) == seg)
        val revision = integer(value.opt("machine_revision"), 1); val sourceRevision = integer(value.opt("source_revision"), 1, revision)
        val source = nullableText(value, "source_text", MAX_TEXT); val translated = nullableText(value, "translated_text", MAX_TEXT)
        require(source != null || translated != null)
        source?.let { humanText(it) }; translated?.let { humanText(it) }
        val reason = nullableText(value, "reason", MAX_REASON); reason?.let { humanText(it, MAX_REASON) }
        return ContentHuman(integer(value.opt("id"), 1), seg, integer(value.opt("edit_version"), 1, Int.MAX_VALUE.toLong()).toInt(),
            revision, sourceRevision, source, translated, reason)
    }
    private fun historyPage(value: JSONObject, request: ContentHistoryRequest): ContentHistoryPage {
        val keys = mutableSetOf<String>(); val names = value.keys(); while (names.hasNext()) keys.add(names.next())
        require(keys == setOf("version", "page_size", "machine_after", "human_after", "machine_next", "human_next", "machine_previous", "human_previous"))
        val version = historyVersion(required(value, "version"))
        val size = integer(required(value, "page_size"), 1, HISTORY_PAGE_SIZE.toLong()).toInt()
        val machineAfter = cursor(required(value, "machine_after")); val humanAfter = cursor(required(value, "human_after"))
        require(size == request.pageSize && machineAfter == request.machineAfter && humanAfter == request.humanAfter)
        require(request.historyVersion == null || request.historyVersion == version)
        fun optional(key: String): String? { val raw = required(value, key); return if (raw === JSONObject.NULL) null else cursor(raw) }
        return ContentHistoryPage(version, size, machineAfter, humanAfter, optional("machine_next"), optional("human_next"),
            optional("machine_previous"), optional("human_previous"))
    }
    private fun pageCursors(after: String, next: String?, previous: String?, ids: List<Long>, size: Int) {
        val cursor = after.toLong(); require(ids.all { it > cursor })
        if (next != null) require(ids.size == size && ids.isNotEmpty() && next.toLong() == ids.last() && next.toLong() > cursor)
        if (cursor == 0L) require(previous == null) else require(previous != null && previous.toLong() < cursor)
    }
    private fun sameHuman(left: ContentHuman?, right: ContentHuman?): Boolean {
        if (left == null || right == null) return left === right
        return left.rowId == right.rowId && left.segmentId == right.segmentId && left.editVersion == right.editVersion &&
            left.machineRevision == right.machineRevision && left.sourceRevision == right.sourceRevision && left.sourceText == right.sourceText &&
            left.translatedText == right.translatedText && left.reason == right.reason
    }
    private fun sameMachine(left: ContentMachine, right: ContentMachine) = left.segmentId == right.segmentId && left.trackId == right.trackId &&
        left.startMs == right.startMs && left.endMs == right.endMs && left.sourceText == right.sourceText && left.translatedText == right.translatedText &&
        left.revision == right.revision && left.sourceRevision == right.sourceRevision && left.modelProfileVersion == right.modelProfileVersion && left.translationState == right.translationState
    fun sameHistoryPin(loaded: ContentHistory, updated: ContentHistory): Boolean = loaded.sessionId == updated.sessionId && loaded.segmentId == updated.segmentId &&
        loaded.historyPage != null && loaded.historyPage.version == updated.historyPage?.version && loaded.editVersion == updated.editVersion &&
        sameMachine(loaded.machine, updated.machine) && sameHuman(loaded.latestHumanEdit, updated.latestHumanEdit)
    fun history(value: JSONObject, sid: String, seg: String, request: ContentHistoryRequest = ContentHistoryRequest()): ContentHistory {
        envelope(value, sid, seg); val currentMachine = machine(row(value.opt("machine")), sid, seg)
        val page = if (value.has("history_page")) historyPage(row(value.opt("history_page")), request) else null
        require(page != null || (request.historyVersion == null && request.machineAfter == "0" && request.humanAfter == "0" && !value.has("latest_human_edit"))) { "Pinned page requires paged response" }
        val old = rows(value.opt("history"), if (page == null) MAX_HISTORY else page.pageSize)
        val history = ArrayList<ContentRevision>(); var previousId = page?.machineAfter?.toLong() ?: 0L
        for (i in 0 until old.length()) {
            val item = row(old.opt(i)); val rowId = integer(item.opt("id"), 1)
            require(rowId > previousId); previousId = rowId
            history.add(ContentRevision(rowId, machine(item, sid, seg, historyRow = true)))
        }
        val edits = rows(value.opt("human_edits"), if (page == null) MAX_EDITS else page.pageSize)
        val humans = ArrayList<ContentHuman>(); var previousVersion = 0; previousId = page?.humanAfter?.toLong() ?: 0L
        for (i in 0 until edits.length()) {
            val edit = human(row(edits.opt(i)), sid, seg)
            require(edit.rowId > previousId && edit.editVersion > previousVersion)
            require((i == 0 && page != null && page.humanAfter != "0") || edit.editVersion.toLong() == previousVersion.toLong() + 1)
            previousId = edit.rowId; previousVersion = edit.editVersion; humans.add(edit)
        }
        val version = integer(value.opt("edit_version"), 0, Int.MAX_VALUE.toLong()).toInt()
        val latest = if (page == null) { require(version == previousVersion); humans.lastOrNull() } else {
            val raw = required(value, "latest_human_edit"); val last = if (raw === JSONObject.NULL) null else human(row(raw), sid, seg)
            require(version == (last?.editVersion ?: 0))
            require(humans.all { it.editVersion <= version && last != null && it.rowId <= last.rowId })
            for (item in humans) if (last != null && (item.rowId == last.rowId || item.editVersion == version)) require(sameHuman(item, last))
            if (page.humanNext != null) require(last != null && page.humanNext.toLong() < last.rowId)
            if (last == null) require(humans.isEmpty() && page.humanAfter == "0" && page.humanNext == null)
            else {
                require(page.humanAfter.toLong() <= last.rowId)
                if (page.humanNext == null && humans.isNotEmpty()) require(sameHuman(humans.last(), last))
                if (humans.isEmpty()) require(page.humanAfter.toLong() == last.rowId && page.humanNext == null)
            }
            pageCursors(page.machineAfter, page.machineNext, page.machinePrevious, history.map { it.rowId }, page.pageSize)
            pageCursors(page.humanAfter, page.humanNext, page.humanPrevious, humans.map { it.rowId }, page.pageSize)
            last
        }
        return ContentHistory(sid, seg, currentMachine, history, humans, version, page, latest)
    }
    fun patch(loaded: ContentHistory, source: String, translated: String, reason: String): JSONObject {
        require(loaded.editVersion in 0..MAX_EXPECTED_VERSION && (loaded.historyPage != null || loaded.humanEdits.size < MAX_EDITS))
        val patch = JSONObject().put("expected_edit_version", loaded.editVersion)
        if (source != loaded.effectiveSource) patch.put("source_text", humanText(source))
        if (translated != loaded.effectiveTranslation) patch.put("translated_text", humanText(translated))
        require(patch.length() > 1) { "Change a human text field before Save" }
        if (reason != "") patch.put("reason", humanText(reason, MAX_REASON))
        return patch
    }
    fun encodedPatch(loaded: ContentHistory, source: String, translated: String, reason: String): String {
        val body = patch(loaded, source, translated, reason).toString()
        val bytes = body.toByteArray(Charsets.UTF_8)
        try { require(bytes.size <= MAX_REQUEST_BYTES) { "Save exceeds 65536 UTF-8 JSON bytes; shorten draft. No request sent" } }
        finally { bytes.fill(0) }
        return body
    }
    fun saved(value: JSONObject, sid: String, seg: String, expected: Int): ContentHuman {
        envelope(value, sid, seg); require(expected in 0..MAX_EXPECTED_VERSION)
        val version = integer(value.opt("edit_version"), 1, Int.MAX_VALUE.toLong())
        val edit = human(row(value.opt("human_edit")), sid, seg)
        require(version == expected.toLong() + 1 && edit.editVersion.toLong() == version)
        return edit // Complete validated server row only; machine is never replaced by human text.
    }
    fun search(value: JSONObject, sid: String, literal: String, pageOffset: Int): ContentSearchPage {
        session(value, sid, true); query(literal); offset(pageOffset)
        require(string(value, "q") == literal && integer(value.opt("limit"), SEARCH_LIMIT.toLong(), SEARCH_LIMIT.toLong()) == SEARCH_LIMIT.toLong())
        require(integer(value.opt("offset"), 0, MAX_OFFSET.toLong()) == pageOffset.toLong())
        val list = rows(value.opt("segments"), SEARCH_LIMIT); val results = ArrayList<ContentMachine>(); val seen = mutableSetOf<String>()
        for (i in 0 until list.length()) {
            val item = machine(row(list.opt(i)), sid); require(seen.add(item.segmentId)); results.add(item)
        }
        return ContentSearchPage(literal, pageOffset, results) // Replace page, never append partially validated rows.
    }
    // Identical bounded transport for fresh authority snapshots AND content replies. Never generic 1MiB request().
    fun readJSON(response: Response, checkCurrent: () -> Unit): JSONObject {
        fun header(name: String, mandatory: Boolean = false): String? {
            val values = response.headers.values(name); require(values.size <= 1 && (!mandatory || values.size == 1))
            return values.firstOrNull()?.also { require(it.length <= 128 && it.none { ch -> ch == ',' || ch == '\r' || ch == '\n' }) }
        }
        val mime = requireNotNull(header("Content-Type", true)).split(';').map { it.trim().lowercase(java.util.Locale.ROOT) }
        require(mime[0] == "application/json" && mime.size <= 2 && (mime.size == 1 || mime[1] in setOf("charset=utf-8", "charset=\"utf-8\"")))
        require(header("Content-Encoding")?.lowercase(java.util.Locale.ROOT) in listOf(null, "identity"))
        val declared = header("Content-Length")?.let { require(Regex("[0-9]{1,20}").matches(it)); requireNotNull(it.toLongOrNull()).also { n -> require(n <= MAX_BYTES) } }
        val body = requireNotNull(response.body); val reported = body.contentLength(); require(reported in -1..MAX_BYTES.toLong())
        val buffer = ByteArray(MAX_BYTES); val chunk = ByteArray(8192); var count = 0
        try {
            body.byteStream().use { input -> while (true) {
                checkCurrent(); val size = input.read(chunk); checkCurrent(); if (size < 0) break
                require(size <= MAX_BYTES - count); System.arraycopy(chunk, 0, buffer, count, size); count += size
            } }
            require(declared == null || declared == count.toLong()); require(reported == -1L || reported == count.toLong()); checkCurrent()
            val decoder = Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT)
            val decoded = decoder.decode(ByteBuffer.wrap(buffer, 0, count))
            try {
                val tokener = JSONTokener(decoded.toString()); val value = tokener.nextValue()
                require(value is JSONObject && tokener.nextClean() == '\u0000'); checkCurrent(); return value
            } finally { if (decoded.hasArray()) decoded.array().fill('\u0000') }
        } finally { buffer.fill(0); chunk.fill(0) }
        // Best-effort byte/char wipe only: immutable JSON/String/IME/runtime copies cannot be guaranteed zeroed.
    }
}
