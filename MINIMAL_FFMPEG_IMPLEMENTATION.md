# RadioGolha: minimal FFmpeg Windows prototype

## خلاصهٔ اجرایی

نمونهٔ مستقل ویندوز RadioGolha با همان ساختار C# و WinForms و بدون LibVLC، با موتور FFmpeg و WASAPI ساخته و آزمایش شد. هر ۸ ایستگاه با نشانی‌های اصلی پخش شدند و خروجی صوتی WASAPI به فرایند برنامه منتسب شد (نتیجه صرفاً رمزگشایی PCM نیست). در ۱۰۰ چرخهٔ تعویض و توقف هنگام انتظار پاسخ سرور، کندترین توقف ۸۵ میلی‌ثانیه بود و هر ۲۰۰ decoder خاتمه یافت. در ۱۰۰ تعویض صتا-به-صتا روی MP3/AAC محلی، هر decoder جدیدRender شد و decoder قبلی قبل از راه‌اندازی بعدی خاتمه یافت. پس از قطع و اتصال سرور محلی، صدا ۲٫۱۸ ثانیه پس از بازگشت سرور برگشت. نسخهٔ قابل‌حمل، دات‌نت و FFmpeg را همراه دارد (فولدر ZIP ۸۰٫۱ مگابایت؛ نسخه فشرده ۷۴٫۳ مگابایت با اجراِ اولیئ کندتر). آزمون هشت‌ساعته، ویندوز تمیز بدون VLC/.NET، قطع شبکه واقعی، کیفیت صدا و حجم هنوز انجام نشده‌اند؛ جایگزینی LibVLC در نسخه اصلی فعلاً توصیه نمی‌شود. شاخه اصلی و برنامه اندروید دست‌نخورده‌اند.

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

## Package analysis: why ~166 MB when FFmpeg is 1.88 MiB

The FFmpeg binary itself is 1,972,736 bytes (~1.88 MiB), about 1.2% of the folder. The complete portable folder is ~166 MB because the .NET 8 Windows desktop runtime is self-contained: it bundles `coreclr.dll`, the framework libraries, `System.Windows.Forms.dll`, NAudio, the CoreAudioApi interop, the app EXE (~152 KB), and related dependencies. The runtime is the dominant contributor; FFmpeg is a small sidecar.

Three Release, self-contained, untrimmed Windows x64 WinForms layouts were built with `Publish-Portable.ps1`. All include the audited FFmpeg 9.1 sidecar, its pinned source archive and build recipe under `ThirdParty/`, LGPL/NAudio notices, and the app source under `Source/`:

| Layout | Folder, logical bytes | Compressed ZIP, bytes | ZIP SHA-256 | First launch | Repeat launch |
|---|---:|---:|---:|---:|---:|
| Folder | 166,702,620 | 80,107,655 | `AC38E101…52720` | 788 ms | ~241 ms |
| SingleFile | 160,214,742 | 76,316,786 | `4671DB52…E5E3` | 1,557 ms | ~262 ms |
| SingleFileCompressed | 80,813,640 | 74,265,368 | `D5A6F932…379A` | 1,886 ms | ~397 ms |

Single-file modes embed managed assemblies in one EXE but FFmpeg must remain loose next to it; compressed mode shrinks the ZIP ~5% more than Folder but costs ~8 MB one-time bundle extraction on first launch and ~150 ms steady-state startup. Folder is fastest and simplest; SingleFileCompressed is best only when download size dominates and the slower first launch is acceptable.

Tested portable ZIP SHA-256 (Folder layout): `AC38E101ADF6B597FC008B51112FE46C2C78B36F4DA6A3AF5ADCBFC227852720`. The Folder EXE and DLLs are byte-identical to the playback-tested build; only source/notice files were added to the ZIP.

Allocation estimate rounds each file to the host’s 4,096-byte NTFS cluster; excludes metadata and does not model filesystem compression or resident small files. The Folder ZIP is about 40.5% smaller than the comparable app-plus-LibVLC bundle (80,107,655 vs 134,620,930 bytes), but larger than the stock application EXE by itself (which excludes VLC).

Safe removals considered and rejected: trimming (unsupported with WinForms reflection-based layout), removing FFmpeg source/notices (LGPL redistribution requirement), removing the sidecar (no replacement decoder). Debug symbols are already disabled (`DebugType=None`); the loose-file layout already excludes `bin`/`obj` and local profiles.

Keep the Folder layout as the default: fastest startup, simplest debugging, fully playback-tested (8/8 stations, 100 blocked cycles, local recovery). Use `Publish-Portable.ps1 -Layout SingleFileCompressed` only when download size dominates and the slower first launch is acceptable.
### Full WinForms performance smoke

Three controlled MP3 trials with an external WASAPI PID observer on an interim self-contained FFmpeg build: median visible window **348 ms**, launch-to-audio **1,764 ms**, Play-to-audio **1,437 ms**, CPU **3.42% of one logical core**, working set **69.68 MiB**, private memory **21.92 MiB** including the decoder. All three rendered and closed cleanly. The production WinForms baseline writes directly to the active Windows profile; the runner refused to launch it because existing settings were present. There was no disposable Windows login or VM, so there is no matched LibVLC runtime result. See the [benchmark protocol and raw trial summaries](experiments/minimal-ffmpeg-benchmark/README.md).

Maintenance differs: FFmpeg reduces native binary scope and ships as a replaceable child process, but RadioGolha would own decoder supervision, retries, redirect policy, WASAPI buffering, and codec regression coverage. LibVLC carries more native code and plugins but provides a mature integrated player. Size alone does not settle that trade-off.

## Release decision

**Keep LibVLC in production.** This is a working candidate, not an approved replacement.

### Completed qualification

- **8/8 exact presets** rendered with nonzero WASAPI peaks attributed to the WinForms PID on the extracted portable ZIP (Folder layout).
- **100 blocked switch/stop cycles** on a local fixture: all 200 decoders launched, reaped, and OS-exited; no overlapping decoder processes; max Stop **85 ms**.
- **100 rendered-to-rendered transitions** on a controlled localhost MP3/AAC pair: each new decoder re-rendered with advancing position and nonzero meter peaks; each prior decoder confirmed OS-exited before the next launch; median switch confirmation ~358 ms. Live preset sequence (Iran International → Radio Farda → Radio Navahang) also rendered cleanly; app exit code 0, zero surviving PIDs.
- **Local connection loss and recovery**: server closed the active stream, rejected reconnects with HTTP 503, then restored; PID-attributed audio returned **2,184 ms** after restoration without clicking Play again.
- **Invalid `file:` input** did not launch the decoder; UI reported invalid URL.
- **Footprint**: Folder ZIP **80,107,655 bytes** (~40.5% smaller than the LibVLC baseline ZIP of 134,620,930 bytes). SingleFileCompressed ZIP **74,265,368 bytes** available via `-Layout SingleFileCompressed` with slower startup (~400 ms vs ~241 ms repeats) and first-launch bundle extraction (~8 MB).

### Gates still open (do not claim as passed)

- **Eight-hour rendered soak** with process-tree CPU/memory: not run; requires an uninterrupted, awake Windows audio session. A shorter `--soak-seconds` smoke is available via `test_winforms.py --soak-seconds`.
- **Clean Windows 10/11 without VLC or .NET**: no clean VM or disposable login available in this session. See `experiments/minimal-ffmpeg-qualification/CLEAN_MACHINE.md` for the runbook.
- **Real NIC disconnection / network switching**: host has one physical Ethernet adapter; disconnecting it would sever this session. Local HTTP loss/restore was tested, but not physical network handover.
- **100 live preset transitions** (not just the controlled pair): covered 3 live presets in sequence; full 8-station × 100 not completed.
- **Audio quality and volume behavior**: perceptual comparison and WinForms volume verification not completed.
- **Clean-machine playback**: not performed on a machine without installed .NET/VLC.
- **Perceptual audio quality, ICY title display, installed disk allocation, single-file playback timing**: not established.

### Prerequisites before replacing LibVLC

Clean Windows 10/11 playback without VLC or .NET installed, eight-hour rendered soak with process-tree telemetry, real network interruption and recovery, representative user-added stations, audio quality/volume comparison, separate explicit MMST/MMSH and ICY behavior, and TLS redirect policy characterization. No production source, Android application, merge, or release deployment is part of this experiment.
