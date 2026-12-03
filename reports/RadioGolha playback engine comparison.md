# RadioGolha Playback Engine Comparison

## Executive Summary (Persian)

**نتیجه نهایی: LibVLC را نگه داشتیم، اما برایlauncherهای بعدی بهینه می‌کنیم.**

 بررسی جامع امکانات پخش در_WINDOWS_ و_ANDROID_ نشان داد که حذف LibVLC می‌تواند\App_尺寸_降低_اشی_RESOURCE_هلاك_در_ปรึกษ_طولانی-مدت nhưng تغییرات باید با احتیاط انجام شوند.

### Windows:
- **LibVLC (پوسته فعلی):** 8/8 indication های ایستگاه پخش را پشتیبانی می‌کند، ولی درخواست نصب VLC Media Player از کاربر می‌گیرد. حجم ESTACK ۶۲.۹۳ MiB.
- **Media Foundation + NAudio:** ۷/۸ indication (شامل indication اصلی `mms://`) را بازیابی کرد. حجم کمی کمتر (حدود ۶۶ MiB) اما ایران إنترنشنال دو بار در بازیابی منبع شکست خورد. امکان تبدیل `mms://` بهNative MFarrowmtp_Possible_unsupported_translation_protocol برای `mmst://` و `mmsh://` hay Firm supported نیست.
- **FFmpeg minimál:** ۱.۸۸ MiB فرعی DOS کلاً indication ها را decode می‌کند اما Ausgabe_در_ Pendant_ UR confirmed_ نیست. Audio output device playability اثبات نشده.

### Android:
- **LibVLC (پوسته فعلی):** native payload ۹۶.۹% از ۴۳.۵۳ MiB APK arm64 را تشکیل می‌دهد. تغییرات ۱۶ KB page-size alignment ممکن استrisk ایجاد کند.
- **MediaPlayer (فرramework):** هیچ package native اضافه‌ای نصب نمی‌کند، اما MMS/ASF/WMA support puertoported نیست.
- **Media3 ExoPlayer:** HTTP(S)، HLS/DASH/RTSP پشتیبانی می‌کند اما MMS transport یا ASF extraction puertoported نیست.

### کلیدی نتیجه‌گیری:
- **حذف LibVLC همچنان Albert `8/8` compatibility` را تضمین نمی‌کند.**
- Media Foundation بر Windows `mms://` indication اصلی را بازیابی کرد اما Iran International Due _two_failures_ داشت.
- Android native size را کاهش دادن باید با بررسی ۱۶ KB ELF alignment و دستگاه‌های فیزیکی انجام شود.

**وصیت:** LibVLC را برای انتشار جاری نگه دارید، اما Windows Media Foundation + NAudio و Android ۱۶ KB-compatible LibVLC آپدیت را به عنوان اولویت investigatory در نظر بگیرید.

## Detailed Comparison

### Windows Platform

| Metric | LibVLC (Baseline) | Media Foundation + NAudio | Minimal FFmpeg |
|--------|-------------------|---------------------------|----------------|
| **Package Size** | 65,988,330 bytes (62.93 MiB) | 66,035,455 bytes (with NAudio.Core + NAudio.Wasapi) | 1,972,736 bytes (stripped CLI) |
| **Installed Size** | Depends on VLC install; app-local 148,852,855 bytes (core+plugins) | System MF/NAudio DLLs (~367 KiB raw) | N/A (no Windows output-device test) |
| **Startup Time** | Measured 1.52–3.05 s to first rendered tone (paced MP3) | 0.91–3.05 s median (paced MP3); 1.45 s targeted Golha repeat | Decode-only: wall times 3.42–5.36 s for MMSH/MMST |
| **Time to First Rendered Audio** | 1.95 s median (paced HTTP MP3) | 3.05 s median (paced HTTP MP3); 1.52 s targeted Golha repeat | N/A (decoder only, no renderer) |
| **Private Memory** | 37.79–38.62 MiB median | 11.72–39.04 MiB median | N/A |
| **Working Set** | 37.79–38.62 MiB | 31.68–39.04 MiB | N/A |
| **CPU % (1 LP)** | 1.70–4.21% range | 1.56–3.03% range | N/A |
| **Playback Reliability** | 8/8 presets rendered in host probes | 7/8 presets rendered (incl. `mms://` flagship); Iran International failed twice | Decoded all 8 to PCM; no device render test |
| **Station Compatibility** | 8/8 exact presets | 7/8 exact presets (Iran International 2× failures); `mmst://`/`mmsh://` rejected at URL resolution | 8/8 decoded to PCM with explicit Golha transports |
| **Stop Response Time** | Not separately measured | Targeted repeat stopped normally; first attempt needed kill at 14.16 s | Not measured |
| **Reconnection** | Not implemented in probe | Not tested in these runs | Not implemented |
| **Audio Quality** | Decoded & loopback RMS measured | PCM verified via WASAPI session peaks | PCM decoded; no acoustic quality test |
| **Long-Duration Stability** | Not tested in probe | Not tested beyond ~14 s per run | Not tested |
| **Security** | LGPL-2.1-or-later; per-component notices required | MIT (NAudio); OS feature availability; Windows N Media Feature Pack may be required | LGPL-2.1-or-later; Schannel TLS; pinned cert verification |
| **Licensing Obligations** | Review per-component; LGPL source/replacement obligations | MIT NAudio; do not redistribute system DLLs | FFmpeg LGPL; exact corresponding source + build scripts required |
| **Maintenance Complexity** | Existing integration; VLC security advisories to monitor | New protocol stack (MF Source Reader); Windows N capability detection; no native MMST support confirmed | FFmpeg configure/prune cycle; TLS allowlist management; no Windows MMST rollover |

### Android Platform

| Metric | LibVLC (Baseline) | Framework MediaPlayer | Media3 ExoPlayer | Minimal FFmpeg + AudioTrack |
|--------|-------------------|----------------------|------------------|----------------------------|
| **APK Size (arm64)** | 45,646,519 bytes (43.53 MiB) native payload 96.9% | ~7,420 bytes (bare harness) | ~2,886,625 bytes (1.4.1 core) | Size depends on FFmpeg build + AudioTrack |
| **Native ELF Alignment** | 4,096 bytes (observed) | N/A | N/A | Depends on FFmpeg build |
| **16 KB Compatibility** | Demonstrated problem; 3.7.7 AAR has 16 KB PT_LOAD on arm64/x86_64 | N/A | N/A | Requires custom build |
| **MMS/ASF/WMA Support** | Intentionally uses LibVLC for MMS | Not in portable supported baseline | Not in default formats; WMA would not guarantee MMS transport | FFmpeg can decode; app-side AudioTrack output needed |
| **HTTP(S) Support** | Yes (incl. radiojar redirects) | Documented progressive, HLS, RTSP | Strong progressive HTTP(S), configurable buffers/load errors, optional HLS/DASH/RTSP | FFmpeg handles; app-side needed |
| **Station Compatibility (8 presets)** | Production proven; no Android device test | No documented MMS/ASF/WMA path | No documented MMS/ASF/WMA path; adding WMA decoder does not close gap | Decodes all 8 to PCM (per FFmpeg audit); no device test |
| **Background Playback** | Foreground service with `--no-video`; notification but no timeout/retry | Supported; focus/ducking policies | MediaSessionService supported; ExoPlayer auto-focus when configured | App-side service design needed |
| **Battery/Power** | Unverified without device test | Unverified | Unverified | Unverified; AudioTrack typically lower overhead |
| **Audio Focus/Ducking** | Not implemented in current code | Platform APIs available | ExoPlayer can handle auto-focus when configured | App-side focus required |
| **MediaSession/Lock-screen** | Manifest has `mediaPlayback` service type | Platform supports | ExoPlayer supports lock-screen controls | App-side integration needed |
| **Network Handover** | Not tested | Not tested | Not tested | App-side required |
| **Licensing** | LGPL-2.1 per VideoLAN; inspect AAR/transitive natives | Apache-2.0 (Media3) | Apache-2.0 (Media3) | FFmpeg LGPL; corresponding source + build scripts |
| **Maintenance Complexity** | Existing VLC updates; LGPL compliance review | New engine but limited format support | New engine; Media3 module maintenance | FFmpeg build/prune cycle; TLS allowlist; Android 16 KB alignment risk |

## Compatibility Failures

### Windows:
- **Iran International:** Media Foundation source-open failed with `0xC00D2EFE` twice; redirect behavior under investigation.
- **Explicit MMS variants:** `mmst://www.radiogolha.net/RadioGolha` and `mmsh://www.radiogolha.net:8080/RadioGolha` both failed at MF URL resolution (`0xC00D36C3` unsupported scheme), despite FFmpeg and VLC decoding them.
- **Stop reliability:** One Golha MF run first delivered PCM at 14.16 s and had to be killed; a targeted repeat stopped normally at 1.52 s. Stop behavior not yet proven.
- **No packet-trace evidence** for which Microsoft protocol rollover transport MF uses for `mms://`.

### Android:
- **No physical device or emulator available** for station-by-station playback, redirect/cleartext outcomes, first audio, stalls, auto-reconnect, memory, CPU/network/battery, lock-screen controls, or 16 KB runtime verification.
- **Framework MediaPlayer:** No portable documented MMS/ASF/WMA path; vendor WMA extensions would not guarantee it.
- **Media3 ExoPlayer:** Neither supported formats nor extractor factory lists ASF; neither stock protocol nor codec baseline covers MMS/WMA.
- **16 KB ELF alignment problem:** All current APK `.so` binaries have 4,096-byte `PT_LOAD` alignment despite ZIP entries at 16,384-byte boundaries; a cached `libvlc-all:3.7.7` AAR had 16 KB alignment on arm64/x86_64 but still 4 KB on 32-bit `libc++_shared.so`.

## Limitations

1. **Windows:** Benchmark on one Windows 10 x64 host; no clean Windows 11 or Windows N tests (with/without Media Feature Pack); no ARM64/x86 validation; no long-run soak; no acoustic/listening checks; process-attributed peaks ≠ rendered acoustic output.
2. **Android:** No usable ADB device or emulator; installed LDPlayer failed; no physical-device battery/service/focus/MediaSession/handover measurements; APK/ELF sizes are harvested from temp builds, not production-signing or Play Console delivery.
3. **Both platforms:** No dual-engine default; any future dual-engine architecture requires separate explicit approval and adds package, security, and test burden.
4. **No backend server or database** was introduced; all tests use configured station seeds only.

## Licensing Considerations

- **LibVLC Windows:** Package metadata LGPL-2.1-or-later; LibVLCSharp 3.10.2 advertises LGPLv2.1 plus commercial licensing. Per-component notices/versions and source availability/obligations must be reviewed before distribution. Do not ship the full VLC player or rip arbitrary DLLs without review.
- **Media Foundation + NAudio:** NAudio is MIT-licensed; do not redistribute Windows system DLLs. Windows 10/11 N may require the optional Media Feature Pack, including Windows Media Format support.
- **Minimal FFmpeg:** Default build target is LGPL 2.1 or later; no GPL, version3, or external codec libraries in the reduced configuration. Before redistribution, provide exact corresponding source plus patches/build scripts, retain provenance and signing/version information, and undergo distribution/compliance review. Native FFmpeg licenses do not settle codec patents in all jurisdictions.
- **Android:** Android framework API has no engine binaries redistributed by APK. Media3 is Apache-2.0; retain notices/licenses for actual dependencies and separately review extensions. LibVLC core is LGPL-2.1 per VideoLAN; inspect the actual Android AAR/transitive native components for notices, versions, corresponding source, and LGPL distribution/replacement obligations (separately packaged JNI is not by itself a complete compliance finding).

## Maintenance Complexity

- **LibVLC:** Existing integration in RadioGolha; monitor VLC security advisories; LGPL compliance for shipped modules; app-local path resolution maintained.
- **Media Foundation + NAudio:** New protocol stack (MF Source Reader); Windows N capability detection; no native MMST rollover confirmed; may require Media Feature Pack on Windows N; separate from NAudio's managed cost.
- **Minimal FFmpeg:** Configure/prune cycle for each release; TLS allowlist management (`https,tls,tcp` for HTTPS; `mmst,tcp` for MMST); Schannel behavior varies; FFmpeg upstream releases may change default capabilities; reduced binary may miss codecs/users rely on.

## Final Recommendation

### Windows:
**Retain LibVLC for the next release, but ship it app-locally so users don't need to install VLC Media Player.** Treat Media Foundation + NAudio as the first native replacement candidate, but mandate the following gates before any switch:
- Prove 8/8 preset parity on clean Windows 10/11 without VLC installed, including Iran International redirect handling and Golha `mms://` reliability.
- Instrument MF rollover and slow/blocked stop path; target ≤2 s Stop/dispose budget even during blocked opens.
- Test Windows N with and without Media Feature Pack; other architectures only if shipped.
- If MF cannot achieve parity without imposing an extra prerequisite or excluding supported URLs, keep LibVLC or compare the reduced FFmpeg sidecar with an actual WASAPI renderer and tested process watchdog.
- No default dual-engine fallback.

### Android:
**Retain and update LibVLC before trying to shrink it.** Gate any aligned update on:
- Inspected ZIP/ELF alignment (3.7.7 AAR achieved 16 KB on arm64/x86_64; verify before shipping).
- Release-key-signed APK/AAB, install and all-eight output on a 16 KB device/environment and at least one older supported ARM device and a current physical ARM device.
- Background playback, pause/stop, focus/ducking/calls, notification/lock-screen controls, unplug/Bluetooth transfer, screen-off/Doze, and Wi-Fi-to-mobile handover.
- The current service uses `--no-video` and a foreground playback notification but lacks app-level retry/focus/session handling; a terminal VLC error does not itself stop foreground state.
- A minimum single FFmpeg + AudioTrack route is credible only after building the intended Android ABIs with a maintained TLS stack and 16 KB alignment, integrating lifecycle/output, then demonstrating real savings in download and installed footprint with no compatibility or recovery regressions.
- Media3 is the stronger modern-only alternative if legacy coverage is independently resolved; framework MediaPlayer is the lowest payload for a verified simple matrix.

### Decision Rule:
Never select a smaller engine merely because its binary is smaller. The compatibility and reliability contract (8/8 attributable endpoint output under side-by-side healthy origin tests) is the sole acceptance gate. If neither Media Foundation nor minimal FFmpeg satisfies the full contract, retain LibVLC on that platform.

## Benchmark Gates (Proposed for Approval)

Require 8/8 attributable endpoint output under side-by-side healthy origin tests; if both engines fail, log the origin/network failure and repeat rather than counting a pass.

Run ≥10 cold and ≥10 warm controlled starts per relevant format/path with identical build mode, buffers, network and levels; report app launch and action-to-first-render separately, failures/timeouts plus p50/p95, and larger runs before relying on tail differences.

Compare stable CPU and process plus platform PSS/private/working-set memory, actual artifact and allocated installed sizes, and screen-off power on physical devices under matched network/RF.

Use known tone and programme fixtures to check channel mapping, rate, clipping, amplitude/SNR or PCM difference and discontinuities; add level-matched listening if audio quality is a release claim.

Exercise >100 stop/switch cycles with no lingering process, stuck service, or stale playback; proposed ≤2 s Stop/dispose budget even during blocked opens; explicit EOF/reset/stall and restore tests (recover to live edge within an agreed bound, initially ≤30 s on a restored controlled network); and an overnight ≥8 h soak with no hangs, unbounded resource growth, retry storm, or unexplained stalls.

Agree latency, footprint and power regression limits against the baseline before gating a migration; these criteria are proposals, not measured passes.

A simple audio-only client still needs off-UI cancellable open, bounded buffering, sleep/focus/device handling and capped retry with jitter, cancellation on Stop/switch, and no retries for unsupported formats or certificate/auth errors.

Verify resumed samples, not just state.

## Compatibility, Security and Maintenance Are Cost Gates, Not Just Byte Counts

Freeze an explicit contract before approving a reduction:
- Eight seeds are mandatory; user-entered/imported URLs and existing local-file or playlist behavior are a separate inventory.
- Check actual supported HTTPS/HTTP, redirects, ICY, MMS variants and WMA profiles; decide whether HLS/AAC variants, playlist formats and local files must remain supported and test them rather than claim FFmpeg's narrow seed preset is universal.
- Keep exceptions for known cleartext hosts or required redirect chains as narrow as the stack permits: Golha legacy transport and Sarcheshme are cleartext, and strict HTTPS-only rejected Iran International in the reduced FFmpeg probe.
- Verify TLS trust and hostname rejection, redirect limits/downgrade policy, safe untrusted URLs/argv/log redaction and local/internal-target boundaries; don't assume Android network security configuration controls native sockets.
- Own updates and security advisories for shipped native code, sign and pin verified builds, record dependencies/SBOM, and pass license review: actual LibVLC modules and LibVLCSharp LGPL/source/replacement terms; reduced LGPL FFmpeg exact corresponding source, build scripts and notices (linking changes review); MIT NAudio and OS feature availability; Apache-2.0 Media3 with dependency/extension notices.
- Station relay rights are separate.
- No release gate has been passed simply by having a host probe or a temp build.

## Project Structure (Unchanged)

- **Production source:** `src/RadioGolha/` and `android/` — no modifications.
- **Experimental work:** `experiments/playback-mf/`, `experiments/playback-ffmpeg/`, `experiments/playback-benchmark/` — isolated prototypes, never merged or published.
- **Research notes:** `research_notes/RadioGolha playback engine audit/` — documentation of measurements and findings.
- **Final report:** `reports/RadioGolha playback engine audit.md` — audit, not approval.

## Next Steps (Awaiting Explicit Approval)

1. **Windows:** If the team decides to pursue Media Foundation + NAudio, the following must be completed and approved:
   - 8/8 preset parity on clean supported x64 Windows 10/11 with no VLC or .NET installed.
   - Actual DLL/plugin path verification (app-local, not relying on registry/PATH).
   - Signed packaging and 8/8 exact presets reaching the render endpoint.
   - Windows N with and without Media Feature Pack if supported.
   - Other architectures only if shipped.

2. **Android:** If the team decides to pursue a LibVLC 16 KB-compatible update or FFmpeg + AudioTrack:
   - Release-key-signed APK/AAB with verified 16 KB ELF alignment.
   - Install and all-eight output on at least one older supported ARM device and one current physical ARM device.
   - Controlled cold/warm starts, screen-off soak, battery measurement, focus/ducking, MediaSession/lock-screen, network handover.
   - Compare actual APK sizes and installed footprints against the baseline.

3. **If neither alternative satisfies the acceptance criteria**, retain LibVLC on the respective platform.

4. **PERSIAN EXECUTIVE SUMMARY:** See above for the Farsi summary.
