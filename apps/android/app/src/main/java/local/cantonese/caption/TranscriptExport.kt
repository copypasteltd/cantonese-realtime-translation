package local.cantonese.caption

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import okhttp3.Headers
import okhttp3.Response
import java.io.OutputStream
import java.nio.ByteBuffer
import java.nio.CharBuffer
import java.nio.charset.CodingErrorAction
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.atomic.AtomicBoolean

// Closed options, not user-provided query strings or server filenames. No cross-app dependency.
enum class TranscriptFormat(val query: String, val mime: String) {
    TXT("txt", "text/plain"), JSON("json", "application/json"),
    SRT("srt", "application/x-subrip"), VTT("vtt", "text/vtt")
}
enum class TranscriptEdition(val query: String) { MACHINE("machine"), REVIEWED("reviewed") }

object TranscriptExport {
    const val MAX_BYTES = 8 * 1024 * 1024
    class ResponseHeaders(val resultVersion: String, val length: Long?)
    private fun one(headers: Headers, name: String, maximum: Int, required: Boolean = true): String? {
        val values = headers.values(name)
        require(values.size <= 1 && (!required || values.size == 1)) { "Invalid export headers" }
        return values.firstOrNull()?.also {
            require(it.length <= maximum && it.none { c -> c == ',' || c == '\r' || c == '\n' }) { "Invalid export headers" }
        }
    }
    fun length(headers: Headers, maximum: Int): Long? = one(headers, "Content-Length", 20, false)?.let { raw ->
        require(raw.isNotEmpty() && raw.all { it in '0'..'9' }) { "Invalid export length" }
        requireNotNull(raw.toLongOrNull()).also { require(it <= maximum) { "Export too large" } }
    }
    fun headers(headers: Headers, format: TranscriptFormat): ResponseHeaders {
        val version = requireNotNull(one(headers, "X-Result-Version", 64))
        require(Regex("[0-9a-f]{64}").matches(version)) { "Invalid export version" }
        val parts = requireNotNull(one(headers, "Content-Type", 128)).split(';').map { it.trim().lowercase(java.util.Locale.ROOT) }
        require(parts.first() == format.mime && parts.size <= 2 &&
            (parts.size == 1 || parts[1] == "charset=utf-8" || parts[1] == "charset=\"utf-8\"")) { "Invalid export type" }
        return ResponseHeaders(version, length(headers, MAX_BYTES))
    }
    fun mayExport(access: SelectedSessionAccess?, tenant: String, sid: String, now: Double = System.currentTimeMillis() / 1000.0): Boolean =
        access != null && access.id == sid && access.tenantId == tenant && access.summary.permissions.read &&
            access.summary.permissions.export && (access.expiresAt == null || now < access.expiresAt)

    // Incremental byte cap: no ResponseBody.bytes/string or unbounded readBytes. Identity checked after each read.
    fun readBody(response: Response, maximum: Int, checkCurrent: () -> Unit): ByteArray {
        val declaredLength = length(response.headers, maximum)
        val encoding = one(response.headers, "Content-Encoding", 32, false)
        require(encoding == null || encoding.equals("identity", true)) { "Invalid export encoding" }
        val body = requireNotNull(response.body)
        val reportedLength = body.contentLength()
        require(reportedLength < 0 || reportedLength <= maximum) { "Export too large" }
        // One bounded staging buffer; all owned transient copies are wiped on every outcome.
        val buffer = ByteArray(maximum); val chunk = ByteArray(8192); var count = 0
        try {
            body.byteStream().use { input ->
                while (true) {
                    val read = input.read(chunk)
                    checkCurrent()
                    if (read < 0) break
                    require(read <= maximum - count) { "Export too large" }
                    System.arraycopy(chunk, 0, buffer, count, read); count += read
                }
            }
            require(declaredLength == null || declaredLength == count.toLong()) { "Export length mismatch" }
            require(reportedLength < 0 || reportedLength == count.toLong()) { "Export length mismatch" }
            checkCurrent()
            return buffer.copyOf(count)
        } finally { buffer.fill(0); chunk.fill(0) }
    }
    fun validateUtf8(bytes: ByteArray) {
        require(bytes.size <= MAX_BYTES) { "Export too large" }
        val decoder = Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT)
        val input = ByteBuffer.wrap(bytes); val chars = CharBuffer.allocate(4096)
        try {
            while (true) {
                val result = decoder.decode(input, chars, true)
                result.throwExceptionIfError(); chars.clear()
                if (result.isUnderflow) break
            }
            val result = decoder.flush(chars); result.throwExceptionIfError()
        } finally { java.util.Arrays.fill(chars.array(), '\u0000') }
    }
    private fun java.nio.charset.CoderResult.throwExceptionIfError() { if (isError) throwException() }
    fun digest(bytes: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 255) }
    fun basename(sid: String, format: TranscriptFormat, edition: TranscriptEdition): String =
        "transcript-" + DirectoryMetadata.id(sid) + "-" + edition.query + "." + format.query
}

// No generated toString, serialization, raw text preview, disk cache or credential-bearing metadata.
class TranscriptExportOperation internal constructor(val sessionId: String, val tenantId: String,
    val format: TranscriptFormat, val edition: TranscriptEdition) {
    internal val nonce: UUID = UUID.randomUUID()
    internal val cancelled = AtomicBoolean(false)
}
data class TranscriptExportMetadata(val sessionId: String, val tenantId: String, val format: TranscriptFormat,
    val edition: TranscriptEdition, val resultVersion: String, val payloadSha256: String, val byteCount: Int) {
    val defaultFileName get() = TranscriptExport.basename(sessionId, format, edition)
}
class TranscriptExportReceipt internal constructor(internal val operation: TranscriptExportOperation, resultVersion: String, payload: ByteArray) : AutoCloseable {
    private var bytes: ByteArray? = payload
    val metadata = TranscriptExportMetadata(operation.sessionId, operation.tenantId, operation.format, operation.edition,
        resultVersion, TranscriptExport.digest(payload), payload.size)
    init { require(payload.size <= TranscriptExport.MAX_BYTES) }
    internal fun validate() {
        val payload = requireNotNull(bytes) { "Export discarded" }
        check(!operation.cancelled.get() && payload.size == metadata.byteCount && TranscriptExport.digest(payload) == metadata.payloadSha256) { "Export discarded" }
    }
    internal fun writeTo(output: OutputStream) {
        val payload = requireNotNull(bytes) { "Export discarded" }; var offset = 0
        while (offset < payload.size) {
            check(!operation.cancelled.get()) { "Export cancelled" }
            val count = minOf(8192, payload.size - offset); output.write(payload, offset, count); offset += count
        }
        check(!operation.cancelled.get()) { "Export cancelled" }; output.flush()
    }
    override fun close() { val owned = bytes; bytes = null; owned?.fill(0) }
    // Best-effort wipe of owned arrays only; JVM/runtime/provider/OS copies cannot be guaranteed zeroed.
}

class TranscriptPickerRequest internal constructor(internal val ticket: NativeExportTicket, internal val receipt: TranscriptExportReceipt) {
    val metadata get() = receipt.metadata
    internal val consumed = AtomicBoolean(false)
}

/** Only a matching RESULT_OK for our ACTION_CREATE_DOCUMENT request can construct this capability.
 * This relies on the OS/provider new-document contract, not proof of provider integrity/locality. */
class TranscriptCreatedDocument private constructor(private val request: TranscriptPickerRequest, private val uri: Uri) {
    private val finished = AtomicBoolean(false)
    companion object {
        fun fromCreateDocument(context: Context, request: TranscriptPickerRequest, resultCode: Int, data: Intent?): TranscriptCreatedDocument? {
            if (resultCode != Activity.RESULT_OK || data == null || !request.consumed.compareAndSet(false, true)) return null
            val uri = data.data ?: return null
            if (uri.scheme != "content" || uri.authority.isNullOrBlank() || uri.encodedAuthority?.contains('@') == true || uri.query != null || uri.fragment != null ||
                !DocumentsContract.isDocumentUri(context, uri) || DocumentsContract.isTreeUri(uri) ||
                (data.flags and Intent.FLAG_GRANT_WRITE_URI_PERMISSION) == 0) return null
            return TranscriptCreatedDocument(request, uri)
        }
    }
    internal fun belongsTo(expected: TranscriptPickerRequest): Boolean = request === expected && !finished.get()
    internal fun writeNewCopy(context: Context, expected: TranscriptPickerRequest) {
        check(belongsTo(expected) && !request.ticket.operation.cancelled.get()) { "Save superseded" }
        var complete = false
        try {
            // New document only. Never ACTION_OPEN_DOCUMENT, arbitrary paths or truncating an existing target.
            // Provider-selected may include remote/cloud storage. Provider IO/atomicity is unconfirmed.
            requireNotNull(context.contentResolver.openOutputStream(uri, "w")).use { request.receipt.writeTo(it) }
            check(!request.ticket.operation.cancelled.get()) { "Save cancelled" }; complete = true
        } finally { finish(context, deleteOwnNewDocument = !complete) }
    }
    internal fun discard(context: Context) { finish(context, deleteOwnNewDocument = true) }
    private fun finish(context: Context, deleteOwnNewDocument: Boolean) {
        if (!finished.compareAndSet(false, true)) return
        if (deleteOwnNewDocument) {
            // Only this capability's own generated URI; never delete an existing/arbitrary document.
            try { DocumentsContract.deleteDocument(context.contentResolver, uri) } catch (_: Exception) { /* Partial new copy may remain. */ }
        }
        try { context.revokeUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION) } catch (_: Exception) { }
        // No persisted grant; a saved exported copy is outside server TTL/deletion and cannot be recalled.
    }
}
