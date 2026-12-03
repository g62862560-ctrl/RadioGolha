# Android loopback TLS audit

Run only after the emulator/harness owner hands over an exclusive slot: instrumentation restarts the **target app process**. No ADB is needed to prepare the fixture or build the test. This is a separate APK, not built by the app's Gradle project. Never install the fixture CA on Android or change app/security config, global trust, or hostname checking. Use an emulator, not a physical phone.

## What the cases establish

The host listens only on `127.0.0.1`; emulator `10.0.2.2` reaches that listener. Both TLS 1.2 endpoints serve the same finite MP3. The second leaf has mismatched IP SAN/CN (`10.0.2.3`) but the same valid issuer. A separate valid unrelated root isolates chain rejection with the **same matching endpoint**. This verifies IP-literal endpoint identity (hostname verification for an IP URL), not a DNS-SAN/SNI case, revocation, expired certificates, TLS 1.3, or all Android devices.

| Layer | Matching IP and fixture CA | Matching IP, unrelated CA | Wrong IP, fixture CA |
| --- | --- | --- | --- |
| Test-scoped Android `HttpsURLConnection` | HTTP 200 | TLS exception | TLS exception |
| Installed APK's `NativeDecoder` direct JNI with private absolute PEM | `open=0`, aligned non-silent PCM | `open=-4`, `read=-3` | `open=-4`, `read=-3` |

A separate unmodified-default `HttpsURLConnection` call must reject the fixture root. That is a platform-default negative control, **not direct execution of** `StreamEndpoints.resolve`. The scoped positive/mismatch cases use only a per-connection `SSLSocketFactory`; no alternate `HostnameVerifier`. The native fixture test bypasses platform preflight by design. Production/default app behavior remains: `StreamEndpoints.resolve()` uses Android default TLS checks for its actual preflight requests, and `NativeTrust.write()` exports only `system:` roots for native use. This probe does **not** substitute a fixture PEM into that production trust path, certify system-root selection at runtime, or prove service-level audio playback. A separate UI run against the matching fixture with the default trust store can exercise the actual preflight error and no-render behavior; absent a run, label this as unverified. A public HTTPS playback smoke with an approved trusted stream is a positive control for the normal chain, not proof of native rejection in isolation.

## Prepare (PowerShell 7)

```powershell
$tests = 'experiments/playback-android/tls-tests'
$work = Join-Path $env:TEMP ('opencode/rg-tls-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $work | Out-Null
$env:OPENSSL = 'C:/Program Files/Git/usr/bin/openssl.exe' # Or another local OpenSSL 3
Push-Location $tests
python -B -m unittest -v test_fixture
Pop-Location
ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=48000' -t 2 -c:a libmp3lame -b:a 64k "$work/tone.mp3"
& "$tests/build.ps1" -Out "$work/apk"
# Start in a separate terminal; keep this foreground server running.
python -B "$tests/fixture.py" "$work/certs" "$work/tone.mp3" --openssl $env:OPENSSL |
    Tee-Object -FilePath "$work/fixture.log"
```

Compare test APK signer fingerprint with the **installed target APK** signer using SDK `apksigner verify --print-certs`; the helper defaults to the standard local SDK debug key. Target is `com.radiogolha.ffmpeg`, not the original LibVLC app. The helper packages neither the `NativeDecoder` class nor `.so`; only their unchanged counterparts from the target can resolve. A mismatched signer, missing class, incompatible ABI, failed positive, unavailable route, or unsupported image is a **blocked/failed run**, never interpreted as a certificate rejection. Fresh keys are ephemeral; do not check them in or include in evidence.

## Run (only after handoff)

Use the harness-confirmed `emulator-NNNN` serial and the intended preinstalled target. Record target APK hash, signer, ABI, fingerprint, fixture leaf fingerprints, timestamps and each result. Pass **only public PEMs** as instrument arguments. No `adb root`, trust installation, disabling verification or proxy redirection.

```powershell
$adb = "$env:LOCALAPPDATA/Android/Sdk/platform-tools/adb.exe"
if ($serial -notmatch '^emulator-\d+$') { throw 'Set the confirmed emulator serial' }
& $adb -s $serial install "$work/apk/RadioGolha-tls-audit.apk"
$ca = [Convert]::ToBase64String([IO.File]::ReadAllBytes("$work/certs/fixture-ca.pem"))
$other = [Convert]::ToBase64String([IO.File]::ReadAllBytes("$work/certs/other-ca.pem"))
& $adb -s $serial shell am instrument -w -r -e goodPort 18443 -e wrongNamePort 18444 `
    -e fixtureCa $ca -e otherCa $other com.radiogolha.audit.tls/.TlsAudit |
    Tee-Object -FilePath "$work/android-tls.txt"
& $adb -s $serial uninstall com.radiogolha.audit.tls
```

Inspect output, not merely `adb` exit code: require `INSTRUMENTATION_CODE: -1`, all labeled platform rows, native counts and no `FAIL`. Expected native: 18 positive/recovery opens and 34 negative opens; stale handles stay invalid and all 16 table slots are usable before/after. Server log should show 20 accepted `GET /tone.mp3` requests on matching listener (2 platform + 18 native), **zero HTTP** on mismatched listener, and TCP evidence for rejected cases. A native backend can complete the cryptographic handshake and only then reject the certificate, so `handshake-ok` is **not** application acceptance. Reconcile requests by count/phase, not by handshake alone. The fixture serializes the test's cases; use fresh server logs with no concurrent clients. `OPEN_FAILED` is intentionally generic: the independent PKI controls, shared audio, reachability and no HTTP on negative connections are what attribute the negative result. Do not claim a precise backend failure code beyond what JNI reports.

Stop the foreground fixture and clean that newly created fixture directory after collecting redacted evidence (public fingerprints, server/request log, instrument output). Don't stop or uninstall the target except as coordinated. This test proves neither AudioTrack release nor absence of native leaks; see [cleanup validation](../cleanup-tests/README.md).
