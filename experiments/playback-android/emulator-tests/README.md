# Full FFmpeg app: emulator integration runbook

See the [implementation report](../../../MINIMAL_FFMPEG_ANDROID_IMPLEMENTATION.md) for completed runs. Use an exclusive emulator and audio-output slot. This is for `com.radiogolha.ffmpeg/com.radiogolha.MainActivity`, not the short JNI probe, Windows app, production Android app, or a physical phone.

For a 16 KB run, install the official API 35 **Google APIs Experimental 16 KB Page Size x86_64** system image (`system-images;android-35;google_apis_ps16k;x86_64`) and create a disposable AVD. After boot, record `adb -s SERIAL shell getconf PAGE_SIZE` (`16384` required), `adb -s SERIAL shell getprop ro.build.fingerprint`, and `adb -s SERIAL shell getprop ro.product.cpu.abilist`; do not infer the runtime page size from the AVD name.

## Setup

1. Use a disposable, booted, unlocked emulator with a compatible APK ABI, sufficient portrait height to show all app controls, and notification permission already handled. Record the AVD/image, ABI/page size, emulator version and backend, system/app media volumes, and APK build revision. Disable **Show favorites only**, **Auto-play on select**, and **Auto-play on startup**. Leave an unmodified eight-station preset list. Do not have any other audio playing. The harness launches with `am start -S`, drives the real UI, writes the app's last-used URL through Play, and force-stops only the experiment package on exit; it does not install, reset data, clear logcat, or change global settings.
2. Install the exact full standalone APK only once coordinated. PowerShell examples from the repo root, with the correct APK and serial substituted. If `adb` is not on PATH, use its full path for setup and `--adb PATH` for the harness.

   ```powershell
   $serial = 'emulator-5554'
   $apk = 'C:\path\to\app-debug.apk'
   $sha = (Get-FileHash $apk -Algorithm SHA256).Hash
   adb -s $serial install -r $apk
   $h = 'experiments/playback-android/emulator-tests/harness.py'
   $out = Join-Path $env:TEMP ('rg-emulator-' + (Get-Date -Format yyyyMMdd-HHmmss))
   ```

3. Use simple, credential-free HTTP fixture URLs. On the standard Android Studio Emulator, `10.0.2.2` accesses host loopback. Create two known, distinct tones at 440 Hz / 880 Hz, with enough duration that the stream cannot end during any single transition. Known host FFmpeg can generate these controls; it is **not** the system under test. Run the server in a separate terminal (foreground, keep request output). `missing.mp3` must not exist and must yield HTTP 404. If this path is rejected by app policy or blocked by the emulator image/firewall, classify the fixture gate as blocked and use an approved reachable lab fixture; do not disable product security. Keep the fixture server running throughout the test.

   ```powershell
   $fixtures = Join-Path $env:TEMP 'rg-tone-fixtures'
   New-Item -ItemType Directory -Force $fixtures
   ffmpeg -f lavfi -i 'sine=frequency=440:sample_rate=48000' -t 300 -c:a libmp3lame -b:a 64k (Join-Path $fixtures 'a.mp3')
   ffmpeg -f lavfi -i 'sine=frequency=880:sample_rate=48000' -t 300 -c:a aac -b:a 64k -f adts (Join-Path $fixtures 'b.aac')
   python -m http.server 8899 --bind 127.0.0.1 --directory $fixtures
   ```

## Run and interpret

```powershell
python -B $h live --serial $serial --artifact $sha --out "$out/live"
$fixtureA = 'http://10.0.2.2:8899/a.mp3'
$fixtureB = 'http://10.0.2.2:8899/b.aac'
python -B $h controlled --serial $serial --artifact $sha --out "$out/controlled" --fixtures $fixtureA $fixtureB
python -B $h bad --serial $serial --artifact $sha --out "$out/bad" --fixtures $fixtureA $fixtureB --bad-http 'http://10.0.2.2:8899/missing.mp3' --quiet 10
```

- **Live:** Play the eight stations from the shared repo JSON with exact URL read-back. Record each pass/failure and recover in-app between cases; if recovery fails, the mode aborts and remaining stations are untested. Report `n/8`, not a decoder result or a substitute URL. Preserve a timeout even when a server was down; report remote availability separately. Don't count fallback or URL normalization beyond what the actual app does.
- **Controlled:** Warm up fixture A, then **100** transitions by default, alternating 50 direct A→B switches while playing and 50 B→Stop→A starts; Stop once at the end. Direct switch requires the previously rendered generation to release before a newer generation renders. Stop requires same-generation stop/release, no new render in the quiet window, and UI `Stopped`. Count groups separately. Aborts on first failed controlled transition. A quick preflight can use `--transitions 2` with its own output directory; it is not the 100-transition gate.
- **Bad:** Unsupported scheme, malformed HTTP, controlled 404. Each requires the expected actionable UI state, no positive render before or after cancellation, observed attempt release if the app logged a stop generation, and successful fixture recovery. Keep host HTTP output as corroboration of the 404 and bounded retries. The service limits consecutive failed opens; this test does not wait for or assert the terminal HTTP error. Raise `--quiet` above the configured maximum retry delay to strengthen the no-resurrection check. This is not a full TLS/certificate or hostile-server suite.
- **Evidence:** `results.jsonl` maps UI action/device marker/process PID to verdict, generation, raw matched events and marker→render/stop device-log elapsed seconds. `events.log` keeps original timestamps, PID/TID, app `RadioGolhaRender` and supplementary `RadioGolhaAudioTrack` lines, and the same-device pre-tap markers. `ui-*.xml` captures the selected URL before an action; `last-ui.xml`, `package.txt`, `device.txt`, and `launch.txt` aid triage. Exact app PID + newer generation + positive AudioTrack head advance are **app-attributed sink presentation evidence**, not independent non-silence. Use sample denominators when reporting latency and retain failures. A Stop pass covers the observed quiet window, not all future time. On a failure leave the original evidence directory intact, record exit status, and use a new directory for the rerun. Treat XML/dumps/logs as private until reviewed.

## Independent output check (optional, separate evidence)

Before a controlled smoke or full run, capture the **emulator's host output** on a dedicated host endpoint (Windows: e.g. Audacity → Windows WASAPI → the emulator's speaker endpoint “(loopback)”; keep other apps and guest sounds off). First record a few seconds idle, then start the test, record through the final quiet interval, and save WAV plus capture start/end wall time, device/host endpoint identity, volume and timestamp alignment uncertainty. In the WAV spectrogram, look for A's 440 Hz, direct A→B change to 880 Hz (check for old-tone overlap), and B→Stop→A with an intervening quiet segment. Distinct test tones plus the isolated endpoint and the matched app generation evidence are stronger than an unspecified nonzero host mix. Capture can be absent, muted, or unavailable on some emulator audio backends; do not treat `adb screenrecord`, shared nonzero audio, `dumpsys` presence, or playback-head motion as independent non-silent output. To make an audio-output claim for all eight live stations, capture each in a separately identifiable time window; never infer that from the controlled tone run. Do not call host loopback physical audibility.

## Later 8-hour telemetry

Use a separate approved host fixture that can play continuously for **longer than 8 hours** (or a deliberately long file; the five-minute controls above will hit EOF). Keep the emulator awake, unlocked and foreground; disable host sleep for this scheduled run, and keep network/route/volume fixed. Run a short soak first to verify the telemetry on that image.

```powershell
python -B $h soak --serial $serial --artifact $sha --out "$out/soak" --soak-url 'http://10.0.2.2:8899/long.mp3' --hours 8 --sample-seconds 300
```

The harness snapshots process PSS/RSS accounting (`meminfo`), a `top` CPU snapshot, and threads per interval, plus audio/audio-flinger/media-session and package batterystats before, while still playing at the end, and after Stop. Compare early/late memory and thread counts; use `events.log` for releases/restarts and logged AudioTrack underruns. The run fails on generation interruption, process replacement or non-Playing UI at a sample; transient stalls between samples can be missed. Snapshots aren't continuous CPU/energy, and charging/emulation precludes a phone battery claim. For continuous sound continuity use independent capture; for hardware gates use the adjacent `device-runbook.md`.

Offline (no device required): `python -B -m unittest discover -v -s experiments/playback-android/emulator-tests`.
