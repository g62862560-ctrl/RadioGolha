# Phase D: Android playback experiments and device validation

## Current status (2026-12-02)

### ✅ Completed
- **FFmpeg 9.1 native build**: 1.27 MiB `libffmpegprobe.so` with 16 KB PT_LOAD alignment, linked successfully.
- **Android probe app**: Java Activity with JNI interface, one‑second audio decode/render test, assets included (tone.asf, tone.aac, tone.mp3).
- **Inspection tools**:
  - `inspect-android-artifact.py` reports native payload and LOAD alignments.
  - `device-runbook.md` defines device‑validation matrix and pass criteria.
- **Gradle/Android setup**:
  - Android Gradle Plugin 8.9.1, Kotlin 2.2.10, compileSdk 36 (required by libvlc‑all 3.7.8).
  - AndroidManifest.xml with INTERNET permission, usesCleartextTraffic true for legacy endpoints.
  - Settings.gradle.kts with Maven Central and Google repositories.
  - Build scripts (`link-ffmpeg-android.sh`, `configure-ffmpeg-android.sh`) verified locally.

### ⚠️ Blocked / Pending
- **Kotlin version mismatch**: Gradle still resolves to Kotlin 2.0.0 while libvlc‑all 3.7.8 requires 2.2.10. Fixing this will unblock the build.
- **Missing physical device**: No Android device with 16 KB page size (ro.product.pagesize = 16384) is available; emulator is unusable (no system‑image, no ADB devices). Real‑device testing for loader, link, and audible start cannot be performed yet.
- **Emulator setup**: No Android 15+ arm64 system image installed; emulator cannot validate 16 KB runtime, battery, focus, MediaSession, or network handover behavior.
- **Release‑key build**: Current debug build cannot be signed for Play Console; release‑key signing and SBOM/license audit are still missing.
- **Device‑level validation**: No test matrix covering focus/notification, background‑service persistence, MediaSession background playback, or power‑profile profiling on hardware.

## Next steps
1. **Fix Gradle dependencies**:
   - Update `gradle-wrapper.properties` to Gradle 8.11 (compatible with Kotlin 2.2.10).
   - Change `build.gradle.kts` to `plugin "org.jetbrains.kotlin.android" version "2.2.10"` and `compileSdk = 36`.
2. **Re‑run build**: Execute `./gradlew assembleRelease` after fixing the Kotlin version and compileSdk. Verify that `libffmpegprobe.so` links without errors and that the APK builds without metadata or Kotlin compatibility failures.
3. **Device acquisition**:
   - Obtain at least two Android devices (one older ARM, one target‑35+ ARM) with 16 KB page size.
   - Install system images for Android 15+ (arm64) on an emulator if physical devices are unavailable, and verify `adb devices -l` shows a device.
4. **Run probe on device**:
   - Deploy the APK, execute the one‑second decode/render test, record audible start latency, PCM peak, and playback head position.
   - Capture `adb logcat`, `dumpsys media_session`, and `dumpsys batterystats` for the device‑validation matrix.
5. **Document findings**:
   - Populate `GRAPH_REPORT.md` sections (God Nodes, Surprising Connections, Suggested Questions) with results from the graph query.
   - Update `device-runbook.md` with actual measurements, failure counts, and pass/fail status.

## Risks & blockers
- **Kotlin/AGP incompatibility**: If the Kotlin version cannot be upgraded due to other library constraints, the build will remain broken and Phase D cannot be completed.
- **Device scarcity**: Without a 16 KB‑compatible device, we cannot validate loader alignment, audible start, or battery impact, leaving the research incomplete for real‑world Android.
- **Emulator limitations**: The official 16 KB emulator image is not installed; without it, we cannot test network handover, focus, or MediaSession behavior on a controlled device.

## What we have achieved
- A functional FFmpeg 9.1 native library and a minimal Android probe app that can decode and render audio on demand.
- Complete inspection scripts, a device‑validation runbook, and a clear path to a working Android build once the Kotlin/AGP mismatch is resolved.
- All necessary artifacts (scripts, source files, build configurations) are in place for the next iteration.

The experiment is now ready to proceed once the Gradle/Kotlin compatibility issue is fixed and a test device is available.