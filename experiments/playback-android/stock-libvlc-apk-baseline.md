# Stock Android LibVLC APK baseline

Fresh `release` ABI splits from stock RadioGolha commit `35120ff368e7b7d12fe3fa11375277eecfbbd02b` (`android/` and `src/RadioGolha/radios.json`). No production source/config overrides in the successful build, commits, or adb. Package `com.radiogolha`, v1.0.0 (1), min API 24 / target and compile API 35. Minification disabled; release signed with local Android debug key.

| Bytes | arm64-v8a | x86_64 |
|---|---:|---:|
| Complete APK | 45,646,523 | 53,314,498 |
| `lib/<abi>/libvlc.so` | 43,227,576 | 50,822,728 |
| `lib/<abi>/libvlcjni.so` | 96,080 | 96,352 |
| `lib/<abi>/libc++_shared.so` | 911,696 | 989,800 |
| Total native entry data | 44,235,352 | 51,908,880 |
| Remaining APK bytes, including ZIP/signing/alignment overhead | 1,411,171 | 1,405,618 |

Every native entry is ZIP STORED (packed = raw). Each split contains only its own ABI. All six native payloads byte-match `jni/<abi>/...` in Maven Central's `org.videolan.android:libvlc-all:3.6.0` AAR (82,212,780 bytes; SHA-256 `cd1855371bc0008e89ef7ec1fcb0042e740ee185d79408193f02d3824c88cb61`). Gradle `dependencyInsight` confirmed the direct runtime dependency. Android's system `libc.so` is linked, not packaged; the packaged runtime is LLVM `libc++_shared.so`, linked by `libvlc.so` in both ABIs. The stock Gradle split setup also produces armeabi-v7a; no universal APK. `apksigner verify` and ZIP CRC pass for both measured APKs.

Fresh APK SHA-256:
- `app-arm64-v8a-release.apk`: `857837b5bb7294b614b14a532c9a75170ca43fbc7113cf5e8c4c57e8c3314582`
- `app-x86_64-release.apk`: `ff3a5c8e4df729e633f972a5728d3b57b7cd383a280924afeb578d2f9790d44d`

## Reproduction on Windows

From the RadioGolha repository, with Temurin 17.0.20.1 on PATH, Android SDK Platform 35 (revision 2) and Build Tools 35.0.0, and the normal Google Maven / Maven Central / Gradle Plugin Portal network access:

```powershell
$a = Join-Path $env:LOCALAPPDATA 'Temp/opencode/radiogolha-stock-libvlc-35120ff'
New-Item -ItemType Directory -Path $a | Out-Null
git archive --format=zip --output="$a/source.zip" 35120ff368e7b7d12fe3fa11375277eecfbbd02b android src/RadioGolha/radios.json
Expand-Archive -LiteralPath "$a/source.zip" -DestinationPath $a
Copy-Item android/local.properties "$a/android/local.properties" # local SDK path; create sdk.dir if missing
Push-Location "$a/android"
.\gradlew.bat --refresh-dependencies --no-daemon --console=plain --max-workers=2 :app:assembleRelease :app:dependencyInsight --configuration releaseRuntimeClasspath --dependency org.videolan.android:libvlc-all
Pop-Location
```

Gradle Wrapper 8.11.1 / AGP 8.9.1 / Kotlin 2.0.0. APKs are in `$a/android/app/build/outputs/apk/release/`; successful build log is `$a/android/build-stock-refresh.log`. Existing Gradle cache initially returned missing AndroidX artifacts even though `curl` reached Google Maven and some content was on disk. `--refresh-dependencies` resolved it without repository changes. A later offline cache-mirror check was incremental and not the source of the measured artifacts. AGP warned that it could not strip the three libraries and packaged them unchanged, verified against the AAR.

Use `inspect-android-artifact.py` in this directory on the resulting APKs to reproduce the size and native ZIP measurements. The archived November stock APKs in the source checkout were 45,646,519 / 53,314,494 bytes. Comparing APK entries for both requested ABIs showed the sole content difference was CRLF vs LF in `assets/radios.json` (fresh archive CRLF, 942 bytes; old checkout LF, 900 bytes), so native totals are unchanged. Signing keys, toolchains, resource line endings, and alignment can affect exact APK bytes. These are local APK file sizes, not Play download or installed storage, and no install, device performance, or playback was tested.
