using System.Diagnostics;
using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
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

    public static bool Run(string exe, string[] attempts, TimeSpan duration, float volume, CancellationToken stop)
    {
        var selected = Stopwatch.StartNew();
        bool rendered = false;
        for (int i = 0; i < attempts.Length && !stop.IsCancellationRequested; i++)
        {
            if (i > 0)
            {
                Events.Log("reconnecting", new { selectedMs = selected.ElapsedMilliseconds });
                if (stop.WaitHandle.WaitOne(400)) break;
            }
            var endpoint = new Uri(attempts[i]);
            Events.Log("opening", new { attempt = i + 1, endpoint.Scheme, endpoint.Host, endpoint.Port });
            rendered |= RunAttempt(exe, attempts[i], selected, volume, stop);
        }
        Events.Log(rendered ? "stopped" : "failed", new { rendered, elapsedMs = selected.ElapsedMilliseconds });
        return rendered;
    }

    private static bool RunAttempt(string exe, string endpoint, Stopwatch selected, float volume, CancellationToken stop)
    {
        var elapsed = Stopwatch.StartNew();
        using var open = CancellationTokenSource.CreateLinkedTokenSource(stop);
        open.CancelAfter(OpenTimeout);
        string[] args;
        try { args = Endpoints.DecoderArguments(endpoint, open.Token); }
        catch (OperationCanceledException) when (stop.IsCancellationRequested) { return false; }
        catch (OperationCanceledException) when (open.IsCancellationRequested)
        {
            Events.Log("open-timeout");
            return false;
        }
        if (stop.IsCancellationRequested) return false;
        using var decoder = DecoderProcess.Start(exe, args);
        Events.Log("decoder", new { decoderPid = decoder.Pid });
        using var pumpStop = CancellationTokenSource.CreateLinkedTokenSource(stop);
        using var killOnStop = pumpStop.Token.Register(decoder.RequestStop);
        var pcm = new BufferedWaveProvider(new WaveFormat(48000, 16, 2)) { BufferLength = Capacity };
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
        bool playing = false, rendered = false, sound = false;
        long nextMeter = 0, lastPosition = 0, lastMovement = 0;

        try
        {
            while (!stop.IsCancellationRequested)
            {
                var ms = elapsed.ElapsedMilliseconds;
                if (!playing && (pcm.BufferedBytes >= Prebuffer || (pump.IsCompleted && pcm.BufferedBytes > 0)))
                {
                    enumerator = new MMDeviceEnumerator();
                    device = enumerator.GetDefaultAudioEndpoint(DataFlow.Render, Role.Multimedia);
                    output = new WasapiOut(device, AudioClientShareMode.Shared, true, 80);
                    output.Init(new VolumeSampleProvider(pcm.ToSampleProvider()) { Volume = volume }.ToWaveProvider());
                    output.PlaybackStopped += (_, e) => Volatile.Write(ref outputError, e.Exception);
                    output.Play();
                    playing = true;
                    lastMovement = ms;
                    Events.Log("render-starting", new { decoderPid = decoder.Pid, device = device.FriendlyName, volume });
                }

                if (output is not null)
                {
                    if (output.PlaybackState == PlaybackState.Stopped)
                    {
                        Events.Log("renderer-stopped", new { error = Volatile.Read(ref outputError)?.GetType().Name });
                        break;
                    }

                    var position = output.GetPosition();
                    if (position > lastPosition)
                    {
                        lastMovement = ms;
                        lastPosition = position;
                        if (!rendered)
                        {
                            rendered = true;
                            Events.Log("rendering", new { decoderPid = decoder.Pid, selectedMs = selected.ElapsedMilliseconds, position });
                        }
                    }

                    if (rendered && ms >= nextMeter)
                    {
                        sound |= Meter(device!, decoder.Pid, position, selected, !sound);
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
                    if (playing) stop.WaitHandle.WaitOne(250);
                    Events.Log("decoder-eof");
                    break;
                }

                if (playing && !pump.IsCompleted && Stopwatch.GetElapsedTime(Volatile.Read(ref stats.LastPcm)) >= StallTimeout)
                {
                    Events.Log("stall-timeout");
                    break;
                }

                stop.WaitHandle.WaitOne(20);
            }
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
                output?.Dispose();
                device?.Dispose();
                enumerator?.Dispose();
            }
        }
        return rendered;
    }

    private static bool Meter(MMDevice device, int decoderPid, long position, Stopwatch selected, bool first)
    {
        var manager = device.AudioSessionManager;
        manager.RefreshSessions();
        var sessions = manager.Sessions;
        for (int i = 0; i < sessions.Count; i++)
        {
            using var session = sessions[i];
            if (session.GetProcessID != (uint)Environment.ProcessId) continue;
            var peak = session.AudioMeterInformation.MasterPeakValue;
            Events.Log("meter", new { decoderPid, sessionPid = session.GetProcessID, peak, position,
                selectedMs = selected.ElapsedMilliseconds, firstNonZero = first && peak > 0 });
            return peak > 0;
        }
        return false;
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