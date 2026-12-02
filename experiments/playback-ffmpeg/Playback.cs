using System.Diagnostics;
using System.Runtime.InteropServices;
using NAudio.CoreAudioApi;
using NAudio.Wave;
using NAudio.Wave.SampleProviders;

internal static class Playback
{
    private const int BytesPerSecond = 48000 * 2 * 2;
    private const int Capacity = BytesPerSecond / 2;
    private const int Prebuffer = BytesPerSecond / 10;
    private static readonly TimeSpan OpenTimeout = TimeSpan.FromSeconds(10);
    private static readonly TimeSpan StallTimeout = TimeSpan.FromSeconds(4);

    public static bool Run(string exe, string[] attempts, TimeSpan duration, float volume, CancellationToken stop,
        Func<float>? currentVolume = null, Action<string, int, long>? onState = null)
    {
        if (!Path.IsPathFullyQualified(exe) || !File.Exists(exe))
            throw new ArgumentException("Supply an existing absolute FFmpeg executable path.", nameof(exe));
        if (attempts.Length == 0) throw new ArgumentException("Supply at least one endpoint.", nameof(attempts));
        var urls = attempts.Select(Endpoints.Validate).ToArray();
        bool continuous = duration == Timeout.InfiniteTimeSpan;
        using var selection = CancellationTokenSource.CreateLinkedTokenSource(stop);
        selection.CancelAfter(duration);
        var selected = Stopwatch.StartNew();
        bool rendered = false;
        long listeningMs = 0;
        int delayMs = 400;
        string? lastState = null;
        long lastUpdate = 0;
        void Report(string state, int buffer, long listening)
        {
            if (state == lastState && selected.ElapsedMilliseconds - lastUpdate < 200) return;
            lastState = state;
            lastUpdate = selected.ElapsedMilliseconds;
            onState?.Invoke(state, buffer, listening);
        }

        bool completed = false;
        try
        {
            for (long i = 0; (continuous || i < urls.Length) && !selection.IsCancellationRequested; i++)
            {
                if (i > 0)
                {
                    Report("reconnecting", -1, listeningMs);
                    Events.Log("reconnecting", new { delayMs, selectedMs = selected.ElapsedMilliseconds });
                    if (selection.Token.WaitHandle.WaitOne(delayMs)) break;
                    if (continuous) delayMs = Math.Min(4000, delayMs * 2);
                }
                string url = urls[i % urls.Length];
                var endpoint = new Uri(url);
                Report("opening", -1, listeningMs);
                Events.Log("opening", new { attempt = i + 1, endpoint.Scheme, endpoint.Host, endpoint.Port });
                var attemptMs = RunAttempt(exe, url, selected, volume, selection.Token, currentVolume,
                    (state, buffer, ms) => Report(state, buffer, listeningMs + ms));
                listeningMs += attemptMs;
                rendered |= attemptMs > 0;
                if (attemptMs >= 10000) delayMs = 400;
            }
            completed = true;
        }
        finally
        {
            string terminal = completed && (rendered || stop.IsCancellationRequested) ? "stopped" : "failed";
            Report(terminal, -1, listeningMs);
            Events.Log(terminal, new { rendered, listeningMs, elapsedMs = selected.ElapsedMilliseconds });
        }
        return rendered;
    }

    private static long RunAttempt(string exe, string endpoint, Stopwatch selected, float volume, CancellationToken stop,
        Func<float>? currentVolume, Action<string, int, long> report)
    {
        var elapsed = Stopwatch.StartNew();
        using var open = CancellationTokenSource.CreateLinkedTokenSource(stop);
        open.CancelAfter(OpenTimeout);
        string[] args;
        try { args = Endpoints.DecoderArguments(endpoint, open.Token); }
        catch (OperationCanceledException) when (stop.IsCancellationRequested) { return 0; }
        catch (OperationCanceledException) when (open.IsCancellationRequested)
        {
            Events.Log("open-timeout");
            return 0;
        }
        catch (HttpRequestException e)
        {
            Events.Log("open-error", new { error = e.HttpRequestError.ToString() });
            return 0;
        }
        if (stop.IsCancellationRequested) return 0;
        using var decoder = DecoderProcess.Start(exe, args);
        Events.Log("decoder", new { decoderPid = decoder.Pid });
        using var pumpStop = CancellationTokenSource.CreateLinkedTokenSource(stop);
        using var killOnStop = pumpStop.Token.Register(decoder.RequestStop);
        var pcm = new BufferedWaveProvider(new WaveFormat(48000, 16, 2)) { BufferLength = Capacity, ReadFully = false };
        var countedPcm = new CountedPcm(pcm);
        var stats = new PumpStats();
        Task pump = Task.Factory.StartNew(() => Pump(decoder.Pcm, pcm, stats, pumpStop.Token),
            CancellationToken.None, TaskCreationOptions.LongRunning, TaskScheduler.Default);

        // Drain stderr even with a full/blocked PCM pipe. Don't log it: FFmpeg may echo signed redirect URLs.
        Task errors = Task.Factory.StartNew(() => decoder.Errors.CopyTo(Stream.Null, 4096),
            CancellationToken.None, TaskCreationOptions.LongRunning, TaskScheduler.Default);

        MMDeviceEnumerator? enumerator = null;
        MMDevice? device = null;
        WasapiOut? output = null;
        Exception? outputError = null;
        AudioSessionControl? meter = null;
        VolumeSampleProvider? samples = null;
        float EffectiveVolume()
        {
            var value = currentVolume?.Invoke() ?? volume;
            return float.IsFinite(value) ? Math.Clamp(value, 0, 1) : 0;
        }
        bool rendered = false, sound = false;
        long nextMeter = 0, lastPosition = 0, listeningMs = 0, lastMovement = 0, lastDrain = 0, lastConsumed = 0;

        try
        {
            while (!stop.IsCancellationRequested)
            {
                var ms = elapsed.ElapsedMilliseconds;
                if (output is null)
                {
                    int buffered = pcm.BufferedBytes;
                    report("buffering", Math.Min(100, buffered * 100 / Prebuffer), 0);
                    if (buffered >= Prebuffer || (pump.IsCompleted && buffered > 0))
                    {
                        enumerator = new MMDeviceEnumerator();
                        device = enumerator.GetDefaultAudioEndpoint(DataFlow.Render, Role.Multimedia);
                        // Polling mode avoids NAudio 2.2.1's undisposed event handle on repeated switches.
                        output = new WasapiOut(device, AudioClientShareMode.Shared, false, 80);
                        samples = new VolumeSampleProvider(countedPcm.ToSampleProvider()) { Volume = EffectiveVolume() };
                        output.Init(samples.ToWaveProvider());
                        output.PlaybackStopped += (_, e) => Volatile.Write(ref outputError, e.Exception);
                        output.Play();
                        lastMovement = lastDrain = ms;
                        Events.Log("render-starting", new { decoderPid = decoder.Pid, device = device.FriendlyName, volume = samples.Volume });
                    }
                    else if (open.IsCancellationRequested && !pump.IsCompleted)
                    {
                        Events.Log("open-timeout");
                        break;
                    }
                }

                if (output is not null)
                {
                    var failure = Volatile.Read(ref outputError);
                    if (failure is not null || output.PlaybackState == PlaybackState.Stopped)
                    {
                        Events.Log("renderer-stopped", new { error = failure?.GetType().Name });
                        break;
                    }

                    var position = output.GetPosition();
                    if (position > lastPosition)
                    {
                        lastMovement = ms;
                        lastPosition = position;
                    }

                    long consumed = countedPcm.ConsumedBytes;
                    if (position > 0 && consumed > lastConsumed)
                    {
                        lastConsumed = consumed;
                        lastDrain = ms;
                        listeningMs = Math.Max(1, consumed * 1000 / BytesPerSecond);
                        report("playing", -1, listeningMs);
                        if (!rendered)
                        {
                            rendered = true;
                            Events.Log("rendering", new { decoderPid = decoder.Pid, selectedMs = selected.ElapsedMilliseconds, position });
                        }
                    }
                    else if (ms - lastDrain >= 160)
                    {
                        report("buffering", Math.Min(100, pcm.BufferedBytes * 100 / Prebuffer), listeningMs);
                    }

                    if (rendered && ms >= nextMeter)
                    {
                        if (currentVolume is not null) samples!.Volume = EffectiveVolume();
                        try
                        {
                            meter ??= FindMeter(device!);
                            if (meter is not null)
                            {
                                var peak = meter.AudioMeterInformation.MasterPeakValue;
                                Events.Log("meter", new { decoderPid = decoder.Pid, sessionPid = Environment.ProcessId, peak,
                                    position, selectedMs = selected.ElapsedMilliseconds, firstNonZero = !sound && peak > 0 });
                                sound |= peak > 0;
                            }
                        }
                        catch (COMException e)
                        {
                            Events.Log("meter-error", new { e.HResult });
                            meter?.Dispose();
                            meter = null;
                        }
                        nextMeter = ms + 200;
                    }
                }

                if (pump.IsFaulted)
                {
                    Events.Log("decoder-pipe-error", new { error = pump.Exception!.GetBaseException().GetType().Name });
                    break;
                }

                if (pump.IsCompleted && pcm.BufferedBytes == 0)
                {
                    if (output is not null && ms - lastDrain < 200)
                    {
                        stop.WaitHandle.WaitOne(20);
                        continue;
                    }
                    Events.Log("decoder-eof");
                    break;
                }

                if (output is not null && ms - lastMovement >= StallTimeout.TotalMilliseconds)
                {
                    Events.Log("renderer-timeout");
                    break;
                }
                if (output is not null && !pump.IsCompleted && pcm.BufferedBytes == 0 &&
                    Stopwatch.GetElapsedTime(Volatile.Read(ref stats.LastPcm)) >= StallTimeout)
                {
                    Events.Log("stall-timeout");
                    break;
                }

                stop.WaitHandle.WaitOne(20);
            }
        }
        catch (COMException e)
        {
            Events.Log("renderer-error", new { e.HResult });
        }
        finally
        {
            try
            {
                pumpStop.Cancel();
                int exitCode = decoder.StopAndReap();
                var workers = Task.WhenAll(pump, errors);
                if (!Task.WhenAny(workers, Task.Delay(3000)).GetAwaiter().GetResult().Equals(workers))
                    throw new InvalidOperationException("Decoder pipes did not close; refusing to switch or retry.");
                _ = workers.Exception;
                Events.Log("decoder-exit", new { decoderPid = decoder.Pid, exitCode,
                    decodedBytes = stats.Bytes, highWaterBytes = stats.HighWater, attemptMs = elapsed.ElapsedMilliseconds });

            }
            finally
            {
                try { meter?.Dispose(); }
                finally
                {
                    try { output?.Dispose(); }
                    finally
                    {
                        try { device?.Dispose(); }
                        finally { enumerator?.Dispose(); }
                    }
                }
            }
        }
        return listeningMs;
    }

    private static AudioSessionControl? FindMeter(MMDevice device)
    {
        var manager = device.AudioSessionManager;
        manager.RefreshSessions();
        var sessions = manager.Sessions;
        for (int i = 0; i < sessions.Count; i++)
        {
            var session = sessions[i];
            try
            {
                if (session.GetProcessID == (uint)Environment.ProcessId && session.AudioMeterInformation is not null)
                    return session;
            }
            catch
            {
                session.Dispose();
                throw;
            }
            session.Dispose();
        }
        return null;
    }

    private sealed class CountedPcm(BufferedWaveProvider source) : IWaveProvider
    {
        private long consumed;
        public long ConsumedBytes => Interlocked.Read(ref consumed);
        public WaveFormat WaveFormat => source.WaveFormat;

        public int Read(byte[] buffer, int offset, int count)
        {
            var read = source.Read(buffer, offset, count);
            Interlocked.Add(ref consumed, read);
            // NAudio sees a full read, but progress excludes underrun silence.
            if (read < count) Array.Clear(buffer, offset + read, count - read);
            return count;
        }
    }

    private sealed class PumpStats
    {
        public long LastPcm = Stopwatch.GetTimestamp();
        public long Bytes;
        public int HighWater;
    }

    private static void Pump(Stream source, BufferedWaveProvider pcm, PumpStats stats, CancellationToken stop)
    {
        const int Chunk = 4096;
        var buffer = new byte[Chunk];
        int carry = 0;
        while (!stop.IsCancellationRequested)
        {
            if (pcm.BufferedBytes > Capacity - Chunk)
            {
                stop.WaitHandle.WaitOne(10);
                continue;
            }

            int read = source.Read(buffer, carry, Chunk - carry);
            if (read == 0) break;

            int aligned = (read + carry) & ~3;
            if (aligned > 0)
            {
                Volatile.Write(ref stats.LastPcm, Stopwatch.GetTimestamp());
                pcm.AddSamples(buffer, 0, aligned);
                stats.Bytes += aligned;
                stats.HighWater = Math.Max(stats.HighWater, pcm.BufferedBytes);
            }

            carry = read + carry - aligned;
            Array.Copy(buffer, aligned, buffer, 0, carry);
        }
    }
}