package com.radiogolha

/**
 * Capped-jitter retry budget for station reconnect attempts.
 *
 * Transient failures back off; only sustained healthy render (`HEALTH_MS`) resets the
 * failure count so repeated short bursts followed by disconnects still exhaust `LIMIT`.
 */
class PlaybackRetry {
    var failures = 0
        private set
    private var healthyRenderedMs = 0L

    fun reset() {
        failures = 0
        healthyRenderedMs = 0L
    }

    fun onProgress(deltaMs: Long, playing: Boolean) {
        if (playing && deltaMs > 0L) {
            healthyRenderedMs += deltaMs
            if (healthyRenderedMs >= HEALTH_MS) {
                failures = 0
                healthyRenderedMs = 0L
            }
        }
    }

    fun onFailure(immediateFirst: Boolean, jitter: Double = Math.random()): Long? {
        healthyRenderedMs = 0L
        if (failures == 0 && immediateFirst) {
            failures = 1
            return 0L
        }
        if (failures >= LIMIT) return null
        failures++
        return delayMs(failures, jitter)
    }

    companion object {
        const val LIMIT = 8
        const val BASE_MS = 500L
        const val CAP_MS = 8_000L
        const val HEALTH_MS = 30_000L

        fun delayMs(retry: Int, jitter: Double): Long {
            if (retry <= 0) return 0L
            val exp = (BASE_MS shl (retry - 1).coerceAtMost(10)).coerceAtMost(CAP_MS)
            val half = exp / 2
            return half + ((exp - half) * jitter.coerceIn(0.0, 1.0)).toLong()
        }
    }
}
