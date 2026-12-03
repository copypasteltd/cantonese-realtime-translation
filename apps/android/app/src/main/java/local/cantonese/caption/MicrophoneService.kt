package local.cantonese.caption

import android.Manifest
import android.app.*
import android.content.*
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.*
import java.util.concurrent.Executors

object NativeState {
    @Volatile var active = false
    @Volatile var sourceIdle = true // false until the source finally callback confirms release
    @Volatile var peak = 0.0
    @Volatile var samples = 0L
    @Volatile var status = "Idle · no recording or upload"
    @Volatile var ack = "No audio ACK"
    @Volatile var warning = ""
    @Volatile var captions = "No server captions"; private set
    @Volatile var captionProjection: CaptionProjection? = null; private set
    // Called only through NativeAccount's monitor, after whole-projection validation and scope checks.
    internal fun clearCaptions() { captionProjection = null; captions = "No server captions"; warning = "" }
    internal fun applyCaptions(projection: CaptionProjection) { captionProjection = projection; captions = projection.render(); warning = "" }
    internal fun dropPartials(notice: String?) {
        captionProjection = captionProjection?.withoutPartials()
        captions = captionProjection?.render() ?: "No server captions"
        if (notice != null) warning = notice
    }
}

class MicrophoneService : Service() {
    private val main = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private var worker: AudioRecordWorker? = null
    private var stream: NativeStream? = null
    private var runScope: NativeScope? = null
    private var started = false
    private var stopping = false
    private var sourceReleased = true
    private var streamFinished = false
    private var diagnostic = false
    private var destroyed = false
    private var startTicket = -1L
    override fun onBind(intent: Intent?) = null
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == "STOP") { stopSource(); return START_NOT_STICKY }
        if (started) return START_NOT_STICKY
        startTicket = intent?.getLongExtra("START_TICKET", -1L) ?: -1L
        if (intent == null || !NativeStartGate.valid(startTicket) || checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) { stopSelf(); return START_NOT_STICKY }
        started = true; NativeState.active = true; diagnostic = intent.action == "DIAGNOSTIC"
        NativeState.samples = 0; NativeState.warning = ""; NativeState.ack = "No audio ACK"
        try { foreground() } catch (_: Exception) { NativeState.status = "Foreground microphone permission/start denied"; stopSelf(); return START_NOT_STICKY }
        if (diagnostic) { streamFinished = true; startSource(null); return START_NOT_STICKY }
        try {
            val run = NativeAccount.claim(); runScope = run
            NativeState.status = "Allocating mic track · no microphone yet"
            io.execute {
                try {
                    NativeStream.prepareUpload(run, startTicket)
                    check(NativeAccount.ownsRun(run) && NativeAccount.owns(run) && NativeStartGate.valid(startTicket) && run.api.mayCapture()) { "Request superseded" }
                    val lease = run.api.createTrack()
                    main.post {
                        if (destroyed || !NativeAccount.ownsRun(run) || !NativeAccount.owns(run) || lease.sessionId != run.sessionId) { lease.token = null; return@post }
                        val connection = NativeStream(run.api, lease, run,
                            onReady = { main.post { if (!destroyed && NativeAccount.owns(run)) { if (stopping || !NativeStartGate.valid(startTicket)) { stopping = true; stream?.endAfterSourceReleased() } else startSource(stream) } } },
                            onError = { main.post { if (!destroyed && NativeAccount.ownsRun(run)) { stopping = true; if (worker != null) worker?.requestStop() else stream?.endAfterSourceReleased() } } },
                            onFinished = { main.post { if (!destroyed && NativeAccount.ownsRun(run)) { streamFinished = true; finishIfReleased() } } })
                        stream = connection; connection.connect()
                    }
                } catch (failure: Exception) {
                    NativeAccount.snapshotFailure(run, failure)
                    main.post { if (!destroyed && NativeAccount.ownsRun(run)) { NativeState.status = "Track creation rejected; no microphone started"; streamFinished = true; stopping = true; finishIfReleased() } }
                }
            }
        } catch (_: Exception) { NativeState.status = "Login/session required or another track active"; stopSelf() }
        return START_NOT_STICKY
    }
    private fun startSource(connection: NativeStream?) {
        if (stopping || destroyed || !NativeStartGate.valid(startTicket)) { stopping = true; connection?.endAfterSourceReleased(); if (diagnostic) finishIfReleased(); return }
        if (connection != null) {
            val run = requireNotNull(runScope)
            if (!NativeAccount.ownsRun(run) || !NativeAccount.owns(run) || !run.api.mayCapture()) { stopping = true; connection.endAfterSourceReleased(); return }
        }
        sourceReleased = false; NativeState.sourceIdle = false
        NativeState.status = if (connection == null) "LOCAL ONLY · captured PCM discarded" else "Recording + WSS · PCM16LE/16k/mono · server-configured ASR, quality unverified"
        worker = AudioRecordWorker(connection?.let { value -> { pcm: ByteArray -> value.offerPCM(pcm) } }) { failed ->
            main.post {
                worker = null; sourceReleased = true; NativeState.sourceIdle = true; stopping = true
                if (destroyed) { NativeState.active = false; runScope?.let { NativeAccount.release(it) }; return@post }
                if (failed && !streamFinished) { NativeState.status = "Capture interrupted · tail unconfirmed"; connection?.abort() }
                else if (connection != null) connection.endAfterSourceReleased()
                else NativeState.status = "Diagnostic stopped · microphone released · PCM discarded"
                finishIfReleased()
            }
        }.also { it.start() }
    }
    private fun stopSource() {
        NativeStartGate.cancel()
        stream?.stopCaptions()
        if (stopping) return
        stopping = true
        if (worker != null) { NativeState.status = "Stopping microphone now"; worker?.requestStop() }
        else if (stream != null) stream?.endAfterSourceReleased()
        else if (!started) stopSelf() // track allocation may still be in progress; its ready callback will end without mic
        finishIfReleased()
    }
    private fun finishIfReleased() { if (sourceReleased && streamFinished) { runScope?.let { NativeAccount.release(it) }; stopForeground(STOP_FOREGROUND_REMOVE); stopSelf() } }
    private fun foreground() {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("mic", "User-started microphone captions", NotificationManager.IMPORTANCE_LOW))
        val stop = PendingIntent.getService(this, 1, Intent(this, MicrophoneService::class.java).setAction("STOP"), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val notification = Notification.Builder(this, "mic").setSmallIcon(android.R.drawable.ic_btn_speak_now).setContentTitle(if (diagnostic) "Local mic diagnostic" else "Microphone captions")
            .setContentText("Mic track only, not calls/all apps. Stop releases mic before drain.").setContentIntent(open)
            .addAction(android.R.drawable.ic_media_pause, "Stop microphone", stop).setOngoing(true).build()
        if (Build.VERSION.SDK_INT >= 30) startForeground(11, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE) else startForeground(11, notification)
    }
    override fun onTaskRemoved(rootIntent: Intent?) { stopSource() }
    override fun onDestroy() {
        destroyed = true; worker?.requestStop(); stream?.abort(); io.shutdownNow()
        if (worker == null) { NativeState.active = false; runScope?.let { NativeAccount.release(it) } }
        stopForeground(STOP_FOREGROUND_REMOVE); super.onDestroy()
    }
}
