package com.radiogolha

import org.junit.Assert.*
import org.junit.Test

class PlaybackRetryTest {
    @Test fun jitterStaysWithinCapAndIsNonzero() {
        assertEquals(250L, PlaybackRetry.delayMs(1, 0.0))
        assertEquals(500L, PlaybackRetry.delayMs(1, 1.0))
        for (retry in 1..PlaybackRetry.LIMIT) {
            assertTrue(PlaybackRetry.delayMs(retry, 0.5) in 250L..PlaybackRetry.CAP_MS)
        }
        assertEquals(PlaybackRetry.CAP_MS, PlaybackRetry.delayMs(PlaybackRetry.LIMIT, 1.0))
    }

    @Test fun shortBurstsFollowedByDisconnectsExhaustBudget() {
        val retry = PlaybackRetry()
        repeat(PlaybackRetry.LIMIT) {
            retry.onProgress(5_000L, true)
            assertNotNull(retry.onFailure(immediateFirst = false, jitter = 0.5))
        }
        retry.onProgress(5_000L, true)
        assertNull(retry.onFailure(immediateFirst = false, jitter = 0.5))
        assertEquals(PlaybackRetry.LIMIT, retry.failures)
    }

    @Test fun sustainedHealthyRenderResetsBudget() {
        val retry = PlaybackRetry()
        assertNotNull(retry.onFailure(immediateFirst = false))
        assertEquals(1, retry.failures)
        retry.onProgress(10_000L, true)
        assertEquals(1, retry.failures)
        retry.onProgress(20_000L, true)
        assertEquals(0, retry.failures)
    }

    @Test fun onlyFirstAlternateIsImmediateAndExhaustionIsFinite() {
        val retry = PlaybackRetry()
        assertEquals(0L, retry.onFailure(immediateFirst = true))
        repeat(PlaybackRetry.LIMIT - 1) {
            val delay = retry.onFailure(immediateFirst = true, jitter = 0.5)
            assertTrue(delay != null && delay > 0L)
        }
        assertNull(retry.onFailure(immediateFirst = true))
    }
}
