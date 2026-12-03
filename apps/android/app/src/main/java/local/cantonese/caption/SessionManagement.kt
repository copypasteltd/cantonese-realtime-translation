package local.cantonese.caption

import okhttp3.Call
import okhttp3.Response
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.text.Normalizer
import java.util.Collections
import java.util.Locale
import java.util.UUID
import java.util.concurrent.atomic.AtomicBoolean

// Detached card models. No generated string representation containing private terms or user IDs.
enum class ManagementCard(val path: String) { ROLES("/roles"), GLOSSARY("/glossary"), RETENTION("/retention") }
enum class SessionRole(val wire: String) { VIEWER("viewer"), COLLECTOR("collector"), CONTROLLER("controller") }
enum class GlossaryMode { INHERIT, OVERRIDE }
interface ManagementDocument { val card: ManagementCard }
class ManagementRole(val userId: String, val role: SessionRole, val revoked: Boolean, val version: Long)
class ManagementRoles(rows: List<ManagementRole>, val page: RolePages? = null) : ManagementDocument {
    override val card = ManagementCard.ROLES
    val rows: List<ManagementRole> = Collections.unmodifiableList(ArrayList(rows))
}
class ManagementTerm(val source: String, val target: String)
class ManagementGlossary(val version: Long, entries: List<ManagementTerm>?, val contentHash: String,
    val overrideEnabled: Boolean, val effectiveVersion: String, effective: List<ManagementTerm>, val effectiveHash: String,
    val appliesTo: String) : ManagementDocument {
    override val card = ManagementCard.GLOSSARY
    val entries: List<ManagementTerm>? = entries?.let { Collections.unmodifiableList(ArrayList(it)) }
    val effectiveEntries: List<ManagementTerm> = Collections.unmodifiableList(ArrayList(effective))
}
class ManagementRetention(val sessionId: String, val days: Int, val expiresAt: Double?, val version: Long,
    val completed: Boolean, val exists: Boolean, val expired: Boolean, val blocked: Boolean, val accessible: Boolean) : ManagementDocument {
    override val card = ManagementCard.RETENTION
    fun contentExpired(now: Double = System.currentTimeMillis() / 1000.0) = expired || (expiresAt != null && now >= expiresAt)
}
class ManagementAccess(val read: Boolean, val owner: Boolean, val expiresAt: Double?, val state: String,
    val completed: Boolean, val allTracksEnded: Boolean) {
    fun readable(now: Double = System.currentTimeMillis() / 1000.0) = read && owner && (expiresAt == null || now < expiresAt)
    fun writable(card: ManagementCard) = readable() && state == "idle" && allTracksEnded && (card != ManagementCard.GLOSSARY || !completed)
}
class ManagementLoaded internal constructor(val tenantId: String, val sessionId: String, val document: ManagementDocument,
    internal val deadline: Long = android.os.SystemClock.elapsedRealtime() + 300_000L)
class ManagementMutation internal constructor(val card: ManagementCard, internal val body: String,
    internal val expectedVersion: Long, internal val userId: String? = null, internal val role: SessionRole? = null,
    internal val revoked: Boolean? = null, internal val entries: List<ManagementTerm>? = null, internal val days: Int? = null)
class ManagementOperation internal constructor(val card: ManagementCard, val tenantId: String, val sessionId: String,
    val saving: Boolean, loaded: ManagementLoaded?, internal val rolePage: RolePageRequest? = null) {
    @Volatile internal var loaded: ManagementLoaded? = loaded
        private set
    internal fun releaseLoaded() { loaded = null } // Do not retain the prior page after successful replacement.
    internal val nonce = UUID.randomUUID()
    val cancelled = AtomicBoolean(false)
    private var call: Call? = null
    @Synchronized internal fun attach(value: Call) { check(!cancelled.get()); call = value }
    @Synchronized internal fun detach(value: Call) { if (call === value) call = null }
    fun cancel() { cancelled.set(true); synchronized(this) { call?.cancel(); call = null } }
}
class NativeManagementTicket internal constructor(internal val scope: NativeScope, internal val serial: Long,
    val operation: ManagementOperation) { val api get() = scope.api; internal var authorityStatus: Int? = null }
class NativeManagementView internal constructor(internal val api: NativeApi?, val epoch: Long, val generation: Long?,
    val tenantId: String?, val sessionId: String?, val available: Boolean) {
    fun sameIdentity(other: NativeManagementView) = api === other.api && epoch == other.epoch && generation == other.generation &&
        tenantId == other.tenantId && sessionId == other.sessionId
}

object SessionManagement {
    const val MAX_BYTES = 1024 * 1024
    const val MAX_REQUEST_BYTES = 65536
    const val MAX_SAFE_INTEGER = 9007199254740991L
    const val MAX_EXPECTED_VERSION = MAX_SAFE_INTEGER - 1
    private fun row(value: Any?): JSONObject { require(value is JSONObject); return value }
    private fun rows(value: Any?, maximum: Int): JSONArray { require(value is JSONArray && value.length() <= maximum); return value }
    fun id(value: Any?): String { require(value is String && Regex("[A-Za-z0-9_-]{1,128}").matches(value)); return value }
    private fun integer(value: Any?, minimum: Long = 0, maximum: Long = MAX_SAFE_INTEGER): Long {
        require(value is Int || value is Long) { "Actual integer required" }
        val number = (value as Number).toLong(); require(number in minimum..maximum); return number
    }
    private fun flag(value: Any?): Boolean { require(value is Boolean) { "Actual boolean required" }; return value }
    private fun hash(value: Any?): String { require(value is String && Regex("[0-9a-f]{64}").matches(value)); return value }
    private fun expiry(value: JSONObject): Double? {
        require(value.has("expires_at")); val raw = value.opt("expires_at")
        if (raw === JSONObject.NULL) return null
        require(raw is Number); return raw.toDouble().also { require(it.isFinite()) }
    }
    private fun role(value: Any?): SessionRole { require(value is String); return requireNotNull(SessionRole.values().find { it.wire == value }) }
    private fun roleRow(value: Any?, posted: Boolean): ManagementRole {
        val item = row(value)
        val revoked = if (posted) flag(item.opt("revoked")) else integer(item.opt("revoked"), 0, 1) == 1L
        return ManagementRole(id(item.opt("user_id")), role(item.opt("role")), revoked, integer(item.opt("version"), 1))
    }
    internal fun rolePage(value: JSONObject, tenant: String, sid: String, request: RolePageRequest): ManagementRoles =
        RolePages.parse(value, tenant, sid, request)
    // Legacy unpaged 200-row parser is retained for source compatibility; the actual roles load uses rolePage.
    fun roles(value: JSONObject): ManagementRoles {
        val list = rows(value.opt("roles"), 200); val seen = mutableSetOf<String>(); val result = ArrayList<ManagementRole>()
        for (i in 0 until list.length()) {
            val item = roleRow(list.opt(i), false); require(seen.add(item.userId + ":" + item.role.wire)); result.add(item)
        }
        return ManagementRoles(result)
    }
    private fun term(value: Any?): String {
        require(value is String && value.codePointCount(0, value.length) in 1..80)
        val normal = Normalizer.normalize(value, Normalizer.Form.NFKC)
        require(normal.codePointCount(0, normal.length) <= 80 && normal.any { !Character.isWhitespace(it) && !Character.isSpaceChar(it) })
        var offset = 0
        while (offset < value.length) {
            val point = value.codePointAt(offset); val type = Character.getType(point)
            require(type !in setOf(Character.CONTROL.toInt(), Character.FORMAT.toInt(), Character.SURROGATE.toInt(),
                Character.LINE_SEPARATOR.toInt(), Character.PARAGRAPH_SEPARATOR.toInt()))
            offset += Character.charCount(point)
        }
        return value // Normalize for validation only; preserve original spelling.
    }
    fun validateTerms(entries: List<ManagementTerm>): List<ManagementTerm> {
        require(entries.size <= 50); var total = 0; val seen = mutableSetOf<String>()
        for (entry in entries) {
            term(entry.source); term(entry.target)
            val normal = Normalizer.normalize(entry.source, Normalizer.Form.NFKC).trim { Character.isWhitespace(it) || Character.isSpaceChar(it) }
            // ASCII collision check only. Native lowercase is NOT full Unicode casefold; server resolves all Unicode collisions.
            if (normal.all { it.code <= 127 }) require(seen.add(normal.lowercase(Locale.ROOT)))
            total += entry.source.codePointCount(0, entry.source.length) + entry.target.codePointCount(0, entry.target.length)
            require(total <= 4000)
        }
        return entries.toList()
    }
    private fun terms(value: Any?): List<ManagementTerm> {
        val list = rows(value, 50); val entries = ArrayList<ManagementTerm>()
        for (i in 0 until list.length()) {
            val entry = row(list.opt(i)); require(entry.length() == 2 && entry.has("source") && entry.has("target"))
            entries.add(ManagementTerm(term(entry.opt("source")), term(entry.opt("target"))))
        }
        return validateTerms(entries)
    }
    fun parseGlossaryText(text: String): List<ManagementTerm> {
        if (text.isEmpty()) return emptyList()
        require(text.length <= MAX_REQUEST_BYTES)
        return validateTerms(text.split('\n').map { line ->
            require(line.count { it == '\t' } == 1)
            val split = line.indexOf('\t'); ManagementTerm(line.substring(0, split), line.substring(split + 1))
        })
    }
    fun formatGlossaryText(entries: List<ManagementTerm>) = entries.joinToString("\n") { it.source + "\t" + it.target }
    private fun sameTerms(left: List<ManagementTerm>?, right: List<ManagementTerm>?): Boolean =
        if (left == null || right == null) left == null && right == null else left.size == right.size && left.indices.all {
            left[it].source == right[it].source && left[it].target == right[it].target }
    fun glossary(value: JSONObject): ManagementGlossary {
        val version = integer(value.opt("version")); require(value.has("entries"))
        val entries = if (value.opt("entries") === JSONObject.NULL) null else terms(value.opt("entries"))
        val overriding = flag(value.opt("override")); require(overriding == (entries != null))
        val digest = hash(value.opt("content_hash")); val effective = row(value.opt("effective"))
        val effectiveVersion = effective.opt("version"); require(effectiveVersion is String)
        val match = requireNotNull(Regex("tenant(0|[1-9][0-9]{0,15})/session(0|[1-9][0-9]{0,15})").matchEntire(effectiveVersion))
        val tenantVersion = match.groupValues[1].toLong(); val sessionVersion = match.groupValues[2].toLong()
        require(tenantVersion <= MAX_SAFE_INTEGER && sessionVersion == version)
        val effectiveEntries = terms(effective.opt("entries")); val effectiveHash = hash(effective.opt("content_hash"))
        if (overriding) require(sameTerms(entries, effectiveEntries) && digest == effectiveHash)
        require(value.opt("applies_to") == "future_segments")
        return ManagementGlossary(version, entries, digest, overriding, effectiveVersion, effectiveEntries, effectiveHash, "future_segments")
        // Hashes are syntax checked only, never treated as proof of authenticity or locally recomputed canonical digests.
    }
    fun retention(value: JSONObject, sid: String): ManagementRetention {
        require(id(value.opt("session_id")) == id(sid))
        val days = integer(value.opt("retention_days"), 0, 365).toInt(); val version = integer(value.opt("version"), 1)
        val completed = flag(value.opt("completed")); val exists = flag(value.opt("exists")); val expired = flag(value.opt("expired"))
        val blocked = flag(value.opt("blocked")); val accessible = flag(value.opt("accessible")); val expires = expiry(value)
        require(exists && accessible == (!expired && !blocked) && (!expired || expires != null))
        require(flag(value.opt("original_audio_stored")) == false && value.opt("deletion_scope") == "local_sqlite_content")
        val contracts = rows(value.opt("needs_contract"), 4); val names = (0 until contracts.length()).map { contracts.opt(it) }
        require(names.size == 4 && names.toSet() == setOf("database_backups", "exported_files", "object_storage", "physical_sqlite_erasure"))
        return ManagementRetention(sid, days, expires, version, completed, exists, expired, blocked, accessible)
    }
    fun ownerRead(value: JSONObject, tenant: String, sid: String): Boolean {
        require(id(value.opt("id")) == id(sid)); id(tenant)
        if (value.has("tenant_id")) require(id(value.opt("tenant_id")) == tenant)
        val permissions = row(value.opt("permissions")); val read = flag(permissions.opt("read")); val owner = flag(permissions.opt("owner"))
        return read && owner
    }
    fun access(value: JSONObject, tenant: String, sid: String): ManagementAccess {
        val allowed = ownerRead(value, tenant, sid); val state = value.opt("state")
        require(state is String && state in setOf("idle", "live", "draining"))
        val completed = flag(value.opt("completed")); val expires = expiry(value)
        val tracks = rows(value.opt("tracks"), 200); val seen = mutableSetOf<String>(); var ended = true
        for (i in 0 until tracks.length()) {
            val track = row(tracks.opt(i)); require(seen.add(id(track.opt("id"))))
            if (track.has("session_id")) require(id(track.opt("session_id")) == sid)
            val trackState = track.opt("state"); require(trackState is String && trackState in setOf("created", "active", "draining", "ended"))
            ended = ended && trackState == "ended"
        }
        return ManagementAccess(allowed, allowed, expires, state, completed, ended)
    }
    fun parseRetentionDays(text: String): Int {
        require(Regex("0|[1-9][0-9]{0,2}").matches(text)); return text.toInt().also { require(it in 0..365) }
    }
    private fun encoded(value: JSONObject): String {
        val body = value.toString(); val bytes = body.toByteArray(Charsets.UTF_8)
        try { require(bytes.size <= MAX_REQUEST_BYTES) } finally { bytes.fill(0) }; return body
    }
    fun roleMutation(loaded: ManagementRoles, userId: String, role: SessionRole, revoked: Boolean, confirmed: Boolean): ManagementMutation {
        id(userId); require(confirmed)
        val version = loaded.rows.find { it.userId == userId && it.role == role }?.version ?: 0L
        require(version <= MAX_EXPECTED_VERSION)
        return ManagementMutation(ManagementCard.ROLES, encoded(JSONObject().put("user_id", userId).put("role", role.wire)
            .put("revoked", revoked).put("expected_version", version)), version, userId, role, revoked)
    }
    fun glossaryMutation(loaded: ManagementGlossary, mode: GlossaryMode, text: String): ManagementMutation {
        require(loaded.version <= MAX_EXPECTED_VERSION)
        val entries = if (mode == GlossaryMode.INHERIT) null else parseGlossaryText(text)
        val array = entries?.let { list -> JSONArray().also { a -> list.forEach { a.put(JSONObject().put("source", it.source).put("target", it.target)) } } }
        return ManagementMutation(ManagementCard.GLOSSARY, encoded(JSONObject().put("entries", array ?: JSONObject.NULL)
            .put("expected_version", loaded.version).put("allow_active", false)), loaded.version, entries = entries)
    }
    fun retentionMutation(loaded: ManagementRetention, text: String): ManagementMutation {
        val days = parseRetentionDays(text); require(loaded.version <= MAX_EXPECTED_VERSION)
        return ManagementMutation(ManagementCard.RETENTION, encoded(JSONObject().put("retention_days", days)
            .put("expected_version", loaded.version)), loaded.version, days = days)
    }
    fun saved(value: JSONObject, mutation: ManagementMutation, sid: String): ManagementDocument = when (mutation.card) {
        ManagementCard.ROLES -> {
            val role = roleRow(value.opt("role"), true)
            require(role.version == mutation.expectedVersion + 1 && role.userId == mutation.userId && role.role == mutation.role && role.revoked == mutation.revoked)
            ManagementRoles(listOf(role))
        }
        ManagementCard.GLOSSARY -> glossary(value).also { require(it.version == mutation.expectedVersion + 1 && sameTerms(it.entries, mutation.entries)) }
        ManagementCard.RETENTION -> retention(value, sid).also { require(it.version == mutation.expectedVersion + 1 && it.days == mutation.days) }
    }
    // Dedicated 1MiB reader for both authority snapshots and management documents.
    fun readJSON(response: Response, checkCurrent: () -> Unit): JSONObject {
        fun header(name: String, mandatory: Boolean = false): String? {
            val values = response.headers.values(name); require(values.size <= 1 && (!mandatory || values.size == 1))
            return values.firstOrNull()?.also { require(it.length <= 128 && it.none { ch -> ch == ',' || ch == '\r' || ch == '\n' }) }
        }
        val mime = requireNotNull(header("Content-Type", true)).split(';').map { it.trim().lowercase(Locale.ROOT) }
        require(mime[0] == "application/json" && mime.size <= 2 && (mime.size == 1 || mime[1] in setOf("charset=utf-8", "charset=\"utf-8\"")))
        require(header("Content-Encoding")?.lowercase(Locale.ROOT) in listOf(null, "identity"))
        val declared = header("Content-Length")?.let {
            require(Regex("0|[1-9][0-9]{0,15}").matches(it)); requireNotNull(it.toLongOrNull()).also { n -> require(n <= MAX_BYTES) }
        }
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
    }
}
