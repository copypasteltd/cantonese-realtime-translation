package local.cantonese.caption

import android.media.*
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.abs
import kotlin.math.max

/** Recorder creation/read/release all belong to this worker. stop() unblocks read; never join on main. */
class AudioRecordWorker(private val output: ((ByteArray) -> Boolean)?, private val stopped: (Boolean) -> Unit) {
    private val running = AtomicBoolean(true)
    private val lock = Any()
    private var recorder: AudioRecord? = null
    fun start() { Thread({ runCapture() }, "AudioRecordWorker").start() }
    fun requestStop() {
        running.set(false)
        synchronized(lock) { try { recorder?.stop() } catch (_: Exception) { } }
    }
    private fun runCapture() {
        var audio: AudioRecord? = null
        var failed = false
        val bytes = ByteArray(3200); var used = 0
        fun emit(): Boolean { if (used == 0) return true; val value = bytes.copyOf(used); used = 0; return output?.invoke(value) ?: true }
        try {
            if (!running.get()) return
            val minimum = AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            require(minimum > 0)
            val local = AudioRecord.Builder().setAudioSource(MediaRecorder.AudioSource.MIC)
                .setAudioFormat(AudioFormat.Builder().setSampleRate(16000).setChannelMask(AudioFormat.CHANNEL_IN_MONO).setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
                .setBufferSizeInBytes(max(minimum, 6400)).build()
            audio = local
            synchronized(lock) {
                recorder = local
                if (running.get()) { check(local.state == AudioRecord.STATE_INITIALIZED); local.startRecording(); check(local.recordingState == AudioRecord.RECORDSTATE_RECORDING) }
            }
            val samples = ShortArray(1600)
            while (running.get()) {
                val count = local.read(samples, 0, samples.size, AudioRecord.READ_BLOCKING)
                if (count < 0) { if (running.get()) error("Audio read failed") else break }
                if (count == 0) continue
                var peak = 0
                for (i in 0 until count) {
                    val sample = samples[i].toInt(); peak = max(peak, abs(sample))
                    bytes[used++] = (sample and 255).toByte(); bytes[used++] = ((sample shr 8) and 255).toByte()
                    if (used == bytes.size && !emit()) { failed = true; running.set(false); break }
                }
                NativeState.samples += count; NativeState.peak = peak / 32768.0
            }
        } catch (_: Exception) { failed = true }
        finally {
            // Release source BEFORE the transport flush/end barrier; no microphone during server drain.
            running.set(false)
            synchronized(lock) { try { audio?.stop() } catch (_: Exception) { }; audio?.release(); recorder = null }
            NativeState.peak = 0.0
            if (!failed && !emit()) failed = true
            stopped(failed)
        }
    }
}
