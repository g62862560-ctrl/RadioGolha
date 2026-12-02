using System.Globalization;
using System.Text.Json;

var presets = Endpoints.ReadPresets();
if (args is ["list"])
{
    Console.WriteLine(JsonSerializer.Serialize(presets));
    return 0;
}
if (args.Length < 4 || args[0] != "play" ||
    !int.TryParse(args[1], out var seconds) || seconds is < 1 or > 3600 ||
    !float.TryParse(args[2], NumberStyles.Float, CultureInfo.InvariantCulture, out var volume) ||
    !float.IsFinite(volume) || volume is < 0 or > 1)
{
    Console.Error.WriteLine("Usage: PlaybackFfmpeg list | PlaybackFfmpeg play SECONDS VOLUME PRESET_NAME_OR_URL [PRESET_NAME_OR_URL ...]");
    Console.Error.WriteLine("Set RG_FFMPEG to the absolute path of the audited reduced FFmpeg executable.");
    return 2;
}
var exe = Environment.GetEnvironmentVariable("RG_FFMPEG");
if (exe is null || !Path.IsPathFullyQualified(exe) || !File.Exists(exe))
{
    Console.Error.WriteLine("RG_FFMPEG must point to an existing absolute FFmpeg executable path.");
    return 2;
}

try
{
    var selections = args[3..].Select(input => Endpoints.Attempts(
        presets.FirstOrDefault(p => p.Name.Equals(input, StringComparison.OrdinalIgnoreCase))?.Url ?? input)).ToArray();
    // FFmpeg reads these process environment settings. This experiment uses direct connections only.
    foreach (var name in new[] { "http_proxy", "https_proxy", "all_proxy" })
        Environment.SetEnvironmentVariable(name, null);
    using var stop = new CancellationTokenSource();
    ConsoleCancelEventHandler cancel = (_, e) => { e.Cancel = true; stop.Cancel(); };
    Console.CancelKeyPress += cancel;
    try
    {
        bool ok = true;
        foreach (var selection in selections)
        {
            if (stop.IsCancellationRequested) return 130;
            ok &= Playback.Run(exe, selection, TimeSpan.FromSeconds(seconds), volume, stop.Token);
        }
        return stop.IsCancellationRequested ? 130 : ok ? 0 : 1;
    }
    finally { Console.CancelKeyPress -= cancel; }
}
catch (ArgumentException e)
{
    Console.Error.WriteLine(e.Message);
    return 2;
}
catch (Exception e)
{
    Events.Log("fatal", new { error = e.GetType().Name, e.HResult });
    return 1;
}

internal static class Events
{
    public static void Log(string kind, object? fields = null)
    {
        var row = new Dictionary<string, object?> { ["event"] = kind, ["utc"] = DateTimeOffset.UtcNow, ["pid"] = Environment.ProcessId };
        if (fields is not null)
            foreach (var field in fields.GetType().GetProperties()) row.Add(field.Name, field.GetValue(fields));
        Console.WriteLine(JsonSerializer.Serialize(row));
        Console.Out.Flush();
    }
}
