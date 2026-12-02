# RadioGolha: reduced FFmpeg + WASAPI prototype

Isolated Windows x64 experiment, not a production engine or distribution. An audited reduced FFmpeg CLI decodes the network stream to 48 kHz stereo signed 16-bit PCM. The .NET 8 host renders through NAudio.Wasapi 2.2.1 to the default multimedia endpoint in shared mode. The managed PCM queue is limited to 96,000 bytes (500 ms), plus a 4 KiB scratch read, OS pipe buffers and WASAPI buffers. Normal startup uses 100 ms of PCM. Output keeps the WASAPI stream alive through a short underrun with zero padding, but padded samples do not advance the listening counter.

## Run

```powershell
$env:RG_FFMPEG = 'C:\absolute\path\to\audited\ffmpeg.exe'
dotnet build experiments/playback-ffmpeg -c Release
$app = 'experiments/playback-ffmpeg/bin/Release/net8.0-windows/PlaybackFfmpeg.exe'
& $app list
& $app play 14 0.1 'Radio Golha' 'Iran International'
```

A finite duration is a **wall-clock budget per selection**, not per retry. A selection tries at most two endpoints; a cancelled budget stops a healthy stream without starting another decoder. Ctrl+C/Break stops the CLI, which returns 130; return 0 means every requested selection moved decoded PCM into an advancing renderer, not that unmuted audio was heard.

WinForms can link the top-level `.cs` files except `Program.cs` and include the same `radios.json` resource. Run `Playback.Run(exe, Endpoints.Attempts(url), duration, initialVolume, cancellationToken, currentVolume: readLevel, onState: update)` on a worker; cancel and await it before switching. `Timeout.InfiniteTimeSpan` retries until cancelled (400 ms through 4 s exponential backoff; resets after at least 10 s of decoded PCM drains within an attempt). Provider and progress callbacks run synchronously on that worker; do not block or touch UI controls directly. `onState` reports `opening`, `buffering`, `playing`, `reconnecting`, `stopped`, or `failed`, with 0–100 prebuffer percent when buffering (otherwise −1) and cumulative milliseconds of decoded PCM submitted to the renderer. Repeated updates for the same state are limited to one every 200 ms. Set `Events.Writer` before starting and keep it open until the worker joins; use `TextWriter.Null` when no diagnostic sink is needed.

## Boundaries

- Exact Golha `mms://` maps first to the tested MMSH feed on TCP 8080, then to explicit MMST on TCP 1755. This is not a generic `mms://` handler. Seven ordinary HTTP(S) presets are read from the same embedded app resource.
- Direct uncredentialed HTTP(S), MMSH and MMST only; no shell, arbitrary input options, local files, playlists or custom protocol chaining. Child proxy environment entries are removed without changing the app process. HTTP hands the decoder at most three redirects; normal HTTPS uses certificate verification. The one deliberate exception is the exact Iran International seed: the managed resolver accepts its HTTPS response or one redirect to a RadioJar `n##.radiojar.com` host, default port, and `/iintl_c` path, then disables further redirects. MMSH's inner HTTP options are FFmpeg's own; its whitelist still excludes local files. Neither this nor the HTTP(S) allowlist isolates destinations on a private network; do not use as a security boundary for untrusted imports. Logs omit paths, queries, raw stderr and signed redirect URLs. The decoder child also drops `FFREPORT` so no diagnostic file can log full URLs to disk.
- A 10 s open watchdog includes seed resolution and waiting for prebuffer. After start, a 4 s decoded PCM stall or stopped renderer triggers cleanup and a bounded retry. The decoder joins a kill-on-close Windows Job Object atomically during creation. Stop kills/reaps it, joins pipe workers and disposes the renderer before allowing another attempt. The specified 3 s process and pipe waits are fail-closed; they are not a guarantee against a third-party audio-driver hang.
- Audited FFmpeg 9.1 sidecar: 1,972,736 bytes stripped, SHA-256 `17c700e82fd54302ce5e2f496377c0a7eb42ca38186a16f9c6b792b060ba39b5`; Schannel and Windows system DLLs, no bundled FFmpeg/compiler/TLS DLLs. No FFmpeg binary is checked in. See the [build/audit notes](../../research_notes/RadioGolha%20playback%20engine%20audit/ffmpeg.md) for configure, provenance and capability limits. Shipping would require exact corresponding source, build scripts, notices and security maintenance.

## Evidence

Windows 10 Pro x64 build 19045, default Realtek Digital Output. On 2026-12-02 at 18:25–18:28 UTC, a fresh process per preset rendered **8/8 exact configured presets**; explicit Golha MMST separately rendered too. Each row passed on two nonzero WASAPI samples for the **player's PID** with advancing device position and matched decoder exits. The 14 s windows used gain 0.1. First peak is from `Playback.Run` selection, not process launch or physical sound. Meter polling bounds its resolution. Gachsaran stalled in the first attempt but rendered again after reaping/retry. These are short, host-specific, standalone CLI observations, not a soak, a healthy-origin comparison, or a release gate. The times below are from before the final listening-counter and meter-cache change.

| Preset | Player PID | Decoder PID(s) | First peak | Max peak | PCM queue high-water |
|---|---:|---|---:|---:|---:|
| Radio Golha (MMSH) | 7684 | 13984 | 2.135 s | .023062 | 96,000 B |
| Iran International | 15004 | 6588 | 3.342 s | .094150 | 95,992 B |
| Radio Farda | 11036 | 13732 | 3.360 s | .043860 | 95,992 B |
| Radio Navahang | 7964 | 11728 | 1.766 s | .100000 | 95,952 B |
| Radio Simorgh | 9160 | 3684 | 4.001 s | .046732 | 95,992 B |
| Radio Yar | 14092 | 15172 | 1.999 s | .080011 | 95,992 B |
| Radio Gachsaran | 14324 | 4436, 14856 | 1.586 s | .009515 | 95,992 B |
| Radio Sarcheshme | 5416 | 7256 | 5.550 s | .088699 | 95,992 B |
| Golha explicit MMST (extra) | 8916 | 13772 | 4.336 s | .062387 | 96,000 B |

Reproduce the live sweep with `python experiments/playback-ffmpeg/sweep_playback.py $app C:\scratch\live-jsonl`. Original raw JSONL remains in host scratch `rg-ffmpeg-live-sweep/` and is not checked in.

### Controlled integration

The original timeout reproduced: the 3 s redirect selection was still rendering after 15 s, because `Playback.Run` ignored its duration. The fixed version exercised an ordered two-selection switch (~3.05 s each), PID-attributed tone, tampered proxy environment, URL/redirect rejection and diagnostic redaction, two header timeouts (~20.5 s total), a post-render stall and retry, graceful cancellation both before and after rendering, and hard termination with external decoder PID exit checks. A linked-source test covers finite-rate progress callbacks, live mute/unmute/mute, caller cancellation and indefinite retries capped at 4 s. The PCM high-water check is independent of renderer clock and meter checks. Both Release builds and the entire controlled suite passed on the final counted-PCM/cached-meter snapshot, including the assertion that at least 3.5 s of underrun wall time did not advance listening time.

```powershell
dotnet build experiments/playback-ffmpeg/tests -c Release
$checks = 'experiments/playback-ffmpeg/tests/bin/Release/net8.0-windows/EngineChecks.exe'
# Use a non-silent 12–16 s ADTS AAC tone generated with a full/encoder-capable FFmpeg.
python experiments/playback-ffmpeg/test_playback.py $app C:\scratch\tone.aac $checks
```

The linked WinForms UI and clean-VM/performance/soak gates are separate work. No 8 h run was started here. The pre-existing untracked zero-byte `decoded-pcm` scratch file is not part of this experiment deliverable.
