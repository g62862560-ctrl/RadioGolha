# Radio Golha: Minimal FFmpeg Android experiment

## خلاصهٔ اجرایی

نسخهٔ آزمایشی رادیو گل‌ها با Kotlin، FFmpeg، JNI و AudioTrack ساخته شد. بستهٔ آزمایشی جدا از نسخهٔ اصلی نصب می‌شود و داده‌های برنامهٔ LibVLC را تغییر نمی‌دهد. هر هشت نشانی اصلی در بسته حفظ شده‌اند. فایل APK کوچک‌تر است و هم‌ترازی ۱۶ کیلوبایتی کتابخانه‌ها و بسته بررسی شده است؛ این بررسی به‌تنهایی پخش صدا را ثابت نمی‌کند. معیارهای پخش، پایداری، مصرف باتری و سازگاری روی گوشی واقعی هنوز برای جایگزینی LibVLC کافی نیستند. نسخهٔ اصلی نباید جایگزین شود.

## Implementation and data

This experimental app is `com.radiogolha.ffmpeg`, Android API 24+, ARM64 and x86‑64. It shares the production screen, station store, resources and all eight canonical station URLs. Station add/remove/import, favorites, volume, autoplay and preferences use the same UI and storage code. They are stored privately under the experiment package. Existing production data is untouched, but **not migrated automatically**: use the experiment’s import menu if you already have a compatible local station JSON file, and reapply preferences manually.

The native worker opens and decodes incremental PCM into a bounded queue. Playback uses a single AudioTrack at 48 kHz stereo; the UI listening counter and first-render marker use playback-head progress, not decoded bytes. The foreground service owns playback, MediaSession, notification controls, audio focus, ducking, stream switching, and network retry. These paths are implemented, not all qualified. Legacy playback covers MP3, AAC/ADTS, ASF/WMA v1/v2 and explicit MMSH/MMST. Unsupported WMA variants and unsupported URL schemes are not silently redirected.

See [transport and license notes](experiments/playback-android/LICENSES.md), [native build and relinking](experiments/playback-android/native-decoder-build.md), and the [emulator/physical test procedures](experiments/playback-android/emulator-tests/README.md).

## Build and inspect

Use JDK 17, Gradle wrapper 8.11.1, AGP 8.10.1, Kotlin 2.2.20, Android SDK 36 and Build Tools 35.0.0 for the Gradle build (36.0.0 was also used for artifact verification). The comparison targets Android 15 (API 35), not Play submission. Build the JNI libraries with the pinned inputs in the native build instructions. From the repository root on Windows:

```powershell
$jni = 'C:/absolute/native-build/out/jniLibs'
$project = 'experiments/playback-android'
.\android\gradlew.bat -p $project "-PffmpegJniLibsDir=$jni" :app:testDebugUnitTest :app:assembleDebug :app:assembleRelease :app:bundleRelease
python -B -m unittest discover -s "$project/emulator-tests"
```

A Kotlin/unit-test-only build can omit the JNI directory; never distribute its APK. Put only one `ABI/libnative_decoder.so` in a separate JNI input directory to build a standalone single-ABI APK. Outputs are under `experiments/playback-android/app/build/outputs/`. Debug is signed with the local Android debug key; release APK and AAB are unsigned by default. Release uses R8 and resource shrinking; the JNI class and method names are kept. Use SDK `zipalign -c -P 16 4 <apk>`, `apksigner verify <signed-apk>`, and `inspect-android-artifact.py` to verify packages. Check `bundletool dump config` for `PAGE_ALIGNMENT_16K`.

## Measured package size

| Local artifact (bytes) | ARM64 | x86‑64 | Both ABIs |
|---|---:|---:|---:|
| [Stock LibVLC 3.6.0 release](experiments/playback-android/stock-libvlc-apk-baseline.md) | 45,646,523 | 53,314,498 | — |
| FFmpeg native ELF only | 1,847,792 | 1,853,344 | 3,701,136 |
| FFmpeg release APK, minified and debug-key signed | 1,910,407 | 1,914,500 | — |
| FFmpeg release APK, unsigned | — | — | 3,757,621 |
| FFmpeg debug test APK, signed | — | — | 4,660,650 |
| FFmpeg release AAB, unsigned | — | — | 1,788,448 |

The AAB is not an installable APK. APK sizes are filesystem bytes, not total installed size or Play transfer size. The emulator's installed `base.apk` for the debug build was 4,660,650 bytes; that does not count compiled code, private data/cache or filesystem allocation. The signed FFmpeg release APK is 95.8% smaller on ARM64 and 96.4% smaller on x86‑64. The stock release uses no minification, so the complete-APK difference includes both the engine change and app-code shrinking. The native payload comparison excludes app-code shrinking. 
| Test artifact | SHA‑256 |
|---|---|
| `RadioGolha-FFmpeg-arm64-v8a-minified-debug-signed.apk` | `1bbcb1046882d481f6123f8a7948d670579c615fc2ce68faec49df91f24f3e81` |
| `RadioGolha-FFmpeg-x86_64-minified-debug-signed.apk` | `43808202d302e84edd09943e5a1980679c4c30e4ad05761a7b5e4b65fb4f44ec` |
| `RadioGolha.FFmpeg-Android-test.apk` | `c61229da8c11f7ddfcb2457e0c9c411bc29d8ff2632d1da9f8409b56ebeef68b` |
| `RadioGolha.FFmpeg-Android-unsigned.aab` | `eb28dfe4d86d4db2dbc04800f3a6e9d61d354e1953beb1abf3ed719a296b309b` |

## Manual ARM64 installation

Use the signed standalone ARM64 APK on an Android 7.0+ phone whose ABI list includes `arm64-v8a`. On Windows, enable USB debugging, connect and unlock the phone, accept its USB debugging prompt, then run:

```powershell
$adb = "$env:LOCALAPPDATA/Android/Sdk/platform-tools/adb.exe"
$apk = "$env:LOCALAPPDATA/Temp/opencode/radiogolha-android-deliverables/RadioGolha-FFmpeg-arm64-v8a-33e8659-test.apk"
Get-Item $apk | Select-Object FullName, Length
Get-FileHash $apk -Algorithm SHA256
& $adb devices -l
$serial = '<phone serial from adb devices>'
& $adb -s $serial shell getprop ro.product.cpu.abilist
& $adb -s $serial install -r $apk
& $adb -s $serial shell am start -n com.radiogolha.ffmpeg/com.radiogolha.MainActivity
```

The updated standalone ARM64 APK is 1,910,407 bytes; SHA‑256 `35b32f807d3bb20d1f49f8f35c872a30a4222c9fe6997bd17b2a2d183dbbcb0d`. It includes the native fix in `33e8659` and the PCM worker fix in `bcb3f4f` (the file was named for the native fix before the worker change was committed). The older artifacts in the size and evidence tables remain the tested baselines. Signature, ABI and 16 KB packaging checks passed for the new APK, but its runtime is not yet qualified. See the [phone diagnostics](experiments/playback-android/matched-benchmark/PHONE-DIAGNOSTICS.md) for what to collect during playback and after Stop.

This APK uses a debug key and installs alongside the original. If Android rejects an update due to a signing mismatch, do not uninstall the original app or clear either app’s data. Record the error. Alternatively, copy the APK to the phone and open it in Files; grant the source permission to install unknown apps only for this installation, and revoke it afterward.

## Qualification

- **Static/build:** Both native libraries have 16,384-byte `PT_LOAD` alignment. Both are stored uncompressed on 16 KB boundaries in debug/release APKs. Build, APK signature/manifest verification, six JVM tests (station store and endpoint policy), and six offline harness tests passed.
- **Emulator:** The debug APK installed and launched on the official API 35 x86‑64 Google APIs 16 KB image (rev. 5, build `AE3A.240806.043`, emulator 37.1.11/WHPX). The guest reported `PAGE_SIZE=16384`. The [controlled smoke rerun](experiments/playback-android/evidence/debug-16kb-smoke.jsonl) passed both transitions: a direct MP3→AAC switch and an AAC→Stop→MP3 restart, with subsequent final Stop. Device-log times from the pre-tap markers were 1.526 s to first MP3 head movement, 0.756 s to AAC head movement on direct switch, 0.860 s to MP3 head movement on restart, and 66/79 ms for the two Stop/release events; UI automation overhead is included. The first run ended on an input-method dump error, not a playback assertion. The two-transition smoke does not satisfy the 100-transition gate. This is app-attributed AudioTrack-head evidence, not independent non-silent output or physical ARM64 qualification.
- **Live presets:** All eight canonical URLs passed the [live sweep](experiments/playback-android/evidence/debug-16kb-live.jsonl) on the same APK and 16 KB emulator: each advanced the app’s AudioTrack head and passed its Stop check. Play-marker-to-first-head-advance was 2.580–7.113 s. Radio Golha advanced on generation 1, but native read returned `-5` 201 ms later. The worker released generation 1 and the service started generation 2 before Stop. The cause was a valid 5,632-sample WMA frame at 16 kHz: converting it to 48 kHz required at least 16,896 output frames, more than the old 16,384-frame buffer. The decoder now uses a bounded FFmpeg output estimate. The host regression failed before the fix and passed afterward; the fixed Windows JNI decoder produced 60.084 seconds of live PCM on a single connection, versus about 0.54 seconds before the fix. That verifies the decoder fix off-device, not uninterrupted Android output. No independent output recording was made.
- **100 transitions:** The first full run completed 59 transitions without a playback assertion failure (30 direct switches and 29 Stop/restarts) before the harness’s 15-minute command limit ended it. The [second run](experiments/playback-android/evidence/debug-16kb-controlled-interrupted.jsonl) then completed 17 transitions; transition 18 (Stop→Play) timed out with no new app attempt logged and the UI still showing Stopped. This did not distinguish a missed tap from a failed start. Neither run passed the 100-transition gate.
- **Minified APK:** The [x86‑64 signed minified APK](experiments/playback-android/evidence/minified-x86-64-smoke.jsonl) installed and passed both controlled transitions on the 16 KB emulator. Its installed `base.apk` measured 1,914,500 bytes. This is not the total installed footprint, and it does not qualify the ARM64 runtime.
- **Invalid URLs:** The [minified x86‑64 bad-URL test](experiments/playback-android/evidence/minified-x86-64-bad-urls.jsonl) passed unsupported scheme, malformed HTTP URL, and controlled HTTP 404. None advanced the AudioTrack head; valid fixture playback recovered and stopped after each case in the same process. This tests cancellation and recovery, not terminal HTTP error behavior or network handover.
- **Transport:** Redirect policy and fail-closed native configuration are documented. Windows host JNI loopback decoded MP3, AAC, WMA v1/v2 to non-silent PCM, accepted valid TLS, rejected an unrelated CA and a wrong server identity, and did not connect to redirect targets. A stalled HTTP open cancelled in 46 ms on that host. These are native tests, not Android playback or Android CA-store validation; repeat valid TLS, untrusted root, trusted wrong hostname and redirect cases on Android. Java redirect preflight can delay Stop or Switch during DNS/response headers; a one-use URL or different responses to the two requests may fail. Plain HTTP and legacy MMS transports are unauthenticated.
- **Eight-hour soak:** A baseline run launched on the older minified x86‑64 APK (`43808202…`), reached first AudioTrack head advance in 2.309 s and saved the first telemetry sample. Completion has not been verified. This run cannot qualify the updated APK.
- **Release gates:** Independent non-silent output capture, a continuous eight-hour soak, installed size and matched runtime LibVLC comparisons (startup/first render, CPU, RSS/PSS, battery/screen-off power, network, Stop/recovery, leaks) are not established. Physical Bluetooth/wired route changes, calls, real Wi‑Fi/mobile handover, OEM lock-screen/media controls, process/service lifecycle and physical 16 KB ARM64 still need testing. Record actual results in the runbook; do not infer them from an emulator or from generated PCM.

**Recommendation:** retain LibVLC in production. Keep the experiment branch separate and do not treat the test signing key or static licensing work as public release approval.
