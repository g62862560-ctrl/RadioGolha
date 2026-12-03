# RadioGolha configured-station playback audit

## Which station seeds are actually present?

### Takeaway
One source seed supplies both platforms. All three physical `radios.json` files and all three existing release APK assets matched byte-for-byte, yielding eight distinct configured URLs. The Windows RID build DLLs also contained that same seed.

### Cited Findings
- Repo checkout `00e15a8032400143a6a860364ca1a07b80fa491c`; `git ls-files '*radios.json'` returned just [`src/RadioGolha/radios.json`](../../src/RadioGolha/radios.json). A forced recursive file inventory found that file and two generated Android copies: [`android/app/build/seed/radios.json`](../../android/app/build/seed/radios.json) and [`android/app/build/intermediates/assets/release/mergeReleaseAssets/radios.json`](../../android/app/build/intermediates/assets/release/mergeReleaseAssets/radios.json). [Android Gradle](../../android/app/build.gradle.kts#L41-L49) copies the Windows seed into the Android asset source directory at pre-build.
- The probe read `assets/radios.json` directly from each local `app-{arm64-v8a,armeabi-v7a,x86_64}-release.apk` under [`android/app/build/outputs/apk/release/`](../../android/app/build/outputs/apk/release/). All six files/assets above had SHA-256 `c2708511292c1aaf27be03178c4cad1da14348d712d783fb9034e6375fb49a53`; there were eight rows per copy, only Radio Golha marked favorite. [Config and APK inventory script](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe.py)
- The [Windows project](../../src/RadioGolha/RadioGolha.csproj#L33) embeds that file as `RadioGolha.radios.json`; `Assembly.LoadFile(...).GetManifestResourceStream('RadioGolha.radios.json')` returned the matching SHA-256 in the present Debug and Release `net8.0-windows/win-x64/RadioGolha.dll` outputs. [Windows seed loader](../../src/RadioGolha/StationStore.cs#L133) permits a next-to-executable `radios.json` override; no such loose copy was found under this repo's `dist/`. [Android loader](../../android/app/src/main/java/com/radiogolha/StationStore.kt#L15-L30) uses the seed asset and persists to its own `stations.json`.

### Inferences
- No platform-specific seed URL adjustment is reflected in the observed files. An engine change therefore needs to preserve behavior for the same eight endpoints on both platforms, unless a deliberate seed migration is made. [Shared copy task](../../android/app/build.gradle.kts#L41-L49)

### Gaps
- This is a checkout/build-artifact inventory, not a read of any user's persisted station library or an Android install. The compressed single-file `dist/RadioGolha.exe` was not independently unpacked to verify its embedded seed; the loose Windows RID DLL resources were verified.

## Which configured URLs deliver non-silent decoded audio?

### Takeaway
Seven HTTP(S) URLs decoded directly in FFmpeg. The eighth, Radio Golha, decoded from its configured `mms://` in VLC over TCP 1755; FFmpeg decoded the same host/path using explicit `mmst://`, not plain `mms://` or `mmsh://`. All eight therefore had a positive decode path, but would not all work by passing the seed strings unchanged to this FFmpeg build.

### Cited Findings
- A single parallel batch on **2026-12-02 13:16:30–13:16:42 UTC**, Windows NT `10.0.19045.0` x64, FFmpeg `9.1-full_build-www.gyan.dev`, Windows curl `8.13.0` Schannel, Python `3.13.15` AMD64, current host network (`NO_PROXY` present, no `HTTP_PROXY`/`HTTPS_PROXY` env vars seen). FFmpeg decoded first audio track to 48 kHz mono signed 16-bit PCM, 6 s nominal, with `-rw_timeout 8000000` and a Python subprocess kill at 24 s per URL. Positive requires sample data and nonzero energy, not HTTP status/metadata. The curl GET used `-L` (≤6 hops), 5 s connect and 9 s total deadline. All seven curl streams logged HTTP 200 / `audio/mpeg` with bytes received, then exited `28` at the deliberate live-transfer time cap; decoder results, not curl exit, establish success. [Timestamped probe commands, PCM hashes/counts, wall times and curl summaries](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/summary.json)

| Station | Exact configured URL | Effective transport and redirects | Detected demux / audio codec | FFmpeg PCM (seconds / nonzero samples / RMS dBFS) |
|---|---|---|---|---:|
| Radio Golha | `mms://www.radiogolha.net/RadioGolha` | VLC resolved original scheme to **MMST/TCP :1755**, same host/path, no redirect observed. FFmpeg plain `mms://` failed `Protocol not found`; `mmsh://` connected to :80 and got **404**. Same host/path `mmst://` succeeded (9.404 s wall). [VLC exact URL log](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_golha-mms-vlc.stderr.txt) · [FFmpeg MMST log](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_golha-mmst-ffmpeg.stderr.txt) | ASF / WMA v2 (`wmav2`, `0x0161`), 16 kHz stereo ≈20 kb/s | 5.968 / 286,423 / −22.34 on `mmst://`; **0** on `mms://` and `mmsh://` |
| Iran International | `https://stream.radiojar.com/iintl_c` | **HTTPS → HTTP** via 302; curl `http://n04.radiojar.com/iintl_c`, FFmpeg `n0b.radiojar.com:80`, VLC `n02.radiojar.com:80`. [Headers](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/iran_international-curl-headers.txt) · [Decode](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/iran_international-https-ffmpeg.stderr.txt) | Raw MP3 / MP3 | 6.000 / 286,262 / −17.35 |
| Radio Farda | `https://stream.radiojar.com/cp13r2cpn3quv` | HTTPS → HTTPS via 302; curl `https://n01.radiojar.com/cp13r2cpn3quv`, FFmpeg `n03.radiojar.com:443`, VLC `n02.radiojar.com:443`. [Headers](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_farda-curl-headers.txt) · [Decode](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_farda-https-ffmpeg.stderr.txt) | Raw MP3 / MP3 | 6.000 / 286,230 / −16.92 |
| Radio Navahang | `https://navairan.com/;stream.nsv` | HTTPS direct; no redirect observed. The `.nsv` path is not a detected NSV container. [Headers](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_navahang-curl-headers.txt) · [Decode](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_navahang-https-ffmpeg.stderr.txt) | Raw MP3 / MP3 | 6.000 / 286,003 / −14.53 |
| Radio Simorgh | `https://stream.zeno.fm/jl8n7thgcdftv` | HTTPS → HTTPS via 302 to `https://stream-289.surfernetwork.com/jl8n7thgcdftv` in all three initial tools. [Headers](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_simorgh-curl-headers.txt) · [Decode](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_simorgh-https-ffmpeg.stderr.txt) | Raw MP3 / MP3 | 6.000 / 286,039 / −13.18 |
| Radio Yar | `https://shoutcast.glwiz.com/RadioYAR.mp3` | HTTPS direct; no redirect observed. [Headers](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_yar-curl-headers.txt) · [Decode](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_yar-https-ffmpeg.stderr.txt) | Raw MP3 / MP3 | 6.000 / 286,533 / −22.90 |
| Radio Gachsaran | `https://radio.gachsaran.org/gach` | HTTPS direct; no redirect observed. [Headers](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_gachsaran-curl-headers.txt) · [Decode](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_gachsaran-https-ffmpeg.stderr.txt) | Raw MP3 / MP3 | 6.000 / 285,792 / −31.91 |
| Radio Sarcheshme | `http://sarcheshmeh.icdndhcp.com:18452/stream` | HTTP direct on :18452; curl no HTTP redirect. VLC `icyx://` is internal HTTP/ICY handling, not a new server URL. [Headers](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_sarcheshme-curl-headers.txt) · [Decode](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_sarcheshme-http-ffmpeg.stderr.txt) | Raw MP3 / MP3 | 6.000 / 287,103 / −13.06 |

- All seven MP3 inputs were detected as 44.1 kHz stereo, 128 kb/s; none was detected as HLS, AAC or a playlist. Query strings on redirected URLs are omitted above; use configured URLs, not the observed tokenized destinations. VLC's HTTP/ICY modules exposed an `icyx://` internal retry also for Iran International. [FFmpeg logs and commands](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/) · [Iran International VLC log](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/iran_international-https-vlc.stderr.txt)

### Inferences
- A replacement that handles HTTPS MP3 but blocks cleartext will not reproduce all seed behavior: Iran International really downgraded and Sarcheshme starts on cleartext HTTP. A requirement to support Radio Golha as configured tests MMST/TCP and WMA v2 in ASF, not just an `mms` URL parser or generic HTTP fallback. [Iran International headers](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/iran_international-curl-headers.txt) · [Sarcheshme headers](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_sarcheshme-curl-headers.txt) · [Golha VLC log](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_golha-mms-vlc.stderr.txt)
- If FFmpeg is considered, test an explicit `mms`→`mmst` normalization for this known station with the exact packaged FFmpeg binary. The observed `mmsh` 404 argues against treating it as a guaranteed fallback. [Plain MMS failure](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_golha-mms-ffmpeg.stderr.txt) · [MMSH failure](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_golha-mmsh-ffmpeg.stderr.txt)

### Gaps
- The test is a short sample on one Windows machine and network, not an uptime/buffering benchmark or proof of Android network-policy behavior. Redirect hosts and tokens varied across requests; no mirror search was performed.

## Which configured URLs actually reached audio output, and how can we reproduce this?

### Takeaway
All eight original seed URLs produced played-buffer counters in Windows LibVLC 3.0.24 and non-silent PCM in a second pass capturing the default Windows render endpoint via WASAPI loopback. This is stronger evidence than the separate FFmpeg decode-to-pipe test, but it is not confirmation from physical speakers or a listener.

### Cited Findings
- **2026-12-02 13:17:54–13:18:41 UTC** (last sample timestamps): Python `python-vlc 3.0.21203` with installed LibVLC `3.0.24 Vetinari`, interactive Windows session 1, `--ignore-config --no-video --aout=mmdevice --stats`, default device selected. Tests were sequential, fresh player processes, cut off after roughly 2 seconds of advancing played-buffer counters or 21 s hard deadline. All ended `State.Playing`, `mute=0`, `volume=100`; `device=null` in the API, but VLC debug explicitly says `using default device`, loads `mmdevice`, and logs `wasapi` buffer setup. [VLC runner](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_render.py) · [Radio Golha renderer log](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_golha-mms-vlc.stderr.txt)

| Station | LibVLC last snapshot UTC | Decoded / played / lost audio buffers | Raw snapshots |
|---|---:|---:|---|
| Radio Golha (`mms://` exact) | 13:17:54.866 | 30 / 13 / 2 | [JSONL](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_golha-mms-vlc.jsonl) |
| Radio Golha (supplemental `mmst://`) | 13:18:04.240 | 26 / 9 / 4 | [JSONL](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_golha-mmst-vlc.jsonl) |
| Iran International | 13:18:12.157 | 274 / 137 / 0 | [JSONL](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/iran_international-https-vlc.jsonl) |
| Radio Farda | 13:18:18.216 | 264 / 132 / 0 | [JSONL](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_farda-https-vlc.jsonl) |
| Radio Navahang | 13:18:22.215 | 270 / 135 / 0 | [JSONL](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_navahang-https-vlc.jsonl) |
| Radio Simorgh | 13:18:27.081 | 254 / 127 / 0 | [JSONL](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_simorgh-https-vlc.jsonl) |
| Radio Yar | 13:18:31.346 | 274 / 137 / 0 | [JSONL](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_yar-https-vlc.jsonl) |
| Radio Gachsaran | 13:18:35.812 | 274 / 137 / 0 | [JSONL](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_gachsaran-https-vlc.jsonl) |
| Radio Sarcheshme | 13:18:40.752 | 274 / 137 / 0 | [JSONL](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_sarcheshme-http-vlc.jsonl) |

- An independent pass **2026-12-02 13:19:04–13:20:13 UTC** used SoundCard `0.4.6`, CFFI `2.1.1`, NumPy `2.5.4`, and 48 kHz stereo WASAPI loopback of Windows' default **Realtek Digital Output (Realtek High Definition Audio)**. Only exact seed URLs were played, in fresh bounded VLC child processes, sequentially. The sampler took three 0.5 s windows before launch, sampled during, and took three afterward, retaining timestamps/levels (not audio recordings). All VLC children exited 0 after positive playback counters (11 for exact Golha, 125–137 for the others). [Loopback script and method](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_loopback.py)

| Station | Loudest 0.5 s playback window RMS dBFS | Loudest baseline RMS dBFS (before or after) | Loopback measurements |
|---|---:|---:|---|
| Radio Golha (`mms://` exact) | −20.41 | All zero | [JSON](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_golha-loopback.json) |
| Iran International | −15.84 | All zero | [JSON](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/iran_international-loopback.json) |
| Radio Farda | −16.33 | All zero | [JSON](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_farda-loopback.json) |
| Radio Navahang | −14.20 | All zero | [JSON](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_navahang-loopback.json) |
| Radio Simorgh | −11.26 | All zero | [JSON](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_simorgh-loopback.json) |
| Radio Yar | −14.78 | All zero | [JSON](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_yar-loopback.json) |
| Radio Gachsaran | −27.89 | −41.53 | [JSON](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_gachsaran-loopback.json) |
| Radio Sarcheshme | −11.37 | −41.92 | [JSON](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_sarcheshme-loopback.json) |

- The loopback is endpoint-wide (not process-exclusive), so the Gachsaran and Sarcheshme runs had nonzero background; their loudest playing windows were respectively ~14 dB and ~31 dB above the measured baseline and coincided with VLC output. Iran International and Sarcheshme reported a SoundCard recording discontinuity; the captured nonzero windows still establish output, not uninterrupted playback. [Gachsaran loopback](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_gachsaran-loopback.json) · [Sarcheshme loopback](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_sarcheshme-loopback.json) · [Iran International loopback](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/iran_international-loopback.json)

### Inferences
- Successful FFmpeg decode is not an output-device test; positive VLC counters on the actual device output module establish a stronger claim than a player state alone. Golha's absolute VLC clock was around 438.6 million milliseconds during playback; it was not treated as elapsed wall time. [PCM methods](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe.py) · [Golha VLC JSONL](file:///C:/Users/asus/AppData/Local/Temp/opencode/radiogolha_probe_evidence/radio_golha-mms-vlc.jsonl)

### Gaps
- No human listening or physical speaker/microphone confirmation, nor native app UI or Android device playback; this evaluates the stream/engine and Windows system output path only.

### Reproduce (PowerShell from repo root)

These host-local evidence links point to a temp directory; preserve the scripts and logs alongside the report if moving it off this machine. No app modifications or backend are needed.

```powershell
$probe = "$env:LOCALAPPDATA\Temp\opencode"
$repo = (Get-Location).Path
$out = "$probe\radiogolha_recheck"
Get-ChildItem -Recurse -Force -Filter radios.json | Get-FileHash
python "$probe\radiogolha_probe.py" "$repo" "$out"
python "$probe\radiogolha_render.py" "$repo" "$out"
# Optional render-endpoint capture; NumPy and python-vlc already installed on this host.
python -m pip install --target "$probe\rg-audio" 'SoundCard==0.4.6' 'cffi==2.1.1'
$env:PYTHONPATH = "$probe\rg-audio"
python "$probe\radiogolha_loopback.py" "$repo" "$out"
```

Equivalent individual port/redirect/decode checks use a single argv URL (always quote Navahang). The batch script is preferred because it bounds wall time and calculates PCM metrics rather than assuming success from console messages:

```powershell
$url = 'https://navairan.com/;stream.nsv'
curl.exe -sS -L --max-redirs 6 --connect-timeout 5 --max-time 9 -D "$probe\headers.txt" -o NUL -w 'status=%{http_code} redirects=%{num_redirects} effective=%{url_effective}' "$url"
# Under a 24 s wall watchdog, as in the Python runner:
ffmpeg -nostdin -loglevel debug -rw_timeout 8000000 -i "$url" -map '0:a:0' -t 6 -ac 1 -ar 48000 -af volumedetect -f null NUL
# To reproduce Golha's three FFmpeg protocol outcomes, repeat with each:
# mms://www.radiogolha.net/RadioGolha
# mmsh://www.radiogolha.net/RadioGolha
# mmst://www.radiogolha.net/RadioGolha
```
