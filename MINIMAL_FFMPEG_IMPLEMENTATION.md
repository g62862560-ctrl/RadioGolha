# RadioGolha: minimal FFmpeg Windows prototype

## خلاصهٔ اجرایی

نمونهٔ مستقل ویندوز با همان ساختار C# و WinForms، بدون استفاده از LibVLC، ساخته شد. هر هشت ایستگاه با نشانی‌های اصلی در برنامه پخش شدند. خروجی غیرصفر WASAPI به فرایند خود برنامه منتسب شد؛ بنابراین نتیجه صرفاً رمزگشایی PCM نیست. در ۱۰۰ چرخهٔ تعویض و توقف نسخهٔ قابل‌حمل هنگام انتظار پاسخ سرور، کندترین توقف ۸۵ میلی‌ثانیه بود. پس از برقراری دوبارهٔ اتصال در آزمون محلی، پخش در حدود ۲٫۲ ثانیه از سر گرفته شد. نسخهٔ قابل‌حمل، ‎.NET‎ و FFmpeg را همراه دارد. هنوز آزمون هشت‌ساعته و آزمون روی ویندوز تمیز بدون VLC انجام نشده‌اند؛ جایگزینی LibVLC در نسخهٔ اصلی فعلاً توصیه نمی‌شود. شاخهٔ اصلی و برنامهٔ اندروید دست‌نخورده‌اند.

## Run and reproduce

- App: [`experiments/minimal-ffmpeg-winforms`](experiments/minimal-ffmpeg-winforms/). Run `RadioGolha.Ffmpeg.WinForms.exe` with its audited `ffmpeg.exe` sidecar in the same folder. No installed .NET runtime or VLC is required by the package; normal use does not require installing a service or writing to the application folder.
- Build, source, and third-party notices: [`experiments/minimal-ffmpeg-packaging`](experiments/minimal-ffmpeg-packaging/). The audited CLI is 1,972,736 bytes. Its LGPL source archive and build recipe ship alongside the executable in `ThirdParty/`. Do not substitute arbitrary binaries. Further codec removal is not recommended before broader station coverage; the runtime input allowlists disallow `file` and `pipe` even though the build includes them.
- Start with a snapshot of the existing user’s last URL, stations, and autoplay settings; the prototype writes only to `%LOCALAPPDATA%\RadioGolha.FfmpegExperiment`. Subsequent changes to either profile do not sync. Station import, add/remove, favorites, volume, and autoplay keep their existing WinForms workflow. The optional **Open in VLC** button is deliberately absent. General media-file/playlist playback and ICY now-playing title display are not parity claims.
- The decoder is a supervised process. WASAPI renders bounded 48 kHz, stereo PCM, with live volume, rendered-audio detection and listening time. Network operations stay off the UI thread; switching awaits cancellation and cleanup before starting another decoder. Reconnection backoff is bounded. Golha’s exact MMS input maps to its verified MMSH/MMST routes only; arbitrary legacy `mms://` URLs are rejected rather than silently rewritten. Uncredentialed HTTP, HTTPS, explicit MMST and MMSH are supported; see engine notes for redirect restrictions. This is a desktop radio client, not a network sandbox: do not import station lists from untrusted sources. TLS/redirect security and private-network access require separate release review.

## Complete-app test on Windows 10 Pro 22H2 (19045)

The automated driver operates the real Play/Stop controls and checks nonzero WASAPI session peaks attributed to the WinForms PID. The self-contained Release ZIP was extracted into a folder with spaces and launched from a different working directory. Results for its WinForms PID 12844:

| Preset | First attributable audio | Stop |
|---|---:|---:|
| Radio Golha | 1,965 ms | 72 ms |
| Iran International | 2,420 ms | 68 ms |
| Radio Farda | 2,889 ms | 63 ms |
| Radio Navahang | 2,003 ms | 64 ms |
| Radio Simorgh | 2,516 ms | 60 ms |
| Radio Yar | 1,354 ms | 61 ms |
| Radio Gachsaran | 1,875 ms | 69 ms |
| Radio Sarcheshme | 1,320 ms | 69 ms |

The first post-extraction window discovery took 5,393 ms (single observation; not a controlled cold-start benchmark). An earlier framework-dependent run passed the same eight stations. Invalid `file:` input did not launch a decoder. In 100 cycles the driver switched between two endpoints withholding headers, then stopped immediately after the second decoder launch. The window processed each control message within one second; all 200 cycle decoders had matching reap events and had exited when checked through Windows process handles. Maximum Stop was **85 ms** (149 ms on the earlier run). This is blocked-open stress, not 100 rendered-to-rendered transitions or a memory soak. In the local interruption test, the server closed the active stream, rejected reconnects with HTTP 503, and restored service; PID-attributed audio returned **2,184 ms** after restoration without clicking Play again.

```powershell
python experiments/minimal-ffmpeg-winforms/test_winforms.py PATH_TO_EXE --cycles 100 --recovery-mp3 PATH_TO_TONE_MP3
python experiments/minimal-ffmpeg-winforms/test_winforms.py PATH_TO_EXE --url https://example.invalid/replace-with-test-stream --soak-seconds 28800 --results soak.json
```

The soak command needs an approved live stream and an uninterrupted, awake Windows audio session. Use a disposable user profile/VM for clean-machine testing. Disconnecting the whole host’s network would also disconnect this work session; the local fixture separately tests loss and restoration of the server connection, not NIC/DNS/Wi-Fi handover.

## Package comparison

Both are Release, self-contained, untrimmed Windows x64 WinForms folders. The LibVLC package includes the native core and plugin tree needed by the app; the FFmpeg package includes its corresponding source and notices. This is a footprint comparison, not a claim that the LibVLC baseline folder is a distributable product.

| Metric | LibVLC baseline | FFmpeg prototype |
|---|---:|---:|
| Folder, logical bytes | 300,635,791 | 166,631,085 |
| Extracted file allocation estimate, bytes | 301,809,664 | 167,137,280 |
| Compressed ZIP, bytes | 134,620,930 | 80,083,602 |

Tested portable ZIP SHA-256: `1555085B673B5A77182E1DD28CA934FFCED6632CE8312B09F2E8ED4F418770E8`.

Allocation estimate rounds each file to the host’s 4,096-byte NTFS cluster; excludes metadata and does not model filesystem compression or resident small files. The ZIP is about 40.5% smaller than the comparable app-plus-LibVLC bundle, but larger than the stock application EXE by itself (which excludes VLC).

The Windows desktop runtime dominates the remaining size. Keep the folder and replaceable FFmpeg sidecar as the default. Single-file managed bundling would still need the sidecar or add extraction and licensing/replacement complexity; no single-file timing is claimed. WASAPI peaks establish audio output, not perceptual equivalence.
### Full WinForms performance smoke

Three controlled MP3 trials with an external WASAPI PID observer on an interim self-contained FFmpeg build: median visible window **348 ms**, launch-to-audio **1,764 ms**, Play-to-audio **1,437 ms**, CPU **3.42% of one logical core**, working set **69.68 MiB**, private memory **21.92 MiB** including the decoder. All three rendered and closed cleanly. The production WinForms baseline writes directly to the active Windows profile; the runner refused to launch it because existing settings were present. There was no disposable Windows login or VM, so there is no matched LibVLC runtime result. See the [benchmark protocol and raw trial summaries](experiments/minimal-ffmpeg-benchmark/README.md).

Maintenance differs: FFmpeg reduces native binary scope and ships as a replaceable child process, but RadioGolha would own decoder supervision, retries, redirect policy, WASAPI buffering, and codec regression coverage. LibVLC carries more native code and plugins but provides a mature integrated player. Size alone does not settle that trade-off.

## Release decision

**Keep LibVLC in production.** This is a working candidate, not an approved replacement. Require a clean Windows 10/11 test without VLC or .NET installed, an eight-hour rendered soak with process-tree memory/CPU, real network interruption and recovery, representative user streams, and an audio quality / volume comparison. Dedicated fixtures should also establish separate explicit MMST/MMSH and ICY behavior and characterize the TLS redirect policy before replacing a mature engine. The local host already has VLC 3.0.24 and .NET; there is no clean test image in this session. No production source, Android application, merge, or release deployment is part of this experiment.
