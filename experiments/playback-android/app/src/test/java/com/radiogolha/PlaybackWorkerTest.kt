package com.radiogolha

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.nio.ByteBuffer
import java.util.Collections
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong

class PlaybackWorkerTest {

    @Test
    fun reusesBoundedDirectBuffersAndLogsReleasedAfterSinkAndNativeClose() {
        val events = Collections.synchronizedList(mutableListOf<String>())
        val bufferIds = Collections.synchronizedSet(mutableSetOf<Int>())
        val chunksRemaining = AtomicInteger(12)
        val totalFrames = AtomicLong(0L)

        val bridge = object : PlaybackWorker.DecoderBridge {
            override fun create() = 1L
            override fun open(handle: Long, url: String, caFile: String) = 0
            override fun read(handle: Long, directBuffer: ByteBuffer): Int {
                assertTrue(directBuffer.isDirect)
                bufferIds.add(System.identityHashCode(directBuffer))
                val left = chunksRemaining.getAndDecrement()
                if (left <= 0) return NativeDecoder.END
                val bytes = 400
                for (i in 0 until bytes) directBuffer.put(i, (i and 0x7f).toByte())
                return bytes
            }
            override fun cancel(handle: Long) {}
            override fun close(handle: Long) {
                events.add("native.close")
            }
        }

        val sink = object : PlaybackWorker.AudioSink {
            override val sessionId = 42
            override val underrunCount = 0
            override val playbackHeadPosition get() = totalFrames.get().toInt()
            override fun setVolume(gain: Float) = 0
            override fun write(buffer: ByteBuffer, count: Int): Int {
                buffer.position(buffer.position() + count)
                totalFrames.addAndGet((count / 4).toLong())
                return count
            }
            override fun play() {}
            override fun pause() { events.add("sink.pause") }
            override fun flush() { events.add("sink.flush") }
            override fun release() { events.add("sink.release") }
        }

        var time = 0L
        val worker = PlaybackWorker(
            url = "https://example.com/stream",
            caFile = "/data/local/ca.pem",
            gain = { 1f },
            observer = { _, _ -> },
            decoderFactory = { bridge },
            sinkFactory = { sink },
            clockMs = { time += 10L; time },
            logDebug = { _, msg ->
                if (msg.contains("released")) events.add("log.released")
            },
            drainMs = 100L,
            sinkWaitMs = 5L,
        )

        worker.run()

        assertTrue("Expected <= 4 reused direct buffers, got ${bufferIds.size}", bufferIds.size in 1..4)
        val releaseIdx = events.indexOf("sink.release")
        val closeIdx = events.indexOf("native.close")
        val logIdx = events.indexOf("log.released")
        assertTrue("Expected sink.release, native.close, and log.released in $events", releaseIdx >= 0 && closeIdx >= 0 && logIdx >= 0)
        assertTrue("log.released must happen after sink.release and native.close: $events", logIdx > releaseIdx && logIdx > closeIdx)
    }

    @Test
    fun nativeTimeoutMapsToStreamTimeoutFailure() {
        val bridge = object : PlaybackWorker.DecoderBridge {
            override fun create() = 1L
            override fun open(handle: Long, url: String, caFile: String) = 0
            override fun read(handle: Long, directBuffer: ByteBuffer) = NativeDecoder.TIMEOUT
            override fun cancel(handle: Long) {}
            override fun close(handle: Long) {}
        }
        val sink = FakeAudioSink()
        val worker = PlaybackWorker(
            url = "https://example.com/stream",
            caFile = "/data/local/ca.pem",
            gain = { 1f },
            observer = { _, _ -> },
            decoderFactory = { bridge },
            sinkFactory = { sink },
            clockMs = { System.currentTimeMillis() },
            logDebug = { _, _ -> },
            drainMs = 20L,
            sinkWaitMs = 5L,
        )

        try {
            worker.run()
            fail("Expected PlaybackWorker.Failure")
        } catch (failure: PlaybackWorker.Failure) {
            assertEquals(PlaybackWorker.FailureKind.STREAM_TIMEOUT, failure.kind)
        }
    }

    @Test
    fun stalledConnectedStreamEndsWithStreamTimeoutFailure() {
        val cancelledLatch = CountDownLatch(1)
        val firstReadDone = AtomicInteger(0)
        val bridge = object : PlaybackWorker.DecoderBridge {
            override fun create() = 1L
            override fun open(handle: Long, url: String, caFile: String) = 0
            override fun read(handle: Long, directBuffer: ByteBuffer): Int {
                if (firstReadDone.getAndIncrement() == 0) {
                    return 400
                }
                cancelledLatch.await(2, TimeUnit.SECONDS)
                return NativeDecoder.CANCELLED
            }
            override fun cancel(handle: Long) { cancelledLatch.countDown() }
            override fun close(handle: Long) {}
        }
        val sink = FakeAudioSink()
        val clock = AtomicLong(0L)
        val worker = PlaybackWorker(
            url = "https://example.com/stream",
            caFile = "/data/local/ca.pem",
            gain = { 1f },
            observer = { _, _ -> },
            decoderFactory = { bridge },
            sinkFactory = { sink },
            clockMs = { clock.addAndGet(20L) },
            logDebug = { _, _ -> },
            streamStallMs = 60L,
            openStallMs = 200L,
            drainMs = 20L,
            sinkWaitMs = 5L,
        )

        try {
            worker.run()
            fail("Expected PlaybackWorker.Failure")
        } catch (failure: PlaybackWorker.Failure) {
            assertEquals(PlaybackWorker.FailureKind.STREAM_TIMEOUT, failure.kind)
        }
        assertTrue(sink.released)
    }

    @Test
    fun stalledSinkEndsWithAudioOutputFailure() {
        val cancelledLatch = CountDownLatch(1)
        val bridge = object : PlaybackWorker.DecoderBridge {
            override fun create() = 1L
            override fun open(handle: Long, url: String, caFile: String) = 0
            override fun read(handle: Long, directBuffer: ByteBuffer): Int {
                return if (cancelledLatch.count == 0L) NativeDecoder.CANCELLED else 400
            }
            override fun cancel(handle: Long) { cancelledLatch.countDown() }
            override fun close(handle: Long) {}
        }
        val sink = FakeAudioSink(acceptBytes = false)
        val clock = AtomicLong(0L)
        val worker = PlaybackWorker(
            url = "https://example.com/stream",
            caFile = "/data/local/ca.pem",
            gain = { 1f },
            observer = { _, _ -> },
            decoderFactory = { bridge },
            sinkFactory = { sink },
            clockMs = { clock.addAndGet(25L) },
            logDebug = { _, _ -> },
            sinkStallMs = 50L,
            sinkWaitMs = 5L,
        )

        try {
            worker.run()
            fail("Expected PlaybackWorker.Failure")
        } catch (failure: PlaybackWorker.Failure) {
            assertEquals(PlaybackWorker.FailureKind.AUDIO_OUTPUT, failure.kind)
        }
        assertTrue(sink.released)
    }

    @Test
    fun externalCancelReturnsSilently() {
        val readStarted = CountDownLatch(1)
        val cancelledLatch = CountDownLatch(1)
        val bridge = object : PlaybackWorker.DecoderBridge {
            override fun create() = 1L
            override fun open(handle: Long, url: String, caFile: String) = 0
            override fun read(handle: Long, directBuffer: ByteBuffer): Int {
                readStarted.countDown()
                cancelledLatch.await(2, TimeUnit.SECONDS)
                return NativeDecoder.CANCELLED
            }
            override fun cancel(handle: Long) { cancelledLatch.countDown() }
            override fun close(handle: Long) {}
        }
        val sink = FakeAudioSink()
        val worker = PlaybackWorker(
            url = "https://example.com/stream",
            caFile = "/data/local/ca.pem",
            gain = { 1f },
            observer = { _, _ -> },
            decoderFactory = { bridge },
            sinkFactory = { sink },
            clockMs = { System.currentTimeMillis() },
            logDebug = { _, _ -> },
            sinkWaitMs = 5L,
        )

        val thread = Thread(worker)
        thread.start()
        assertTrue(readStarted.await(2, TimeUnit.SECONDS))
        worker.cancel()
        thread.join(2_000)
        assertTrue(!thread.isAlive)
        assertTrue(sink.released)
    }

    private class FakeAudioSink(private val acceptBytes: Boolean = true) : PlaybackWorker.AudioSink {
        @Volatile var released = false
        private val writtenFrames = AtomicLong(0L)
        override val sessionId = 9
        override val underrunCount = 0
        override val playbackHeadPosition get() = writtenFrames.get().toInt()
        override fun setVolume(gain: Float) = 0
        override fun write(buffer: ByteBuffer, count: Int): Int {
            if (!acceptBytes) return 0
            buffer.position(buffer.position() + count)
            writtenFrames.addAndGet((count / 4).toLong())
            return count
        }
        override fun play() {}
        override fun pause() {}
        override fun flush() {}
        override fun release() { released = true }
    }
}
