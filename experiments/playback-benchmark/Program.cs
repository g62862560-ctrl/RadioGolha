using System.Diagnostics;
using System.Globalization;
using LibVLCSharp.Shared;
using NAudio.CoreAudioApi;

CultureInfo.DefaultThreadCurrentCulture = CultureInfo.InvariantCulture;
void Mark(string message) => Console.WriteLine($"{Stopwatch.GetTimestamp()} {message}");
Mark($"clock {Stopwatch.Frequency}");

if (args is ["meter"])
{
    using var enumerator = new MMDeviceEnumerator();
    using var device = enumerator.GetDefaultAudioEndpoint(DataFlow.Render, Role.Multimedia);
    var manager = device.AudioSessionManager;
    var mix = device.AudioClient.MixFormat;
    int[]? pids = [];
    _ = Task.Run(() =>
    {
        while (Console.ReadLine() is { } line)
            Volatile.Write(ref pids, line.Split(' ', StringSplitOptions.RemoveEmptyEntries).Select(int.Parse).ToArray());
        Volatile.Write(ref pids, null);
    });
    Mark($"ready {mix.SampleRate}Hz/{mix.Channels}ch/{mix.BitsPerSample}bit");
    long nextResource = 0;
    while (Volatile.Read(ref pids) is { } targets)
    {
        if (targets.Length != 0)
        {
            var peaks = targets.ToDictionary(id => id, _ => 0f);
            manager.RefreshSessions();
            var sessions = manager.Sessions;
            for (int i = 0; i < sessions.Count; ++i)
            {
                using var session = sessions[i];
                int pid = (int)session.GetProcessID;
                if (peaks.ContainsKey(pid) && !session.IsSystemSoundsSession)
                    peaks[pid] = Math.Max(peaks[pid], session.AudioMeterInformation.MasterPeakValue);
            }
            foreach (var (pid, peak) in peaks) Mark($"peak {pid} {peak:F6}");
            if (Stopwatch.GetTimestamp() >= nextResource)
            {
                nextResource = Stopwatch.GetTimestamp() + Stopwatch.Frequency / 4;
                foreach (int pid in targets)
                    try
                    {
                        using var sampled = Process.GetProcessById(pid);
                        Mark($"resource {pid} {sampled.TotalProcessorTime.TotalMilliseconds:F3} {sampled.WorkingSet64} {sampled.PrivateMemorySize64} {sampled.HandleCount}");
                    }
                    catch (ArgumentException) { } // PID already exited between samples.
                    catch (InvalidOperationException) { } // PID exited between counters.
            }
        }
        Thread.Sleep(25);
    }
    return;
}

if (args is not ["vlc", var native])
    throw new ArgumentException("Expected meter, or vlc <native-directory>");
Core.Initialize(Path.GetFullPath(native));
using var engine = new LibVLC("--no-video", "--ignore-config");
using var player = new MediaPlayer(engine);
player.Playing += (_, _) => Mark("playing");
player.EndReached += (_, _) => Mark("eof");
player.EncounteredError += (_, _) => Mark("playback_error");
using var process = Process.GetCurrentProcess();
Mark($"ready libvlc={engine.Version} {string.Join(" ", process.Modules.Cast<ProcessModule>().Where(m => m.ModuleName.StartsWith("libvlc", StringComparison.OrdinalIgnoreCase)).Select(m => m.FileName))}");
while (Console.ReadLine() is { } command && command != "quit")
{
    if (command.StartsWith("play ", StringComparison.Ordinal))
    {
        Mark("request");
        using var media = new Media(engine, command[5..], FromType.FromLocation);
        player.Media = media;
        player.Volume = 20;
        if (!player.Play()) Mark("rejected");
    }
    else if (command == "stop")
    {
        player.Stop();
        Mark("stopped");
    }
    else Mark("unknown_command");
}
