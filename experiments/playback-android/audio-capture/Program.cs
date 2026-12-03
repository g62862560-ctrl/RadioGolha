using System.Diagnostics;
using System.Runtime.InteropServices;
using NAudio.CoreAudioApi;
using NAudio.CoreAudioApi.Interfaces;
using NAudio.Wasapi.CoreAudioApi.Interfaces;
using NAudio.Wave;

try
{
    if (args.Length != 3 || !int.TryParse(args[0], out int pid) || pid <= 0 ||
        !int.TryParse(args[1], out int seconds) || seconds is < 1 or > 3600)
        throw new ArgumentException("Usage: Capture <host PID> <seconds 1..3600> <new PCM16 WAV path>");
    using var target = Process.GetProcessById(pid);
    Console.WriteLine($"target={pid} name={target.ProcessName} started={target.StartTime.ToUniversalTime():O} os={Environment.OSVersion.Version}");
    using var client = Activation.Open(pid);
    var format = new WaveFormat(44100, 16, 2);
    using var ready = new AutoResetEvent(false);
    client.Initialize(AudioClientShareMode.Shared, AudioClientStreamFlags.Loopback |
                      AudioClientStreamFlags.EventCallback | AudioClientStreamFlags.AutoConvertPcm,
                      0, 0, format, Guid.Empty);
    client.SetEventHandle(ready.SafeWaitHandle.DangerousGetHandle());
    var capture = client.AudioCaptureClient;
    int frames = 0, silence = 0, glitches = 0, badTime = 0;
    long firstQpc = 0, lastQpc = 0, maxClockError = 0;
    // The virtual process client can report a sentinel buffer size; bound each real packet instead.
    byte[] buffer = new byte[format.AverageBytesPerSecond];
    using var file = new FileStream(args[2], FileMode.CreateNew, FileAccess.Write);
    using var wav = new WaveFileWriter(file, format);
    client.Start();
    var elapsed = Stopwatch.StartNew();
    Console.WriteLine($"ready_utc={DateTimeOffset.UtcNow:O} qpc={Stopwatch.GetTimestamp()} qpc_rate={Stopwatch.Frequency}");
    try
    {
        while (elapsed.Elapsed.TotalSeconds < seconds && !target.HasExited)
        {
            ready.WaitOne(100);
            while (capture.GetNextPacketSize() > 0)
            {
                var ptr = capture.GetBuffer(out int count, out var flags, out _, out long qpc);
                try
                {
                    int bytes = checked(count * format.BlockAlign);
                    if (bytes > buffer.Length) throw new InvalidDataException("Oversize WASAPI packet");
                    if ((flags & AudioClientBufferFlags.Silent) != 0)
                    {
                        Array.Clear(buffer, 0, bytes);
                        silence += count;
                    }
                    else Marshal.Copy(ptr, buffer, 0, bytes);
                    if ((flags & AudioClientBufferFlags.DataDiscontinuity) != 0) glitches++;
                    if ((flags & AudioClientBufferFlags.TimestampError) != 0) badTime++;
                    else
                    {
                        if (firstQpc == 0) firstQpc = qpc - frames * 10_000_000L / format.SampleRate;
                        maxClockError = Math.Max(maxClockError,
                            Math.Abs(qpc - firstQpc - frames * 10_000_000L / format.SampleRate));
                        lastQpc = qpc;
                    }
                    wav.Write(buffer, 0, bytes);
                    frames += count;
                }
                finally { capture.ReleaseBuffer(count); }
            }
        }
    }
    finally { client.Stop(); }
    Console.WriteLine($"end_utc={DateTimeOffset.UtcNow:O} wall_s={elapsed.Elapsed.TotalSeconds:F3} frames={frames} silent_frames={silence} discontinuities={glitches} timestamp_errors={badTime} first_packet_qpc_100ns={firstQpc} last_packet_qpc_100ns={lastQpc} max_packet_clock_error_100ns={maxClockError}");
    if (target.HasExited || glitches != 0 || badTime != 0 || maxClockError > 500_000 ||
        Math.Abs((double)frames / format.SampleRate - elapsed.Elapsed.TotalSeconds) > 0.25)
        throw new InvalidDataException("Capture timebase compromised or target exited: do not infer quiet or transition timing");
    return 0;
}
catch (Exception error)
{
    Console.Error.WriteLine($"0x{error.HResult:X8}: {error}");
    return 1;
}

// Microsoft ApplicationLoopback sample: VT_BLOB with an include-target-tree activation payload.
static class Activation
{
    [StructLayout(LayoutKind.Sequential)]
    private struct Blob
    {
        public ushort Type, Ignored1, Ignored2, Ignored3;
        public int Size;
        public IntPtr Data;
    }

    [DllImport("Mmdevapi.dll", ExactSpelling = true, CharSet = CharSet.Unicode)]
    private static extern int ActivateAudioInterfaceAsync(string path, in Guid iid, in Blob parameters,
        IActivateAudioInterfaceCompletionHandler callback, out IActivateAudioInterfaceAsyncOperation operation);

    public static AudioClient Open(int pid)
    {
        IntPtr payload = Marshal.AllocHGlobal(12);
        try
        {
            Marshal.Copy(new[] { 1, pid, 0 }, 0, payload, 3); // PROCESS_LOOPBACK, PID, INCLUDE_TARGET_PROCESS_TREE
            var callback = new Completion();
            Marshal.ThrowExceptionForHR(ActivateAudioInterfaceAsync(@"VAD\Process_Loopback", typeof(IAudioClient).GUID,
                new Blob { Type = 65, Size = 12, Data = payload }, callback, out var operation));
            try
            {
                return new AudioClient(callback.Result.Task.WaitAsync(TimeSpan.FromSeconds(5)).GetAwaiter().GetResult());
            }
            finally { Marshal.ReleaseComObject(operation); }
        }
        finally { Marshal.FreeHGlobal(payload); }
    }
}

[ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90")]
interface IAgileObject { }

[ComVisible(true), ClassInterface(ClassInterfaceType.None)]
sealed class Completion : IActivateAudioInterfaceCompletionHandler, IAgileObject
{
    public TaskCompletionSource<IAudioClient> Result { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

    public void ActivateCompleted(IActivateAudioInterfaceAsyncOperation operation)
    {
        try
        {
            operation.GetActivateResult(out int hr, out object audio);
            Marshal.ThrowExceptionForHR(hr);
            Result.SetResult((IAudioClient)audio);
        }
        catch (Exception error) { Result.SetException(error); }
    }
}
