using System.Diagnostics;
using System.Reflection;
using System.Text.Json;
using System.Threading.Channels;

try
{
    if (args is ["worker", var workerLocation, var workerGain])
    {
        return Worker.Run(workerLocation, ParseGain(workerGain));
    }
    if (args is ["self-test"])
    {
        IranRoute.Check();
        Log.Line("policy-check passed");
        return 0;
    }
    using var seed = Assembly.GetExecutingAssembly().GetManifestResourceStream("radios.json")!;
    var presets = JsonSerializer.Deserialize<Preset[]>(seed, new JsonSerializerOptions { PropertyNameCaseInsensitive = true })!;
    if (args is ["list"])
    {
        for (int i = 0; i < presets.Length; i++) Console.WriteLine($"{i + 1}\t{presets[i].Name}\t{presets[i].Url}");
        return 0;
    }

    string Location(string selector) => int.TryParse(selector, out int index) && index >= 1 && index <= presets.Length
        ? presets[index - 1].Url : selector;
    using var quit = new CancellationTokenSource();
    Console.CancelKeyPress += (_, e) => { e.Cancel = true; quit.Cancel(); };
    if (args.Length is >= 2 and <= 4 && args[0] == "play")
    {
        int seconds = args.Length > 2 ? int.Parse(args[2]) : 3;
        if (seconds is < 1 or > 3600) throw new ArgumentOutOfRangeException(nameof(seconds));
        return await Supervisor.Play(Location(args[1]), args.Length == 4 ? ParseGain(args[3]) : 0.25f,
            TimeSpan.FromSeconds(seconds), quit.Token);
    }
    if (args is ["shell"])
    {
        var commands = Channel.CreateBounded<string>(16);
        new Thread(() =>
        {
            try
            {
                while (Console.ReadLine() is { } line)
                    commands.Writer.WriteAsync(line).AsTask().GetAwaiter().GetResult();
            }
            finally { commands.Writer.TryComplete(); }
        }) { IsBackground = true }.Start();
        CancellationTokenSource? active = null;
        Task<int>? session = null;
        async Task Stop()
        {
            if (active is null) return;
            active.Cancel();
            try { await session!; }
            finally { active.Dispose(); active = null; }
        }
        Log.Line("shell-ready");
        try
        {
            await foreach (var line in commands.Reader.ReadAllAsync(quit.Token))
            {
                var parts = line.Split(' ', 3, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
                if (parts is ["quit"]) break;
                if (parts is ["stop"]) { await Stop(); continue; }
                if (parts is ["play", _, _])
                {
                    var location = Location(parts[2]);
                    float gain;
                    try { gain = ParseGain(parts[1]); }
                    catch (ArgumentException) { Log.Line("invalid-gain"); continue; }
                    await Stop();
                    active = CancellationTokenSource.CreateLinkedTokenSource(quit.Token);
                    session = Supervisor.Play(location, gain, null, active.Token);
                }
                else Log.Line("expected: play <gain> <preset-or-path>, stop, quit");
            }
        }
        finally { await Stop(); }
        return 0;
    }
    Console.Error.WriteLine("MfRadio list | play <preset-or-path> [seconds=3] [gain=0.25] | shell | self-test");
    return 2;
}
catch (OperationCanceledException) { return 130; }
catch (Exception e) { Log.Line($"fatal {e.GetType().Name} 0x{e.HResult:X8}"); return 2; }

static float ParseGain(string value) => float.TryParse(value, System.Globalization.NumberStyles.Float,
    System.Globalization.CultureInfo.InvariantCulture, out var gain) && float.IsFinite(gain) && gain is >= 0 and <= 1
    ? gain : throw new ArgumentException("Gain must be between 0 and 1");

record Preset(string Name, string Url);

static class Log
{
    public static void Line(string message) => Console.WriteLine(FormattableString.Invariant(
        $"{Stopwatch.GetTimestamp()} pid={Environment.ProcessId} {message}"));
}

static class Supervisor
{
    public static async Task<int> Play(string location, float gain, TimeSpan? duration, CancellationToken token)
    {
        try
        {
            for (int attempt = 1; attempt <= 3; attempt++)
            {
                token.ThrowIfCancellationRequested();
                if (await Attempt(location, gain, duration, attempt, token))
                {
                    Log.Line("state stopped reason=duration");
                    return 0;
                }
                token.ThrowIfCancellationRequested();
                if (attempt < 3)
                {
                    Log.Line($"state retrying next={attempt + 1}");
                    await Task.Delay(TimeSpan.FromMilliseconds(500 * attempt), token);
                }
            }
            Log.Line("state failed reason=attempts-exhausted");
            return 1;
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested)
        {
            Log.Line("state stopped reason=cancelled");
            return 130;
        }
    }

    static async Task<bool> Attempt(string location, float gain, TimeSpan? duration, int attempt, CancellationToken token)
    {
        var info = new ProcessStartInfo(Environment.ProcessPath!)
        {
            UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardInput = true, CreateNoWindow = true
        };
        if (Path.GetFileNameWithoutExtension(info.FileName).Equals("dotnet", StringComparison.OrdinalIgnoreCase))
            info.ArgumentList.Add(Assembly.GetExecutingAssembly().Location);
        info.ArgumentList.Add("worker");
        info.ArgumentList.Add(location);
        info.ArgumentList.Add(gain.ToString(System.Globalization.CultureInfo.InvariantCulture));
        using var child = Process.Start(info) ?? throw new InvalidOperationException("Could not start worker");
        Log.Line($"state opening attempt={attempt} worker={child.Id}");
        var launched = Stopwatch.GetTimestamp();
        long lastPlaying = 0, continuousSince = 0;
        bool playing = false;
        try
        {
            var read = child.StandardOutput.ReadLineAsync();
            while (true)
            {
                token.ThrowIfCancellationRequested();
                if (read.IsCompleted)
                {
                    var line = await read;
                    if (line is null) return false;
                    Console.WriteLine(line);
                    if (line.EndsWith("output-clock", StringComparison.Ordinal))
                    {
                        lastPlaying = Stopwatch.GetTimestamp();
                        if (!playing)
                        {
                            playing = true;
                            continuousSince = lastPlaying;
                            Log.Line($"state playing worker={child.Id}");
                        }
                    }
                    if (line.EndsWith("output-buffering", StringComparison.Ordinal) && playing)
                    {
                        playing = false;
                        Log.Line($"state buffering worker={child.Id}");
                    }
                    read = child.StandardOutput.ReadLineAsync();
                }
                var elapsed = Stopwatch.GetElapsedTime(lastPlaying == 0 ? launched : lastPlaying);
                if (playing && elapsed >= TimeSpan.FromSeconds(1))
                {
                    playing = false;
                    Log.Line($"state buffering worker={child.Id}");
                }
                if (elapsed >= TimeSpan.FromSeconds(lastPlaying == 0 ? 25 : 6))
                {
                    Log.Line($"watchdog reason={(lastPlaying == 0 ? "startup" : "stall")} worker={child.Id}");
                    return false;
                }
                if (playing && duration is { } d && Stopwatch.GetElapsedTime(continuousSince) >= d) return true;
                if (!read.IsCompleted) await Task.WhenAny(read, Task.Delay(50, token));
            }
        }
        finally
        {
            var stopped = Stopwatch.GetTimestamp();
            try { child.StandardInput.WriteLine("stop"); child.StandardInput.Flush(); }
            catch (IOException) { }
            using var grace = new CancellationTokenSource(300);
            bool killed = false;
            try { await child.WaitForExitAsync(grace.Token); }
            catch (OperationCanceledException)
            {
                try { child.Kill(); killed = true; }
                catch (InvalidOperationException) when (child.HasExited) { }
                await child.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(2));
            }
            Log.Line(FormattableString.Invariant($"worker-reaped worker={child.Id} exit={child.ExitCode} killed={killed} stop-ms={Stopwatch.GetElapsedTime(stopped).TotalMilliseconds:F0}"));
        }
    }
}
