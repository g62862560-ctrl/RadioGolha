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

/** One playback attempt. The service owns retries; callbacks run on its worker thread. */
class PlaybackWorker(
    private val url: String,
    private val caFile: String,
    private val gain: () -> Float,
    private val observer: (renderedFrames: Long, playing: Boolean) -> Unit,
) : Runnable {
    private val handleLock = Any()
    private var handle = 0L
    @Volatile private var cancelled = false

    fun cancel() = synchronized(handleLock) {
        if (!cancelled) {
            cancelled = true
            if (handle != 0L) NativeDecoder.cancel(handle)
        }
    }

    override fun run() {
        if (cancelled) return
        // The same direct buffer moves between the decoder and AudioTrack; neither queues PCM.
        val free = ArrayBlockingQueue<ByteBuffer>(1)
        val ready = ArrayBlockingQueue<ByteBuffer>(1)
        free.add(ByteBuffer.allocateDirect(RATE * FRAME_BYTES / 50))
        val decode = FutureTask<Unit> { decode(free, ready) }
        val decoderThread = Thread(decode, "RadioGolhaDecoder")
        decoderThread.start()
        try {
            play(free, ready, decode)
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
        } finally {
            cancel()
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
        }
    }

    private fun decode(free: ArrayBlockingQueue<ByteBuffer>, ready: ArrayBlockingQueue<ByteBuffer>) {
        if (cancelled) return
        val decoder = NativeDecoder.create()
        if (decoder == 0L) throw IOException("Native decoder allocation failed")
        try {
            synchronized(handleLock) {
                if (cancelled) return
                handle = decoder
            }
            val opened = NativeDecoder.open(decoder, url, caFile)
            if (cancelled) return
            if (opened != 0) throw decoderFailure("open", opened)
            while (!cancelled) {
                val pcm = free.poll(POLL_MS, TimeUnit.MILLISECONDS) ?: continue
                if (cancelled) return
                pcm.clear()
                val bytes = NativeDecoder.read(decoder, pcm)
                if (cancelled || bytes == NativeDecoder.END) return
                if (bytes <= 0) throw decoderFailure("read", bytes)
                if (bytes > pcm.capacity() || bytes % FRAME_BYTES != 0) {
                    throw IOException("Native decoder returned invalid PCM size ($bytes)")
                }
                pcm.position(0)
                pcm.limit(bytes)
                ready.add(pcm)
            }
        } finally {
            // Detach under the same lock as cancel before destroying the handle on its owner.
            synchronized(handleLock) { handle = 0L }
            NativeDecoder.close(decoder)
        }
    }

    private fun decoderFailure(stage: String, code: Int): IOException {
        val message = "Native decoder $stage failed ($code)"
        Log.d(TAG, message)
        return IOException(message)
    }

    private fun play(
        free: ArrayBlockingQueue<ByteBuffer>,
        ready: ArrayBlockingQueue<ByteBuffer>,
        decode: FutureTask<Unit>,
    ) {
        val channels = AudioFormat.CHANNEL_OUT_STEREO
        val encoding = AudioFormat.ENCODING_PCM_16BIT
        val minimum = AudioTrack.getMinBufferSize(RATE, channels, encoding)
        if (minimum <= 0) throw IOException("No supported AudioTrack buffer ($minimum)")
        val track = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
            .setAudioFormat(AudioFormat.Builder().setSampleRate(RATE).setChannelMask(channels)
                .setEncoding(encoding).build())
            .setBufferSizeInBytes(maxOf(minimum, RATE * FRAME_BYTES / 10))
            .setTransferMode(AudioTrack.MODE_STREAM)
            .build()
        var started = false
        var playing = false
        var rendered = 0L
        try {
            if (track.state != AudioTrack.STATE_INITIALIZED) throw IOException("AudioTrack initialization failed")
            val session = track.audioSessionId
            Log.d(TAG, "AudioTrack session=$session")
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
            var pending: ByteBuffer? = null
            while (!cancelled) {
                val now = SystemClock.elapsedRealtime()
                if (started) {
                    // AudioTrack exposes an unsigned 32-bit counter; wrap within this track is normal.
                    val head = track.playbackHeadPosition.toLong() and HEAD_MASK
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
                    val count = track.underrunCount
                    if (count != underruns) {
                        underruns = count
                        Log.d(TAG, "AudioTrack session=$session underruns=$count")
                    }
                }
                if (cancelled) break
                val level = gain().let { if (it.isNaN()) 0f else it.coerceIn(0f, 1f) }
                if (level != lastGain) {
                    val result = track.setVolume(level)
                    if (result != AudioTrack.SUCCESS) throw IOException("AudioTrack setVolume failed ($result)")
                    lastGain = level
                }
                val pcm = pending ?: ready.poll()
                pending = pcm
                if (pcm != null) {
                    val requested = pcm.remaining()
                    val accepted = track.write(pcm, requested, AudioTrack.WRITE_NON_BLOCKING)
                    if (accepted !in 0..requested || accepted % FRAME_BYTES != 0) {
                        throw IOException("AudioTrack write failed ($accepted)")
                    }
                    if (accepted > 0) {
                        writeBlockedSince = 0L
                        written += accepted / FRAME_BYTES
                        if (!started) {
                            track.play()
                            started = true
                        }
                    } else {
                        if (writeBlockedSince == 0L) writeBlockedSince = now
                        if (now - writeBlockedSince >= WRITE_TIMEOUT_MS) {
                            throw IOException("AudioTrack stopped accepting PCM")
                        }
                    }
                    if (!pcm.hasRemaining()) {
                        free.add(pcm)
                        pending = null
                    }
                    if (accepted > 0) continue
                } else if (decode.isDone && ready.isEmpty()) {
                    // Allow PCM already accepted by AudioTrack to render before reporting terminal read.
                    if (drainUntil == Long.MAX_VALUE) drainUntil = now + DRAIN_MS
                    if (rendered == written || now >= drainUntil) {
                        try {
                            decode.get()
                        } catch (failure: ExecutionException) {
                            throw failure.cause ?: failure
                        }
                        break
                    }
                }
                if (pcm == null && drainUntil == Long.MAX_VALUE) {
                    // A fractional decoder chunk can be much shorter than the polling interval.
                    pending = ready.poll(POLL_MS, TimeUnit.MILLISECONDS)
                } else {
                    Thread.sleep(POLL_MS)
                }
            }
        } finally {
            try {
                if (started) {
                    track.pause()
                    track.flush()
                    Log.d(TAG, "AudioTrack session=${track.audioSessionId} underruns=${track.underrunCount} released")
                }
            } finally {
                track.release()
                if (playing) observer(rendered, false)
            }
        }
    }

    private companion object {
        const val TAG = "RadioGolhaAudioTrack"
        const val RATE = 48_000
        const val FRAME_BYTES = 4
        const val POLL_MS = 10L
        const val REPORT_MS = 100L
        const val STALL_MS = 250L
        const val DRAIN_MS = 1_000L
        const val WRITE_TIMEOUT_MS = 2_000L
        const val HEAD_MASK = 0xffff_ffffL
    }
}
