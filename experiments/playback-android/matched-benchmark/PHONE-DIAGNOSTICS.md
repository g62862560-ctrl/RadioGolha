# Physical phone diagnostics (authorized lab device)

These are diagnostic snapshots, not the [physical-device qualification matrix](../device-runbook.md). With the owner's consent, use an unlocked lab phone, authorize USB debugging and confirm the serial. Do not overwrite or reset a personal production install. `$package` is `com.radiogolha.ffmpeg` for the FFmpeg app and `com.radiogolha` for stock LibVLC on a lab device. Commands below are PowerShell; run in a private evidence directory. Avoid `adb root`, global log clear or battery/network resets. Take equivalent before/after snapshots with UTC timestamps, record route, app/device volume, battery/charging state, network, screen state, APK hash, and notes on the symptom.

```powershell
adb devices -l
$serial = 'REPLACE_WITH_AUTHORIZED_SERIAL'
$package = 'com.radiogolha.ffmpeg'
adb -s $serial shell getprop ro.build.fingerprint
adb -s $serial shell getprop ro.product.cpu.abilist
adb -s $serial shell getconf PAGE_SIZE
adb -s $serial shell pm list packages -U $package
adb -s $serial shell dumpsys package $package > package.txt
```

## Logs and output attribution

Before reproducing, start a live log in a second terminal and stop it with Ctrl+C after the issue. Insert a unique marker such as `adb -s $serial shell log -p i -t RGPhone start_route_case1` before the repro action. If logs were not started, `logcat -d` saves what's still in the ring buffers; missing old evidence is not proof of no error.

```powershell
adb -s $serial logcat -b main -b system -b crash -v epoch > phone.log
adb -s $serial shell dumpsys activity services $package > services.txt
adb -s $serial shell dumpsys audio > audio.txt
adb -s $serial shell dumpsys media.audio_flinger > flinger.txt
adb -s $serial shell dumpsys media_session > sessions.txt
```

Use the run marker, exact package, PID and session/track IDs. Keep system logs for `Displayed`, foreground service, focus, route and media-server events; app-only PID filters exclude them and miss a process restart. For FFmpeg, `RadioGolhaRender` and `RadioGolhaAudioTrack` supplement Android observations; method availability and log detail depend on build. Neither an active track nor increasing counters proves audible output. For first audible time or continuity, use aligned isolated wired/acoustic capture with a known control. Some OEM dumps redact fields or require permissions; retain the result and label absent evidence `N/A`.

## CPU and memory

```powershell
$appPid = (adb -s $serial shell pidof $package | Out-String).Trim()
if ($appPid -notmatch '^\d+$') { throw 'Expected one live app PID; inspect the process list first.' }
adb -s $serial shell top -b -d 1 -n 2 -p $appPid > cpu.txt
adb -s $serial shell dumpsys cpuinfo > cpu-system.txt
adb -s $serial shell dumpsys meminfo $appPid > mem.txt
adb -s $serial shell pidof $package
```

Use the second `top` iteration; check help/normalization on the phone and note actual sample time, thermals and background load. `cpuinfo` has a service-defined recent window, not the same interval. PID changes invalidate same-process deltas; record media/audioserver CPU separately. `TOTAL PSS` apportions shared mappings; RSS does not. Report KiB, use elapsed time and repeated samples at matched states, and don't infer a leak from one snapshot. Polling, profilers and USB can affect performance.

## Network

```powershell
adb -s $serial shell dumpsys connectivity > connectivity.txt
adb -s $serial shell dumpsys netstats detail > netstats-before.txt
# Reproduce; then take a corresponding snapshot without resetting counters.
adb -s $serial shell dumpsys netstats detail > netstats-after.txt
```

Match app UID and user/profile exactly; exclude other traffic under that UID where possible. If available, use comparable RX/TX byte counters at both endpoints for the same scope (same interfaces/identities/fields; don't double-count tagged versus aggregate rows). Dumps can be bucketed/delayed, limited by Android/OEM permissions, and differ for VPN, tethering, and loopback. Missing or unchanged-but-stale rows are not proof of no network use. Connectivity dumps describe route/default network and transitions, not transferred bytes. Use an owned fixture server or lab AP capture for corroboration; distinguish server payload, billed bytes, and on-wire traffic. Do not capture other users' traffic.

## Battery and thermal

```powershell
adb -s $serial shell dumpsys battery > battery-before.txt
adb -s $serial shell dumpsys batterystats $package > batterystats-before.txt
adb -s $serial shell dumpsys thermalservice > thermal-before.txt
# After an unplugged matched-duration trial, repeat to *-after.txt and record when USB was reconnected.
```

Battery level is coarse; `batterystats` uses accumulation/estimates and is not direct per-app energy. On available supported devices, prefer measured power rails or an external monitor. Use same phone, unplugged, screen off, same route/volume, fixture, radio signal and comparable temperature/SOC; alternate repeated trials and include idle control. No continuous USB or wireless ADB/polling during power runs. Reconnection or `dumpsys battery` charging-state simulation is not an unplugged measurement. Do not use global `batterystats --reset` on a shared device; use before/after snapshots and document missing counters. Never extrapolate phone battery from emulator CPU/apk size. Redact network IDs/addresses, logs, serials, URLs, media metadata and any bugreport before sharing.
