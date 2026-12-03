package com.radiogolha

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.os.SystemClock
import android.util.Log
import java.io.IOException
import java.nio.ByteBuffer
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.ExecutionException
import java.util.concurrent.FutureTask
import java.util.concurrent.TimeUnit

/**
 * One playback attempt. The service owns retries; callbacks run on its worker thread.
 *
 * Failures are typed so the service can distinguish stream timeouts, transport/decode errors, and
 * audio-sink failures without parsing exception text. Normal EOF and cancellation return silently.
 */
class PlaybackWorker internal constructor(
    private val url: String,
    private val caFile: String,
    private val gain: () -> Float,
    private val observer: (renderedFrames: Long, playing: Boolean) -> Unit,
    private val decoderFactory: () -> DecoderBridge,
    private val sinkFactory: () -> AudioSink,
    private val clockMs: () -> Long,
    private val logDebug: (String, String) -> Unit,
    private val streamStallMs: Long = STREAM_STALL_MS,
    private val openStallMs: Long = OPEN_STALL_MS,
    private val sinkStallMs: Long = WRITE_TIMEOUT_MS,
    private val drainMs: Long = DRAIN_MS,
    private val sinkWaitMs: Long = SINK_WAIT_MS,
) : Runnable {

    constructor(
        url: String,
        caFile: String,
        gain: () -> Float,
        observer: (renderedFrames: Long, playing: Boolean) -> Unit,
    ) : this(
        url = url,
        caFile = caFile,
        gain = gain,
        observer = observer,
        decoderFactory = { JniDecoderBridge },
        sinkFactory = { createAudioTrackSink() },
        clockMs = { SystemClock.elapsedRealtime() },
        logDebug = { tag, message -> Log.d(tag, message) },
    )

    enum class FailureKind {
        STREAM_TIMEOUT,
        STREAM_OPEN,
        STREAM_READ,
        AUDIO_OUTPUT,
    }

    class Failure(val kind: FailureKind, message: String) : IOException(message)

    internal interface DecoderBridge {
        fun create(): Long
        fun open(handle: Long, url: String, caFile: String): Int
        fun read(handle: Long, directBuffer: ByteBuffer): Int
        fun cancel(handle: Long)
        fun close(handle: Long)
    }

    internal interface AudioSink {
        val sessionId: Int
        val underrunCount: Int
        val playbackHeadPosition: Int
        fun setVolume(gain: Float): Int
        fun write(buffer: ByteBuffer, count: Int): Int
        fun play()
        fun pause()
        fun flush()
        fun release()
    }

    private data class ReleaseInfo(val sessionId: Int, val underruns: Int)

    private val handleLock = Any()
    private var handle = 0L
    private var activeBridge: DecoderBridge? = null
    @Volatile private var cancelled = false

    fun cancel() = synchronized(handleLock) {
        if (!cancelled) {
            cancelled = true
            val bridge = activeBridge
            if (handle != 0L && bridge != null) bridge.cancel(handle)
        }
    }

    override fun run() {
        if (cancelled) return
        // Fixed direct buffers circulate between decode and play with zero per-chunk allocation.
        val free = ArrayBlockingQueue<ByteBuffer>(BUFFER_COUNT)
        val ready = ArrayBlockingQueue<ByteBuffer>(BUFFER_COUNT + 1)
        repeat(BUFFER_COUNT) { free.add(ByteBuffer.allocateDirect(BUFFER_BYTES)) }
        val decode = FutureTask<Unit> { decode(free, ready) }
        val decoderThread = Thread(decode, "RadioGolhaDecoder")
        decoderThread.start()
        var releaseInfo: ReleaseInfo? = null
        try {
            releaseInfo = play(free, ready, decode)
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
        } finally {
            cancel()
            decoderThread.interrupt()
            // Do not let a retry overlap JNI ownership, even if the executor was interrupted.
            var interrupted = Thread.interrupted()
            while (decoderThread.isAlive) {
                try {
                    decoderThread.join()
                } catch (_: InterruptedException) {
                    interrupted = true
                }
            }
            if (interrupted) Thread.currentThread().interrupt()
            releaseInfo?.let { info ->
                logDebug(TAG, "AudioTrack session=${info.sessionId} underruns=${info.underruns} released")
            }
        }
    }

    private fun decode(free: ArrayBlockingQueue<ByteBuffer>, ready: ArrayBlockingQueue<ByteBuffer>) {
        if (cancelled) return
        val bridge = decoderFactory()
        val decoder = bridge.create()
        if (decoder == 0L) throw Failure(FailureKind.STREAM_OPEN, "Native decoder allocation failed")
        try {
            synchronized(handleLock) {
                if (cancelled) return
                handle = decoder
                activeBridge = bridge
            }
            val opened = bridge.open(decoder, url, caFile)
            if (cancelled || opened == NativeDecoder.CANCELLED) return
            if (opened != 0) throw decoderFailure("open", opened)
            while (!cancelled) {
                val pcm = free.poll(DECODE_WAIT_MS, TimeUnit.MILLISECONDS) ?: continue
                if (cancelled) return
                pcm.clear()
                val bytes = bridge.read(decoder, pcm)
                if (cancelled || bytes == NativeDecoder.END || bytes == NativeDecoder.CANCELLED) return
                if (bytes <= 0) throw decoderFailure("read", bytes)
                if (bytes > pcm.capacity() || bytes % FRAME_BYTES != 0) {
                    throw Failure(FailureKind.STREAM_READ, "Native decoder returned invalid PCM size ($bytes)")
                }
                pcm.position(0)
                pcm.limit(bytes)
                while (!cancelled && !ready.offer(pcm, DECODE_WAIT_MS, TimeUnit.MILLISECONDS)) {
                    // Retry bounded offer until cancelled or interrupted.
                }
            }
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
            return
        } finally {
            // Detach under the same lock as cancel before destroying the handle on its owner.
            synchronized(handleLock) {
                handle = 0L
                activeBridge = null
            }
            bridge.close(decoder)
            ready.offer(END_MARKER)
        }
    }

    private fun decoderFailure(stage: String, code: Int): Failure {
        val kind = when (code) {
            NativeDecoder.TIMEOUT -> FailureKind.STREAM_TIMEOUT
            NativeDecoder.OPEN_FAILED -> FailureKind.STREAM_OPEN
            else -> FailureKind.STREAM_READ
        }
        val message = "Native decoder $stage failed ($code)"
        logDebug(TAG, message)
        return Failure(kind, message)
    }

    private fun play(
        free: ArrayBlockingQueue<ByteBuffer>,
        ready: ArrayBlockingQueue<ByteBuffer>,
        decode: FutureTask<Unit>,
    ): ReleaseInfo {
        val sink = sinkFactory()
        var started = false
        var playing = false
        var rendered = 0L
        var releaseInfo = ReleaseInfo(sink.sessionId, 0)
        try {
            val session = sink.sessionId
            logDebug(TAG, "AudioTrack session=$session")
            observer(0, false)
            var written = 0L
            var rawHead = 0L
            var lastAdvance = 0L
            var lastReport = 0L
            var reportedFrames = 0L
            var lastGain = Float.NaN
            var underruns = 0
            var drainUntil = Long.MAX_VALUE
            var writeBlockedSince = 0L
            var gotPcm = false
            var lastPcmAt = clockMs()
            var pending: ByteBuffer? = null
            while (!cancelled) {
                val now = clockMs()
                if (started) {
                    // AudioTrack exposes an unsigned 32-bit counter; wrap within this track is normal.
                    val head = sink.playbackHeadPosition.toLong() and HEAD_MASK
                    val advanced = (head - rawHead) and HEAD_MASK
                    if (advanced in 1..(written - rendered)) {
                        rendered += advanced
                        rawHead = head
                        lastAdvance = now
                    }
                }
                val active = rendered > 0 && now - lastAdvance < STALL_MS
                if (playing != active || (rendered != reportedFrames && now - lastReport >= REPORT_MS)) {
                    playing = active
                    lastReport = now
                    reportedFrames = rendered
                    observer(rendered, playing)
                    val count = sink.underrunCount
                    if (count != underruns) {
                        underruns = count
                        logDebug(TAG, "AudioTrack session=$session underruns=$count")
                    }
                }
                if (cancelled) break
                val level = gain().let { if (it.isNaN()) 0f else it.coerceIn(0f, 1f) }
                if (level != lastGain) {
                    val result = sink.setVolume(level)
                    if (result != AudioTrack.SUCCESS) {
                        throw Failure(FailureKind.AUDIO_OUTPUT, "AudioTrack setVolume failed ($result)")
                    }
                    lastGain = level
                }
                var pcm = pending ?: pollReady(ready)
                if (pcm != null && pending == null) {
                    gotPcm = true
                    lastPcmAt = now
                }
                pending = pcm
                if (pcm != null) {
                    val requested = pcm.remaining()
                    val accepted = sink.write(pcm, requested)
                    if (accepted !in 0..requested || accepted % FRAME_BYTES != 0) {
                        throw Failure(FailureKind.AUDIO_OUTPUT, "AudioTrack write failed ($accepted)")
                    }
                    if (accepted > 0) {
                        writeBlockedSince = 0L
                        written += accepted / FRAME_BYTES
                        if (!started) {
                            sink.play()
                            started = true
                        }
                    } else {
                        if (writeBlockedSince == 0L) writeBlockedSince = now
                        if (now - writeBlockedSince >= sinkStallMs) {
                            throw Failure(FailureKind.AUDIO_OUTPUT, "AudioTrack stopped accepting PCM")
                        }
                    }
                    if (!pcm.hasRemaining()) {
                        free.add(pcm)
                        pending = null
                        pcm = null
                    }
                    if (accepted > 0) continue
                } else if (decode.isDone && ready.isEmpty()) {
                    // Allow PCM already accepted by AudioTrack to render before reporting terminal read.
                    if (drainUntil == Long.MAX_VALUE) drainUntil = now + drainMs
                    if (rendered == written || now >= drainUntil) {
                        try {
                            decode.get()
                        } catch (failure: ExecutionException) {
                            throw failure.cause ?: failure
                        }
                        break
                    }
                }
                if (pcm == null && drainUntil == Long.MAX_VALUE && !decode.isDone) {
                    val stallLimit = if (gotPcm) streamStallMs else openStallMs
                    val elapsedSincePcm = now - lastPcmAt
                    if (elapsedSincePcm >= stallLimit) {
                        cancel()
                        throw Failure(
                            FailureKind.STREAM_TIMEOUT,
                            "Stream stalled (no decoded PCM for ${elapsedSincePcm}ms)",
                        )
                    }
                    val waitMs = minOf(REPORT_MS, stallLimit - elapsedSincePcm).coerceAtLeast(1L)
                    val next = ready.poll(waitMs, TimeUnit.MILLISECONDS)
                    if (next != null && next !== END_MARKER) {
                        pending = next
                        gotPcm = true
                        lastPcmAt = clockMs()
                    }
                } else {
                    val waitMs = when {
                        drainUntil != Long.MAX_VALUE -> minOf(sinkWaitMs, (drainUntil - now).coerceAtLeast(1L))
                        writeBlockedSince != 0L -> minOf(sinkWaitMs, (sinkStallMs - (now - writeBlockedSince)).coerceAtLeast(1L))
                        else -> sinkWaitMs
                    }
                    Thread.sleep(waitMs.coerceAtLeast(1L))
                }
            }
        } finally {
            try {
                if (started) {
                    sink.pause()
                    sink.flush()
                }
                releaseInfo = ReleaseInfo(sink.sessionId, sink.underrunCount)
            } finally {
                sink.release()
                if (playing) observer(rendered, false)
            }
        }
        return releaseInfo
    }

    private fun pollReady(ready: ArrayBlockingQueue<ByteBuffer>): ByteBuffer? {
        while (true) {
            val item = ready.poll() ?: return null
            if (item !== END_MARKER) return item
        }
    }

    private object JniDecoderBridge : DecoderBridge {
        override fun create() = NativeDecoder.create()
        override fun open(handle: Long, url: String, caFile: String) = NativeDecoder.open(handle, url, caFile)
        override fun read(handle: Long, directBuffer: ByteBuffer) = NativeDecoder.read(handle, directBuffer)
        override fun cancel(handle: Long) = NativeDecoder.cancel(handle)
        override fun close(handle: Long) = NativeDecoder.close(handle)
    }

    private companion object {
        const val TAG = "RadioGolhaAudioTrack"
        const val RATE = 48_000
        const val FRAME_BYTES = 4
        const val BUFFER_COUNT = 4
        const val BUFFER_BYTES = RATE * FRAME_BYTES / 25
        const val DECODE_WAIT_MS = 250L
        const val SINK_WAIT_MS = 40L
        const val REPORT_MS = 100L
        const val STALL_MS = 250L
        const val DRAIN_MS = 1_000L
        const val WRITE_TIMEOUT_MS = 2_000L
        const val STREAM_STALL_MS = 8_000L
        const val OPEN_STALL_MS = 15_000L
        const val HEAD_MASK = 0xffff_ffffL
        val END_MARKER: ByteBuffer = ByteBuffer.allocateDirect(0)

        fun createAudioTrackSink(): AudioSink {
            val channels = AudioFormat.CHANNEL_OUT_STEREO
            val encoding = AudioFormat.ENCODING_PCM_16BIT
            val minimum = AudioTrack.getMinBufferSize(RATE, channels, encoding)
            if (minimum <= 0) throw Failure(FailureKind.AUDIO_OUTPUT, "No supported AudioTrack buffer ($minimum)")
            val track = AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build()
                )
                .setAudioFormat(
                    AudioFormat.Builder().setSampleRate(RATE).setChannelMask(channels)
                        .setEncoding(encoding).build()
                )
                .setBufferSizeInBytes(maxOf(minimum, RATE * FRAME_BYTES / 10))
                .setTransferMode(AudioTrack.MODE_STREAM)
                .build()
            if (track.state != AudioTrack.STATE_INITIALIZED) {
                track.release()
                throw Failure(FailureKind.AUDIO_OUTPUT, "AudioTrack initialization failed")
            }
            return object : AudioSink {
                override val sessionId get() = track.audioSessionId
                override val underrunCount get() = track.underrunCount
                override val playbackHeadPosition get() = track.playbackHeadPosition
                override fun setVolume(gain: Float) = track.setVolume(gain)
                override fun write(buffer: ByteBuffer, count: Int) =
                    track.write(buffer, count, AudioTrack.WRITE_NON_BLOCKING)
                override fun play() = track.play()
                override fun pause() = track.pause()
                override fun flush() = track.flush()
                override fun release() = track.release()
            }
        }
    }
}
