package local.cantonese.caption

import okhttp3.*
import okio.ByteString.Companion.toByteString
import org.json.JSONObject
import java.util.ArrayDeque
import java.util.concurrent.*
import java.util.concurrent.atomic.AtomicBoolean

/** One track, one serial owner. AudioRecord never touches the socket, seq, ACKs or credentials. */
class NativeStream(private val api: NativeApi, private val lease: TrackLease, private val runScope: NativeScope,
    private val onReady: () -> Unit, private val onError: (String) -> Unit, private val onFinished: () -> Unit) {
    companion object {
        // Runs on the service IO executor. A cached directory permission is never sufficient to upload.
        fun prepareUpload(run: NativeScope, startTicket: Long) {
            val scope = NativeAccount.snapshotScope(run)
            val value = run.api.snapshot()
            val projection = CaptionProjection.parse(value, requireNotNull(run.sessionId))
            check(NativeAccount.ownsRun(run) && NativeAccount.owns(run) && NativeAccount.scopeCurrent(scope) && NativeStartGate.valid(startTicket)) { "Request superseded" }
            check(NativeAccount.applySnapshot(scope, projection)) { "Request superseded" }
            val capabilities = value.opt("capabilities")
            check(capabilities is JSONObject && capabilities.opt("provider_ready") == true) { "Provider not ready" }
            check(run.api.mayCapture()) { "Capture permission required" }
        }
    }
    private val serial = Executors.newSingleThreadScheduledExecutor { r -> Thread(r, "native-track-serial") }
    private val io = Executors.newSingleThreadExecutor { r -> Thread(r, "native-track-rest") }
    private val gate = Any()
    private val inbox = ArrayBlockingQueue<ByteArray>(256)
    private val wake = AtomicBoolean(false)
    private var accepting = false // opens only after the requested output profile validates
    private var retainedSamples = 0 // inbox + pending + in-flight, including callback handoff
    private data class Frame(val seq: ULong, val end: ULong, val pcm: ByteArray) { val samples get() = pcm.size / 2 }
    private val pending = ArrayDeque<Frame>()
    private val flight = linkedMapOf<ULong, Frame>()
    private var socket: WebSocket? = null
    private var ready = false
    private var ending = false
    private var endSent = false
    @Volatile private var terminal = false
    private var sequence = 0uL
    private var pts = 0uL
    private var highestAck: ULong? = null
    private var acceptedEnd = 0uL
    private var creditSamples = 0
    private var maxBatchSamples = 1600
    private var renewalPending = false
    private var authTimeout: ScheduledFuture<*>? = null
    private var endTimeout: ScheduledFuture<*>? = null
    private var renewTimeout: ScheduledFuture<*>? = null
    private var heartbeat: ScheduledFuture<*>? = null
    private var renewal: ScheduledFuture<*>? = null
    @Volatile private var snapshot: ScheduledFuture<*>? = null
    private class SnapshotRead(val scope: NativeScope, val automatic: Boolean, val feedMark: CaptionChangeFeed.ReadMark? = null) {
        @Volatile var proposal: CaptionChangeFeed.Proposal? = null
    }
    @Volatile private var snapshotOwner: SnapshotRead? = null
    @Volatile private var forceSnapshotPending = false
    private val changeFeed = CaptionChangeFeed()
    private val captionLive = AtomicBoolean(true)
    @Volatile private var finalRefreshing = false

    private fun post(work: () -> Unit) {
        if (serial.isShutdown) return
        try { serial.execute { if (!terminal) try { work() } catch (_: Exception) { fail("PROTOCOL_INVALID") } } }
        catch (_: RejectedExecutionException) { }
    }
    fun connect() = post {
        check(NativeAccount.owns(runScope) && runScope.sessionId == lease.sessionId) { "Request superseded" }
        NativeAccount.bindCaptionFeed(runScope, changeFeed)
        NativeState.status = "Connecting · microphone not opened"
        socket = api.transport.newWebSocket(Request.Builder().url(lease.url).build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) = post {
                val token = requireNotNull(lease.token); lease.token = null
                sendJSON(JSONObject().put("type", "authenticate").put("token", token).put("protocol", 1)
                    .put("audio_profile", AudioOutputProfile.ID))
            }
            override fun onMessage(webSocket: WebSocket, text: String) {
                if (text.length > 1048576) { post { fail("EVENT_TOO_LARGE") }; return }
                post { event(JSONObject(text)) }
            }
            override fun onMessage(webSocket: WebSocket, bytes: okio.ByteString) = post { fail("UNEXPECTED_BINARY_EVENT") }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = post { fail("NETWORK_INTERRUPTED") }
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) = post { fail("CLOSED_BEFORE_ENDED") }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = post { fail("CLOSED_BEFORE_ENDED") }
        })
        authTimeout = serial.schedule({ if (!ready && !terminal) fail("READY_TIMEOUT") }, 10, TimeUnit.SECONDS)
    }
    // Bounded handoff: no unbounded executor task per PCM block; overload stops the source, never silently drops audio.
    fun offerPCM(pcm: ByteArray): Boolean {
        require(pcm.isNotEmpty() && pcm.size % 2 == 0 && pcm.size <= 3200)
        val accepted = synchronized(gate) {
            if (!accepting) return false
            val count = pcm.size / 2
            if (retainedSamples + count > 16000 * 12 || !inbox.offer(pcm)) false
            else { retainedSamples += count; true }
        }
        if (!accepted) { post { fail("QUEUE_LIMIT_12S") }; return false }
        if (wake.compareAndSet(false, true)) post { drainInbox(); wake.set(false); if (inbox.isNotEmpty()) scheduleDrain() }
        return true
    }
    private fun scheduleDrain() {
        if (wake.compareAndSet(false, true)) post { drainInbox(); wake.set(false); if (inbox.isNotEmpty()) scheduleDrain() }
    }
    private fun drainInbox() {
        while (true) {
            val bytes = inbox.poll() ?: break
            var offset = 0
            while (offset < bytes.size) {
                val end = minOf(bytes.size, offset + maxBatchSamples * 2)
                val pcm = bytes.copyOfRange(offset, end); val count = pcm.size / 2
                check(sequence < ULong.MAX_VALUE && pts <= ULong.MAX_VALUE - count.toULong())
                pending.add(Frame(sequence++, pts + count.toULong(), pcm)); pts += count.toULong(); offset = end
            }
        }
        pump()
    }
    private fun sendJSON(value: JSONObject) { check(socket?.send(value.toString()) == true) }
    private fun decimal(value: Any): ULong {
        require(value is String && value.matches(Regex("0|[1-9][0-9]*"))); return value.toULong()
    }
    private fun checkEpoch(value: JSONObject) { require(value.getLong("epoch") == lease.epoch.toLong()) }
    private fun event(value: JSONObject) {
        if (value.has("error") || value.optString("type") == "error") { fail("SERVER_REJECTED"); return }
        if (!ready && value.opt("type") != "stream.ready") { fail("PROTOCOL_INVALID"); return }
        when (value.getString("type")) {
            "stream.ready" -> {
                check(!ready)
                if (!AudioOutputProfile.matchesReady(value)) { fail(AudioOutputProfile.MISMATCH); return }
                checkEpoch(value)
                require(value.getString("track_id") == lease.trackId && value.getLong("lease_generation") == lease.generation)
                require(value.getInt("sample_rate") == 16000)
                val batch = value.getInt("max_batch_ms"); require(batch in 1..200)
                maxBatchSamples = minOf(1600, batch * 16); creditSamples = credit(value)
                ready = true; authTimeout?.cancel(false)
                synchronized(gate) { if (!ending) accepting = true }
                heartbeat = serial.scheduleAtFixedRate({ if (!terminal) try { sendJSON(JSONObject().put("type", "ping")) } catch (_: Exception) { fail("PING_FAILED") } }, 5, 5, TimeUnit.SECONDS)
                renewal = serial.scheduleAtFixedRate({ renew() }, 240, 240, TimeUnit.SECONDS)
                snapshot = serial.scheduleAtFixedRate({ pollSnapshot() }, 0, 1, TimeUnit.SECONDS)
                NativeState.status = "Ready · 16k mono PCM · server-configured ASR, quality unverified"
                onReady(); pump()
            }
            "audio.ack" -> {
                check(ready); checkEpoch(value)
                val ack = decimal(value.get("highest_contiguous_seq")); val end = decimal(value.get("accepted_pts_end"))
                val old = highestAck
                require(ack < sequence && (old == null || ack >= old))
                if (old != null && ack == old) require(end == acceptedEnd)
                else {
                    val frame = requireNotNull(flight[ack]); require(frame.end == end)
                    var released = 0
                    val it = flight.iterator()
                    while (it.hasNext()) { val entry = it.next(); if (entry.key <= ack) { released += entry.value.samples; it.remove() } }
                    synchronized(gate) { retainedSamples -= released; check(retainedSamples >= 0) }
                    highestAck = ack; acceptedEnd = end
                }
                // credit is at ACK watermark: subtract all later in-flight samples before sending anything else.
                creditSamples = maxOf(0, credit(value) - flight.values.sumOf { it.samples })
                NativeState.ack = "ACK seq=" + ack + " pts=" + end + " · accepted, not ASR complete"
                pump()
            }
            "flow", "flow.credit" -> {
                // Unanchored/stale credit must not reset a previously consumed allowance.
                checkEpoch(value)
                val mark = value.opt("highest_contiguous_seq")
                if (mark != null && highestAck != null && decimal(mark) == highestAck) {
                    creditSamples = maxOf(0, credit(value) - flight.values.sumOf { it.samples }); pump()
                }
            }
            "stream.reauthenticated" -> { require(renewalPending && value.getString("track_id") == lease.trackId && value.getInt("expires_in") > 0); renewalPending = false; renewTimeout?.cancel(false) }
            "stream.ended" -> {
                require(endSent && pending.isEmpty() && flight.isEmpty() && value.getString("track_id") == lease.trackId)
                NativeState.status = "Ended · microphone released · server drain confirmed"
                refreshFinalSnapshot()
            }
            "asr.final", "translation.final" -> {
                require(value.getString("session_id") == lease.sessionId && value.getString("track_id") == lease.trackId)
                // Authenticated snapshot is the revision-aware authority used by the UI; no synthetic transcript.
                pollSnapshot(forceSnapshot = true)
            }
            "warning" -> NativeState.warning = "Server warning · inspect authenticated session snapshot"
            "pong", "session.state" -> Unit
        }
    }
    private fun credit(value: JSONObject): Int { val ms = value.getDouble("credit_ms"); require(ms.isFinite() && ms >= 0 && ms <= 12000); return (ms * 16).toInt() }
    private fun pump() {
        if (!ready || terminal) return
        while (pending.isNotEmpty()) {
            val frame = pending.first
            if (creditSamples < frame.samples || flight.values.sumOf { it.samples } + frame.samples > 32000 || (socket?.queueSize() ?: 0L) > 131072) return
            pending.removeFirst()
            check(socket?.send(Cav1.encode(lease.epoch, frame.seq, frame.end - frame.samples.toULong(), frame.pcm).toByteString()) == true)
            flight[frame.seq] = frame; creditSamples -= frame.samples
        }
        if (ending && !endSent && flight.isEmpty() && inbox.isEmpty()) { endSent = true; sendJSON(JSONObject().put("type", "end")) }
    }
    /** Call ONLY after AudioRecordWorker's finally released microphone and offered its final partial block. */
    fun stopCaptions() {
        val wasLive = captionLive.getAndSet(false)
        changeFeed.reset(); snapshotOwner?.proposal = null; forceSnapshotPending = false; snapshot?.cancel(false)
        if (wasLive) NativeAccount.dropPartials(runScope)
    }
    fun endAfterSourceReleased() {
        stopCaptions()
        post {
        synchronized(gate) { accepting = false }
        if (ending) return@post
        ending = true; drainInbox()
        NativeState.status = "Microphone released · flushing then waiting for stream.ended"
        endTimeout = serial.schedule({ if (!terminal) fail("DRAIN_TIMEOUT_UNCONFIRMED_TAIL") }, 180, TimeUnit.SECONDS)
        pump()
        }
    }
    fun abort() { stopCaptions(); post { fail("CLIENT_CANCELLED_UNCONFIRMED_TAIL") } }
    private fun renew() {
        if (!ready || terminal || renewalPending) return
        val scope = try { NativeAccount.snapshotScope(runScope) } catch (_: Exception) { fail("ACCOUNT_SCOPE_CHANGED"); return }
        renewalPending = true
        renewTimeout = serial.schedule({ if (!terminal && renewalPending) fail("REAUTH_TIMEOUT") }, 25, TimeUnit.SECONDS)
        io.execute {
            try { val token = api.renew(lease); post { sendJSON(JSONObject().put("type", "reauthenticate").put("token", token)) } }
            catch (failure: Exception) { NativeAccount.snapshotFailure(scope, failure); post { fail("RENEW_FAILED") } }
        }
    }
    private fun snapshotReadCurrent(read: SnapshotRead): Boolean = snapshotOwner === read && !terminal && !finalRefreshing &&
        NativeAccount.scopeCurrent(read.scope) && NativeAccount.ownsRun(runScope) && NativeAccount.owns(runScope) &&
        (!read.automatic || captionLive.get())
    private fun completeSnapshot(read: SnapshotRead) {
        read.proposal?.let { changeFeed.abort(it) }; read.proposal = null
        if (snapshotOwner !== read) return // An old completion never releases the final/successor slot.
        snapshotOwner = null
        if (forceSnapshotPending && !terminal && !finalRefreshing) {
            forceSnapshotPending = false; pollSnapshot(forceSnapshot = true)
        }
    }
    private fun pollSnapshot(forceSnapshot: Boolean = false) {
        if (terminal || !ready || finalRefreshing || (!forceSnapshot && !captionLive.get())) return
        if (snapshotOwner != null) { if (forceSnapshot) forceSnapshotPending = true; return }
        val scope = try { NativeAccount.snapshotScope(runScope) } catch (_: Exception) { fail("ACCOUNT_SCOPE_CHANGED"); return }
        val mark = if (forceSnapshot) null else changeFeed.readMark()
        val read = SnapshotRead(scope, !forceSnapshot, mark); snapshotOwner = read
        if (forceSnapshot) { enqueueActualSnapshot(read); return }
        val after = requireNotNull(mark).after
        io.execute {
            try {
                if (!snapshotReadCurrent(read)) { post { completeSnapshot(read) }; return@execute }
                val summary = api.readCaptionEvents(after, lease.sessionId)
                post {
                    if (!snapshotReadCurrent(read)) { completeSnapshot(read); return@post }
                    val proposal = changeFeed.prepareIfCurrent(requireNotNull(read.feedMark), summary, android.os.SystemClock.elapsedRealtime())
                    if (proposal == null) { completeSnapshot(read); return@post }
                    read.proposal = proposal
                    if (!proposal.needsSnapshot) {
                        // Quiet deltas never publish captions, permissions, gate state or metadata freshness.
                        if (NativeAccount.scopeCurrent(scope) && NativeAccount.ownsRun(runScope) && captionLive.get())
                            NativeAccount.commitCaptionEvents(scope, runScope, changeFeed, proposal, captionLive.get())
                        completeSnapshot(read)
                    } else if (snapshotReadCurrent(read)) enqueueActualSnapshot(read)
                    else completeSnapshot(read)
                }
            } catch (failure: Exception) {
                val accepted = NativeAccount.snapshotFailure(scope, failure)
                val denied = api.isCaptionEventFailure(failure) || (failure as? NativeApi.HTTPRejected)?.status in setOf(401, 403, 404, 410)
                post { if (accepted && (denied || !read.automatic)) fail("SNAPSHOT_FAILED") else completeSnapshot(read) }
            }
        }
    }
    private fun enqueueActualSnapshot(read: SnapshotRead) {
        if (!snapshotReadCurrent(read)) { completeSnapshot(read); return }
        val scope = read.scope
        io.execute {
            try {
                // Final may reserve its slot while an event result is being handed back to serial.
                if (!snapshotReadCurrent(read)) { post { completeSnapshot(read) }; return@execute }
                val projection = CaptionProjection.parse(api.snapshot(), lease.sessionId)
                post {
                    if (snapshotReadCurrent(read) && lease.sessionId == scope.sessionId) {
                        val allowPartials = captionLive.get()
                        val applied = NativeAccount.applySnapshot(scope, projection, allowPartials)
                        if (applied) read.proposal?.let { proposal ->
                            NativeAccount.commitCaptionEvents(scope, runScope, changeFeed, proposal, captionLive.get(),
                                snapshotAccepted = true, snapshotVolatile = allowPartials && (projection.partials.isNotEmpty() || projection.drafts.isNotEmpty()))
                        }
                        if (applied && NativeAccount.ownsRun(runScope) && NativeAccount.owns(runScope) && !api.mayCapture()) {
                            // Preserve readable final captions; only this run's physical source is stopped.
                            stopCaptions(); onError("CAPTURE_ACCESS_ENDED")
                        }
                    }
                    completeSnapshot(read)
                }
            } catch (failure: Exception) {
                val accepted = NativeAccount.snapshotFailure(scope, failure)
                val denied = api.isCaptionEventFailure(failure) || (failure as? NativeApi.HTTPRejected)?.status in setOf(401, 403, 404, 410)
                post { if (accepted && (denied || !read.automatic)) fail("SNAPSHOT_FAILED") else completeSnapshot(read) }
            }
        }
    }
    private fun refreshFinalSnapshot() {
        if (terminal || finalRefreshing) return
        finalRefreshing = true; stopCaptions(); snapshot?.cancel(false)
        val scope = try { NativeAccount.snapshotScope(runScope) } catch (_: Exception) { fail("ACCOUNT_SCOPE_CHANGED"); return }
        val finalRead = SnapshotRead(scope, false); snapshotOwner = finalRead
        // Existing SINGLE IO queue waits for an in-flight event/actual GET, then performs this real final GET.
        io.execute {
            try {
                if (snapshotOwner !== finalRead || !finalRefreshing || !NativeAccount.ownsRun(runScope) || !NativeAccount.scopeCurrent(scope)) {
                    post { if (snapshotOwner === finalRead) fail("FINAL_SNAPSHOT_SUPERSEDED") }; return@execute
                }
                val projection = CaptionProjection.parse(api.snapshot(), lease.sessionId).withoutPartials()
                post {
                    if (snapshotOwner !== finalRead || !finalRefreshing || !NativeAccount.ownsRun(runScope) ||
                        !NativeAccount.scopeCurrent(scope)) { fail("FINAL_SNAPSHOT_SUPERSEDED"); return@post }
                    val applied = NativeAccount.applySnapshot(scope, projection, false)
                    if (!applied) { fail("FINAL_SNAPSHOT_SUPERSEDED"); return@post }
                    snapshotOwner = null; finish(true)
                }
            } catch (failure: Exception) {
                NativeAccount.snapshotFailure(scope, failure)
                post { if (snapshotOwner === finalRead) { snapshotOwner = null; fail("FINAL_SNAPSHOT_FAILED") } }
            }
        }
    }
    private fun fail(code: String) {
        if (terminal) return
        synchronized(gate) { accepting = false }
        stopCaptions()
        NativeAccount.dropPartials(runScope, "Caption stream stopped; live cleared; confirmed captions may be stale")
        if (NativeAccount.ownsRun(runScope)) NativeState.status = "Stopped: " + code + " · tail unconfirmed; refresh snapshot"
        onError(code) // asks service to release AudioRecord immediately; no network wait
        finish(false)
    }
    private fun finish(success: Boolean) {
        if (terminal) return
        terminal = true; lease.token = null; stopCaptions(); snapshotOwner = null
        synchronized(gate) { accepting = false; retainedSamples = 0; inbox.clear() }
        pending.clear(); flight.clear()
        listOf(authTimeout, endTimeout, renewTimeout, heartbeat, renewal, snapshot).forEach { it?.cancel(false) }
        if (success) socket?.close(1000, "capture complete") else socket?.cancel()
        socket = null; io.shutdownNow(); onFinished(); serial.shutdown()
    }
}
