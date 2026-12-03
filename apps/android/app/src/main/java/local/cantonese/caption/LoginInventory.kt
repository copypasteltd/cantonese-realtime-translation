package local.cantonese.caption

import okhttp3.Call
import okhttp3.Response
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.util.Collections
import java.util.Locale
import java.util.UUID
import java.util.concurrent.atomic.AtomicBoolean

// Public credential metadata only. A login ID is neither an auth token nor an attested physical device.
class LoginRow(val loginId: String, val kind: String, val createdAt: Double?, val expiresAt: Double, val isCurrent: Boolean)
class LoginPage(rows: List<LoginRow>, val nextAfter: String?) {
    val rows: List<LoginRow> = Collections.unmodifiableList(ArrayList(rows))
}
class LoginLoaded internal constructor(val page: LoginPage,
    internal val deadline: Long = android.os.SystemClock.elapsedRealtime() + 300_000L)
class LoginRevocation(val loginId: String, val requiresLogin: Boolean, val revokedTracks: Long) {
    // Only the API producer sets this after validating a 200 and clearing the captured credential.
    internal var clearedCredentialGeneration: Long? = null
}
enum class LoginError { FAILED, CANCELLED, REQUIRED, INVALID_REQUEST, INVALID_RESPONSE, TOO_LARGE, TIMEOUT, CONFLICT, NOT_FOUND, WRONG_PASSWORD, RELOAD_REQUIRED }
class LoginFailure(val kind: LoginError) : IllegalStateException("Login inventory request failed") {
    internal var clearedCredentialGeneration: Long? = null
}
class LoginOperation internal constructor(val after: String?, val revoking: Boolean,
    internal val loaded: LoginLoaded?, val target: LoginRow?) {
    internal val nonce = UUID.randomUUID()
    val cancelled = AtomicBoolean(false)
    private var call: Call? = null
    @Synchronized internal fun attach(value: Call) { check(!cancelled.get()); call = value }
    @Synchronized internal fun detach(value: Call) { if (call === value) call = null }
    fun cancel() { cancelled.set(true); synchronized(this) { call?.cancel(); call = null } }
}
// Account ticket deliberately has no caption NativeScope, tenant, SID, content or password.
class NativeLoginTicket internal constructor(val api: NativeApi, internal val credential: Long,
    internal val serial: Long, val operation: LoginOperation)
class NativeLoginView internal constructor(internal val api: NativeApi?, val credential: Long?, val available: Boolean) {
    fun sameIdentity(other: NativeLoginView) = api === other.api && credential == other.credential
}

object LoginInventory {
    const val PAGE_SIZE = 50
    const val MAX_BYTES = 256 * 1024
    const val MAX_REQUEST_BYTES = 65536
    const val MAX_SAFE_INTEGER = 9007199254740991L
    private val pageKeys = setOf("logins", "limit", "next_after", "scope", "device_identity")
    private val rowKeys = setOf("login_id", "kind", "created_at", "expires_at", "is_current")
    private val receiptKeys = setOf("ok", "revoked_login_id", "requires_login", "revoked_tracks", "scope")
    private fun exact(value: JSONObject, keys: Set<String>) { require(value.keys().asSequence().toSet() == keys) }
    fun id(value: Any?): String {
        require(value is String && Regex("[A-Za-z0-9_-]{1,128}").matches(value)); return value
    }
    private fun integer(value: Any?, maximum: Long = MAX_SAFE_INTEGER): Long {
        require(value is Int || value is Long); return (value as Number).toLong().also { require(it in 0..maximum) }
    }
    private fun flag(value: Any?): Boolean { require(value is Boolean); return value }
    private fun time(value: Any?, positive: Boolean = true): Double {
        require(value is Number); return value.toDouble().also { require(it.isFinite() && (!positive || it > 0) && it <= 253402300799.0) }
    }
    fun page(value: JSONObject, after: String?): LoginPage {
        after?.let { id(it) }; exact(value, pageKeys)
        require(value.opt("scope") == "account_credentials" && value.opt("device_identity") == "not_attested")
        require(integer(value.opt("limit"), PAGE_SIZE.toLong()) == PAGE_SIZE.toLong())
        val rows = value.opt("logins"); require(rows is JSONArray && rows.length() <= PAGE_SIZE)
        val result = ArrayList<LoginRow>(); val seen = mutableSetOf<String>(); var currentCount = 0; var previous = after
        for (i in 0 until rows.length()) {
            val row = rows.opt(i); require(row is JSONObject); exact(row, rowKeys)
            val loginId = id(row.opt("login_id")); require(seen.add(loginId) && (previous == null || loginId > previous!!)); previous = loginId
            val kind = row.opt("kind"); require(kind is String && kind in setOf("cookie", "bearer"))
            val expires = time(row.opt("expires_at"))
            val created = if (row.opt("created_at") === JSONObject.NULL) null else time(row.opt("created_at"), false)
            require(created == null || created <= expires)
            val isCurrent = flag(row.opt("is_current")); if (isCurrent) currentCount += 1; require(currentCount <= 1)
            result.add(LoginRow(loginId, kind, created, expires, isCurrent))
        }
        val next = if (value.opt("next_after") === JSONObject.NULL) null else id(value.opt("next_after"))
        require(next == null || (result.size == PAGE_SIZE && next == result.last().loginId))
        return LoginPage(result, next)
    }
    fun revocation(value: JSONObject, target: LoginRow): LoginRevocation {
        exact(value, receiptKeys); require(flag(value.opt("ok")))
        require(id(value.opt("revoked_login_id")) == target.loginId && value.opt("scope") == "selected_credential_only")
        val requiresLogin = flag(value.opt("requires_login")); require(requiresLogin == target.isCurrent)
        return LoginRevocation(target.loginId, requiresLogin, integer(value.opt("revoked_tracks")))
    }
    fun password(value: String): String {
        require(value.codePointCount(0, value.length) in 1..1024)
        var offset = 0; var nonblank = false
        while (offset < value.length) {
            val point = value.codePointAt(offset); val type = Character.getType(point)
            require(type != Character.CONTROL.toInt() && type != Character.SURROGATE.toInt())
            if (!Character.isWhitespace(point) && !Character.isSpaceChar(point)) nonblank = true
            offset += Character.charCount(point)
        }
        require(nonblank)
        val bytes = value.toByteArray(Charsets.UTF_8)
        try { require(bytes.size <= 4096) } finally { bytes.fill(0) }
        return value // Literal spelling; no trim, normalization or case conversion.
    }
    // Transport payload is short lived; never retained by a model, ticket, retry or error.
    fun revokeBody(loaded: LoginLoaded, target: LoginRow, secret: String, confirmed: Boolean): ByteArray {
        require(confirmed && loaded.page.rows.any { it === target }); id(target.loginId); password(secret)
        val bytes = JSONObject().put("login_id", target.loginId).put("current_password", secret).put("confirmed", true)
            .toString().toByteArray(Charsets.UTF_8)
        if (bytes.size > MAX_REQUEST_BYTES) { bytes.fill(0); throw LoginFailure(LoginError.TOO_LARGE) }
        return bytes
    }
    fun validateRevokeBody(bytes: ByteArray, loaded: LoginLoaded, target: LoginRow) {
        require(bytes.size <= MAX_REQUEST_BYTES && loaded.page.rows.any { it === target })
        val decoder = Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT)
        val decoded = decoder.decode(ByteBuffer.wrap(bytes))
        try {
            val tokener = JSONTokener(decoded.toString()); val value = tokener.nextValue()
            require(value is JSONObject && tokener.nextClean() == '\u0000'); exact(value, setOf("login_id", "current_password", "confirmed"))
            require(id(value.opt("login_id")) == target.loginId && flag(value.opt("confirmed")))
            val secret = value.opt("current_password"); require(secret is String); password(secret)
        } finally { if (decoded.hasArray()) decoded.array().fill('\u0000') }
    }
    fun message(error: LoginError): String = when (error) {
        LoginError.WRONG_PASSWORD -> "Current password incorrect; account kept. Explicit Refresh required"
        LoginError.NOT_FOUND -> "Selected credential no longer available. Explicit Refresh required"
        LoginError.CONFLICT -> "Account security changed; revocation blocked until explicit Refresh"
        LoginError.REQUIRED -> "Login required; private account memory cleared"
        LoginError.INVALID_REQUEST -> "Invalid selection, confirmation or password; no request sent"
        LoginError.INVALID_RESPONSE -> "Invalid login response; explicit Refresh required"
        LoginError.TOO_LARGE -> "Login response or request exceeds its size limit; explicit Refresh required"
        LoginError.TIMEOUT -> "Request timed out; revocation may have committed. Explicit Refresh required"
        LoginError.CANCELLED -> "Cancelled; a submitted revocation may have committed. Explicit Refresh required"
        LoginError.RELOAD_REQUIRED -> "Explicit Refresh required before revoking a credential"
        LoginError.FAILED -> "Request unconfirmed; revocation may have committed. Explicit Refresh required"
    }
    // Dedicated 256KiB streaming JSON reader. No error response body is read or reported.
    fun readJSON(response: Response, checkCredential: () -> Unit): JSONObject {
        fun header(name: String, mandatory: Boolean = false): String? {
            val values = response.headers.values(name); require(values.size <= 1 && (!mandatory || values.size == 1))
            return values.firstOrNull()?.also { require(it.length <= 128 && it.none { ch -> ch == ',' || ch == '\r' || ch == '\n' }) }
        }
        val mime = requireNotNull(header("Content-Type", true)).split(';').map { it.trim().lowercase(Locale.ROOT) }
        require(mime[0] == "application/json" && mime.size <= 2 && (mime.size == 1 || mime[1] in setOf("charset=utf-8", "charset=\"utf-8\"")))
        require(header("Content-Encoding")?.lowercase(Locale.ROOT) in listOf(null, "identity"))
        val declared = header("Content-Length")?.let {
            require(Regex("0|[1-9][0-9]{0,15}").matches(it)); requireNotNull(it.toLongOrNull()).also { n ->
                if (n > MAX_BYTES) throw LoginFailure(LoginError.TOO_LARGE)
            }
        }
        val body = requireNotNull(response.body); val reported = body.contentLength()
        require(reported >= -1); if (reported > MAX_BYTES) throw LoginFailure(LoginError.TOO_LARGE)
        val buffer = ByteArray(MAX_BYTES); val chunk = ByteArray(8192); var count = 0
        try {
            body.byteStream().use { input -> while (true) {
                checkCredential(); val size = input.read(chunk); checkCredential(); if (size < 0) break
                if (size > MAX_BYTES - count) throw LoginFailure(LoginError.TOO_LARGE)
                System.arraycopy(chunk, 0, buffer, count, size); count += size
            } }
            require(declared == null || declared == count.toLong()); require(reported == -1L || reported == count.toLong()); checkCredential()
            val decoder = Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT)
            val decoded = decoder.decode(ByteBuffer.wrap(buffer, 0, count))
            try {
                val tokener = JSONTokener(decoded.toString()); val value = tokener.nextValue()
                require(value is JSONObject && tokener.nextClean() == '\u0000'); checkCredential(); return value
            } finally { if (decoded.hasArray()) decoded.array().fill('\u0000') }
        } finally { buffer.fill(0); chunk.fill(0) }
    }
}
