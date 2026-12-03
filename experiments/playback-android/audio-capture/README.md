# Independent emulator output: Windows WASAPI process loopback

This standalone tool captures **only the selected Windows PID and its descendants**, not the endpoint mix. It does not use ADB, control the emulator, or change any audio route. The Android emulator process tree can contain sounds from any guest app; the controlled fixture frequencies, quiet guest, and app/harness evidence are what tie the output to RadioGolha. Reuse the [emulator harness's 440 Hz MP3 and 880 Hz AAC fixtures](../emulator-tests/README.md), never play those fixtures on the host during an emulator test, and reserve an exclusive emulator slot with the harness owner. Do not disturb the running soak or disable the only render endpoint.

## Run (PowerShell, from repository root)

```powershell
$src = 'experiments/playback-android/audio-capture'
$build = Join-Path $env:LOCALAPPDATA 'Temp/opencode/rg-android-host-capture'
$out = Join-Path $build ([guid]::NewGuid().ToString())
New-Item -ItemType Directory $out | Out-Null
dotnet build "$src/Capture.csproj" --artifacts-path $build
$cap = "$build/bin/Capture/debug/Capture.exe"
Get-CimInstance Win32_Process |
  Where-Object Name -Match '^(emulator|qemu-system-.*)\.exe$' |
  Select-Object Name, ProcessId, ParentProcessId, CommandLine | Format-List |
  Out-String | Tee-Object "$out/processes.txt"
```

Identify the top-level emulator PID by AVD and port, then verify its QEMU child's name and parent. Do not use the Android app PID or the adb server PID. With the app stopped and other guest audio off, start the capture. In another terminal have the harness owner wait at least five seconds **after** `ready_utc`, then run `controlled --transitions 2 --quiet 4` with the matching APK and fixture URLs. Log host UTC immediately before and after the harness command. Keep capturing five seconds after the final stop. Select a duration that gives the harness time to finish; rerun with a fresh directory if the recording ends early. Preserve the harness log and fixture server log separately.

```powershell
$emulatorPid = 12345 # replace from processes.txt
& $cap $emulatorPid 90 "$out/controlled.wav" 2>&1 | Tee-Object "$out/capture.log"
if ($LASTEXITCODE -ne 0) { throw 'Capture failed; see capture.log' }
python -B "$src/analyze.py" "$out/controlled.wav" > "$out/windows.csv"
python -B -m unittest discover -s $src -v
```

Record host and guest volume/mute state, host render endpoint, host build, AVD and serial, package/APK and artifact hash, capture UTC/QPC, harness entry/exit UTC, output hash, and window verdicts. If endpoint routing is uncertain, corroborate with the relevant WASAPI session on that endpoint (PID and peak), not a whole-endpoint peak. Do not infer guest-to-host precise latency from independent clocks. For WAV-relative alignment use first packet QPC (100 ns), capture UTC/QPC pair, and `max_packet_clock_error_100ns`; host UTC must be synchronized if comparing with guest UTC. A failed clock, gap, target exit, or truncated run cannot establish quiet/timing. Captured duration and wall time are checked; a failed check leaves the WAV available for diagnosis only.

Inspect the windows in sequence: sustained quiet baseline, sustained A (440 Hz), sustained B (880 Hz) without old A in steady B, quiet after B's stop, sustained A, and final quiet. Confirm against each app generation and action. The script does not infer a harness verdict or time alignment from order alone. Each nonoverlapping 250 ms Hann window reports RMS and spectral power within ±8 Hz of both frequencies, summed across channels to avoid phase cancellation. `quiet` is below −55 dBFS; `overlap` means both bands occupy at least 10% of window power; `A`/`B` means one band occupies at least 75%; `other` is inconclusive. A boundary window with both tones can be entirely sequential; no overlap label does not rule out sub-window overlap. Report anomalous windows and their offsets, rather than deleting them. To claim real simultaneous overlap or quantify sub-window timing, inspect finer windows or the waveform. The thresholds are for these controlled tones, not live station content or psychoacoustic audibility.

## Host calibration and limits

The existing temporary `rgwinbench/Program.cs` uses NAudio 2.2.1 endpoint capture, a tone correlator and independent WASAPI process meters. That cannot guarantee source isolation; this tool reuses NAudio and the already established WASAPI approach but requests PID-tree PCM directly through Microsoft's [ApplicationLoopback sample API](https://learn.microsoft.com/en-us/samples/microsoft/windows-classic-samples/applicationloopbackaudio-sample/) and [activation contract](https://learn.microsoft.com/en-us/windows/win32/api/mmdeviceapi/nf-mmdeviceapi-activateaudiointerfaceasync). The Microsoft sample lists build 20348+ and the API page lists build 20438 for process parameters. Do not promise availability on all Windows 10 systems. On this Win10 19045 host the API actually activated and the positive/negative host-process calibration passed. The sole active endpoint seen was Realtek Digital Output; no separate endpoint was assumed. If PID capture fails on another host, explicitly route the emulator to an exclusive secondary/approved virtual output and use endpoint WASAPI loopback only after verifying the route and isolation; a shared endpoint recording alone is not a substitute.

Host-only calibration: loopback for a silent PowerShell PID had 11 complete quiet windows (about −97 dBFS). Two separate PowerShell PIDs then played decoded copies of the 440 and 880 fixtures concurrently. The capture targeting only the 440 player found 17 A and 22 quiet windows, 0 B/overlap. The capture targeting only the 880 player found 16 B and 22 quiet windows, 0 A/overlap, plus one tone-to-quiet boundary `other` window (880 Hz peak). Both had zero reported discontinuities or timestamp errors; maximum clock deviations were about 42 ms and 23 ms. This confirms the process filter and frequency analysis on the host; it is **not** an emulator capture. No ADB commands were issued by the capture preparer. A matching, coordinated controlled emulator capture was not yet run.

Even a verified emulator capture would establish samples at the Windows process-loopback tap, not physical speaker output, listener audibility, phone behavior, live-preset audio, or uninterrupted soak output. AudioTrack playback-head motion is separate sink presentation evidence and is not independent non-silence.
