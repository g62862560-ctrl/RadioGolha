# Full WinForms playback benchmark

This measures the actual Radio Golha production WinForms app (LibVLC) and the experimental minimal-FFmpeg WinForms app, not the CLI playback prototypes. Run on an interactive Windows desktop with a default multimedia render endpoint. Close any running Radio Golha instance, leave the same output selected for both apps, and coordinate before enabling audio.

## Reproduce

From the repo root, with x64 PowerShell 7, Python 3.10+ and .NET 8:

```powershell
dotnet build experiments/playback-benchmark/Bench.csproj -c Release
$base = "$env:LOCALAPPDATA/Temp/opencode"
$ff = '<absolute path to portable RadioGolha.Ffmpeg.WinForms.exe>' # ffmpeg.exe alongside it
$vlc = "$base/rg-minimal-deliverables/libvlc-win-x64/RadioGolha.exe"
$tone = "$base/rgwinbench/tone.mp3"
$meter = 'experiments/playback-benchmark/bin/Release/net8.0-windows/Bench.exe'
$common = @('--ffmpeg-app', $ff, '--meter', $meter, '--tone', $tone, '--allow-audio')
python -B experiments/minimal-ffmpeg-benchmark/benchmark.py @common
```

The observed fixture was the scratch 45 s, 44.1 kHz mono, 128 kbit/s CBR MP3 (SHA-256 `e5974aa49577652c257563bbb463a55c7caec36d9d65a125fc906f872634325a`). A replacement can be generated with `ffmpeg -f lavfi -i sine=frequency=997:sample_rate=44100:duration=45 -c:a libmp3lame -b:a 128k tone.mp3`; its hash may differ. The harness serves the same payload and URL over rate-limited loopback HTTP. It creates a new process per trial and alternates app order when both are included; disk caches are not flushed.

**For the paired run, log in to a clean disposable Windows account or VM first** (same account and desktop for both apps), copy the supplied builds and fixture there, and run:

```powershell
python -B experiments/minimal-ffmpeg-benchmark/benchmark.py @common --libvlc-app $vlc --disposable-profile $env:USERPROFILE
```

Production resolves the Windows shell user profile, seeds the station file on first run, saves the URL on Play and Close, and may autoplay from existing settings. No changes to the production app or original settings are required. The runner checks the actual shell path and refuses to launch production if any Radio Golha profile file exists; it leaves test-account files behind. Use a fresh profile or reset **only** the disposable account/VM between invocations. Do not rely on redirecting `USERPROFILE`, changing the working directory, or extracting the app into another folder. FFmpeg uses a unique `--test-profile` under each run, so FFmpeg-only runs are safe from interference with the original profile.

Production checks installer registry and Program Files before PATH. The runner prepends each app's own directory to PATH but records the **loaded** `libvlc.dll` / `libvlccore.dll` paths and file versions in paired results. On the host, both the installed DLL and the staged DLL report 3.0.24; a native launch would normally choose the installed stack. Neither was loaded for this benchmark. Use a clean VM without a conflicting install to measure the staged DLLs.

## Metrics and evidence

Each ignored `runs/winforms-*/` folder contains `results.json` (JSON summaries, binary and tone hashes, timing parameters, fixture requests) and the raw observer log and FFmpeg diagnostics per trial. Timing uses the Windows performance counter: spawn request → visible main window; Play button request → first external WASAPI peak >0.0001 for the app PID. The peak is an endpoint-session measurement, not listener perception or a waveform correctness check. The observer polls the default multimedia endpoint; no peak on that endpoint is a timeout, not proof of no playback elsewhere. Both apps default to 80% in a fresh profile. CPU is percentage of **one logical core**, with working set/private bytes sampled roughly every 250 ms, for 5 s starting 1 s after the initial peak. FFmpeg totals include the decoder process (from diagnostics); sums of working sets can count shared pages twice. Short windows and CPU timer resolution limit interpretation, especially a reported child CPU delta of zero.

### Host smoke · 2026-12-02 · interim portable FFmpeg only

Windows 10 build 19045, 8 logical CPUs, 48 kHz stereo / 32-bit default multimedia mix. Passed 3/3 with a nonzero PID peak at every steady-window sample and exit code 0 without a forced stop. Fixture logged three HTTP 200 requests. This is **not** a head-to-head comparison or a final-package result.

| Trial | Launch → window | Launch → audio | Play → audio | CPU (% of one logical core) | Working set (MiB) | Private (MiB) |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 754 ms | 2360 ms | 1603 ms | 3.42 | 72.13 | 21.92 |
| 2 | 325 ms | 1764 ms | 1437 ms | 1.03 | 69.68 | 22.06 |
| 3 | 348 ms | 1751 ms | 1401 ms | 3.77 | 69.55 | 21.86 |
| Median | 348 ms | 1764 ms | 1437 ms | 3.42 | 69.68 | 21.92 |

Raw local run: `runs/winforms-pt2ksxzo/results.json`. Interim `RadioGolha.Ffmpeg.WinForms.exe`: SHA-256 `5eb4db6f9e2391bd1da21502c6a72dade5375b386d3286ee8bbe29cbfa94920b`; sidecar: `17c700e82fd54302ce5e2f496377c0a7eb42ca38186a16f9c6b792b060ba39b5`. Production preflight on the active account refused the run before launch because `.radio_golha_url` already exists. The paired run and production CPU/RAM, audio timing, and loaded version remain unmeasured. No live radio, interrupts or long-run stability were tested here.

No-audio checks: `python -B experiments/minimal-ffmpeg-benchmark/test_benchmark.py`.
