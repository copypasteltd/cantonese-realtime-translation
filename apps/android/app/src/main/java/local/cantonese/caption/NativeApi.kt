package local.cantonese.caption

import okhttp3.*
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.net.URI
import java.util.UUID
import java.util.concurrent.TimeUnit

// No cookie jar, disk cache, HTTP logger, URL token, or persistent credential store.
class NativeApi(origin: String) {
    private val base = URI(origin).also { u ->
        val loopback = u.host in listOf("127.0.0.1", "localhost", "::1", "[::1]")
        require(u.scheme == "https" || (BuildConfig.DEBUG && u.scheme == "http" && loopback)) { "TLS required" }
        require(!u.host.isNullOrBlank() && u.userInfo == null && u.query == null && u.fragment == null && u.path in listOf("", "/")) { "Origin only" }
    }.toString().trimEnd('/')
    internal val transport = OkHttpClient.Builder()
        .followRedirects(false).followSslRedirects(false).retryOnConnectionFailure(false)
        .connectTimeout(15, TimeUnit.SECONDS).readTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(15, TimeUnit.SECONDS).callTimeout(20, TimeUnit.SECONDS).build()
    private var bearer: String? = null
    @Volatile var sessionId: String? = null; private set
    private var identityGeneration: Long = 0
    private var credentialGeneration: Long = 0
    enum class WorkspaceScope { READY, UNCERTAIN }
    @Volatile var workspaceScope = WorkspaceScope.UNCERTAIN; private set
    @Volatile var activeTenantId: String? = null; private set
    @Volatile var selectedSessionAccess: SelectedSessionAccess? = null; private set
    private val instance = "android-" + UUID.randomUUID()
    // At most one pending operation of each kind; never persisted or logged.
    private class Identity(val generation: Long, val token: String?, val session: String?)
    private class PendingCreate(val key: String, val body: String, val identity: Identity,
        val replayDeadline: Long = android.os.SystemClock.elapsedRealtime() + 86_400_000L)
    private var pendingSession: PendingCreate? = null
    private var pendingTrack: PendingCreate? = null
    class HTTPRejected(val status: Int) : IllegalStateException("API request rejected") {
        internal var requestGeneration: Long? = null; internal var requestSession: String? = null
        internal var exportClearedGeneration: Long? = null
        internal var contentClearedGeneration: Long? = null
        internal var managementClearedGeneration: Long? = null; internal var managementTenant: String? = null
        internal var managementCredential: Long? = null; internal var managementCredentialCleared: Long? = null
    }

    class ContentHistoryChanged : IllegalStateException("History changed; explicit Reload required") { val status = 409 }
    private fun captureIdentity() = Identity(identityGeneration, bearer, sessionId)
    private fun requireCurrent(identity: Identity) {
        check(identityGeneration == identity.generation && bearer == identity.token && sessionId == identity.session) { "Request superseded" }
    }
    private fun validIdempotencyKey(value: String): String {
        require(value.matches(Regex("[A-Za-z0-9_-]{16,128}"))) { "Invalid idempotency key" }; return value
    }
    // Used only on an IO executor, never on the Activity, AudioRecord or stream serial thread.
    fun request(path: String, body: JSONObject? = null, authenticated: Boolean = true, idempotencyKey: String? = null): JSONObject {
        val identity = synchronized(this) { captureIdentity() }
        return performRequest(path, body?.toString(), authenticated, idempotencyKey, identity)
    }
    private fun performRequest(path: String, body: String?, authenticated: Boolean, idempotencyKey: String?, identity: Identity): JSONObject {
        val token = synchronized(this) { requireCurrent(identity); if (authenticated) requireNotNull(identity.token) { "Login required" } else null }
        val builder = Request.Builder().url(base + path).header("Accept", "application/json")
        if (token != null) builder.header("Authorization", "Bearer " + token)
        if (idempotencyKey != null) {
            require(authenticated && body != null && (path == "/v1/sessions" || Regex("/v1/sessions/[A-Za-z0-9_-]{1,128}/tracks").matches(path)))
            builder.header("Idempotency-Key", validIdempotencyKey(idempotencyKey))
        }
        if (body != null) builder.post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
        // No monitor is held over network IO. Recheck after execute AND the response-body read.
        transport.newCall(builder.build()).execute().use { response ->
            synchronized(this) { requireCurrent(identity) }
            if (authenticated && response.code == 401) {
                synchronized(this) {
                    // Recheck under the same monitor as cleanup: a newer login must survive.
                    requireCurrent(identity)
                    if (bearer == token) logout()
                }
                throw HTTPRejected(401).also { it.requestGeneration = identity.generation; it.requestSession = identity.session }
            }
            if (!response.isSuccessful) throw HTTPRejected(response.code).also { it.requestGeneration = identity.generation; it.requestSession = identity.session }
            val input = requireNotNull(response.body).byteStream()
            val output = java.io.ByteArrayOutputStream(); val chunk = ByteArray(8192)
            input.use { while (true) { val n = it.read(chunk); if (n < 0) break; require(output.size() + n <= 1048576); output.write(chunk, 0, n) } }
            val value = JSONObject(output.toString("UTF-8"))
            synchronized(this) { requireCurrent(identity) }
            return value
        }
    }
    // Event success is only a detached change trigger. It cannot promote any permission/capture cache.
    private class CaptionEventContext(val credential: Long, val token: String, val generation: Long,
        val tenant: String, val sid: String)
    private class CaptionEventAuthorityError(val status: Int, val credential: Long, val generation: Long,
        val tenant: String, val sid: String, val clearedCredential: Long, val clearedGeneration: Long) :
        IllegalStateException("Caption event access unavailable") { var consumed = false }
    private val eventTransport = OkHttpClient.Builder()
        .followRedirects(false).followSslRedirects(false).retryOnConnectionFailure(false)
        .connectTimeout(15, TimeUnit.SECONDS).readTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(15, TimeUnit.SECONDS).callTimeout(20, TimeUnit.SECONDS).build()
    private fun requireCaptionEventCredential(context: CaptionEventContext) {
        check(credentialGeneration == context.credential && bearer == context.token && bearer != null) { "Event read superseded" }
    }
    private fun requireCaptionEventResource(context: CaptionEventContext) {
        requireCaptionEventCredential(context)
        check(identityGeneration == context.generation && workspaceScope == WorkspaceScope.READY &&
            activeTenantId == context.tenant && sessionId == context.sid) { "Event read superseded" }
    }
    private fun captionEventRejectedLocked(context: CaptionEventContext, status: Int): Nothing {
        if (status == 401) { requireCaptionEventCredential(context); logout() }
        else {
            requireCaptionEventResource(context)
            if (status == 403) resetDirectory(true) else check(invalidateSession(context.generation, context.sid))
        }
        // The private producer type retains only generations/scope, never its captured bearer or raw response.
        throw CaptionEventAuthorityError(status, context.credential, context.generation, context.tenant, context.sid,
            credentialGeneration, identityGeneration)
    }
    internal fun isCaptionEventFailure(failure: Exception): Boolean = failure is CaptionEventAuthorityError
    @Synchronized internal fun consumeCaptionEventFailure(failure: Exception, generation: Long, sid: String?): Int? {
        val proof = failure as? CaptionEventAuthorityError ?: return null
        if (proof.consumed) return null
        val current = if (proof.status == 401) {
            proof.clearedCredential == proof.credential + 1 && credentialGeneration == proof.clearedCredential &&
                bearer == null && identityGeneration == proof.clearedGeneration
        } else {
            proof.status in setOf(403, 404, 410) && proof.generation == generation && proof.sid == sid &&
                proof.clearedGeneration == proof.generation + 1 && identityGeneration == proof.clearedGeneration &&
                proof.credential == credentialGeneration && bearer != null && sessionId == null &&
                (if (proof.status == 403) activeTenantId == null else activeTenantId == proof.tenant)
        }
        if (!current) return null
        proof.consumed = true; return proof.status
    }
    internal fun readCaptionEvents(after: String, sid: String? = null): CaptionEventSummary {
        val cursor = CaptionEventSummary.cursor(after)
        val context = synchronized(this) {
            val selected = validId(requireNotNull(sessionId)); check(sid == null || selected == validId(sid))
            CaptionEventContext(credentialGeneration, requireNotNull(bearer), identityGeneration, requireWorkspace(), selected)
        }
        val path = "/v1/sessions/" + context.sid + "/events"
        val url = (base + path).toHttpUrl().newBuilder().addQueryParameter("after", cursor).addQueryParameter("limit", "100").build()
        val request = Request.Builder().url(url).get().header("Authorization", "Bearer " + context.token)
            .header("Accept", "application/json").header("Accept-Encoding", "identity").build()
        // No API/NativeAccount monitor spans execute/read/decode. A Stop-only caption serial is not this identity.
        eventTransport.newCall(request).execute().use { response ->
            synchronized(this) {
                requireCaptionEventCredential(context)
                if (response.code == 401) captionEventRejectedLocked(context, 401)
                requireCaptionEventResource(context)
                if (response.code in setOf(403, 404, 410)) captionEventRejectedLocked(context, response.code)
                check(response.code == 200) { "Caption event request rejected" }
            }
            val value = readCaptionEventJSON(response) { synchronized(this) { requireCaptionEventResource(context) } }
            val summary = CaptionEventSummary.parse(value, context.sid, cursor) { embedded ->
                // Inspect known read=false before restrictive legacy projection parsing; never adopt embedded authority.
                require(DirectoryMetadata.id(embedded.opt("id")) == context.sid) { "Invalid event snapshot" }
                if (embedded.has("tenant_id")) require(DirectoryMetadata.id(embedded.opt("tenant_id")) == context.tenant) { "Invalid event snapshot" }
                val permissions = embedded.opt("permissions")
                require(permissions is JSONObject && permissions.opt("read") is Boolean) { "Invalid event snapshot" }
                if (permissions.opt("read") == false) synchronized(this) { captionEventRejectedLocked(context, 403) }
                CaptionProjection.parse(embedded, context.sid)
                DirectoryMetadata.selected(embedded, context.tenant, context.sid)
            }
            synchronized(this) { requireCaptionEventResource(context) }
            return summary
        }
    }
    private fun readCaptionEventJSON(response: Response, checkCurrent: () -> Unit): JSONObject {
        val maxBytes = 8 * 1024 * 1024
        fun header(name: String, mandatory: Boolean = false): String? {
            val values = response.headers.values(name); require(values.size <= 1 && (!mandatory || values.size == 1)) { "Invalid event headers" }
            return values.firstOrNull()?.also { require(it.length <= 128 && it.none { ch -> ch == ',' || ch == '\r' || ch == '\n' }) { "Invalid event headers" } }
        }
        val mime = requireNotNull(header("Content-Type", true)).split(';').map { it.trim().lowercase(java.util.Locale.ROOT) }
        require(mime[0] == "application/json" && mime.size <= 2 &&
            (mime.size == 1 || mime[1] in setOf("charset=utf-8", "charset=\"utf-8\""))) { "Invalid event MIME" }
        require(header("Content-Encoding")?.lowercase(java.util.Locale.ROOT) in listOf(null, "identity")) { "Invalid event encoding" }
        val declared = header("Content-Length")?.let {
            require(Regex("0|[1-9][0-9]{0,6}").matches(it)) { "Invalid event length" }
            requireNotNull(it.toLongOrNull()).also { size -> require(size <= maxBytes) { "Event response too large" } }
        }
        val body = requireNotNull(response.body); val reported = body.contentLength()
        require(reported in -1..maxBytes.toLong()) { "Event response too large" }
        val buffer = ByteArray(maxBytes); val chunk = ByteArray(8192); var count = 0
        try {
            body.byteStream().use { input -> while (true) {
                checkCurrent(); val size = input.read(chunk); checkCurrent(); if (size < 0) break
                require(size <= maxBytes - count) { "Event response too large" }
                System.arraycopy(chunk, 0, buffer, count, size); count += size
            } }
            require(declared == null || declared == count.toLong()); require(reported == -1L || reported == count.toLong())
            val decoder = Charsets.UTF_8.newDecoder().onMalformedInput(java.nio.charset.CodingErrorAction.REPORT)
                .onUnmappableCharacter(java.nio.charset.CodingErrorAction.REPORT)
            val decoded = decoder.decode(java.nio.ByteBuffer.wrap(buffer, 0, count))
            try {
                val tokener = org.json.JSONTokener(decoded.toString()); val value = tokener.nextValue()
                require(value is JSONObject && tokener.nextClean() == '\u0000') { "Invalid caption events" }
                checkCurrent(); return value
            } finally { if (decoded.hasArray()) decoded.array().fill('\u0000') }
        } finally { buffer.fill(0); chunk.fill(0) }
        // org.json is not a duplicate-key/numeric-spelling verifier; native lexical parity remains uncompiled.
    }
    // Capture gate has its own resource context, opaque baseline and operation nonce, never caption serials.
    private class GateContext(val generation: Long, val credential: Long, val token: String,
        val operation: CaptureGateOperation)
    private class GateBaseline(val generation: Long, val credential: Long, val token: String, val loaded: CaptureGateLoaded)
    private var gateContext: GateContext? = null
    private var gateBaseline: GateBaseline? = null
    private var gateAccess: CaptureGateAccess? = null
    private var gateSaveBlocked = false
    private var needsFreshCapture = false
    private var captureAuthorityFence = 0L
    private val gateTransport = OkHttpClient.Builder()
        .followRedirects(false).followSslRedirects(false).retryOnConnectionFailure(false)
        .connectTimeout(15, TimeUnit.SECONDS).readTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(15, TimeUnit.SECONDS).callTimeout(20, TimeUnit.SECONDS).build()
    private fun clearGateResourceLocked() {
        clearGateLocked(); gateAccess = null; needsFreshCapture = false; captureAuthorityFence += 1
    }
    private fun clearGateLocked() {
        gateContext?.operation?.cancel(); gateContext = null; gateBaseline = null; gateSaveBlocked = false
    }
    @Synchronized fun cancelGate(operation: CaptureGateOperation? = null) {
        operation?.cancel()
        if (operation == null || gateContext?.operation === operation) clearGateLocked()
    }
    @Synchronized fun gateCredential(): Long = credentialGeneration
    @Synchronized fun captureAuthorityFresh(): Boolean = !needsFreshCapture
    @Synchronized fun gateVisible(): Boolean = bearer != null && workspaceScope == WorkspaceScope.READY &&
        gateAccess?.let { it.tenantId == activeTenantId && it.sessionId == sessionId && it.readable() } == true
    @Synchronized fun gateAvailable(): Boolean = gateVisible() && gateAccess?.fresh() == true
    private fun requireGateCredential(context: GateContext) {
        check(credentialGeneration == context.credential && bearer == context.token && bearer != null)
    }
    private fun requireGateIdentity(context: GateContext) {
        requireGateCredential(context)
        check(identityGeneration == context.generation && workspaceScope == WorkspaceScope.READY &&
            activeTenantId == context.operation.tenantId && sessionId == context.operation.sessionId)
    }
    private fun requireGateCurrent(context: GateContext) {
        requireGateIdentity(context)
        check(gateContext === context && gateContext?.operation?.nonce == context.operation.nonce && !context.operation.cancelled.get())
    }
    @Synchronized fun gateCurrent(operation: CaptureGateOperation): Boolean = gateContext?.let {
        it.operation === operation && try { requireGateCurrent(it); true } catch (_: Exception) { false }
    } == true
    @Synchronized fun gateCanSave(loaded: CaptureGateLoaded): Boolean = gateBaseline?.let {
        it.loaded === loaded && it.generation == identityGeneration && it.credential == credentialGeneration && it.token == bearer &&
            loaded.tenantId == activeTenantId && loaded.document.sessionId == sessionId && !gateSaveBlocked &&
            android.os.SystemClock.elapsedRealtime() < loaded.deadline && loaded.document.version <= CaptureGate.MAX_EXPECTED_VERSION &&
            gateAccess?.writable() == true
    } == true
    @Synchronized fun gatePrivateAllowed(loaded: CaptureGateLoaded): Boolean = gateBaseline?.loaded === loaded &&
        loaded.tenantId == activeTenantId && loaded.document.sessionId == sessionId &&
        android.os.SystemClock.elapsedRealtime() < loaded.deadline && gateAccess?.readable() == true
    @Synchronized fun beginGate(saving: Boolean, loaded: CaptureGateLoaded? = null): CaptureGateOperation {
        // Reject wrong/old objects BEFORE replacing the owner, nonce or a successor baseline.
        if (saving && (loaded == null || !gateCanSave(loaded))) throw CaptureGateFailure(CaptureGateError.RELOAD_REQUIRED)
        if (!gateAvailable()) throw CaptureGateFailure(CaptureGateError.UNAVAILABLE)
        val tenant = CaptureGate.id(activeTenantId); val sid = CaptureGate.id(sessionId); val token = requireNotNull(bearer)
        gateContext?.operation?.cancel()
        if (!saving) { gateBaseline = null; gateSaveBlocked = false }
        return CaptureGateOperation(tenant, sid, saving, loaded).also {
            gateContext = GateContext(identityGeneration, credentialGeneration, token, it)
        }
    }
    private fun ownedGate(operation: CaptureGateOperation): GateContext = synchronized(this) {
        requireNotNull(gateContext).also { check(it.operation === operation); requireGateCurrent(it) }
    }
    private fun gateRejected(context: GateContext, kind: CaptureGateError) = CaptureGateFailure(kind).also {
        it.credential = context.credential; it.generation = context.generation
        it.tenantId = context.operation.tenantId; it.sessionId = context.operation.sessionId
    }
    @Synchronized fun gateCredentialRevoked(failure: CaptureGateFailure): Boolean = failure.kind == CaptureGateError.LOGIN_REQUIRED &&
        failure.credential != null && failure.clearedCredential == failure.credential!! + 1 &&
        credentialGeneration == failure.clearedCredential && bearer == null
    @Synchronized fun gateResourceCleared(failure: CaptureGateFailure): Boolean =
        failure.credential == credentialGeneration && bearer != null && failure.generation != null &&
        failure.clearedGeneration == failure.generation!! + 1 && identityGeneration == failure.clearedGeneration && sessionId == null
    private fun gateSend(context: GateContext, body: ByteArray? = null): JSONObject {
        if (body != null) require(body.size <= CaptureGate.MAX_REQUEST_BYTES) // Before ANY HTTP.
        val token = synchronized(this) { requireGateCurrent(context); context.token }
        val path = "/v1/sessions/" + CaptureGate.id(context.operation.sessionId) + "/capture-gate"
        val request = Request.Builder().url(base + path).header("Authorization", "Bearer " + token)
            .header("Accept", "application/json").header("Accept-Encoding", "identity")
        if (body == null) request.get() else request.post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
        val call = gateTransport.newCall(request.build()); context.operation.attach(call)
        try { call.execute().use { response ->
            synchronized(this) {
                // Current credential 401 wins even after local cancel/nonce or a same-account SID switch.
                requireGateCredential(context)
                if (response.code == 401) {
                    val failure = gateRejected(context, CaptureGateError.LOGIN_REQUIRED); logout()
                    failure.clearedCredential = credentialGeneration; throw failure
                }
                requireGateIdentity(context)
                if (response.code in setOf(403, 404, 410)) {
                    val failure = gateRejected(context, if (response.code == 403) CaptureGateError.FORBIDDEN else CaptureGateError.EXPIRED)
                    if (response.code == 403) resetDirectory(true) else invalidateSession(context.generation, context.operation.sessionId)
                    failure.clearedGeneration = identityGeneration; throw failure
                }
                requireGateCurrent(context)
                if (response.code != 200) throw gateRejected(context,
                    if (response.code == 409) CaptureGateError.CONFLICT else CaptureGateError.UNAVAILABLE)
            }
            return CaptureGate.readJSON(response) { synchronized(this) { requireGateCurrent(context) } }
        } } catch (failure: CaptureGateFailure) { throw failure }
        catch (_: Exception) { throw CaptureGateFailure(CaptureGateError.UNAVAILABLE) }
        finally { context.operation.detach(call) }
    }
    fun loadGate(operation: CaptureGateOperation): CaptureGateLoaded {
        val context = ownedGate(operation); require(!operation.saving)
        val document = CaptureGate.document(gateSend(context), operation.sessionId)
        synchronized(this) {
            requireGateCurrent(context); val access = requireNotNull(gateAccess); check(access.readable())
            return CaptureGateLoaded(operation.tenantId, document, access.deadline()).also {
                gateBaseline = GateBaseline(context.generation, context.credential, context.token, it); gateSaveBlocked = false
            }
        }
    }
    fun saveGate(operation: CaptureGateOperation, loaded: CaptureGateLoaded, mutation: CaptureGateMutation): CaptureGateLoaded {
        require(operation.saving && operation.loaded === loaded && mutation.loaded === loaded &&
            mutation.expectedVersion == loaded.document.version && mutation.paused != loaded.document.paused)
        require(mutation.body.size <= CaptureGate.MAX_REQUEST_BYTES)
        val context = ownedGate(operation)
        synchronized(this) {
            requireGateCurrent(context); check(gateCanSave(loaded))
            gateSaveBlocked = true // Consume before POST; success/conflict/uncertainty all require explicit Load.
            needsFreshCapture = true; captureAuthorityFence += 1
            selectedSessionAccess = selectedSessionAccess?.let { withoutCapture(it) }
        }
        val document = CaptureGate.saved(gateSend(context, mutation.body), mutation, operation.sessionId)
        synchronized(this) {
            requireGateCurrent(context)
            needsFreshCapture = true; captureAuthorityFence += 1
            selectedSessionAccess = selectedSessionAccess?.let { withoutCapture(it) } // Never grant capture from paused=false.
            return CaptureGateLoaded(operation.tenantId, document, minOf(loaded.deadline, requireNotNull(gateAccess).deadline())).also {
                gateBaseline = GateBaseline(context.generation, context.credential, context.token, it)
            }
        }
    }
    private fun withoutCapture(access: SelectedSessionAccess) = access.copy(summary = access.summary.copy(
        permissions = access.summary.permissions.copy(capture = false)))
    private fun acceptCaptureSnapshotLocked(access: SelectedSessionAccess, fence: Long) {
        if (fence == captureAuthorityFence) needsFreshCapture = false // Only an authorized actual session GET resets the barrier.
        selectedSessionAccess = if (needsFreshCapture) withoutCapture(access) else access
    }
    private fun reconcileGateSnapshotLocked(value: JSONObject, tenant: String, sid: String) {
        val access = try { CaptureGate.access(value, tenant, sid) } catch (_: Exception) {
            gateAccess = null; clearGateLocked(); return
        }
        gateAccess = access
        if (!access.readable()) clearGateLocked()
        // Ordinary unchanged metadata never assigns gateBaseline, gate version or the user's action/confirmation.
    }

    // Login inventory is account-scoped: capture credentialGeneration + bearer directly, never a caption Identity/SID.
    private class LoginContext(val credential: Long, val token: String, val operation: LoginOperation)
    private var loginContext: LoginContext? = null
    private var loginBaseline: LoginLoaded? = null
    private var loginRevokeBlocked = false
    private fun clearLoginsLocked() {
        loginContext?.operation?.cancel(); loginContext = null; loginBaseline = null; loginRevokeBlocked = false
    }
    @Synchronized fun cancelLogins(operation: LoginOperation? = null) {
        operation?.cancel()
        if (operation == null || loginContext?.operation === operation) clearLoginsLocked()
    }
    @Synchronized fun inventoryCredential(): Long = credentialGeneration
    @Synchronized fun inventorySignedIn(): Boolean = bearer != null
    private fun requireLoginCredential(context: LoginContext) {
        check(credentialGeneration == context.credential && bearer == context.token && bearer != null) { "Login credentials changed" }
    }
    private fun requireLoginCurrent(context: LoginContext) {
        requireLoginCredential(context)
        check(loginContext === context && loginContext?.operation?.nonce == context.operation.nonce && !context.operation.cancelled.get()) { "Login operation superseded" }
    }
    @Synchronized fun inventoryCurrent(operation: LoginOperation): Boolean = loginContext?.let {
        it.operation === operation && try { requireLoginCurrent(it); true } catch (_: Exception) { false }
    } == true
    @Synchronized fun beginLogins(after: String? = null, loaded: LoginLoaded? = null, target: LoginRow? = null): LoginOperation {
        val token = requireNotNull(bearer) { "Login required" }; after?.let { LoginInventory.id(it) }
        val revoking = target != null
        if (revoking || after != null) {
            check(loginBaseline === loaded && loaded != null && !loginRevokeBlocked && android.os.SystemClock.elapsedRealtime() < loaded.deadline) { "Explicit Refresh required" }
            if (revoking) require(after == null && loaded.page.rows.any { it === target })
            else require(after == loaded.page.nextAfter)
        }
        loginContext?.operation?.cancel()
        if (!revoking) { loginBaseline = null; loginRevokeBlocked = false }
        return LoginOperation(after, revoking, loaded, target).also { loginContext = LoginContext(credentialGeneration, token, it) }
    }
    @Synchronized fun inventoryCanRevoke(loaded: LoginLoaded): Boolean = inventorySignedIn() && loginBaseline === loaded && !loginRevokeBlocked &&
        android.os.SystemClock.elapsedRealtime() < loaded.deadline
    private fun ownedLogins(operation: LoginOperation): LoginContext = synchronized(this) {
        requireNotNull(loginContext).also { check(it.operation === operation); requireLoginCurrent(it) }
    }
    @Synchronized fun inventoryCleared(credential: Long, marker: Long?): Boolean = marker == credential + 1 &&
        credentialGeneration == marker && bearer == null
    private fun loginSend(context: LoginContext, body: ByteArray? = null): JSONObject {
        if (body != null) require(body.size <= LoginInventory.MAX_REQUEST_BYTES)
        val token = synchronized(this) { requireLoginCurrent(context); context.token }
        val path = if (body == null) "/v1/auth/logins" else "/v1/auth/logins/revoke"
        val url = (base + path).toHttpUrl().newBuilder()
        if (body == null) { url.addQueryParameter("limit", "50"); context.operation.after?.let { url.addQueryParameter("after", LoginInventory.id(it)) } }
        val request = Request.Builder().url(url.build()).header("Authorization", "Bearer " + token)
            .header("Accept", "application/json").header("Accept-Encoding", "identity")
        if (body == null) request.get() else request.post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
        val call = transport.newCall(request.build()); context.operation.attach(call)
        try { call.execute().use { response ->
            synchronized(this) {
                // Current 401 is authority before body/nonce/cancel, including after a SID change. New login is protected.
                requireLoginCredential(context)
                if (response.code == 401) {
                    val failure = LoginFailure(LoginError.REQUIRED); logout()
                    failure.clearedCredentialGeneration = credentialGeneration; throw failure
                }
                if (response.code != 200) {
                    requireLoginCurrent(context)
                    throw LoginFailure(when (response.code) {
                        403 -> if (body != null) LoginError.WRONG_PASSWORD else LoginError.FAILED
                        404 -> LoginError.NOT_FOUND
                        409 -> LoginError.CONFLICT
                        413 -> LoginError.TOO_LARGE
                        else -> LoginError.FAILED
                    }) // No raw error body, generic content/resource cleanup or optimistic logout.
                }
            }
            // Revoke success must be validated even after local Cancel; only credential ownership gates its read.
            return LoginInventory.readJSON(response) { synchronized(this) { requireLoginCredential(context) } }
        } } catch (failure: LoginFailure) { throw failure }
        catch (_: java.io.InterruptedIOException) { throw LoginFailure(LoginError.TIMEOUT) }
        catch (_: java.io.IOException) { throw LoginFailure(LoginError.FAILED) }
        catch (_: Exception) { throw LoginFailure(LoginError.INVALID_RESPONSE) }
        finally { context.operation.detach(call) }
    }
    fun loadLogins(operation: LoginOperation): LoginLoaded {
        val context = ownedLogins(operation); require(!operation.revoking)
        val page = LoginInventory.page(loginSend(context), operation.after)
        synchronized(this) {
            requireLoginCurrent(context)
            return LoginLoaded(page).also { loginBaseline = it; loginRevokeBlocked = false }
        }
    }
    fun revokeLogin(operation: LoginOperation, payload: ByteArray): LoginRevocation {
        try {
            val context = ownedLogins(operation); require(operation.revoking && payload.size <= LoginInventory.MAX_REQUEST_BYTES)
            LoginInventory.validateRevokeBody(payload, requireNotNull(operation.loaded), requireNotNull(operation.target))
            synchronized(this) {
                requireLoginCurrent(context); check(loginBaseline === operation.loaded && !loginRevokeBlocked)
                requireNotNull(operation.loaded).also { check(android.os.SystemClock.elapsedRealtime() < it.deadline) }
                loginRevokeBlocked = true // Consumed before the single potentially ambiguous POST; only explicit Refresh recovers.
            }
            val result = LoginInventory.revocation(loginSend(context, payload), requireNotNull(operation.target))
            synchronized(this) {
                requireLoginCredential(context)
                if (result.requiresLogin) {
                    // Validated same-credential self success BEFORE ordinary cancel/nonce. Producer marker is not a public receipt field.
                    logout(); result.clearedCredentialGeneration = credentialGeneration; return result
                }
                requireLoginCurrent(context); loginBaseline = null
                return result
            }
        } finally { payload.fill(0) }
    }
    // Management owns an independent context and one explicitly loaded card; generic request/create behavior is untouched.
    private class ManagementContext(val identity: Identity, val credential: Long, val operation: ManagementOperation)
    private class ManagementBaseline(val identity: Identity, val loaded: ManagementLoaded)
    private var managementContext: ManagementContext? = null
    private var managementBaseline: ManagementBaseline? = null
    private var managementAccess: ManagementAccess? = null
    private var managementSaveBlocked = false
    private fun clearManagementLocked() {
        managementContext?.operation?.cancel(); managementContext = null
        managementBaseline = null; managementAccess = null; managementSaveBlocked = false
    }
    @Synchronized fun cancelManagement(operation: ManagementOperation? = null) {
        operation?.cancel()
        if (operation == null || managementContext?.operation === operation) clearManagementLocked()
    }
    private fun requireManagementBaseline(card: ManagementCard, loaded: ManagementLoaded?, tenant: String, sid: String): ManagementLoaded {
        val baseline = requireNotNull(managementBaseline); requireCurrent(baseline.identity)
        check(!managementSaveBlocked && baseline.loaded === loaded && loaded != null && loaded.document.card == card &&
            loaded.tenantId == tenant && loaded.sessionId == sid && android.os.SystemClock.elapsedRealtime() < loaded.deadline) { "Reload required" }
        return loaded
    }
    @Synchronized fun beginManagement(card: ManagementCard, saving: Boolean, loaded: ManagementLoaded? = null,
        pageDirection: RolePageDirection? = null): ManagementOperation {
        val tenant = SessionManagement.id(requireWorkspace()); val sid = SessionManagement.id(sessionId); requireNotNull(bearer)
        // Wrong card/object/edge is rejected BEFORE nonce creation, cancellation, baseline consumption or HTTP.
        if (saving) { require(pageDirection == null); requireManagementBaseline(card, loaded, tenant, sid) }
        val rolePage = if (pageDirection != null) {
            require(!saving && card == ManagementCard.ROLES)
            val current = requireManagementBaseline(card, loaded, tenant, sid)
            val context = requireNotNull(managementContext); requireManagementCurrent(context)
            check(context.operation.card == ManagementCard.ROLES && managementAccess?.readable() == true) { "Reload required" }
            val page = requireNotNull((current.document as? ManagementRoles)?.page)
            check(page.tenantId == tenant && page.sessionId == sid)
            page.continuation(pageDirection)
        } else if (!saving && card == ManagementCard.ROLES) RolePageRequest() else null
        managementContext?.operation?.cancel()
        if (pageDirection != null) managementSaveBlocked = true // Consume only this current role-page baseline.
        else if (!saving) { managementBaseline = null; managementAccess = null; managementSaveBlocked = false }
        return ManagementOperation(card, tenant, sid, saving, loaded, rolePage).also {
            managementContext = ManagementContext(captureIdentity(), credentialGeneration, it)
        }
    }
    private fun requireManagementCredential(context: ManagementContext) {
        check(credentialGeneration == context.credential && bearer == context.identity.token && bearer != null) { "Management credentials changed" }
    }
    @Synchronized fun managementCredentialRevoked(failure: HTTPRejected): Boolean = failure.status == 401 &&
        failure.managementCredential != null && failure.managementCredentialCleared == failure.managementCredential!! + 1 &&
        credentialGeneration == failure.managementCredentialCleared && bearer == null
    private fun requireManagementIdentity(context: ManagementContext) {
        requireCurrent(context.identity)
        check(workspaceScope == WorkspaceScope.READY && activeTenantId == context.operation.tenantId && sessionId == context.operation.sessionId) { "Management scope changed" }
    }
    private fun requireManagementCurrent(context: ManagementContext) {
        requireManagementIdentity(context)
        check(managementContext === context && managementContext?.operation?.nonce == context.operation.nonce && !context.operation.cancelled.get()) { "Management superseded" }
    }
    @Synchronized fun managementCurrent(operation: ManagementOperation): Boolean {
        val context = managementContext ?: return false
        return context.operation === operation && try { requireManagementCurrent(context); true } catch (_: Exception) { false }
    }
    private fun ownedManagement(operation: ManagementOperation): ManagementContext = synchronized(this) {
        requireNotNull(managementContext).also { check(it.operation === operation); requireManagementCurrent(it) }
    }
    private fun managementRejected(context: ManagementContext, status: Int) = HTTPRejected(status).also {
        it.requestGeneration = context.identity.generation; it.requestSession = context.identity.session; it.managementTenant = context.operation.tenantId
        it.managementCredential = context.credential
    }
    private fun managementResourceRejectedLocked(context: ManagementContext, status: Int): Nothing {
        requireManagementIdentity(context)
        val failure = managementRejected(context, status)
        if (status == 403) resetDirectory(true) else invalidateSession(context.identity.generation, context.identity.session)
        failure.managementClearedGeneration = identityGeneration; throw failure
    }
    // Per-Save only: retain a shortened original deadline through dispatch and a read-only receipt.
    private class RoleSaveDeadline(var deadline: Long)
    // Only fixed management paths or fresh authority. All use the same 1MiB JSON streaming bound.
    private fun managementSend(context: ManagementContext, authority: Boolean = false, body: String? = null,
        rolePage: RolePageRequest? = null, roleSave: RoleSaveDeadline? = null): JSONObject {
        val operation = context.operation; require(!authority || body == null)
        require(authority || body != null || operation.card != ManagementCard.ROLES || rolePage != null)
        require(rolePage == null || (!authority && body == null && !operation.saving && operation.card == ManagementCard.ROLES && rolePage === operation.rolePage))
        require(roleSave == null || (!authority && body != null && operation.saving && operation.card == ManagementCard.ROLES && rolePage == null))
        if (body != null) {
            val bytes = body.toByteArray(Charsets.UTF_8)
            try { require(bytes.size <= SessionManagement.MAX_REQUEST_BYTES) } finally { bytes.fill(0) }
        }
        val token = synchronized(this) { requireManagementCurrent(context); requireNotNull(context.identity.token) }
        val path = "/v1/sessions/" + SessionManagement.id(operation.sessionId) + if (authority) "" else operation.card.path
        // The only management query is this fixed roles GET; no query-bearing POST or caller URL.
        val query = rolePage?.fixedQuery() ?: ""
        val request = Request.Builder().url(base + path + query).header("Authorization", "Bearer " + token)
            .header("Accept", "application/json").header("Accept-Encoding", "identity")
        if (body == null) request.get() else request.post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
        val call = transport.newCall(request.build()); operation.attach(call)
        try {
            if (roleSave != null) synchronized(this) {
                requireManagementCurrent(context)
                roleSave.deadline = rolePageDeadline(roleSave.deadline, managementAccess)
                check(android.os.SystemClock.elapsedRealtime() < roleSave.deadline) { "Role page expired; Reload required" }
            }
            call.execute().use { response ->
                synchronized(this) {
                    // Credential first for 401, including a newer SID selected with the SAME credential; a newer login survives.
                    requireManagementCredential(context)
                    if (response.code == 401) {
                        val failure = managementRejected(context, 401); logout(); failure.managementClearedGeneration = identityGeneration
                        failure.managementCredentialCleared = credentialGeneration; throw failure
                    }
                    requireManagementIdentity(context)
                    if (response.code in setOf(403, 404, 410)) managementResourceRejectedLocked(context, response.code)
                    requireManagementCurrent(context)
                    if (response.code != 200) throw managementRejected(context, response.code)
                }
                return SessionManagement.readJSON(response) { synchronized(this) { requireManagementCurrent(context) } }
            }
        } finally { operation.detach(call) }
    }
    private fun managementAuthorizationSnapshot(context: ManagementContext, writing: Boolean): ManagementAccess {
        val operation = context.operation; val value = managementSend(context, authority = true)
        synchronized(this) {
            requireManagementCurrent(context)
            if (!SessionManagement.ownerRead(value, operation.tenantId, operation.sessionId)) managementResourceRejectedLocked(context, 403)
            val access = SessionManagement.access(value, operation.tenantId, operation.sessionId)
            if (!access.readable()) managementResourceRejectedLocked(context, 410)
            check(!writing || access.writable(operation.card)) { "Idle session and ended tracks required" }
            managementAccess = access; return access
        }
    }
    private fun rolePageDeadline(original: Long, access: ManagementAccess?): Long {
        val now = android.os.SystemClock.elapsedRealtime()
        // Only known content expiry is converted to monotonic remaining time. Android has no known bearer TTL.
        val remaining = access?.expiresAt?.let { ((it - System.currentTimeMillis() / 1000.0) * 1000.0).coerceIn(0.0, 300_000.0).toLong() }
        return if (remaining == null) original else minOf(original, now + remaining)
    }
    private fun blockOwnedRolePage(context: ManagementContext) = synchronized(this) {
        val operation = context.operation
        if (operation.rolePage != null && operation.loaded != null && managementContext === context &&
            managementContext?.operation?.nonce == operation.nonce && managementBaseline?.loaded === operation.loaded)
            managementSaveBlocked = true // Old failure/cleanup cannot block a successor.
    }
    fun loadManagement(operation: ManagementOperation): ManagementLoaded {
        val context = ownedManagement(operation); check(!operation.saving)
        var deadline = if (operation.rolePage?.version != null) requireNotNull(operation.loaded).deadline
            else android.os.SystemClock.elapsedRealtime() + 300_000L
        try {
            // Owner-only metadata GET intentionally has NO content snapshot or cached-expiry/read gate.
            if (operation.card != ManagementCard.RETENTION) managementAuthorizationSnapshot(context, false)
            if (operation.card == ManagementCard.ROLES) synchronized(this) {
                requireManagementCurrent(context); deadline = rolePageDeadline(deadline, managementAccess)
                check(android.os.SystemClock.elapsedRealtime() < deadline) { "Role page expired; Reload required" }
            }
            val value = managementSend(context, rolePage = operation.rolePage)
            val document = when (operation.card) {
                ManagementCard.ROLES -> SessionManagement.rolePage(value, operation.tenantId, operation.sessionId, requireNotNull(operation.rolePage))
                ManagementCard.GLOSSARY -> SessionManagement.glossary(value)
                ManagementCard.RETENTION -> SessionManagement.retention(value, operation.sessionId)
            }
            if (operation.card != ManagementCard.RETENTION) managementAuthorizationSnapshot(context, false)
            synchronized(this) {
                requireManagementCurrent(context)
                val result = if (document is ManagementRoles) {
                    if (operation.rolePage?.version != null) check(operation.loaded != null && managementBaseline?.loaded === operation.loaded) { "Role page superseded" }
                    deadline = rolePageDeadline(deadline, managementAccess)
                    check(android.os.SystemClock.elapsedRealtime() < deadline) { "Role page expired; Reload required" }
                    ManagementLoaded(operation.tenantId, operation.sessionId, document, deadline)
                } else ManagementLoaded(operation.tenantId, operation.sessionId, document)
                if (document is ManagementRoles) operation.releaseLoaded()
                managementBaseline = ManagementBaseline(context.identity, result); managementSaveBlocked = false
                if (document is ManagementRetention && document.contentExpired()) managementContentExpiredLocked()
                return result
            }
        } catch (failure: Exception) { blockOwnedRolePage(context); throw failure }
    }
    private fun managementContentExpiredLocked() {
        clearGateResourceLocked(); clearContentLocked(); clearExportLocked(); managementAccess = null; selectedSessionAccess = null
    }
    fun saveManagement(operation: ManagementOperation, loaded: ManagementLoaded, mutation: ManagementMutation): ManagementLoaded {
        val context = ownedManagement(operation)
        require(operation.saving && operation.loaded === loaded && mutation.card == operation.card && loaded.document.card == mutation.card)
        // Bind the mutation CAS to the exact loaded card, never a caption-session version or caller-supplied row version.
        when (val document = loaded.document) {
            is ManagementRoles -> require(mutation.expectedVersion == (document.rows.find { it.userId == mutation.userId && it.role == mutation.role }?.version ?: 0L))
            is ManagementGlossary -> require(mutation.expectedVersion == document.version)
            is ManagementRetention -> require(mutation.expectedVersion == document.version && !document.contentExpired() && document.accessible)
        }
        // Serialized 64KiB preflight BEFORE any HTTP, including fresh authority.
        val bytes = mutation.body.toByteArray(Charsets.UTF_8)
        try { require(bytes.size <= SessionManagement.MAX_REQUEST_BYTES) } finally { bytes.fill(0) }
        val roleSave = if (loaded.document is ManagementRoles) RoleSaveDeadline(loaded.deadline) else null
        synchronized(this) {
            requireManagementCurrent(context); check(!managementSaveBlocked && managementBaseline?.loaded === loaded &&
                android.os.SystemClock.elapsedRealtime() < loaded.deadline)
            // Consume this card token before any potentially ambiguous dispatch. Only explicit Reload unfreezes it.
            managementSaveBlocked = true
            roleSave?.let { it.deadline = rolePageDeadline(it.deadline, managementAccess) }
        }
        managementAuthorizationSnapshot(context, true)
        if (roleSave != null) synchronized(this) {
            requireManagementCurrent(context)
            roleSave.deadline = rolePageDeadline(roleSave.deadline, managementAccess)
            check(android.os.SystemClock.elapsedRealtime() < roleSave.deadline) { "Role page expired; Reload required" }
        }
        val value = if (roleSave != null) managementSend(context, body = mutation.body, roleSave = roleSave)
            else managementSend(context, body = mutation.body)
        val saved = SessionManagement.saved(value, mutation, operation.sessionId)
        // Shortening a policy can immediately expire content. Its validated receipt is still authoritative metadata.
        if (saved !is ManagementRetention || !saved.contentExpired()) managementAuthorizationSnapshot(context, true)
        synchronized(this) {
            requireManagementCurrent(context)
            if (saved is ManagementRetention && saved.contentExpired()) managementContentExpiredLocked()
            if (saved is ManagementRoles) operation.releaseLoaded()
            // A dispatched role POST may finish after its deadline. Keep its verified receipt read-only, never renew the cap.
            val result = if (saved is ManagementRoles) ManagementLoaded(operation.tenantId, operation.sessionId, saved,
                rolePageDeadline(requireNotNull(roleSave).deadline, managementAccess))
                else ManagementLoaded(operation.tenantId, operation.sessionId, saved)
            return result.also { managementBaseline = ManagementBaseline(context.identity, it) }
        }
    }
    @Synchronized fun managementCanPage(loaded: ManagementLoaded, direction: RolePageDirection): Boolean {
        return try {
            val current = requireManagementBaseline(ManagementCard.ROLES, loaded, SessionManagement.id(requireWorkspace()), SessionManagement.id(sessionId))
            val context = requireNotNull(managementContext); requireManagementCurrent(context)
            check(managementAccess?.readable() == true)
            requireNotNull((current.document as? ManagementRoles)?.page).continuation(direction); true
        } catch (_: Exception) { false }
    }
    @Synchronized fun managementCanSave(loaded: ManagementLoaded): Boolean {
        if (managementBaseline?.loaded !== loaded || managementSaveBlocked || android.os.SystemClock.elapsedRealtime() >= loaded.deadline) return false
        if (loaded.document is ManagementRetention) {
            val policy = loaded.document
            val access = selectedSessionAccess
            return !policy.contentExpired() && policy.accessible && access != null && access.id == loaded.sessionId && access.tenantId == loaded.tenantId &&
                access.summary.state == "idle" &&
                access.summary.permissions.owner && access.summary.permissions.read && (access.expiresAt == null || System.currentTimeMillis() / 1000.0 < access.expiresAt)
        }
        return managementAccess?.writable(loaded.document.card) == true
    }
    @Synchronized fun managementPrivateAllowed(loaded: ManagementLoaded): Boolean = loaded.tenantId == activeTenantId && loaded.sessionId == sessionId &&
        managementContext?.operation?.card == loaded.document.card && (loaded.document is ManagementRetention || managementAccess?.readable() == true)
    private fun reconcileManagementSnapshotLocked(value: JSONObject, identity: Identity) {
        if (managementBaseline == null && managementContext == null) return
        requireCurrent(identity); val tenant = requireWorkspace(); val sid = requireNotNull(identity.session)
        if (!SessionManagement.ownerRead(value, tenant, sid)) {
            clearManagementLocked() // Ordinary polling reconciles only authority; never replaces any draft/document.
            return
        }
        val access = SessionManagement.access(value, tenant, sid)
        if (!access.readable() && managementBaseline?.loaded?.document !is ManagementRetention) clearManagementLocked()
        else managementAccess = access
    }
    // Content has a distinct owned context/baseline. Generic performRequest and create replay semantics stay unchanged.
    private class ContentContext(val identity: Identity, val operation: ContentOperation)
    private class ContentBaseline(val identity: Identity, val tenantId: String, val history: ContentHistory)
    private var contentContext: ContentContext? = null
    private var contentBaseline: ContentBaseline? = null
    private var contentAccess: ContentAccess? = null
    private var contentSaveBlocked = false
    private fun clearContentOperationLocked() { contentContext?.operation?.cancel(); contentContext = null }
    private fun clearContentLocked() {
        clearContentOperationLocked(); contentBaseline = null; contentAccess = null; contentSaveBlocked = false
    }
    @Synchronized fun cancelContent(operation: ContentOperation? = null) {
        operation?.cancel()
        if (operation == null || contentContext?.operation === operation) clearContentLocked()
    }
    @Synchronized fun beginContent(kind: ContentKind, segment: String?, loaded: ContentHistory? = null): ContentOperation {
        val tenant = requireWorkspace(); val sid = TranscriptContent.id(requireNotNull(sessionId)); requireNotNull(bearer)
        val seg = segment?.let { TranscriptContent.id(it) }
        if (kind != ContentKind.SEARCH) requireNotNull(seg)
        if (kind == ContentKind.SAVE || kind == ContentKind.PAGE) {
            val baseline = requireNotNull(contentBaseline) { "Explicit Load required" }; requireCurrent(baseline.identity)
            check(!contentSaveBlocked && baseline.tenantId == tenant && baseline.history === loaded && loaded != null && loaded.sessionId == sid && loaded.segmentId == seg) { "Reload required" }
            if (kind == ContentKind.PAGE) requireNotNull(loaded.historyPage) { "Legacy history has no page pin" }
        } else { contentBaseline = null; contentSaveBlocked = false }
        clearContentOperationLocked()
        return ContentOperation(kind, tenant, sid, seg, loaded).also { contentContext = ContentContext(captureIdentity(), it) }
    }
    private fun requireContentIdentity(context: ContentContext) {
        requireCurrent(context.identity)
        check(workspaceScope == WorkspaceScope.READY && activeTenantId == context.operation.tenantId && sessionId == context.operation.sessionId) { "Content identity changed" }
    }
    private fun requireContentCurrent(context: ContentContext) {
        requireContentIdentity(context)
        check(contentContext === context && contentContext?.operation?.nonce == context.operation.nonce && !context.operation.cancelled.get()) { "Content superseded" }
    }
    @Synchronized fun contentCurrent(operation: ContentOperation): Boolean {
        val context = contentContext ?: return false
        return context.operation === operation && contentAccess?.allowed() != false && try { requireContentCurrent(context); true } catch (_: Exception) { false }
    }
    private fun ownedContent(operation: ContentOperation): ContentContext = synchronized(this) {
        requireNotNull(contentContext).also { check(it.operation === operation); requireContentCurrent(it) }
    }
    private fun contentRejected(context: ContentContext, status: Int): HTTPRejected = HTTPRejected(status).also {
        it.requestGeneration = context.identity.generation; it.requestSession = context.identity.session
    }
    private fun contentResourceRejectedLocked(context: ContentContext, status: Int): Nothing {
        requireContentIdentity(context)
        val failure = contentRejected(context, status)
        if (status == 403) resetDirectory(true) else invalidateSession(context.identity.generation, context.identity.session)
        failure.contentClearedGeneration = identityGeneration; throw failure
    }
    // Dedicated ContentSend: fresh snapshots AND replies use the same JSON/mime/identity/8MiB stream bound.
    // Called only on the panel IO executor. Never while holding NativeAccount or API monitors over HTTP.
    private fun contentSend(context: ContentContext, suffix: String, body: String? = null,
        literal: String? = null, offset: Int = 0, historyRequest: ContentHistoryRequest? = null): JSONObject {
        val operation = context.operation
        val url = (base + "/v1/sessions/" + TranscriptContent.id(operation.sessionId) + suffix).toHttpUrl().newBuilder()
        if (historyRequest != null) {
            require(body == null && literal == null && offset == 0 && operation.kind in setOf(ContentKind.LOAD, ContentKind.PAGE))
            require(suffix == "/segments/" + TranscriptContent.id(operation.segmentId) + "/history")
            url.addQueryParameter("page_size", historyRequest.pageSize.toString())
                .addQueryParameter("machine_after", historyRequest.machineAfter).addQueryParameter("human_after", historyRequest.humanAfter)
            historyRequest.historyVersion?.let { url.addQueryParameter("history_version", it) }
        }
        if (literal != null) { require(suffix == "/search" && body == null && historyRequest == null) }
        if (literal != null) url.addQueryParameter("q", TranscriptContent.query(literal))
            .addQueryParameter("limit", TranscriptContent.SEARCH_LIMIT.toString()).addQueryParameter("offset", TranscriptContent.offset(offset).toString())
        val token = synchronized(this) { requireContentCurrent(context); requireNotNull(context.identity.token) }
        val request = Request.Builder().url(url.build()).header("Authorization", "Bearer " + token)
            .header("Accept", "application/json").header("Accept-Encoding", "identity")
        if (body == null) request.get() else request.post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
        // No Idempotency-Key, retries, generic request(), or persistent receipt. One attempt per explicit command.
        val call = transport.newCall(request.build()); operation.attach(call)
        try { call.execute().use { response ->
            synchronized(this) {
                // Status authority: identity GEN/bearer/tenant/SID BEFORE cancel/nonce and before stream/body.
                requireContentIdentity(context)
                if (response.code == 401) {
                    val failure = contentRejected(context, 401); logout(); failure.contentClearedGeneration = identityGeneration; throw failure
                }
                requireContentCurrent(context)
                if (response.code in setOf(403, 404, 410)) contentResourceRejectedLocked(context, response.code)
                if (response.code == 409 && historyRequest != null) {
                    contentSaveBlocked = true; throw ContentHistoryChanged() // Route/status only; never read raw error body.
                }
                if (response.code != (if (body == null) 200 else 201)) throw contentRejected(context, response.code)
            }
            return TranscriptContent.readJSON(response) { synchronized(this) { requireContentCurrent(context) } }
        } } finally { operation.detach(call) }
    }
    private fun contentAuthorizationSnapshot(context: ContentContext, writing: Boolean): ContentAccess {
        val value = contentSend(context, "")
        synchronized(this) {
            requireContentCurrent(context)
            // Fresh authority is not initial cached-false denial. Losing edit while holding private editing state clears it.
            val editRequired = writing || (contentBaseline != null && contentAccess?.edit == true)
            if (TranscriptContent.accessDenied(value, context.operation.tenantId, context.operation.sessionId, editRequired)) contentResourceRejectedLocked(context, 403)
            val access = TranscriptContent.access(value, context.operation.tenantId, context.operation.sessionId)
            if (!access.allowed(editRequired)) contentResourceRejectedLocked(context, 410)
            contentAccess = access; return access
        }
    }
    fun loadContent(operation: ContentOperation): ContentHistory {
        val context = ownedContent(operation); check(operation.kind == ContentKind.LOAD)
        contentAuthorizationSnapshot(context, false)
        val request = ContentHistoryRequest()
        val value = contentSend(context, "/segments/" + TranscriptContent.id(operation.segmentId) + "/history", historyRequest = request)
        val history = TranscriptContent.history(value, operation.sessionId, requireNotNull(operation.segmentId), request)
        contentAuthorizationSnapshot(context, false)
        synchronized(this) { requireContentCurrent(context); contentBaseline = ContentBaseline(context.identity, operation.tenantId, history); contentSaveBlocked = false }
        return history
    }
    fun pageContent(operation: ContentOperation, loaded: ContentHistory, request: ContentHistoryRequest): ContentHistory {
        val context = ownedContent(operation); check(operation.kind == ContentKind.PAGE && operation.loaded === loaded)
        val pin = requireNotNull(loaded.historyPage)
        check(request.historyVersion == pin.version && request.pageSize == pin.pageSize)
        val machineMove = request.machineAfter != pin.machineAfter; val humanMove = request.humanAfter != pin.humanAfter
        require(machineMove != humanMove)
        require(if (machineMove) request.machineAfter in listOfNotNull(pin.machineNext, pin.machinePrevious) && request.humanAfter == pin.humanAfter
            else request.humanAfter in listOfNotNull(pin.humanNext, pin.humanPrevious) && request.machineAfter == pin.machineAfter)
        synchronized(this) { requireContentCurrent(context); check(!contentSaveBlocked && contentBaseline?.history === loaded) }
        contentAuthorizationSnapshot(context, false)
        val value = contentSend(context, "/segments/" + TranscriptContent.id(operation.segmentId) + "/history", historyRequest = request)
        val updated = TranscriptContent.history(value, operation.sessionId, requireNotNull(operation.segmentId), request)
        require(TranscriptContent.sameHistoryPin(loaded, updated)) { "History pin baseline changed" }
        contentAuthorizationSnapshot(context, false)
        synchronized(this) {
            requireContentCurrent(context); check(!contentSaveBlocked && contentBaseline?.history === loaded)
            contentBaseline = ContentBaseline(context.identity, operation.tenantId, updated); operation.loaded = updated
        }
        return updated // Replace only after full page + fresh authority; failed navigation retains private baseline.
    }
    fun searchContent(operation: ContentOperation, query: String, offset: Int): ContentSearchPage {
        val context = ownedContent(operation); check(operation.kind == ContentKind.SEARCH)
        val literal = TranscriptContent.query(query); TranscriptContent.offset(offset)
        contentAuthorizationSnapshot(context, false)
        val value = contentSend(context, "/search", literal = literal, offset = offset)
        val page = TranscriptContent.search(value, operation.sessionId, literal, offset)
        contentAuthorizationSnapshot(context, false)
        synchronized(this) { requireContentCurrent(context) }; return page
    }
    fun saveContent(operation: ContentOperation, loaded: ContentHistory, source: String, translated: String, reason: String): ContentHistory {
        val context = ownedContent(operation); check(operation.kind == ContentKind.SAVE)
        // Actual serialized UTF-8 <= server 64KiB BEFORE any HTTP (even fresh auth). Text codepoints alone are not enough.
        val body = TranscriptContent.encodedPatch(loaded, source, translated, reason)
        synchronized(this) { requireContentCurrent(context); check(!contentSaveBlocked && contentBaseline?.history === loaded && operation.loaded === loaded) }
        try {
            contentAuthorizationSnapshot(context, true)
            val value = contentSend(context, "/segments/" + TranscriptContent.id(operation.segmentId) + "/edits", body)
            val saved = TranscriptContent.saved(value, operation.sessionId, requireNotNull(operation.segmentId), loaded.editVersion)
            val updated = loaded.saved(saved)
            contentAuthorizationSnapshot(context, true)
            synchronized(this) {
                requireContentCurrent(context); contentBaseline = ContentBaseline(context.identity, operation.tenantId, updated); operation.loaded = updated
                contentSaveBlocked = updated.historyPage != null // Saved paged pin is stale; Reload before another page/save.
            }
            return updated
        } catch (failure: Exception) {
            synchronized(this) { if (contentContext === context && contentBaseline?.history === loaded) contentSaveBlocked = true }
            throw failure // 409 and uncertain POST keep baseline/draft; only explicit Reload unblocks saving.
        }
    }
    @Synchronized fun contentCanSave(loaded: ContentHistory): Boolean = contentBaseline?.history === loaded && !contentSaveBlocked && contentAccess?.allowed(true) == true
    @Synchronized fun contentCanPage(loaded: ContentHistory): Boolean = loaded.historyPage != null && contentBaseline?.history === loaded && !contentSaveBlocked && contentAccess?.allowed() == true
    @Synchronized fun contentCanEdit(loaded: ContentHistory): Boolean = contentBaseline?.history === loaded && contentAccess?.allowed(true) == true
    // Normal matching caption refreshes reconcile only rights, never replace a human draft or load history.
    private fun reconcileContentSnapshotLocked(value: JSONObject, identity: Identity) {
        requireCurrent(identity)
        val tenant = requireWorkspace(); val sid = requireNotNull(identity.session)
        val privateContent = contentBaseline != null || contentContext != null || contentAccess != null
        val editing = contentBaseline != null && contentAccess?.edit == true
        val denied = TranscriptContent.accessDenied(value, tenant, sid, editing)
        val permissions = value.opt("permissions") as JSONObject
        if (permissions.opt("read") == false || (privateContent && denied)) {
            val failure = HTTPRejected(403).also { it.requestGeneration = identity.generation; it.requestSession = sid }
            resetDirectory(true); failure.contentClearedGeneration = identityGeneration; throw failure
        }
        if (privateContent) {
            val access = TranscriptContent.access(value, tenant, sid)
            if (!access.allowed(editing)) {
                val failure = HTTPRejected(410).also { it.requestGeneration = identity.generation; it.requestSession = sid }
                invalidateSession(identity.generation, sid); failure.contentClearedGeneration = identityGeneration; throw failure
            }
            contentAccess = access
        }
    }
    // Export has its own nonce and authority; it never reuses or rotates creation idempotency keys.
    private class ExportContext(val identity: Identity, val operation: TranscriptExportOperation)
    private class ExportCopyAuthorization(val receipt: TranscriptExportReceipt, val access: SelectedSessionAccess)
    private var exportContext: ExportContext? = null
    private var exportReceipt: TranscriptExportReceipt? = null
    private var exportCopyAuthorization: ExportCopyAuthorization? = null
    private fun clearExportLocked() {
        exportContext?.operation?.cancelled?.set(true); exportContext = null
        exportCopyAuthorization = null; exportReceipt?.close(); exportReceipt = null
    }
    @Synchronized fun cancelExport(operation: TranscriptExportOperation? = null) {
        operation?.cancelled?.set(true)
        if (operation == null || exportContext?.operation === operation) clearExportLocked()
    }
    @Synchronized fun mayExport(): Boolean {
        val tenant = activeTenantId ?: return false; val sid = sessionId ?: return false
        return bearer != null && workspaceScope == WorkspaceScope.READY && TranscriptExport.mayExport(selectedSessionAccess, tenant, sid)
    }
    @Synchronized fun beginExport(format: TranscriptFormat, edition: TranscriptEdition): TranscriptExportOperation {
        check(mayExport()) { "Read and export permission required" }
        val tenant = requireWorkspace(); val sid = validId(requireNotNull(sessionId))
        clearExportLocked()
        return TranscriptExportOperation(sid, tenant, format, edition).also { exportContext = ExportContext(captureIdentity(), it) }
    }
    private fun requireExportIdentity(context: ExportContext) {
        requireCurrent(context.identity)
        check(workspaceScope == WorkspaceScope.READY && activeTenantId == context.operation.tenantId && sessionId == context.operation.sessionId) { "Export scope changed" }
    }
    private fun requireExportCurrent(context: ExportContext) {
        requireExportIdentity(context)
        check(exportContext === context && exportContext?.operation?.nonce == context.operation.nonce && !context.operation.cancelled.get()) { "Export superseded" }
    }
    @Synchronized fun exportCurrent(operation: TranscriptExportOperation): Boolean {
        val context = exportContext ?: return false
        if (context.operation !== operation) return false
        return try { requireExportCurrent(context); true } catch (_: Exception) { false }
    }
    private fun exportContext(operation: TranscriptExportOperation): ExportContext = synchronized(this) {
        requireNotNull(exportContext).also { check(it.operation === operation); requireExportCurrent(it) }
    }
    private fun makeExportRequest(context: ExportContext, snapshot: Boolean): Request {
        val operation = context.operation
        val path = "/v1/sessions/" + validId(operation.sessionId) + if (snapshot) "" else "/transcript/export"
        val url = URI(base + path + if (snapshot) "" else "?format=" + operation.format.query + "&edition=" + operation.edition.query)
        val origin = URI(base)
        require(url.scheme == origin.scheme && url.host == origin.host && url.port == origin.port && url.rawUserInfo == null && url.rawFragment == null)
        val token = synchronized(this) { requireExportCurrent(context); requireNotNull(context.identity.token) }
        return Request.Builder().url(url.toString()).get().header("Authorization", "Bearer " + token)
            .header("Accept", if (snapshot) "application/json" else operation.format.mime).header("Accept-Encoding", "identity").build()
    }
    private fun performExportRead(context: ExportContext, request: Request, snapshot: Boolean): Pair<ByteArray, String?> {
        synchronized(this) { requireExportCurrent(context) }
        // Exactly one attempt. No account/API monitor during execute, body read or fresh authorization HTTP.
        transport.newCall(request).execute().use { response ->
            synchronized(this) {
                // Identity/bearer/SID/tenant first. A CURRENT 401 wins cancel/nonce filtering; an old identity never clears a newer one.
                requireExportIdentity(context)
                if (response.code == 401) {
                    logout()
                    throw HTTPRejected(401).also {
                        it.requestGeneration = context.identity.generation; it.requestSession = context.identity.session
                        it.exportClearedGeneration = identityGeneration
                    }
                }
                requireExportCurrent(context)
            }
            if (response.code != 200) throw HTTPRejected(response.code).also {
                it.requestGeneration = context.identity.generation; it.requestSession = context.identity.session
            }
            val headers = if (snapshot) null else TranscriptExport.headers(response.headers, context.operation.format)
            val bytes = TranscriptExport.readBody(response, if (snapshot) 1048576 else TranscriptExport.MAX_BYTES) {
                synchronized(this) { requireExportCurrent(context) }
            }
            try {
                synchronized(this) { requireExportCurrent(context) }
                return Pair(bytes, headers?.resultVersion)
            } catch (failure: Exception) { bytes.fill(0); throw failure }
        }
    }
    private fun requireExportAccess(context: ExportContext, access: SelectedSessionAccess) {
        check(TranscriptExport.mayExport(access, context.operation.tenantId, context.operation.sessionId)) { "Read and export permission required or expired" }
    }
    private fun exportAuthorizationSnapshot(context: ExportContext): SelectedSessionAccess {
        val bytes = performExportRead(context, makeExportRequest(context, snapshot = true), snapshot = true).first
        try {
            TranscriptExport.validateUtf8(bytes)
            val value = JSONObject(String(bytes, Charsets.UTF_8))
            require(value.has("expires_at")) { "Explicit expiry required" }
            val access = DirectoryMetadata.selected(value, context.operation.tenantId, context.operation.sessionId)
            requireExportAccess(context, access)
            synchronized(this) { requireExportCurrent(context); selectedSessionAccess = access }
            return access
        } finally { bytes.fill(0) }
    }
    fun exportTranscript(operation: TranscriptExportOperation): TranscriptExportReceipt {
        val context = exportContext(operation)
        val before = exportAuthorizationSnapshot(context); requireExportAccess(context, before)
        val (bytes, version) = performExportRead(context, makeExportRequest(context, snapshot = false), snapshot = false)
        var retained = false
        try {
            TranscriptExport.validateUtf8(bytes)
            val after = exportAuthorizationSnapshot(context); requireExportAccess(context, after)
            synchronized(this) {
                requireExportCurrent(context)
                val receipt = TranscriptExportReceipt(operation, requireNotNull(version), bytes)
                exportReceipt?.close(); exportReceipt = receipt; exportCopyAuthorization = null; retained = true
                return receipt
            }
        } finally { if (!retained) bytes.fill(0) }
    }
    private fun validateExportReceiptLocked(receipt: TranscriptExportReceipt): ExportContext {
        val context = requireNotNull(exportContext)
        requireExportCurrent(context)
        check(exportReceipt === receipt && receipt.operation === context.operation) { "Export receipt superseded" }
        requireExportAccess(context, requireNotNull(selectedSessionAccess)); receipt.validate(); return context
    }
    @Synchronized fun exportMetadata(operation: TranscriptExportOperation): TranscriptExportMetadata? {
        if (!exportCurrent(operation)) return null
        val receipt = exportReceipt ?: return null
        return if (TranscriptExport.mayExport(selectedSessionAccess, operation.tenantId, operation.sessionId)) receipt.metadata else null
    }
    @Synchronized fun exportReceipt(operation: TranscriptExportOperation): TranscriptExportReceipt {
        check(exportCurrent(operation)); return requireNotNull(exportReceipt).also { validateExportReceiptLocked(it) }
    }
    fun authorizeExportCopy(receipt: TranscriptExportReceipt) {
        val context = synchronized(this) { validateExportReceiptLocked(receipt); exportCopyAuthorization = null; requireNotNull(exportContext) }
        val access = exportAuthorizationSnapshot(context) // IO executor only; never inside an account/API monitor.
        synchronized(this) {
            requireExportCurrent(context); validateExportReceiptLocked(receipt); requireExportAccess(context, access)
            exportCopyAuthorization = ExportCopyAuthorization(receipt, access)
        }
    }
    @Synchronized fun commitExportCopy(context: android.content.Context, request: TranscriptPickerRequest, document: TranscriptCreatedDocument) {
        val receipt = request.receipt; val operation = validateExportReceiptLocked(receipt)
        val authorization = requireNotNull(exportCopyAuthorization)
        check(authorization.receipt === receipt && document.belongsTo(request)) { "Save superseded" }
        requireExportAccess(operation, authorization.access)
        // Called under NativeAccount's write-token monitor. No dispatch/network/yield between checks/open/write.
        try { document.writeNewCopy(context, request) } finally { clearExportLocked() }
    }
    fun login(email: String, password: String) {
        val identity = synchronized(this) { logout(); captureIdentity() }
        val value = performRequest("/v1/auth/client-login", JSONObject().put("email", email).put("password", password).toString(), false, null, identity)
        val token = value.getString("access_token").also { require(it.isNotBlank()) }
        synchronized(this) { requireCurrent(identity); bearer = token }
    }
    // Called synchronously at the account boundary, before dispatching any directory HTTP.
    @Synchronized fun resetDirectory(workspace: Boolean): Long {
        clearGateResourceLocked(); clearContentLocked(); clearExportLocked(); clearManagementLocked()
        identityGeneration += 1; sessionId = null; pendingSession = null; pendingTrack = null; selectedSessionAccess = null
        if (workspace) { workspaceScope = WorkspaceScope.UNCERTAIN; activeTenantId = null }
        return identityGeneration
    }
    @Synchronized fun requireWorkspace(): String {
        requireNotNull(bearer) { "Login required" }
        check(workspaceScope == WorkspaceScope.READY) { "Refresh workspaces first" }
        return requireNotNull(activeTenantId)
    }
    @Synchronized fun mayCapture(): Boolean = !needsFreshCapture && workspaceScope == WorkspaceScope.READY &&
        selectedSessionAccess?.let { it.id == sessionId && it.tenantId == activeTenantId && it.mayCapture() } == true
    private fun directoryIdentity(expectedGeneration: Long): Identity = synchronized(this) {
        check(identityGeneration == expectedGeneration) { "Request superseded" }; captureIdentity()
    }
    private fun reconcileWorkspaces(identity: Identity): WorkspaceDirectory {
        val result = DirectoryMetadata.workspaces(performRequest("/v1/workspaces", null, true, null, identity))
        synchronized(this) {
            requireCurrent(identity); activeTenantId = result.activeTenantId; workspaceScope = WorkspaceScope.READY
        }
        return result
    }
    fun workspaces(expectedGeneration: Long = resetDirectory(true)): WorkspaceDirectory =
        reconcileWorkspaces(directoryIdentity(expectedGeneration))
    fun selectWorkspace(id: String, expectedGeneration: Long = resetDirectory(true)): WorkspaceDirectory {
        val target = DirectoryMetadata.id(id); val identity = directoryIdentity(expectedGeneration)
        // Even selecting the displayed home ID must POST: a recovery GET does not persist token scope.
        try { performRequest("/v1/workspaces/" + target + "/select", "{}", true, null, identity) }
        catch (failure: Exception) {
            if ((failure as? HTTPRejected)?.status == 401) throw failure
            synchronized(this) { requireCurrent(identity) }
        }
        // POST success, rejection and timeout are all ambiguous. Only this GET authorizes READY.
        return reconcileWorkspaces(identity)
    }
    fun sessions(expectedGeneration: Long = generation()): List<SessionSummary> {
        val identity = directoryIdentity(expectedGeneration); val tenant = synchronized(this) { requireCurrent(identity); requireWorkspace() }
        val result = DirectoryMetadata.sessions(performRequest("/v1/sessions", null, true, null, identity), tenant)
        synchronized(this) { requireCurrent(identity); check(requireWorkspace() == tenant) }
        return result // This metadata list never adopts a session ID.
    }
    private fun requireFreshReadFlag(value: JSONObject, tenant: String, sid: String, identity: Identity) {
        // Known matching read=false is a typed resource rejection before restrictive legacy projection parsing.
        TranscriptContent.accessDenied(value, tenant, sid, false)
        if ((value.opt("permissions") as JSONObject).opt("read") == false) synchronized(this) {
            requireCurrent(identity); throw HTTPRejected(403).also { it.requestGeneration = identity.generation; it.requestSession = identity.session }
        }
    }
    fun selectSession(id: String, expectedGeneration: Long = resetDirectory(false)): SelectedSessionRead {
        val sid = DirectoryMetadata.id(id); val identity = directoryIdentity(expectedGeneration)
        val tenant = synchronized(this) { requireCurrent(identity); requireWorkspace() }
        val captureFence = synchronized(this) { captureAuthorityFence }
        val value = performRequest("/v1/sessions/" + sid, null, true, null, identity)
        requireFreshReadFlag(value, tenant, sid, identity)
        val projection = CaptionProjection.parse(value, sid)
        val access = DirectoryMetadata.selected(value, tenant, sid)
        synchronized(this) {
            requireCurrent(identity); check(requireWorkspace() == tenant)
            clearGateLocked(); clearContentLocked(); clearExportLocked(); clearManagementLocked(); sessionId = sid; selectedSessionAccess = access
            acceptCaptureSnapshotLocked(access, captureFence); reconcileGateSnapshotLocked(value, tenant, sid)
        }
        return SelectedSessionRead(access, projection)
    }
    fun createSession(body: JSONObject = JSONObject().put("title", "Android microphone session").put("scenario", "conversation").put("language_pair", "yue-zh-CN")) {
        val requestedBody = body.toString()
        val operation = synchronized(this) {
            requireNotNull(bearer) { "Login required" }; requireWorkspace()
            val old = pendingSession
            if (old != null && old.body == requestedBody && old.identity.generation == identityGeneration && old.identity.token == bearer && old.identity.session == sessionId) old
            else {
                clearGateResourceLocked(); clearContentLocked(); clearExportLocked(); clearManagementLocked(); identityGeneration += 1; sessionId = null; pendingTrack = null; selectedSessionAccess = null
                PendingCreate(UUID.randomUUID().toString(), requestedBody, captureIdentity()).also { pendingSession = it }
            }
        }
        // Failed/uncertain results (including 409 or expiry) retain it, except a current authenticated 401.
        // Only an explicit user call may send it again; there is no TTL-based key rotation.
        requireReplayAvailable(operation)
        val value = performRequest("/v1/sessions", operation.body, true, operation.key, operation.identity)
        val sid = validId(if (value.has("id")) value.getString("id") else value.getJSONObject("session").getString("id"))
        val snapshot = if (value.has("id")) value else value.getJSONObject("session")
        CaptionProjection.parse(snapshot, sid)
        val access = DirectoryMetadata.selected(snapshot, requireWorkspace(), sid)
        synchronized(this) {
            requireCurrent(operation.identity); check(pendingSession?.key == operation.key) { "Request superseded" }
            sessionId = sid; selectedSessionAccess = access; reconcileGateSnapshotLocked(snapshot, requireWorkspace(), sid); clearSessionOperation(operation.key)
        }
    }
    private fun requireReplayAvailable(operation: PendingCreate) {
        check(android.os.SystemClock.elapsedRealtime() < operation.replayDeadline) { "Idempotency result unavailable; verify prior result, change operation or log in again" }
    }
    private fun clearSessionOperation(capturedKey: String) { if (pendingSession?.key == capturedKey) pendingSession = null }
    private fun clearTrackOperation(capturedKey: String) { if (pendingTrack?.key == capturedKey) pendingTrack = null }
    fun snapshot(): JSONObject {
        val identity = synchronized(this) { captureIdentity() }
        val sid = validId(requireNotNull(identity.session))
        val captureFence = synchronized(this) { captureAuthorityFence }
        val value = performRequest("/v1/sessions/" + sid, null, true, null, identity)
        synchronized(this) { reconcileManagementSnapshotLocked(value, identity); reconcileContentSnapshotLocked(value, identity) }
        CaptionProjection.parse(value, sid)
        val access = DirectoryMetadata.selected(value, requireWorkspace(), sid)
        synchronized(this) {
            requireCurrent(identity); check(sessionId == sid) { "Request superseded" }
            acceptCaptureSnapshotLocked(access, captureFence); reconcileGateSnapshotLocked(value, requireWorkspace(), sid)
        }
        return value
    }
    // Opaque generation only; credentials never leave the API through an account scope.
    @Synchronized fun generation(): Long = identityGeneration
    @Synchronized fun current(generation: Long, sid: String?): Boolean = identityGeneration == generation && sessionId == sid
    @Synchronized fun invalidateSession(generation: Long, sid: String?): Boolean {
        if (!current(generation, sid)) return false
        clearGateResourceLocked(); clearContentLocked(); clearExportLocked(); clearManagementLocked()
        identityGeneration += 1; sessionId = null; pendingSession = null; pendingTrack = null; selectedSessionAccess = null
        return true // resource access revoked; retain bearer for explicit new-session action
    }
    @Synchronized fun invalidateDirectory(generation: Long, sid: String?): Boolean {
        if (!current(generation, sid)) return false
        resetDirectory(true); return true
    }
    fun createTrack(body: JSONObject = JSONObject().put("source_type", "mic").put("client_instance", instance)): TrackLease {
        val requestedBody = body.toString()
        val operation = synchronized(this) {
            requireNotNull(bearer) { "Login required" }; validId(requireNotNull(sessionId)); check(mayCapture()) { "Capture permission required" }
            val old = pendingTrack
            if (old != null && old.body == requestedBody && old.identity.generation == identityGeneration && old.identity.token == bearer && old.identity.session == sessionId) old
            else PendingCreate(UUID.randomUUID().toString(), requestedBody, captureIdentity()).also { pendingTrack = it }
        }
        val sid = requireNotNull(operation.identity.session)
        // A replay can return only a still-created, unconnected, unexpired original lease.
        // 409 idempotency_result_unavailable stays pending: no automatic new key/track/retry.
        requireReplayAvailable(operation)
        val value = performRequest("/v1/sessions/" + sid + "/tracks", operation.body, true, operation.key, operation.identity)
        val track = value.getJSONObject("track")
        require(track.getInt("sample_rate") == 16000 && value.getInt("expires_in") in 1..300)
        val epoch = track.getLong("epoch"); require(epoch in 0..0xffffffffL)
        val generation = track.getLong("lease_generation"); require(generation >= 0)
        val lease = TrackLease(sid, validId(track.getString("id")), epoch.toUInt(), generation,
            validStreamToken(value.getString("stream_token")), streamURL(value.getString("ws_url")))
        synchronized(this) {
            requireCurrent(operation.identity); check(pendingTrack?.key == operation.key) { "Request superseded" }
            clearTrackOperation(operation.key)
        }
        return lease
    }
    fun renew(lease: TrackLease): String {
        val identity = synchronized(this) { captureIdentity().also { check(it.session == lease.sessionId) { "Request superseded" } } }
        val value = performRequest("/v1/sessions/" + validId(lease.sessionId) + "/tracks/" + validId(lease.trackId) + "/renew", "{}", true, null, identity)
        require(value.getString("track_id") == lease.trackId && value.getInt("expires_in") in 1..300)
        return validStreamToken(value.getString("stream_token"))
    }
    private fun validStreamToken(value: String): String {
        // 32-byte random/HMAC credentials are unpadded URL-safe base64.
        require(value.matches(Regex("[A-Za-z0-9_-]{43}"))) { "Invalid stream credential" }; return value
    }
    private fun streamURL(path: String): String {
        // A server response may not move a stream credential to a different origin.
        val origin = URI(base); val target = origin.resolve(path)
        val scheme = when (origin.scheme) { "https" -> "wss"; else -> "ws" }
        require(target.scheme in listOf(origin.scheme, scheme) && target.host == origin.host && target.port == origin.port)
        require(target.rawUserInfo == null && target.rawQuery == null && target.rawFragment == null && target.path == "/v1/streams")
        return URI(scheme, null, target.host, target.port, target.path, null, null).toString()
    }
    @Synchronized fun logout() { clearGateResourceLocked(); clearLoginsLocked(); clearContentLocked(); clearExportLocked(); clearManagementLocked(); credentialGeneration += 1; identityGeneration += 1; bearer = null; sessionId = null; pendingSession = null; pendingTrack = null; selectedSessionAccess = null; activeTenantId = null; workspaceScope = WorkspaceScope.UNCERTAIN }
    private fun validId(value: String): String { require(value.matches(Regex("[A-Za-z0-9_-]{1,128}"))); return value }
}
// Deliberately not a data class: generated toString must not expose stream_token.
class SelectedSessionRead(val access: SelectedSessionAccess, val projection: CaptionProjection)
class TrackLease(val sessionId: String, val trackId: String, val epoch: UInt, val generation: Long, var token: String?, val url: String)

// No network IO under this monitor. Every UI caption mutation is scoped to this account epoch.
data class NativeDirectoryView(val epoch: Long, val workspaces: List<WorkspaceRow>, val sessions: List<SessionSummary>,
    val selected: SelectedSessionAccess?, val activeTenantId: String?, val scope: NativeApi.WorkspaceScope)
class NativeScope internal constructor(val api: NativeApi, internal val epoch: Long,
    val sessionId: String?, internal val apiGeneration: Long, internal val serial: Long, internal val owner: Any?, internal val creation: Boolean = false)

class NativeExportTicket internal constructor(internal val scope: NativeScope, internal val operation: TranscriptExportOperation) {
    val api get() = scope.api
}

object NativeAccount {
    private var api: NativeApi? = null
    private var epoch = 0L
    private var requestSerial = 0L
    private var runOwner: Any? = null
    private var directoryEpoch = 0L
    private var failurePublication: NativeScope? = null
    private var failureEpoch = -1L
    private var failureSerial = -1L
    private var workspaceRows: List<WorkspaceRow> = emptyList()
    private var sessionRows: List<SessionSummary> = emptyList()
    private var selected: SelectedSessionAccess? = null
    private var captionFeed: CaptionChangeFeed? = null
    private var captionFeedOwner: Any? = null
    private var needsFreshCapture = false
    @Volatile private var exportTicket: NativeExportTicket? = null
    @Volatile private var contentTicket: NativeContentTicket? = null
    @Volatile private var managementTicket: NativeManagementTicket? = null
    @Volatile private var gateTicket: NativeGateTicket? = null
    @Volatile private var gateBusyTicket: NativeGateTicket? = null
    private var gateSerial = 0L
    private var gateFailureTicket: NativeGateTicket? = null
    private var gateFailureView: NativeGateView? = null
    @Volatile private var loginTicket: NativeLoginTicket? = null
    private var loginSerial = 0L
    private var loginClearNonce: UUID? = null
    private var managementSerial = 0L
    private var managementFailureTicket: NativeManagementTicket? = null
    private var managementFailureView: NativeManagementView? = null
    private var contentSerial = 0L
    private var contentFailureTicket: NativeContentTicket? = null
    private var contentFailureView: NativeContentView? = null
    @Volatile var active = false; private set
    private fun capture(value: NativeApi, creation: Boolean = false) = NativeScope(value, epoch, value.sessionId, value.generation(), requestSerial, runOwner, creation)
    private fun accountMatches(scope: NativeScope) = api === scope.api && epoch == scope.epoch && runOwner === scope.owner
    private fun current(scope: NativeScope) = accountMatches(scope) && scope.serial == requestSerial && scope.api.current(scope.apiGeneration, scope.sessionId)
    private fun resetCaptions() { captionFeed?.reset(); requestSerial += 1; NativeState.clearCaptions() }
    private fun clearDirectory(all: Boolean) {
        clearAccountGateLocked(); clearAccountLoginsLocked(); clearAccountContentLocked(); clearAccountExportLocked(); clearAccountManagementLocked()
        loginClearNonce = null; needsFreshCapture = false; directoryEpoch += 1; sessionRows = emptyList(); selected = null
        if (all) workspaceRows = emptyList()
    }
    private fun clearAccountGateLocked() {
        gateSerial += 1; gateTicket?.operation?.cancel(); gateTicket = null; gateBusyTicket = null; api?.cancelGate()
        gateFailureTicket = null; gateFailureView = null
    }
    fun cancelGate(ticket: NativeGateTicket? = null) {
        ticket?.operation?.cancel()
        synchronized(this) {
            if (ticket == null || gateTicket === ticket) clearAccountGateLocked()
            else ticket.api.cancelGate(ticket.operation)
        }
    }
    @Synchronized fun gatePending(): Boolean = gateBusyTicket != null
    @Synchronized fun gateView(): NativeGateView {
        val value = api
        return NativeGateView(value, epoch, value?.generation(), value?.gateCredential(), value?.activeTenantId, value?.sessionId,
            value?.gateVisible() == true && sourceIdleForExport())
    }
    @Synchronized fun beginGate(saving: Boolean, loaded: CaptureGateLoaded? = null): NativeGateTicket {
        if (!sourceIdleForExport() || gatePending()) throw CaptureGateFailure(CaptureGateError.BUSY)
        val value = idleAPI()
        // API checks old/wrong opaque objects before either owner changes the operation nonce.
        val operation = value.beginGate(saving, loaded)
        if (saving) needsFreshCapture = true
        NativeStartGate.cancel(); gateTicket?.operation?.cancel(); gateSerial += 1
        gateFailureTicket = null; gateFailureView = null
        return NativeGateTicket(value, epoch, value.generation(), value.gateCredential(), gateSerial, operation).also {
            gateTicket = it; gateBusyTicket = it
        }
    }
    @Synchronized fun gateCurrent(ticket: NativeGateTicket): Boolean = api === ticket.api && epoch == ticket.epoch &&
        gateTicket === ticket && gateSerial == ticket.serial && sourceIdleForExport() &&
        ticket.api.current(ticket.generation, ticket.operation.sessionId) && ticket.api.activeTenantId == ticket.operation.tenantId &&
        ticket.api.gateCurrent(ticket.operation)
    @Synchronized fun gateCanLoad(): Boolean = api?.gateAvailable() == true && sourceIdleForExport() && !gatePending()
    @Synchronized fun gateCanSave(ticket: NativeGateTicket, loaded: CaptureGateLoaded): Boolean =
        gateCurrent(ticket) && ticket.api.gateCanSave(loaded)
    @Synchronized fun gatePrivateAllowed(ticket: NativeGateTicket, loaded: CaptureGateLoaded): Boolean =
        gateCurrent(ticket) && ticket.api.gatePrivateAllowed(loaded)
    @Synchronized fun finishGate(ticket: NativeGateTicket) {
        if (gateBusyTicket === ticket) gateBusyTicket = null // Late finally never unlocks a successor.
    }
    @Synchronized fun gateSaved(ticket: NativeGateTicket) {
        if (!gateCurrent(ticket)) return
        needsFreshCapture = true; selected = ticket.api.selectedSessionAccess; directoryEpoch += 1
    }
    @Synchronized fun captureReady(): Boolean = !needsFreshCapture && api?.mayCapture() == true
    @Synchronized fun gateFailure(ticket: NativeGateTicket, failure: Exception): Boolean {
        val rejected = failure as? CaptureGateFailure ?: return false
        // Producer credential authority is first: no epoch/SID/nonce/cancel before a current 401.
        if (api === ticket.api && ticket.api.gateCredentialRevoked(rejected)) {
            NativeStartGate.cancel(); clearDirectory(true); resetCaptions(); epoch += 1; api = null
        } else {
            if (api !== ticket.api || epoch != ticket.epoch) return false
            val exact = rejected.generation == ticket.generation && rejected.credential == ticket.credential &&
                rejected.tenantId == ticket.operation.tenantId && rejected.sessionId == ticket.operation.sessionId
            if (!exact || rejected.kind !in setOf(CaptureGateError.FORBIDDEN, CaptureGateError.EXPIRED) ||
                !ticket.api.gateResourceCleared(rejected)) return false
            NativeStartGate.cancel(); clearDirectory(rejected.kind == CaptureGateError.FORBIDDEN); resetCaptions(); epoch += 1
        }
        gateFailureTicket = ticket; gateFailureView = gateView()
        NativeState.warning = CaptureGate.message(rejected.kind); return true
    }
    @Synchronized fun gateFailureCurrent(ticket: NativeGateTicket): Boolean = gateFailureTicket === ticket &&
        gateFailureView?.sameIdentity(gateView()) == true
    private fun clearAccountLoginsLocked() {
        loginSerial += 1; loginTicket?.operation?.cancel(); loginTicket = null; api?.cancelLogins()
    }
    fun cancelLogins(ticket: NativeLoginTicket? = null) {
        ticket?.operation?.cancel()
        synchronized(this) {
            if (ticket == null || loginTicket === ticket) clearAccountLoginsLocked()
            else ticket.api.cancelLogins(ticket.operation)
        }
    }
    @Synchronized fun inventoryView(): NativeLoginView {
        val value = api
        return NativeLoginView(value, value?.inventoryCredential(), value?.inventorySignedIn() == true && sourceIdleForExport())
    }
    @Synchronized fun beginLogins(after: String? = null, loaded: LoginLoaded? = null, target: LoginRow? = null): NativeLoginTicket {
        check(!gatePending()) { "Capture gate pending" }
        NativeStartGate.cancel(); check(sourceIdleForExport()) { "Stop microphone first" }
        val value = idleAPI()
        // Validate selected loaded object/Next cursor before replacing the owner. No workspace/content/SID gate.
        val operation = value.beginLogins(after, loaded, target)
        loginTicket?.operation?.cancel(); loginSerial += 1
        return NativeLoginTicket(value, value.inventoryCredential(), loginSerial, operation).also { loginTicket = it }
    }
    @Synchronized fun inventoryCurrent(ticket: NativeLoginTicket): Boolean = api === ticket.api &&
        ticket.credential == ticket.api.inventoryCredential() && loginTicket === ticket && loginSerial == ticket.serial &&
        sourceIdleForExport() && ticket.api.inventoryCurrent(ticket.operation)
    @Synchronized fun inventoryCanRevoke(ticket: NativeLoginTicket, loaded: LoginLoaded): Boolean =
        inventoryCurrent(ticket) && ticket.api.inventoryCanRevoke(loaded)
    private fun consumeLoginClearLocked(ticket: NativeLoginTicket, marker: Long?): Boolean {
        // No caption scope, operation serial, selected SID, account epoch or cancel filtering before producer authority.
        if (api !== ticket.api || !ticket.api.inventoryCleared(ticket.credential, marker)) return false
        NativeStartGate.cancel(); clearDirectory(true); resetCaptions(); epoch += 1; api = null; loginClearNonce = ticket.operation.nonce
        NativeState.warning = "Login credential invalidated; private account state cleared"; return true
    }
    @Synchronized fun inventoryRevoked(ticket: NativeLoginTicket, result: LoginRevocation): Boolean =
        result.requiresLogin && ticket.operation.target?.isCurrent == true && result.loginId == ticket.operation.target?.loginId &&
        consumeLoginClearLocked(ticket, result.clearedCredentialGeneration)
    @Synchronized fun inventoryFailure(ticket: NativeLoginTicket, failure: Exception): Boolean =
        failure is LoginFailure && failure.kind == LoginError.REQUIRED && consumeLoginClearLocked(ticket, failure.clearedCredentialGeneration)
    @Synchronized fun inventoryClearCurrent(ticket: NativeLoginTicket): Boolean = api == null && loginClearNonce == ticket.operation.nonce
    private fun clearAccountManagementLocked() {
        managementSerial += 1; managementTicket?.operation?.cancel(); managementTicket = null; api?.cancelManagement()
        managementFailureTicket = null; managementFailureView = null
    }
    fun cancelManagement(ticket: NativeManagementTicket? = null) {
        ticket?.operation?.cancel()
        synchronized(this) {
            if (ticket == null || managementTicket === ticket) clearAccountManagementLocked()
            else ticket.api.cancelManagement(ticket.operation)
        }
    }
    @Synchronized fun managementView(): NativeManagementView {
        val value = api
        return NativeManagementView(value, epoch, value?.generation(), value?.activeTenantId, value?.sessionId,
            value != null && value.workspaceScope == NativeApi.WorkspaceScope.READY && value.sessionId != null && sourceIdleForExport())
    }
    @Synchronized fun beginManagement(card: ManagementCard, saving: Boolean, loaded: ManagementLoaded? = null,
        pageDirection: RolePageDirection? = null): NativeManagementTicket {
        check(!gatePending()) { "Capture gate pending" }
        check(sourceIdleForExport()) { "Stop microphone first" }
        val value = idleAPI(); value.requireWorkspace()
        // API validates current object, direction/edge and deadline BEFORE either owner cancels or changes serial.
        val operation = value.beginManagement(card, saving, loaded, pageDirection)
        NativeStartGate.cancel()
        managementTicket?.operation?.cancel(); managementSerial += 1
        managementFailureTicket = null; managementFailureView = null
        return NativeManagementTicket(capture(value), managementSerial, operation).also { managementTicket = it }
    }
    @Synchronized fun managementCurrent(ticket: NativeManagementTicket): Boolean = managementTicket === ticket && managementSerial == ticket.serial &&
        accountMatches(ticket.scope) && sourceIdleForExport() && ticket.api.current(ticket.scope.apiGeneration, ticket.scope.sessionId) &&
        ticket.api.activeTenantId == ticket.operation.tenantId && ticket.api.managementCurrent(ticket.operation)
    @Synchronized fun managementCanPage(ticket: NativeManagementTicket, loaded: ManagementLoaded, direction: RolePageDirection): Boolean =
        managementCurrent(ticket) && ticket.api.managementCanPage(loaded, direction)
    @Synchronized fun managementCanSave(ticket: NativeManagementTicket, loaded: ManagementLoaded): Boolean =
        managementCurrent(ticket) && ticket.api.managementCanSave(loaded)
    @Synchronized fun managementPrivateAllowed(ticket: NativeManagementTicket, loaded: ManagementLoaded): Boolean =
        managementCurrent(ticket) && ticket.api.managementPrivateAllowed(loaded)
    @Synchronized fun managementExpiredReceipt(ticket: NativeManagementTicket, loaded: ManagementLoaded) {
        if (!managementCurrent(ticket) || loaded.document !is ManagementRetention || !loaded.document.contentExpired()) return
        clearAccountContentLocked(); clearAccountExportLocked(); selected = null; resetCaptions(); directoryEpoch += 1
        NativeState.warning = "Content expired; policy metadata receipt is read-only"
    }
    @Synchronized fun managementFailure(ticket: NativeManagementTicket, failure: Exception): Boolean {
        val scope = ticket.scope
        val rejected = failure as? NativeApi.HTTPRejected ?: return false
        // Producer-confirmed current credential 401 can cross resource/account epoch changes made by selecting another SID.
        if (api === scope.api && scope.api.managementCredentialRevoked(rejected)) {
            clearDirectory(true); resetCaptions(); epoch += 1; api = null
            ticket.authorityStatus = 401; managementFailureTicket = ticket; managementFailureView = managementView()
            NativeState.warning = "Management login expired; private state cleared"; return true
        }
        if (!accountMatches(scope)) return false // Resource authority still needs the original account/resource epoch.
        val exact = rejected.requestGeneration == scope.apiGeneration && rejected.requestSession == scope.sessionId &&
            rejected.managementTenant == ticket.operation.tenantId
        val cleared = exact && rejected.managementClearedGeneration == scope.apiGeneration + 1 && scope.api.current(scope.apiGeneration + 1, null)
        // Generation-marked resource authority bypasses our own cancellation/nonce/canSave, including an older operation for this SAME resource.
        if (!cleared || rejected.status !in setOf(403, 404, 410)) return false
        clearDirectory(rejected.status == 401 || rejected.status == 403); resetCaptions(); epoch += 1
        if (rejected.status == 401) api = null
        ticket.authorityStatus = rejected.status; managementFailureTicket = ticket; managementFailureView = managementView()
        NativeState.warning = "Management authority rejected; private selection cleared"; return true
    }
    @Synchronized fun managementFailureCurrent(ticket: NativeManagementTicket): Boolean = managementFailureTicket === ticket &&
        managementFailureView?.sameIdentity(managementView()) == true
    private fun clearAccountContentLocked() {

        contentSerial += 1; contentTicket?.operation?.cancel(); contentTicket = null; api?.cancelContent()
        contentFailureTicket = null; contentFailureView = null
    }
    fun cancelContent(ticket: NativeContentTicket? = null) {
        ticket?.operation?.cancel()
        synchronized(this) {
            if (ticket == null || contentTicket === ticket) clearAccountContentLocked()
            else ticket.api.cancelContent(ticket.operation)
        }
    }
    @Synchronized fun contentView(): NativeContentView {
        val value = api
        return NativeContentView(value, epoch, value?.generation(), value?.activeTenantId, value?.sessionId,
            value != null && value.workspaceScope == NativeApi.WorkspaceScope.READY && value.sessionId != null && sourceIdleForExport())
    }
    @Synchronized fun beginContent(kind: ContentKind, segment: String? = null, loaded: ContentHistory? = null): NativeContentTicket {
        check(!gatePending()) { "Capture gate pending" }
        NativeStartGate.cancel(); check(sourceIdleForExport()) { "Stop all sources first" }
        val value = idleAPI(); value.requireWorkspace(); requireNotNull(value.sessionId)
        // Independent serial: ordinary snapshotScope increments requestSerial on every tick, not this one.
        contentTicket?.operation?.cancel(); contentTicket = null; contentSerial += 1
        contentFailureTicket = null; contentFailureView = null
        val scope = capture(value); val operation = value.beginContent(kind, segment, loaded)
        return NativeContentTicket(scope, contentSerial, operation).also { contentTicket = it }
    }
    @Synchronized fun contentCurrent(ticket: NativeContentTicket): Boolean = contentTicket === ticket && contentSerial == ticket.serial &&
        accountMatches(ticket.scope) && sourceIdleForExport() && ticket.api.current(ticket.scope.apiGeneration, ticket.scope.sessionId) &&
        ticket.api.activeTenantId == ticket.operation.tenantId && ticket.api.contentCurrent(ticket.operation)
    @Synchronized fun contentCanSave(ticket: NativeContentTicket, loaded: ContentHistory): Boolean = contentCurrent(ticket) && ticket.api.contentCanSave(loaded)
    @Synchronized fun contentCanPage(ticket: NativeContentTicket, loaded: ContentHistory): Boolean = contentCurrent(ticket) && ticket.api.contentCanPage(loaded)
    @Synchronized fun contentCanEdit(ticket: NativeContentTicket, loaded: ContentHistory): Boolean = contentCurrent(ticket) && ticket.api.contentCanEdit(loaded)
    @Synchronized fun contentFailure(ticket: NativeContentTicket, failure: Exception): Boolean {
        val scope = ticket.scope
        if (!accountMatches(scope)) return false
        val rejected = failure as? NativeApi.HTTPRejected
        val status = rejected?.status
        val exact = rejected?.requestGeneration == scope.apiGeneration && rejected.requestSession == scope.sessionId
        val cleared = exact && rejected?.contentClearedGeneration == scope.apiGeneration + 1 && scope.api.current(scope.apiGeneration + 1, null)
        // A received current 401 is authoritative even if our own clear cancelled the operation. Old credentials never win.
        if (status == 401 && cleared) {
            clearDirectory(true); resetCaptions(); epoch += 1; api = null
        } else if (status in setOf(403, 404, 410) && cleared && contentTicket === ticket && contentSerial == ticket.serial) {
            clearDirectory(status == 403); resetCaptions(); epoch += 1 // retain global bearer for explicit recovery
        } else return false
        ticket.authorityStatus = status; contentFailureTicket = ticket; contentFailureView = contentView(); return true
    }
    @Synchronized fun contentFailureCurrent(ticket: NativeContentTicket): Boolean = contentFailureTicket === ticket &&
        contentFailureView?.sameIdentity(contentView()) == true
    @Synchronized fun durableContentIds(): List<String> {
        val view = contentView(); if (!view.available) return emptyList()
        val projection = NativeState.captionProjection ?: return emptyList()
        if (projection.sessionId != view.sessionId) return emptyList()
        return projection.durable.map { it.segmentId }.distinct().toList() // never partials
    }
    private fun sourceIdleForExport(): Boolean = !active && !NativeState.active && NativeState.sourceIdle
    private fun clearAccountExportLocked() {
        val old = exportTicket; old?.operation?.cancelled?.set(true); exportTicket = null
        old?.api?.cancelExport(old.operation)
    }
    // Flag before waiting on a provider write monitor. No cancellation/new account may wipe bytes mid-write.
    fun cancelExport(ticket: NativeExportTicket? = exportTicket) {
        ticket?.operation?.cancelled?.set(true)
        synchronized(this) {
            if (ticket != null && exportTicket === ticket) clearAccountExportLocked()
            else ticket?.api?.cancelExport(ticket.operation)
        }
    }
    @Synchronized fun mayExport(): Boolean = sourceIdleForExport() && api?.mayExport() == true
    @Synchronized fun beginExport(format: TranscriptFormat, edition: TranscriptEdition): NativeExportTicket {
        check(!gatePending()) { "Capture gate pending" }
        NativeStartGate.cancel()
        check(sourceIdleForExport()) { "Stop microphone first" }
        val value = idleAPI(); check(value.mayExport()) { "Read and export permission required" }
        clearAccountExportLocked()
        val scope = capture(value); val operation = value.beginExport(format, edition)
        return NativeExportTicket(scope, operation).also { exportTicket = it }
    }
    @Synchronized fun exportCurrent(ticket: NativeExportTicket): Boolean = exportTicket === ticket &&
        accountMatches(ticket.scope) && sourceIdleForExport() && ticket.api.exportCurrent(ticket.operation)
    @Synchronized fun exportMetadata(ticket: NativeExportTicket): TranscriptExportMetadata? =
        if (exportCurrent(ticket)) ticket.api.exportMetadata(ticket.operation) else null
    @Synchronized fun beginExportPicker(ticket: NativeExportTicket): TranscriptPickerRequest {
        check(!gatePending()) { "Capture gate pending" }
        NativeStartGate.cancel(); check(exportCurrent(ticket)) { "Export superseded" }
        return TranscriptPickerRequest(ticket, ticket.api.exportReceipt(ticket.operation))
    }
    @Synchronized fun pickerCurrent(request: TranscriptPickerRequest): Boolean {
        if (!exportCurrent(request.ticket)) return false
        return try { request.receipt === request.ticket.api.exportReceipt(request.ticket.operation) } catch (_: Exception) { false }
    }
    @Synchronized fun saveExportCopy(context: android.content.Context, request: TranscriptPickerRequest, document: TranscriptCreatedDocument) {
        check(pickerCurrent(request) && sourceIdleForExport() && document.belongsTo(request)) { "Save superseded" }
        // Only provider OS IO is in this monitor; fresh authorization HTTP must already have finished.
        try { request.ticket.api.commitExportCopy(context, request, document) } finally {
            if (exportTicket === request.ticket) clearAccountExportLocked()
        }
    }
    @Synchronized fun exportFailure(ticket: NativeExportTicket, failure: Exception): Boolean {
        val scope = ticket.scope
        if (!accountMatches(scope)) return false
        val rejected = failure as? NativeApi.HTTPRejected
        // Current identity authority before cancel/nonce. Cancellation alone cannot hide a received current 401.
        if (rejected?.status == 401 && rejected.requestGeneration == scope.apiGeneration &&
            rejected.requestSession == scope.sessionId && rejected.exportClearedGeneration == scope.apiGeneration + 1 &&
            scope.api.current(scope.apiGeneration + 1, null)) {
            clearDirectory(true); resetCaptions(); epoch += 1; api = null
            NativeState.warning = "Export login expired; private state cleared"; return true
        }
        if (!exportCurrent(ticket)) return false
        val status = rejected?.status
        if (status == 403 || status == 404 || status == 410) {
            val invalidated = if (status == 403) scope.api.invalidateDirectory(scope.apiGeneration, scope.sessionId)
                else scope.api.invalidateSession(scope.apiGeneration, scope.sessionId)
            if (!invalidated) return false
            clearDirectory(status == 403); resetCaptions(); epoch += 1
            NativeState.warning = "Export access unavailable; private selection cleared"
        } else clearAccountExportLocked()
        return true
    }
    @Synchronized fun directoryView() = NativeDirectoryView(directoryEpoch, workspaceRows, sessionRows, selected,
        api?.activeTenantId, api?.workspaceScope ?: NativeApi.WorkspaceScope.UNCERTAIN)
    @Synchronized fun viewCurrent(version: Long): Boolean = directoryEpoch == version
    @Synchronized fun publicationCurrent(scope: NativeScope): Boolean =
        (accountMatches(scope) && scope.serial == requestSerial) ||
        (failurePublication === scope && failureEpoch == epoch && failureSerial == requestSerial)
    @Synchronized fun beginDirectory(workspace: Boolean): NativeScope {
        check(!gatePending()) { "Capture gate pending" }
        check(!NativeState.active && NativeState.sourceIdle) { "Stop microphone first" }
        val value = idleAPI(); epoch += 1; resetCaptions(); clearDirectory(workspace)
        value.resetDirectory(workspace); return capture(value)
    }
    @Synchronized fun beginSessions(): NativeScope {
        check(!gatePending()) { "Capture gate pending" }
        check(!NativeState.active && NativeState.sourceIdle) { "Stop microphone first" }
        val value = idleAPI(); value.requireWorkspace(); clearAccountContentLocked(); clearAccountExportLocked(); clearAccountManagementLocked(); requestSerial += 1
        sessionRows = emptyList(); directoryEpoch += 1; return capture(value)
    }
    @Synchronized fun publishWorkspaces(scope: NativeScope, value: WorkspaceDirectory): Boolean {
        if (!current(scope) || scope.api.workspaceScope != NativeApi.WorkspaceScope.READY || scope.api.activeTenantId != value.activeTenantId) return false
        workspaceRows = value.workspaces; directoryEpoch += 1; return true
    }
    @Synchronized fun publishSessions(scope: NativeScope, value: List<SessionSummary>): Boolean {
        if (!current(scope) || scope.api.workspaceScope != NativeApi.WorkspaceScope.READY) return false
        sessionRows = value; directoryEpoch += 1; return true // selected session is deliberately unchanged
    }
    @Synchronized fun publishSelected(scope: NativeScope, value: SelectedSessionRead): Boolean {
        if (!actionCurrent(scope) || !scope.api.current(scope.apiGeneration, value.access.id) || scope.api.selectedSessionAccess !== value.access) return false
        selected = value.access; if (scope.api.captureAuthorityFresh()) needsFreshCapture = false
        directoryEpoch += 1; NativeState.applyCaptions(value.projection); return true
    }
    @Synchronized fun completeCreate(scope: NativeScope): Boolean {
        if (!actionCurrent(scope)) return false
        selected = scope.api.selectedSessionAccess; directoryEpoch += 1; return selected != null
    }
    @Synchronized fun replace(value: NativeApi?) {
        check(!active) { "Stop track first" }; epoch += 1; resetCaptions(); clearDirectory(true); api?.logout(); api = value
    }
    @Synchronized fun idleAPI(): NativeApi { check(!active) { "Stop track first" }; return requireNotNull(api) { "Login first" } }
    @Synchronized fun beginLogin(candidate: NativeApi): NativeScope {
        check(!gatePending()) { "Capture gate pending" }
        replace(candidate); return capture(candidate)
    }
    @Synchronized fun completeLogin(scope: NativeScope): Boolean {
        val accepted = accountMatches(scope) && scope.serial == requestSerial
        if (!accepted && api !== scope.api) scope.api.logout() // only this uninstalled candidate, never a newer account
        return accepted
    }
    @Synchronized fun beginCreate(): NativeScope {
        check(!gatePending()) { "Capture gate pending" }
        val value = idleAPI(); value.requireWorkspace(); epoch += 1; resetCaptions(); clearDirectory(false); return capture(value, creation = true)
    }
    @Synchronized fun actionCurrent(scope: NativeScope): Boolean = accountMatches(scope) && scope.serial == requestSerial
    @Synchronized fun logoutIfIdle(scope: NativeScope) {
        if (!active && accountMatches(scope) && scope.serial == requestSerial) replace(null)
    }
    @Synchronized fun claim(): NativeScope {
        check(!gatePending()) { "Capture gate pending" }
        val value = idleAPI(); check(!needsFreshCapture) { "Refresh the selected session before capture" }
        requireNotNull(value.sessionId) { "Session required" }; check(value.mayCapture()) { "Capture permission required" }
        captionFeed?.reset(); captionFeed = null; captionFeedOwner = null
        clearAccountGateLocked(); clearAccountLoginsLocked(); clearAccountContentLocked(); clearAccountExportLocked(); clearAccountManagementLocked(); epoch += 1; requestSerial += 1; runOwner = Any(); active = true
        NativeState.dropPartials(null); return capture(value)
    }
    @Synchronized fun owns(scope: NativeScope): Boolean = active && accountMatches(scope) && scope.api.current(scope.apiGeneration, scope.sessionId)
    @Synchronized fun ownsRun(scope: NativeScope): Boolean = active && scope.owner != null && runOwner === scope.owner
    @Synchronized fun release(scope: NativeScope) {
        if (active && runOwner === scope.owner && scope.owner != null) {
            captionFeed?.reset(); captionFeed = null; captionFeedOwner = null
            clearAccountGateLocked(); active = false; runOwner = null; epoch += 1; requestSerial += 1; NativeState.dropPartials(null)
        }
    }
    @Synchronized fun snapshotScope(run: NativeScope? = null): NativeScope {
        val value = if (run == null) idleAPI() else { check(owns(run)) { "Request superseded" }; run.api }
        requireNotNull(value.sessionId); requestSerial += 1; return capture(value)
    }
    @Synchronized fun scopeCurrent(scope: NativeScope): Boolean = current(scope)
    @Synchronized fun resetCaptionChanges() { captionFeed?.reset(); requestSerial += 1 }
    @Synchronized internal fun bindCaptionFeed(run: NativeScope, feed: CaptionChangeFeed) {
        check(owns(run)); captionFeed?.reset(); feed.reset(); captionFeed = feed; captionFeedOwner = run.owner
    }
    @Synchronized internal fun commitCaptionEvents(scope: NativeScope, run: NativeScope, feed: CaptionChangeFeed,
        proposal: CaptionChangeFeed.Proposal, live: Boolean, snapshotAccepted: Boolean = false, snapshotVolatile: Boolean = false): Boolean {
        if (!current(scope) || !ownsRun(run) || !owns(run) || !live || captionFeed !== feed ||
            captionFeedOwner !== run.owner || !feed.owns(proposal)) return false
        return feed.commitIfOwned(proposal, snapshotAccepted, snapshotVolatile, android.os.SystemClock.elapsedRealtime())
    }
    private fun captionEventFailure(scope: NativeScope, failure: Exception): Boolean {
        // Private producer proof, current API and account epoch BEFORE Stop-only serial/owner filtering.
        if (api !== scope.api || epoch != scope.epoch) return false
        val status = scope.api.consumeCaptionEventFailure(failure, scope.apiGeneration, scope.sessionId) ?: return false
        NativeStartGate.cancel(); captionFeed?.reset(); clearDirectory(status == 401 || status == 403); resetCaptions(); epoch += 1
        if (status == 401) api = null
        NativeState.warning = "Caption access unavailable; captions cleared"
        failurePublication = scope; failureEpoch = epoch; failureSerial = requestSerial
        return true
    }
    @Synchronized fun applySnapshot(scope: NativeScope, projection: CaptionProjection, allowPartials: Boolean = true): Boolean {
        if (!current(scope) || projection.sessionId != scope.sessionId) return false
        selected = scope.api.selectedSessionAccess
        if (scope.api.captureAuthorityFresh()) needsFreshCapture = false // Only the actual authorized snapshot publication resets this resource barrier.
        directoryEpoch += 1
        val accepted = if (allowPartials) projection else projection.withoutPartials()
        NativeState.applyCaptions(accepted)
        if (captionFeedOwner === scope.owner) captionFeed?.rememberSnapshot(android.os.SystemClock.elapsedRealtime(), accepted.partials.isNotEmpty() || accepted.drafts.isNotEmpty())
        return true
    }
    @Synchronized fun dropPartials(run: NativeScope, notice: String? = null) {
        if (!owns(run)) return
        captionFeed?.reset(); requestSerial += 1; NativeState.dropPartials(notice) // invalidates pre-Stop/in-flight projection tickets
    }
    @Synchronized fun snapshotFailure(scope: NativeScope, failure: Exception): Boolean {
        if (scope.api.isCaptionEventFailure(failure)) return captionEventFailure(scope, failure)
        if (!accountMatches(scope)) return false
        val status = (failure as? NativeApi.HTTPRejected)?.status
        val sensitive = status == 401 || status == 403 || status == 404 || status == 410
        if (!sensitive && scope.serial != requestSerial) return false
        // performRequest already cleared a current 401 identity. Admit exactly that one-step invalidation.
        val rejected = failure as? NativeApi.HTTPRejected
        val creating = scope.creation && rejected?.requestGeneration == scope.apiGeneration + 1 && rejected.requestSession == null
        val authorityGeneration = if (creating) scope.apiGeneration + 1 else scope.apiGeneration
        val authoritySid = if (creating) null else scope.sessionId
        val contentCleared = rejected?.contentClearedGeneration == authorityGeneration + 1 && scope.api.current(authorityGeneration + 1, null) &&
            rejected.requestGeneration == authorityGeneration && rejected.requestSession == authoritySid
        val revoked = status == 401 && (scope.api.current(scope.apiGeneration + 1, null) ||
            (creating && scope.api.current(authorityGeneration + 1, null)))
        if (!scope.api.current(authorityGeneration, authoritySid) && !revoked && !contentCleared) return false
        requestSerial += 1
        if (sensitive) {
            if (status == 403 && !contentCleared) {
                if (!scope.api.invalidateDirectory(authorityGeneration, authoritySid)) return false
            } else if (status != 401 && !contentCleared) {
                val invalidated = if (creating) scope.api.invalidateSession(authorityGeneration, authoritySid)
                    else scope.api.invalidateSession(scope.apiGeneration, scope.sessionId)
                if (!invalidated) return false
            }
            clearDirectory(status == 401 || status == 403)
            NativeState.clearCaptions(); NativeState.warning = "Caption access unavailable; captions cleared"
            epoch += 1
            if (status == 401) api = null // 403 never discards global credentials
        } else NativeState.dropPartials("Caption refresh failed; live cleared; confirmed captions may be stale")
        failurePublication = scope; failureEpoch = epoch; failureSerial = requestSerial
        return true
    }
}
