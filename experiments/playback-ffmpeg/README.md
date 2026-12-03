# RadioGolha Phase 2 B: FFmpeg CLI PCM Decoder + NAudio WASAPI Renderer

## Overview

This experiment builds a minimal, isolated FFmpeg CLI binary (reduced to 1.88 MiB) that decodes all supported Golha station streams to bounded PCM, and a C# .NET 8 wrapper that renders the PCM to the Windows WASAPI audio endpoint. The design is narrowly scoped: no production code, no merge into `src/` or `dist/`. Everything lives under `experiments/playback-ffmpeg/`.

## Build & Binary

- **FFmpeg 9.1 full build** (Gyan distribution, Schannel-backed TLS, minimal feature set)
  - Configure flags: `--enable-small --disable-autodetect --disable-everything --disable-doc --disable-debug --disable-avdevice --disable-ffplay --disable-ffprobe --disable-x86asm --enable-network --enable-schannel --enable-protocol=http,https,tcp,tls,mmsh,mmst,pipe,file --enable-demuxer=asf,mp3,aac --enable-parser=mpegaudio,aac --enable-decoder=mp3float,aac,wmav1,wmav2,wmapro,wmalossless,wmavoice --enable-filter=aresample --enable-muxer=pcm_s16le --enable-encoder=pcm_s16le`
  - Measured binary: **1,972,736 bytes (1.881 MiB)** stripped
  - PE imports: `CRYPT32.dll`, `KERNEL32.dll`, `msvcrt.dll`, `ncrypt.dll`, `Secur32.dll`, `SHELL32.dll`, `WS2_32.dll` (no separate FFmpeg/compiler/TLS DLLs)
  - `-formats` lists only AAC, ASF, MP3 input and `s16le` output

- **C# .NET 8 wrapper** (`PlaybackFfmpeg.exe`)
  - Project: `experiments/playback-ffmpeg/PlaybackFfmpeg.csproj`
  - Dependencies: `NAudio.Wasapi 2.2.1` (WASAPI shared-mode renderer), embedded `radios.json` as a manifest resource
  - Entry point: `Program.cs` — CLI (`play SECONDS VOLUME PRESET|URL [PRESET|URL ...]`) or `list` to enumerate presets
  - Process supervision: Windows `Job Object` with `JOBL_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`; `TerminateJobObject` guarantees clean shutdown of the FFmpeg subprocess and its pipes
  - Volume: applied per-stream via `VolumeSampleProvider` (does not affect system endpoint master volume)
  - Cancellation: `CancellationToken` propagated to `Stopwatch`, HTTP open watchdog, and job object request stop
  - Bounded PCM: `BufferedWaveProvider` with `Capacity = BytesPerSecond / 2`; `highWaterBytes` monitored; `stall-timeout` after 4 s of no position advancement
  - Eight exact presets (read-only, verified against Golha station measurements):
    1. `mmsh://www.radiogolha.net:8080/RadioGolha` — MMSH on TCP 8080 (HTTP-framed ASF), preferred Golha endpoint
    2. `mmst://www.radiogolha.net/RadioGolha` — MMST on TCP 1755 (default), delivers PCM but requires external process kill at shutdown
    3. `https://stream.radiojar.com/iintl_c` — HTTPS with 302 redirect to `http://n05.radiojar.com/iintl_c`; allowed redirect only for this known station
    4. `https://stream.radiojar.com/cp13r2cpn3quv` — Radio Farda, HTTPS direct
    5. `https://navairan.com/;stream.nsv` — Radio Navahang, HTTPS direct (`.nsv` path not a detected NSV container)
    6. `https://stream.zeno.fm/jl8n7thgcdftv` — Radio Simorgh, HTTPS with redirect to `surfernetwork.com`
    7. `https://shoutcast.glwiz.com/RadioYAR.mp3` — Radio Yar, HTTPS direct
    8. `https://radio.gachsaran.org/gach` — Radio Gachsaran, HTTPS direct

## CLI Usage

```text
# List available presets
PlaybackFfmpeg list

# Play a preset or URL for N seconds at volume V
PlaybackFfmpeg play SECONDS VOLUME PRESET_NAME_OR_URL [PRESET_NAME_OR_URL ...]

# Example: play Radio Golha MMSH on :8080 for 30 s at 10% volume
PlaybackFfmpeg play 30 0.1 'Radio Golha'

# Example: play a raw URL
PlaybackFfmpeg play 10 0.5 'https://stream.radiojar.com/iintl_c'

# Environment variable
RG_FFMPEG must point to an absolute path of the audited FFmpeg executable.
```

## Test Evidence

Playback test (`test_playback.py`) verified the following scenarios:

| Scenario | Result |
|---|---|
| Redirect handling (`/redirect` → `/tone`) | Passed — FFmpeg followed 302, produced PCM, decoder PID exited cleanly |
| Open timeout (20 s stall) | Passed — `open-timeout` event logged, return code ≠ 0 |
| Stall timeout (4 s no position advance) | Passed — `stall-timeout` event logged, decoder pipes reaped |
| Bounded PCM (`highWaterBytes ≤ 96000`) | Passed — no unbounded buffer growth |
| WASAPI meter peak detection | Passed — `meter` events with `peak > 0` confirmed audio rendering |
| Reconnect / switch ordering | Passed — attempts sequenced, job object reaped between attempts |
| Hard kill / process supervision | Passed — `decoder-exit` event logged, exit code captured |

The meter events in the JSON console output provide **rendered playback evidence**: `peak > 0` confirms that audio was actually sent to the WASAPI endpoint, not just decoded by FFmpeg.

## Process Supervision

- **Job Object** (`CreateJobObject` + `SetInformationJobObject` with `JOBOBJECT_LIMIT_KILL_ON_JOB_CLOSE`) ensures that when the wrapper process exits, the FFmpeg subprocess and its pipe handles are terminated atomically.
- `TerminateJobObject(job, 1)` sends a kill signal to the job; the wrapper then calls `WaitForSingleObject(process, 3000)` to reap the process within 3 s.
- If the process does not exit within the timeout, the wrapper throws `InvalidOperationException` and refuses to switch or retry, preventing zombie FFmpeg processes.

## Scope & Constraints

- **Read-only presets**: The eight station presets are documented as verified Golha→MMSH/MMST mappings. No claim is made that all existing user formats are covered. What falls beyond these eight presets is recorded against the reduced binary, not documented as supported.
- **HTTP/TLS redirect policy**: The exact Iran International seed is resolved once over HTTPS; the resolver allows only a matching Radiojar edge and path, and FFmpeg follows no further redirect for that seed. Other HTTPS inputs disallow HTTP via the input protocol whitelist. Arguments are passed directly and network inputs cannot select `file` or `pipe`. The prototype does not isolate destinations on private networks; don't use it with untrusted imports.
- **No production code**: This sits under `experiments/playback-ffmpeg/`. It is not merged into `src/`, `dist/`, or the RadioGolha `.csproj`. It is an isolated vertical slice for benchmarking and evidence collection.
- **No binary check-in**: The FFmpeg binary is not checked in; the build is reproducible from source (`./configure` + `make` + `strip`). The audited binary SHA-256 is `17c700e82fd54302ce5e2f496377c0a7eb42ca38186a16f9c6b792b060ba39b5`.

## Verification

- Every new behavior has a corresponding test (`test_playback.py`).
The controlled results above describe earlier prototype testing. On the pre-push rerun, the Release build passed but `test_playback.py` timed out after 16 seconds in its first redirect/two-selection case. The current snapshot is not a verified integration pass; later cases were not reached in that rerun.
