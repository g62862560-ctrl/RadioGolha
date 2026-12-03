package com.radiogolha

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaMetadata
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.Binder
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.util.Log
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicLong

class RadioService : Service() {
    enum class Tone { NORMAL, PLAYING, ERROR }
    data class Snapshot(val status: String, val tone: Tone, val progress: Int, val indeterminate: Boolean, val label: String)
    inner class LocalBinder : Binder() { val service get() = this@RadioService }

    private class Attempt(val id: Long, val source: String) {
        @Volatile var worker: PlaybackWorker? = null
        @Volatile var cancelled = false
        @Volatile var frames = 0L
        var reportedFrames = 0L
        val preflight = StreamEndpoints.Preflight()
        fun cancel() { cancelled = true; preflight.cancel(); worker?.cancel() }
    }

    private val binder = LocalBinder()
    private val main = Handler(Looper.getMainLooper())
    private lateinit var audio: AudioManager
    private lateinit var session: MediaSession
    private lateinit var wake: PowerManager.WakeLock
    private lateinit var connectivity: ConnectivityManager
    private var networkRegistered = false
    private var defaultNetwork: Network? = null
    private var waitingForNetwork = false
    private var focusRequest: AudioFocusRequest? = null
    private var requestedFocus = false
    private var hasFocus = false
    private var resumeOnFocusGain = false
    private var foreground = false
    private var paused = false
    private var active: Attempt? = null
    private var endpoints = emptyList<String>()
    private var next = 0
    private val retry = PlaybackRetry()
    private var completedFrames = 0L
    private var state = PlaybackState.STATE_NONE
    private var status = "Ready"
    private var destroyed = false
    private var lastNotifiedState = -1
    private var lastNotifiedStatus = ""
    private var lastNotifiedTitle = ""
    private var snapshotSecond = -1L
    private var snapshotCache: Snapshot? = null
    @Volatile private var gain = .8f
    @Volatile private var duck = 1f
    var stationName = ""
        private set
    val isActive get() = endpoints.isNotEmpty()

    private val reconnect = Runnable { startAttempt() }
    private val pauseTimeout = Runnable {
        if (isActive && paused && !destroyed) finishPlayback("Stopped", PlaybackState.STATE_STOPPED)
    }
    private var noisyRegistered = false
    private val noisy = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (isActive && !paused) pause()
        }
    }
    private val networkMonitor = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            val caps = connectivity.getNetworkCapabilities(network) ?: return
            onNetworkCapabilities(network, caps)
        }

        override fun onCapabilitiesChanged(network: Network, networkCapabilities: NetworkCapabilities) {
            onNetworkCapabilities(network, networkCapabilities)
        }

        override fun onLost(network: Network) {
            main.post {
                if (!networkRegistered || destroyed || !isActive) return@post
                if (defaultNetwork == network) {
                    defaultNetwork = null
                    if (!hasValidatedNetwork()) {
                        waitingForNetwork = true
                        main.removeCallbacks(reconnect)
                        if (active == null && !paused && hasFocus) {
                            update(PlaybackState.STATE_BUFFERING, "Waiting for network")
                        }
                    }
                }
            }
        }
    }

    private fun onNetworkCapabilities(network: Network, caps: NetworkCapabilities) {
        val validated = caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
            caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        main.post {
            if (!networkRegistered || destroyed || !isActive || !validated) return@post
            if (waitingForNetwork) {
                waitingForNetwork = false
                defaultNetwork = network
                main.removeCallbacks(reconnect)
                if (active == null && !paused && hasFocus) startAttempt()
            } else if (defaultNetwork != network) {
                defaultNetwork = network
                main.removeCallbacks(reconnect)
                active?.let {
                    if (!it.cancelled) completedFrames += it.frames
                    it.cancel()
                }
                retry.reset()
                if (active == null && !paused && hasFocus) startAttempt()
            }
        }
    }

    private fun hasValidatedNetwork(): Boolean {
        val net = connectivity.activeNetwork ?: return false
        val caps = connectivity.getNetworkCapabilities(net) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
            caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
    }

    private var focusEpoch = 0L
    private var focusListener: AudioManager.OnAudioFocusChangeListener? = null

    private fun focusCallback(epoch: Long) = AudioManager.OnAudioFocusChangeListener { change ->
        main.post {
            if (epoch != focusEpoch || !requestedFocus || !isActive || destroyed) return@post
            when (change) {
                AudioManager.AUDIOFOCUS_GAIN -> {
                    duck = 1f
                    hasFocus = true
                    if (!paused && resumeOnFocusGain) {
                        resumeOnFocusGain = false
                        startAttempt()
                    }
                }
                AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK -> duck = .2f
                AudioManager.AUDIOFOCUS_LOSS_TRANSIENT -> {
                    hasFocus = false
                    resumeOnFocusGain = !paused
                    suspendPlayback("Buffering")
                }
                AudioManager.AUDIOFOCUS_LOSS -> {
                    resumeOnFocusGain = false
                    finishPlayback("Stopped", PlaybackState.STATE_STOPPED)
                }
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        audio = getSystemService(AudioManager::class.java)
        connectivity = getSystemService(ConnectivityManager::class.java)
        wake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "$packageName:playback")
        session = MediaSession(this, "RadioGolha").apply {
            setCallback(object : MediaSession.Callback() {
                override fun onPlay() = resume()
                override fun onPause() = pause()
                override fun onStop() = stop()
                override fun onSkipToNext() = selectPreset(1)
                override fun onSkipToPrevious() = selectPreset(-1)
            }, main)
        }
        if (Build.VERSION.SDK_INT >= 26) {
            getSystemService(NotificationManager::class.java).createNotificationChannel(
                NotificationChannel(CHANNEL, "Radio playback", NotificationManager.IMPORTANCE_LOW))
        }
    }

    override fun onBind(intent: Intent?) = binder

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            STOP -> stop()
            PAUSE -> pause()
            PLAY -> resume()
            PREV -> selectPreset(-1)
            NEXT -> selectPreset(1)
        }
        if (!isActive) stopSelf(startId)
        return START_NOT_STICKY
    }

    fun play(url: String, name: String, volume: Int) {
        val candidates = try { StreamEndpoints.attempts(url) } catch (e: IllegalArgumentException) {
            finishPlayback("Playback failed", PlaybackState.STATE_ERROR)
            return
        }
        main.removeCallbacks(reconnect)
        main.removeCallbacks(pauseTimeout)
        active?.cancel()
        endpoints = candidates
        completedFrames = 0
        next = 0
        retry.reset()
        paused = false
        waitingForNetwork = false
        resumeOnFocusGain = false
        stationName = if (name == url) "Custom station" else name
        setVolume(volume)
        session.setMetadata(MediaMetadata.Builder().putString(MediaMetadata.METADATA_KEY_TITLE, stationName).build())
        session.isActive = true
        update(PlaybackState.STATE_BUFFERING, "Connecting")
        try {
            if (!foreground) {
                startService(Intent(this, RadioService::class.java))
                if (Build.VERSION.SDK_INT >= 29) startForeground(NOTIFICATION, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
                else startForeground(NOTIFICATION, notification())
                foreground = true
                lastNotifiedState = state
                lastNotifiedStatus = status
                lastNotifiedTitle = stationName
            }
            if (!networkRegistered) {
                defaultNetwork = connectivity.activeNetwork
                connectivity.registerDefaultNetworkCallback(networkMonitor)
                networkRegistered = true
            }
            resume()
        } catch (_: IllegalStateException) {
            finishPlayback("Playback failed", PlaybackState.STATE_ERROR)
        } catch (_: SecurityException) {
            finishPlayback("Playback failed", PlaybackState.STATE_ERROR)
        }
    }

    @Suppress("DEPRECATION")
    private fun resume() {
        if (!isActive || !foreground) return
        main.removeCallbacks(pauseTimeout)
        paused = false
        registerNoisy()
        if (!requestedFocus) {
            val focus = focusCallback(++focusEpoch)
            focusListener = focus
            val result = if (Build.VERSION.SDK_INT >= 26) {
                val request = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                    .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
                    .setOnAudioFocusChangeListener(focus, main).setAcceptsDelayedFocusGain(true).build()
                focusRequest = request
                audio.requestAudioFocus(request)
            } else audio.requestAudioFocus(focus, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN)
            requestedFocus = result != AudioManager.AUDIOFOCUS_REQUEST_FAILED
            hasFocus = result == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
            resumeOnFocusGain = result == AudioManager.AUDIOFOCUS_REQUEST_DELAYED
            if (!requestedFocus) {
                finishPlayback("Playback failed", PlaybackState.STATE_ERROR)
                return
            }
        }
        if (hasFocus) {
            resumeOnFocusGain = false
            startAttempt()
        } else {
            update(PlaybackState.STATE_PAUSED, "Buffering")
        }
    }

    private fun startAttempt() {
        if (active != null || !isActive || !hasFocus || paused || destroyed) return
        if (!hasValidatedNetwork()) {
            waitingForNetwork = true
            if (wake.isHeld) wake.release()
            update(PlaybackState.STATE_BUFFERING, "Waiting for network")
            return
        }
        waitingForNetwork = false
        if (!wake.isHeld) wake.acquire()
        val attempt = Attempt(generation.incrementAndGet(), endpoints[next % endpoints.size])
        next = (next + 1) % endpoints.size
        active = attempt
        update(PlaybackState.STATE_BUFFERING, if (retry.failures == 0) "Connecting" else "Reconnecting")
        val preflight = attempt.preflight
        executor.execute {
            var failure: String? = null
            var terminal = false
            var trust: java.io.File? = null
            try {
                if (!attempt.cancelled) {
                    val source = preflight.resolve(attempt.source)
                    if (source.startsWith("https://")) trust = NativeTrust.write(this)
                    if (!attempt.cancelled) {
                        var first = true
                        var lastPlaying = false
                        val worker = PlaybackWorker(source, trust?.path.orEmpty(), { gain * duck }) { frames, playing ->
                            attempt.frames = frames
                            if (playing && first && !attempt.cancelled) {
                                first = false
                                Log.i(TAG, "rendered generation=${attempt.id} frames=$frames")
                            }
                            if (playing || playing != lastPlaying) {
                                val stateChanged = playing != lastPlaying
                                lastPlaying = playing
                                main.post {
                                    if (active === attempt && !attempt.cancelled) {
                                        val deltaMs = (frames - attempt.reportedFrames).coerceAtLeast(0L) / 48
                                        attempt.reportedFrames = frames
                                        retry.onProgress(deltaMs, playing)
                                        if (stateChanged || state == PlaybackState.STATE_BUFFERING && playing) {
                                            update(if (playing) PlaybackState.STATE_PLAYING else PlaybackState.STATE_BUFFERING,
                                                if (playing) "Playing" else "Buffering")
                                        }
                                    }
                                }
                            }
                        }
                        attempt.worker = worker
                        if (attempt.cancelled) worker.cancel()
                        worker.run()
                    }
                }
            } catch (_: InterruptedException) {
                // Cancellable preflight: silent.
            } catch (_: StreamEndpoints.PermanentFailure) {
                terminal = true
                failure = "Playback failed"
            } catch (_: LinkageError) {
                terminal = true
                failure = "Playback failed"
            } catch (_: IllegalArgumentException) {
                terminal = true
                failure = "Playback failed"
            } catch (_: Exception) {
                // URLs and transport exception text can contain private query parameters.
            } finally {
                trust?.delete()
                Log.i(TAG, "released generation=${attempt.id}")
                main.post { onReleased(attempt, failure, terminal) }
            }
        }
    }

    private fun onReleased(attempt: Attempt, failure: String?, terminal: Boolean) {
        if (active !== attempt || destroyed) return
        active = null
        if (!isActive || paused || !hasFocus) return
        if (attempt.cancelled) {
            startAttempt()
            return
        }
        if (terminal) {
            finishPlayback(failure ?: "Playback failed", PlaybackState.STATE_ERROR)
            return
        }
        completedFrames += attempt.frames
        if (wake.isHeld) wake.release()
        if (!hasValidatedNetwork()) {
            waitingForNetwork = true
            update(PlaybackState.STATE_BUFFERING, "Waiting for network")
            return
        }
        val delay = retry.onFailure(immediateFirst = next == 0)
        if (delay == null) {
            finishPlayback("Playback failed", PlaybackState.STATE_ERROR)
            return
        }
        update(PlaybackState.STATE_BUFFERING, if (delay == 0L) "Reconnecting" else "Connection lost")
        main.postDelayed(reconnect, delay)
    }

    private fun selectPreset(direction: Int) {
        if (!isActive) return
        val presets = StationStore.load(this)
        if (presets.isEmpty()) return
        val selected = presets.indexOfFirst { it.name == stationName }
        val item = presets[Math.floorMod(selected + direction, presets.size)]
        play(item.url, item.name, (gain * 100).toInt())
    }

    fun setVolume(volume: Int) { gain = volume.coerceIn(0, 100) / 100f }

    fun stop() = finishPlayback("Stopped", PlaybackState.STATE_STOPPED)

    private fun pause() {
        if (!isActive) return
        paused = true
        resumeOnFocusGain = false
        unregisterNoisy()
        abandonFocus()
        suspendPlayback("Paused")
        main.removeCallbacks(pauseTimeout)
        main.postDelayed(pauseTimeout, PAUSE_GRACE_MS)
    }

    private fun suspendPlayback(message: String) {
        main.removeCallbacks(reconnect)
        active?.let { if (!it.cancelled) completedFrames += it.frames; it.cancel() }
        if (wake.isHeld) wake.release()
        update(PlaybackState.STATE_PAUSED, message)
    }

    private fun finishPlayback(message: String, terminal: Int) {
        val id = active?.id
        if (isActive && id != null) Log.i(TAG, "stopped generation=$id")
        endpoints = emptyList()
        active?.cancel()
        main.removeCallbacks(reconnect)
        main.removeCallbacks(pauseTimeout)
        paused = false
        waitingForNetwork = false
        resumeOnFocusGain = false
        unregisterNoisy()
        abandonFocus()
        if (wake.isHeld) wake.release()
        if (networkRegistered) {
            connectivity.unregisterNetworkCallback(networkMonitor)
            networkRegistered = false
        }
        if (foreground) stopForeground(STOP_FOREGROUND_REMOVE)
        foreground = false
        completedFrames = 0
        update(terminal, message)
        session.isActive = false
        stopSelf()
    }

    private fun registerNoisy() {
        if (noisyRegistered) return
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(noisy, IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY), RECEIVER_NOT_EXPORTED)
        else @Suppress("DEPRECATION") registerReceiver(noisy, IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY))
        noisyRegistered = true
    }

    private fun unregisterNoisy() {
        if (!noisyRegistered) return
        try { unregisterReceiver(noisy) } catch (_: IllegalArgumentException) {}
        noisyRegistered = false
    }

    @Suppress("DEPRECATION")
    private fun abandonFocus() {
        ++focusEpoch
        if (requestedFocus) {
            if (Build.VERSION.SDK_INT >= 26) focusRequest?.let(audio::abandonAudioFocusRequest)
            else focusListener?.let(audio::abandonAudioFocus)
        }
        focusRequest = null
        focusListener = null
        requestedFocus = false
        hasFocus = false
        duck = 1f
    }

    override fun onDestroy() {
        destroyed = true
        finishPlayback("Stopped", PlaybackState.STATE_STOPPED)
        unregisterNoisy()
        session.release()
        super.onDestroy()
    }

    private fun listeningMs() = (completedFrames + (active?.takeUnless { it.cancelled }?.frames ?: 0L)) / 48

    fun snapshot(): Snapshot {
        val ms = listeningMs()
        val second = ms / 1000
        val cached = snapshotCache
        if (cached != null && second == snapshotSecond) return cached
        val computed = when (state) {
            PlaybackState.STATE_PLAYING -> Snapshot(status, Tone.PLAYING, 100, false, formatTime(ms))
            PlaybackState.STATE_BUFFERING -> Snapshot(status, Tone.NORMAL, 0, true, formatTime(ms))
            PlaybackState.STATE_ERROR -> Snapshot(status, Tone.ERROR, 0, false, "")
            else -> Snapshot(status, Tone.NORMAL, 0, false, "")
        }
        snapshotSecond = second
        snapshotCache = computed
        return computed
    }

    private fun update(value: Int, message: String) {
        state = value
        status = message
        snapshotSecond = -1L
        snapshotCache = null
        session.setPlaybackState(PlaybackState.Builder().setState(value, listeningMs(),
            if (value == PlaybackState.STATE_PLAYING) 1f else 0f).setActions(PlaybackState.ACTION_PLAY or
            PlaybackState.ACTION_PAUSE or PlaybackState.ACTION_PLAY_PAUSE or PlaybackState.ACTION_STOP or
            PlaybackState.ACTION_SKIP_TO_NEXT or PlaybackState.ACTION_SKIP_TO_PREVIOUS).build())
        if (value == lastNotifiedState && message == lastNotifiedStatus && stationName == lastNotifiedTitle) return
        lastNotifiedState = value
        lastNotifiedStatus = message
        lastNotifiedTitle = stationName
        if (foreground) getSystemService(NotificationManager::class.java).notify(NOTIFICATION, notification())
    }

    @Suppress("DEPRECATION")
    private fun notification(): Notification {
        val resume = state == PlaybackState.STATE_PAUSED
        fun action(id: Int, value: String) = PendingIntent.getService(this, id,
            Intent(this, RadioService::class.java).setAction(value), PendingIntent.FLAG_IMMUTABLE)
        val builder = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CHANNEL) else Notification.Builder(this)
        return builder.setSmallIcon(android.R.drawable.ic_media_play).setContentTitle(stationName)
            .setContentText(status).setOnlyAlertOnce(true).setOngoing(!resume)
            .setContentIntent(PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE))
            .addAction(Notification.Action.Builder(android.R.drawable.ic_media_previous, "Previous", action(3, PREV)).build())
            .addAction(Notification.Action.Builder(if (resume) android.R.drawable.ic_media_play else android.R.drawable.ic_media_pause,
                if (resume) "Play" else "Pause", action(1, if (resume) PLAY else PAUSE)).build())
            .addAction(Notification.Action.Builder(android.R.drawable.ic_media_next, "Next", action(4, NEXT)).build())
            .addAction(Notification.Action.Builder(android.R.drawable.ic_menu_close_clear_cancel, "Stop", action(2, STOP)).build())
            .setStyle(Notification.MediaStyle().setMediaSession(session.sessionToken).setShowActionsInCompactView(0, 1, 2, 3)).build()
    }

    companion object {
        private const val TAG = "RadioGolhaRender"
        private const val CHANNEL = "playback"
        private const val NOTIFICATION = 1
        private const val PLAY = "com.radiogolha.ffmpeg.PLAY"
        private const val PAUSE = "com.radiogolha.ffmpeg.PAUSE"
        private const val STOP = "com.radiogolha.ffmpeg.STOP"
        private const val PREV = "com.radiogolha.ffmpeg.PREV"
        private const val NEXT = "com.radiogolha.ffmpeg.NEXT"
        private const val PAUSE_GRACE_MS = 10 * 60_000L
        private val generation = AtomicLong()
        private val executor = Executors.newSingleThreadExecutor { Thread(it, "RadioGolhaExecutor").apply { isDaemon = true } }

        fun formatTime(ms: Long): String {
            val s = maxOf(0L, ms) / 1000
            return if (s >= 3600) String.format(Locale.ROOT, "%02d:%02d:%02d", s / 3600, s / 60 % 60, s % 60)
            else String.format(Locale.ROOT, "%02d:%02d", s / 60, s % 60)
        }
    }
}
