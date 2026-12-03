# RadioGolha Phase 2 — Playback engine comparison

## خلاصهٔ اجرایی

**پیشنهاد فعلی: در ویندوز و اندروید LibVLC را به‌عنوان تنها موتور پخش نگه داریم.** هنوز هیچ جایگزینی همهٔ آزمون‌های سازگاری و پایداری را پشت سر نگذاشته است. در ویندوز، نمونهٔ آزمایشی Media Foundation و NAudio در یک نوبت آزمون، صدای هر هشت ایستگاه را در خروجی صوتی ثبت کرد؛ از جمله پخش اصلی رادیو گل‌ها و ایران اینترنشنال. این نتیجه امیدوارکننده است، اما جای آزمون پخش طولانی، توقف و بازیابی، و نصب روی ویندوز ۱۰ و ۱۱ تمیز را نمی‌گیرد. نمونهٔ کوچک FFmpeg نیز خروجی واقعی WASAPI داشت، ولی پخش هر هشت ایستگاه با همین نمونه هنوز اثبات نشده است. در اندروید، هم‌ترازی ۱۶ کیلوبایتی برخی فایل‌های بومی در مرحلهٔ ساخت بررسی شده است؛ پخش، مصرف باتری و رفتار برنامه در پس‌زمینه روی دستگاه واقعی همچنان نیاز به آزمون دارد. هیچ تغییری در موتور نسخهٔ اصلی اعمال نشده است.

## Windows evidence

| Engine | Verified result | Remaining limitations |
|---|---|---|
| LibVLC | Phase 1: non-silent Windows endpoint audio for all eight exact presets; app-local core and plugins rendered controlled fixtures without launching VLC Media Player. | The current self-contained EXE does not include native LibVLC. A portable bundle still needs clean-machine and licensing validation. |
| Media Foundation + NAudio | Phase 2: eight exact inputs produced nonzero, PID-attributed Windows audio session peaks; see [worker logs](playback-mf/live-players.txt) and [session peaks](playback-mf/live-session-peaks.txt). | One of the eight workers needed forced cleanup (1,863 ms in the live log). A live pass does not prove reliability across networks, platforms or user-supplied media. |
| Reduced FFmpeg + WASAPI | Phase 2: supervised FFmpeg PCM pipe and bounded NAudio WASAPI renderer exercised with nonzero meter output and controlled redirect, timeout, retry/switch and cleanup tests; see [prototype](playback-ffmpeg/README.md). Phase 1: the actual reduced binary decoded all eight presets with an explicit same-feed transport for Golha. | The Phase 1 decode matrix is not a Phase 2 eight-station render matrix. The pre-push integration rerun timed out in its first redirect/two-selection case. User-added formats, playlist/adaptive compatibility and ICY metadata parity remain unverified. |

Media Foundation's Iran International resolver starts with the unchanged seed URL, disables automatic redirect for this resolution step, validates the Radiojar host/port/path, preserves the query, and upgrades the observed HTTP redirect target to HTTPS before handing it to MF. This worked for the observed CDN response; it relies on the CDN continuing to serve that target over HTTPS. The [Golha worker trace](playback-mf/golha-winsock.jsonl) records RTSP `DESCRIBE`, `SETUP` and `PLAY` on TCP 554 when given the original `mms://` URI. This establishes RTSP control for that run, not MMS wire compatibility or all possible media transport paths. Phase 1's explicit `mmst://` and `mmsh://` MF inputs failed URL resolution. FFmpeg uses the separately verified same-feed explicit transports (MMSH :8080 and MMST :1755) without changing the saved Golha URI.

### Size and performance — existing measurements, not Phase 2 acceptance runs

| Measure | LibVLC | MF + NAudio | Reduced FFmpeg |
|---|---:|---:|---:|
| Phase 1 size evidence | Stock EXE 65,988,330 B (native engine excluded); extracted NuGet x64 core/plugin tree 109,832,806 B | Matched WinForms control 66,035,455 B with NAudio, +157,805 B versus control without it | CLI 1,972,736 B stripped; not a full app package |
| Paced local HTTP MP3, launch-to-render median, 3 runs/engine | 1.95 s | 3.05 s | Not measured comparably |
| Same test, working set / private commit median | 37.79 / 37.11 MiB | 39.04 / 11.72 MiB | Not measured comparably |
| Same test, process CPU % of one logical CPU | 1.94–3.09% | 1.56–2.49% | Not measured comparably |

The short benchmark used Phase 1 harnesses, not the Phase 2 worker architectures. File length is not allocated installed size. No comparable Phase 2 measurements for complete release package/installation size, cold and warm startup, CPU and memory across the process tree, network use, render quality, stopping or recovery distributions are available. The [Phase 2 bench runner](playback-benchmark/) is infrastructure, not a finished three-engine benchmark. The required 10 cold starts, 10 warm starts, 100 switch-and-stop cycles, eight-hour runs and comparable controlled recovery tests have not been completed across the three engines. No verified clean Windows 10/11 VM results; Windows N support and Media Feature Pack testing remain open. See the [Phase 1 audit](../reports/RadioGolha%20playback%20engine%20audit.md) for all historical measurements and test methods.

## Android evidence

The existing arm64 APK measured 43.53 MiB, 96.9% of which was native LibVLC. The pinned 3.6.0 ELF files used 4 KB alignment despite 16 KB ZIP alignment. Phase 1 found 16 KB ELF alignment in 3.7.7's 64-bit AAR libraries; this is static evidence only. Phase 2 [records](playback-android/status.md) a 1.27 MiB, 16 KB-aligned Android FFmpeg JNI library build; that is neither a complete Kotlin player nor an installed-size measurement. The isolated LibVLC upgrade package status needs reconciliation with the checked-in Gradle notes before treating it as reproducible. No usable device was available for installation, rendered audio, battery, playback with screen off, focus, MediaSession, foreground-service reliability or network handover. Keep per-ABI delivery and do not infer Android savings from Windows. Consider removing upstream modules only after demonstrating unchanged playback and preserved supported ABIs; `--no-video` alone does not remove compiled code.

## Security, licensing and decision

- **LibVLC:** keep a single patched engine. Windows portability can use same-version app-local libraries/plugins without VLC Media Player, subject to packaging approval. Review the exact LGPL components and transitive plugin terms, source availability, replacement/relinking path and notices. Maintain native-security updates.
- **MF + NAudio:** prefer this Windows candidate if it eventually passes the full contract. NAudio is MIT licensed; Media Foundation ships with Windows (Windows N may need the Media Feature Pack). Maintaining the worker cleanup and validating redirect behavior and OS variance are the main additional costs.
- **FFmpeg:** CLI isolation and fixed arguments do not replace URL/redirect policy. The Iran resolver validates the Radiojar edge and disables further redirects for that preset. Validate destination restrictions, TLS trust and hostname rejection across the remaining input paths before accepting untrusted stations. The reduced Windows build uses Schannel and LGPL-compatible configuration; review exact source, changes/build scripts, notices and redistribution terms before shipping. The Android native integration would need separate TLS, packaging, security and license validation.

**Keep production LibVLC on both platforms.** Prefer Media Foundation on Windows only after repeatable preset and existing-user compatibility, reliable shutdown/reconnect, clean-system runs and soak pass; evaluate FFmpeg with the same gates if MF fails. Keep existing Android LibVLC while qualifying an aligned upgrade on physical Android devices. No default fallback engine, backend, database, production change or deployment is approved by these results. See the [acceptance contract](PLAYBACK_CONTRACT.md).
