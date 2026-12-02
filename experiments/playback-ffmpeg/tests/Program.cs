using System.Text.Json;

// External loopback fixture runs in the Python parent. This uses exactly the WinForms link boundary.
var exe = Environment.GetEnvironmentVariable("RG_FFMPEG")!;
if (args is ["decode", var source])
{
    // Silent transport checks use production validation, arguments and process creation, not WASAPI.
    try { source = Endpoints.Validate(source); }
    catch (ArgumentException)
    {
        Console.WriteLine("invalid");
        return;
    }
    using var decoder = DecoderProcess.Start(exe, Endpoints.DecoderArguments(source, CancellationToken.None));
    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(10));
    using var stopDecoder = deadline.Token.Register(decoder.RequestStop);
    var drain = decoder.Errors.CopyToAsync(Stream.Null);
    var pcm = new byte[19200];
    int count = 0;
    while (count < pcm.Length)
    {
        int read = decoder.Pcm.Read(pcm, count, pcm.Length - count);
        if (read == 0) break;
        count += read;
    }
    decoder.StopAndReap();
    await drain.WaitAsync(TimeSpan.FromSeconds(3));
    Console.WriteLine(count == pcm.Length && pcm.Any(value => value != 0) ? "pcm" : $"no-pcm count={count}");
    return;
}
var url = args[0];
using var log = new StringWriter();
Events.Writer = log;
using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(4));
var states = new List<(string Name, int Buffer, long Ms)>();
float volume = 0;
Verify(Playback.Run(exe, Endpoints.Attempts(url + "/tone"), Timeout.InfiniteTimeSpan, 0, stop.Token,
    () => volume, (state, buffer, ms) =>
    {
        states.Add((state, buffer, ms));
        if (ms > 900) volume = 0.1f;
        if (ms > 1800) volume = 0;
        if (ms > 2800) stop.Cancel();
    }), "Expected rendering before cancellation");
var meters = ReadLog().Where(row => row.GetProperty("event").GetString() == "meter").ToArray();
var peaks = meters.Select(row => row.GetProperty("peak").GetSingle()).ToArray();
Verify(peaks.Length >= 4 && peaks[0] == 0 && peaks.Any(peak => peak > 0) && peaks[^1] == 0,
    "Expected the player peak to follow live mute/unmute/mute");
Verify(states[0].Name == "opening" && states[^1].Name == "stopped" && states[^1].Ms > 2800 && states.Count < 24,
    "Expected bounded updates and terminal stop only after user cancellation");
Verify(states.Any(s => s.Name == "buffering" && s.Buffer is >= 0 and <= 100) &&
    states.Zip(states.Skip(1)).All(pair => pair.First.Ms <= pair.Second.Ms),
    "Expected buffering and a monotonic listening clock");

log.GetStringBuilder().Clear();
using var retryStop = new CancellationTokenSource(TimeSpan.FromSeconds(14));
int retries = 0;
Verify(!Playback.Run(exe, Endpoints.Attempts(url + "/unsafe-redirect"), Timeout.InfiniteTimeSpan, 0, retryStop.Token,
    onState: (state, _, _) => { if (state == "reconnecting" && ++retries == 6) retryStop.Cancel(); }),
    "Expected a stopped continuous selection with no render");
var retryLog = ReadLog();
Verify(retryLog.Where(row => row.GetProperty("event").GetString() == "reconnecting")
    .Select(row => row.GetProperty("delayMs").GetInt32()).SequenceEqual([400, 800, 1600, 3200, 4000, 4000]),
    "Expected indefinite retry past the two candidate endpoints, capped at four seconds");
Console.WriteLine("PASS: linked engine progress, live volume, caller cancellation and capped continuous retries");

JsonElement[] ReadLog() => log.ToString().Split('\n', StringSplitOptions.RemoveEmptyEntries)
    .Select(line => JsonSerializer.Deserialize<JsonElement>(line)).ToArray();
static void Verify(bool condition, string message)
{
    if (!condition) throw new InvalidOperationException(message);
}
