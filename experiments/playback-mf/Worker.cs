using System.Diagnostics;
using NAudio.CoreAudioApi;
using NAudio.Wave;

static class Worker
{
    public static int Run(string location, float gain)
    {
        using var stop = new CancellationTokenSource();
        new Thread(() =>
        {
            // EOF is also a stop signal (including a vanished supervisor).
            Console.ReadLine();
            stop.Cancel();
            Thread.Sleep(1500);
            Environment.Exit(125);
        }) { IsBackground = true }.Start();
        try { return Render(location, gain, stop); }
        catch (OperationCanceledException) when (stop.IsCancellationRequested) { return 0; }
        catch (Exception e) { Log.Line($"worker-error {e.GetType().Name} 0x{e.HResult:X8}"); return 1; }
    }

    static int Render(string location, float gain, CancellationTokenSource stop)
    {
        var token = stop.Token;
        PcmQueue? queue = null;
        var ready = new TaskCompletionSource<PcmQueue>(TaskCreationOptions.RunContinuationsAsynchronously);
        var decoder = Task.Factory.StartNew(() =>
        {
            try
            {
                var resolved = IranRoute.Resolve(location, token).GetAwaiter().GetResult();
                Log.Line("source-opening");
                using var reader = new MediaFoundationReader(resolved);
                queue = new PcmQueue(reader.WaveFormat, gain);
                Log.Line($"source-open format={queue.WaveFormat} capacity={queue.Capacity}");
                var bytes = new byte[queue.Chunk];
                bool announced = false;
                while (!token.IsCancellationRequested)
                {
                    var n = reader.Read(bytes, 0, bytes.Length);
                    if (n == 0) break;
                    if (!announced && PcmQueue.Nonzero(bytes, n))
                    {
                        announced = true;
                        Log.Line($"decoded-nonzero bytes={n}");
                    }
                    while (queue.Free < n && !token.IsCancellationRequested) token.WaitHandle.WaitOne(15);
                    token.ThrowIfCancellationRequested();
                    queue.Add(bytes, n);
                    if (queue.Buffered >= 4 * queue.Chunk) ready.TrySetResult(queue);
                }
                ready.TrySetResult(queue);
                Log.Line("source-eof");
            }
            catch (Exception e)
            {
                ready.TrySetException(e);
                if (!token.IsCancellationRequested) Log.Line($"source-error {e.GetType().Name} 0x{e.HResult:X8}");
            }
            finally { queue?.Complete(); }
        }, CancellationToken.None, TaskCreationOptions.LongRunning, TaskScheduler.Default);

        try
        {
            var pcm = ready.Task.WaitAsync(token).GetAwaiter().GetResult();
            using var enumerator = new MMDeviceEnumerator();
            using var device = enumerator.GetDefaultAudioEndpoint(DataFlow.Render, Role.Console);
            using var output = new WasapiOut(device, AudioClientShareMode.Shared, false, 100);
            var ended = new TaskCompletionSource<Exception?>();
            output.PlaybackStopped += (_, e) => ended.TrySetResult(e.Exception);
            output.Init(pcm);
            output.Play();
            long lastClock = 0, lastFrames = 0;
            bool buffering = false;
            while (!token.WaitHandle.WaitOne(125) && !ended.Task.IsCompleted)
            {
                var clock = output.GetPosition();
                var frames = pcm.BytesRead;
                if (clock > lastClock && frames > lastFrames)
                {
                    Log.Line("output-clock");
                    buffering = false;
                    lastFrames = frames;
                }
                else if (!buffering && pcm.Buffered == 0 && clock > 0)
                {
                    Log.Line("output-buffering");
                    buffering = true;
                }
                lastClock = clock;
            }
            output.Stop();
            if (ended.Task.IsCompleted && ended.Task.Result is { } error) throw error;
            return token.IsCancellationRequested ? 0 : 1;
        }
        finally
        {
            // Do not race native reader disposal against a blocked Read. The supervisor owns the deadline.
            stop.Cancel();
            decoder.GetAwaiter().GetResult();
        }
    }
}

sealed class PcmQueue : IWaveProvider
{
    readonly BufferedWaveProvider buffer;
    readonly float gain;
    long bytesRead;
    volatile bool complete;
    public WaveFormat WaveFormat { get; }
    public int Chunk { get; }
    public int Capacity => buffer.BufferLength;
    public int Buffered => buffer.BufferedBytes;
    public int Free => Capacity - Buffered;
    public long BytesRead => Interlocked.Read(ref bytesRead);

    public PcmQueue(WaveFormat format, float gain)
    {
        if (format.BitsPerSample != 16 || format.Encoding != WaveFormatEncoding.Pcm ||
            format.Channels is < 1 or > 8 || format.SampleRate is < 8000 or > 192000)
            throw new NotSupportedException("Expected 16-bit MF PCM");
        WaveFormat = format;
        this.gain = gain;
        Chunk = format.ConvertLatencyToByteSize(50);
        buffer = new BufferedWaveProvider(format) { BufferLength = 16 * Chunk, ReadFully = false };
    }

    public void Add(byte[] bytes, int n) => buffer.AddSamples(bytes, 0, n);
    public void Complete() => complete = true;
    public static bool Nonzero(byte[] data, int length) => data.AsSpan(0, length).IndexOfAnyExcept((byte)0) >= 0;

    public int Read(byte[] data, int offset, int count)
    {
        var ended = complete;
        int n = buffer.Read(data, offset, count);
        var samples = System.Runtime.InteropServices.MemoryMarshal.Cast<byte, short>(data.AsSpan(offset, n));
        if (gain != 1)
            for (var i = 0; i < samples.Length; i++) samples[i] = (short)(samples[i] * gain);
        Interlocked.Add(ref bytesRead, n);
        if (ended) return n;
        Array.Clear(data, offset + n, count - n);
        return count;
    }
}
