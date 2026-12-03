package local.cantonese.caption

import okhttp3.Call
import okhttp3.Response
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.util.Locale
import java.util.UUID
import java.util.concurrent.atomic.AtomicBoolean

// Stop-first NEW TRACK admission only; never a source/stream or caption-session version.
class CaptureGateDocument internal constructor(val sessionId: String, val paused: Boolean, val version: Long,
    val scope: String, val requiresExplicitStart: Boolean, val appliesAfterAllTracksEnded: Boolean)
class CaptureGateLoaded internal constructor(val tenantId: String, val document: CaptureGateDocument,
    internal val deadline: Long = android.os.SystemClock.elapsedRealtime() + 300_000L)
class CaptureGateAccess internal constructor(val tenantId: String, val sessionId: String, val read: Boolean,
    val control: Boolean, val expiresAt: Double?, val state: String, val completed: Boolean, val allTracksEnded: Boolean,
    private val observedAt: Long = android.os.SystemClock.elapsedRealtime()) {
    fun readable(now: Double = System.currentTimeMillis() / 1000.0) = read && control && (expiresAt == null || now < expiresAt)
    fun fresh() = android.os.SystemClock.elapsedRealtime() - observedAt in 0..15_000L
    fun writable() = readable() && fresh() && state == "idle" && !completed && allTracksEnded
    fun deadline(): Long {
        val expiryRemaining = expiresAt?.let { ((it - System.currentTimeMillis() / 1000.0) * 1000.0).coerceIn(0.0, 300_000.0).toLong() } ?: 300_000L
        return android.os.SystemClock.elapsedRealtime() + minOf(300_000L, expiryRemaining)
    }
}
class CaptureGateMutation internal constructor(internal val loaded: CaptureGateLoaded, val paused: Boolean,
    val expectedVersion: Long, internal val body: ByteArray)
class CaptureGateOperation internal constructor(val tenantId: String, val sessionId: String,
    val saving: Boolean, internal val loaded: CaptureGateLoaded?) {
    internal val nonce = UUID.randomUUID()
    val cancelled = AtomicBoolean(false)
    private var call: Call? = null
    @Synchronized internal fun attach(value: Call) { check(!cancelled.get()); call = value }
    @Synchronized internal fun detach(value: Call) { if (call === value) call = null }
    fun cancel() { cancelled.set(true); synchronized(this) { call?.cancel(); call = null } }
}
enum class CaptureGateError { UNAVAILABLE, BUSY, CONFLICT, RELOAD_REQUIRED, FORBIDDEN, EXPIRED, LOGIN_REQUIRED }
class CaptureGateFailure(val kind: CaptureGateError) : IllegalStateException("Capture gate unavailable") {
    internal var credential: Long? = null
    internal var clearedCredential: Long? = null
    internal var generation: Long? = null
    internal var clearedGeneration: Long? = null
    internal var tenantId: String? = null
    internal var sessionId: String? = null
}
class NativeGateTicket internal constructor(val api: NativeApi, internal val epoch: Long, internal val generation: Long,
    internal val credential: Long, internal val serial: Long, val operation: CaptureGateOperation)
class NativeGateView internal constructor(internal val api: NativeApi?, internal val epoch: Long,
    internal val generation: Long?, internal val credential: Long?, val tenantId: String?, val sessionId: String?,
    val available: Boolean) {
    fun sameIdentity(other: NativeGateView) = api === other.api && epoch == other.epoch && generation == other.generation &&
        credential == other.credential && tenantId == other.tenantId && sessionId == other.sessionId
}

object CaptureGate {
    const val MAX_BYTES = 128 * 1024
    const val MAX_REQUEST_BYTES = 4096
    const val MAX_SAFE_INTEGER = 9007199254740991L
    const val MAX_EXPECTED_VERSION = MAX_SAFE_INTEGER - 1
    private val keys = setOf("session_id", "paused", "version", "scope", "requires_explicit_start", "applies_after_all_tracks_ended")
    fun id(value: Any?): String { require(value is String && Regex("[A-Za-z0-9_-]{1,128}").matches(value)); return value }
    private fun integer(value: Any?, maximum: Long = MAX_SAFE_INTEGER): Long {
        require(value is Int || value is Long) { "Actual integer required" }
        return (value as Number).toLong().also { require(it in 0..maximum) }
    }
    private fun flag(value: Any?): Boolean { require(value is Boolean) { "Actual boolean required" }; return value }
    fun document(value: JSONObject, sid: String): CaptureGateDocument {
        require(value.keys().asSequence().toSet() == keys)
        val session = id(value.opt("session_id")); require(session == id(sid))
        val paused = flag(value.opt("paused")); val version = integer(value.opt("version"))
        val scope = value.opt("scope"); require(scope is String && scope == "new_tracks_only")
        val explicit = flag(value.opt("requires_explicit_start")); val ended = flag(value.opt("applies_after_all_tracks_ended"))
        require(explicit && ended)
        return CaptureGateDocument(session, paused, version, scope, explicit, ended)
    }
    // Ordinary selected-session snapshots provide hints only; no gate GET or owner-only projection.
    fun access(value: JSONObject, tenant: String, sid: String): CaptureGateAccess {
        id(tenant); require(id(value.opt("id")) == id(sid))
        if (value.has("tenant_id")) require(id(value.opt("tenant_id")) == tenant) // Redacted omission allowed, PRESENT mismatch denied.
        val permissions = value.opt("permissions"); require(permissions is JSONObject)
        val read = flag(permissions.opt("read")); val control = flag(permissions.opt("control"))
        require(value.has("expires_at")); val raw = value.opt("expires_at")
        val expires = if (raw === JSONObject.NULL) null else {
            require(raw is Number)
            raw.toDouble().also { require(it.isFinite() && it >= 0 && it <= MAX_SAFE_INTEGER.toDouble()) }
        }
        val state = value.opt("state"); require(state is String && state in setOf("idle", "live", "draining"))
        val completed = flag(value.opt("completed")); val tracks = value.opt("tracks")
        require(tracks is JSONArray && tracks.length() <= 200)
        val seen = mutableSetOf<String>(); var ended = true
        for (i in 0 until tracks.length()) {
            val track = tracks.opt(i); require(track is JSONObject && seen.add(id(track.opt("id"))))
            if (track.has("session_id")) require(id(track.opt("session_id")) == sid)
            val status = track.opt("state"); require(status is String && status in setOf("created", "active", "draining", "ended"))
            ended = ended && status == "ended"
        }
        return CaptureGateAccess(tenant, sid, read, control, expires, state, completed, ended)
    }
    fun mutation(loaded: CaptureGateLoaded, paused: Boolean, confirmed: Boolean): CaptureGateMutation {
        require(confirmed && paused != loaded.document.paused && loaded.document.version <= MAX_EXPECTED_VERSION)
        val body = JSONObject().put("expected_version", loaded.document.version).put("paused", paused).put("confirmed", true)
            .toString().toByteArray(Charsets.UTF_8)
        require(body.size <= MAX_REQUEST_BYTES)
        return CaptureGateMutation(loaded, paused, loaded.document.version, body)
    }
    fun saved(value: JSONObject, mutation: CaptureGateMutation, sid: String): CaptureGateDocument {
        val receipt = document(value, sid)
        require(receipt.version == mutation.expectedVersion + 1 && receipt.paused == mutation.paused)
        return receipt
    }
    fun message(error: CaptureGateError): String = when (error) {
        CaptureGateError.UNAVAILABLE -> "Gate request unconfirmed; explicit Load required. No automatic retry"
        CaptureGateError.BUSY -> "Stop all sources and wait for other account operations"
        CaptureGateError.CONFLICT -> "409 conflict: loaded version retained; Save blocked until explicit Load"
        CaptureGateError.RELOAD_REQUIRED -> "Save blocked until explicit Load"
        CaptureGateError.FORBIDDEN -> "Gate read/control unavailable; private selection cleared"
        CaptureGateError.EXPIRED -> "Session unavailable or expired; private selection cleared"
        CaptureGateError.LOGIN_REQUIRED -> "Login required; private account memory cleared"
    }
    // Dedicated bounded stream; do not call the generic 1MiB transport/parser or read error bodies.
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
