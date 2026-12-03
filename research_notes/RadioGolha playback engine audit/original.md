# Original RadioGolha: provenance, transport, and successors

## Which transports carry the original service today?

### Takeaway
The original station was **not dead** on the audit network on 2026-12-02. VLC 3.0.24 decoded the original `mms://www.radiogolha.net/RadioGolha` via TCP 1755. Its explicit transports also work: `mmst://www.radiogolha.net/RadioGolha` and **`mmsh://www.radiogolha.net:8080/RadioGolha`**. The port matters: MMSH with no `:8080` fails, and ordinary HTTP on `:8080` is not equivalent to MMSH.

### Cited Findings
- The app's documented default is `mms://www.radiogolha.net/RadioGolha` — [project README](https://github.com/sams86125/RadioGolha/blob/main/README.md); the identical URL is advertised for Windows Media Player in [station help](http://www.radiogolha.com/Golha/PlayerHelp.htm) and the [2019 Wayback capture of that help](https://web.archive.org/web/20191222171532id_/http://www.radiogolha.com:80/Golha/PlayerHelp.htm).
- The station's main play control (`gotoshow()` in the raw HTML) links to `mms://84.244.130.224/RadioGolha`; `.com` also appears in its historical source. This was already true in the [2014 Wayback homepage](https://web.archive.org/web/20141218022951id_/http://radiogolha.net/) and remains true on the [live homepage](http://www.radiogolha.net/). Local DNS on audit day resolved both `www.radiogolha.net` and `www.radiogolha.com` to `.226`, not `.224`; working `.224` is an official alternate, not the current A record.
- **Direct audio measurements (local, 2026-12-02):** FFmpeg 9.1 full Gyan build, `ffmpeg -nostdin -hide_banner -nostats -rw_timeout 5000000 -i URL -map 0:a:0 -t 8 -af volumedetect -f null -`. Outer per-URL wall deadline 17 s, independent concurrent captures. A positive means decoded PCM with elapsed media and non-silent levels, not socket connection, website metadata, headers, or playlist status. Ignore `n_samples: 0` emitted for the initial filter instance; the final filter reports the decoded samples. [FFmpeg MMS protocol reference](https://ffmpeg.org/ffmpeg-protocols.html#mmsh).

| Endpoint | Observed result |
|---|---|
| `mmst://www.radiogolha.net/RadioGolha`, `mmst://www.radiogolha.com/RadioGolha`, `mmst://84.244.130.224/RadioGolha` | All three: ~8.06 s, WMAv2 16 kHz stereo 20 kb/s, 266,240 filter samples, mean −22.6 dB / peak −7.9 dB. Stream duration `N/A`; omitted MMST port is TCP 1755. |
| `mmsh://www.radiogolha.net:8080/RadioGolha` | ~8.03 s of WMAv2 at same format, 268,288 filter samples, mean −24.6 / peak −12.1 dB. |
| `mmsh://84.244.130.224:8080/RadioGolha` | ~8.06 s, same format, 273,408 filter samples, mean −24.5 / peak −11.9 dB. Bare `/` and `/;` on the same MMSh port also decoded (~8.06 s, 277,504 samples, mean −24.7 / peak −11.6 dB); prefer the named path. |
| `mms://www.radiogolha.net/RadioGolha` | Literal `mms://` rejected by this FFmpeg build (`Protocol not found`; it supports explicit `mmst` and `mmsh`), **not** by the origin. VLC 3.0.24 connected via TCP 1755 and transcoded ~17.79 s to PCM WAV, 569,344 samples, mean −24.6 / peak −9.1 dB. Explicit `mmst` in VLC gave the same duration, count and levels in parallel. Explicit `mmsh` at `:8080` in VLC returned 200 to its request and decoded ~18.66 s (596,992 samples, mean −23.1 / peak −8.3 dB). |
| `http://{www.radiogolha.net,www.radiogolha.com,84.244.130.224}/RadioGolha` and same path with `mmsh://` and default port | 404; no audio. |
| Plain HTTP on `:8080` (including `.net`/IP `/RadioGolha`, `/`, and directory's IP `/;`) | 400, no PCM; headers say `Server: Rex/10.0.0.4007` on `/;`. The legacy server on 8080 actually responds to the MMSH framing request. |
| `https://{www.radiogolha.net,www.radiogolha.com,84.244.130.224}/RadioGolha` and tested `:8080` HTTPS variants | TLS read EOF, no PCM. |
| Guessed `.net` HLS paths `/RadioGolha.m3u8` and `/RadioGolha/playlist.m3u8` | HTTP 404, HTTPS TLS EOF, HTTP `:8080` 400. These are bounded negative checks; no manifest seen in official play links. |

- VLC cross-check used a separate dummy-interface process per input, file logging, `--ignore-config --no-one-instance --no-video --sout=#transcode{acodec=s16l}:std{access=file,mux=wav,dst=OUT.wav}`; stopped at a 21 s wall bound, then measured WAV using FFmpeg with `-ignore_length 1` for the unfinished header. The old one-second WAV capture (not the result quoted in the table) had the same SHA-256 for bare MMS, explicit MMST, and official alternate IP: `CC529D9156DBA8F557F761BB09E97BD5101DE173D83BAC4F97C2362573A11CB7`.

- **Same-feed cross-check (local):** a separate concurrent 55-second FFmpeg run used `-t 55 -c:a copy -f framecrc FILE` to compare encoded audio-packet checksums across `.net`/official `.224` and MMST/MMSH. Both MMST hosts had identical sets (173/173); `.net` MMST shared 98 unique audio-packet checksums with each explicit-port MMSH capture despite different starting media timestamps (about 23.84 s apart). All four shared ASF creation timestamp `2026-11-27T11:27:46.633000Z`. This is direct overlapping same-feed evidence, complementary to the independent non-silent decode above; packet copy alone would not have established audibility.

### Inferences
- Treat MMST and explicit-port MMSH as alternate legacy transports for the same official station, not as modern replacement stations. For a client without a literal `mms` protocol handler, test rewriting this known station's URL to explicit `mmst` before declaring it dead; consider explicit MMSH at `:8080` as a tested fallback. Do not blanket-rewrite arbitrary MMS URLs or hard-code the historical IP over the hostname.
- A prior `cannot receive media data` can coexist with today's successful burst; a brief probe cannot settle failure frequency, user-network ACLs, later silence, or app-specific playback state. It does settle that the operator endpoint supplied real non-silent decoded audio in these checks.

### Gaps
- No app code, packaged runtime, sustained reliability, firewall/region matrix, or audio-device output was tested in this subtask. Full seed-station baseline belongs to the parallel inventory agent.

## Is there a verified modern replacement or simulcast?

### Takeaway
No plain HTTP, HTTPS, or HLS endpoint was verified as a modern successor carrying the original editorial service. The working alternate endpoints speak legacy MMS; similarly named directories and digitized historical programmes do not meet the identity and live-decode criteria.

### Cited Findings
- The broadcaster identifies Masoud Novin Farahbakhsh (مسعود نوين فرح بخش) as the compiler/broadcaster and states a 24-hour schedule for the classic Golha series. The published help still documents MMS and recommends searching directories such as Simple Radio (not a new stream address) — [station homepage](http://www.radiogolha.net/), [station help](http://www.radiogolha.com/Golha/PlayerHelp.htm), [historical broadcaster-linked discussion on programme times](https://groups.google.com/g/Friends-of-Radio-Golha/c/xT518xYdRes).
- **Streema / Simple Radio:** [Streema station entry](https://streema.com/radios/Radio_Golha) has the official site/contact, and the station's Nuxt payload `encoded_stream_url` decodes (base64 + zlib) to the exact original `mms://www.radiogolha.net/RadioGolha`. [Streema's Simple Radio page](https://streema.com/mobile) confirms the relationship. Strong directory match, but not a separately verified modern feed or a test of the native Simple Radio app.
- **Live Online Radio:** [Radio Golha](https://liveonlineradio.net/radio-golha) publishes the official raw IP MMS URL in HTML `data-stream`, even though its genre blurb is inconsistent with the operator's description. [Radio Golha Iran](https://liveonlineradio.net/radio-golha-iran) links to the official website and publishes `http://84.244.130.224:8080/;`. Plain HTTP returned 400; the same path carried real audio only when invoked as `mmsh://`, as above. Treat both directory pages as leads, not independent stations or modern providers.
- **Radioguide:** its [station page](https://www.radioguide.fm/internet-radio-iran/radio-golha) advertises non-HLS MP3 source `http://222.122.178.181:7660`; FFmpeg hit EOF before any audio. The [downloadable `.m3u`](https://www.radioguide.fm/listen/iran/radio-golha.m3u) is a one-entry directory wrapper, not HLS; the listed HTTPS wrapper likewise did not open an input in FFmpeg. No independent proof of editorial identity for that IP.
- **Other listings:** [myTuner](https://mytuner-radio.com/radio/rdyw-glh-radio-golha-395259/) and [LogFM](https://logfm.com/radio-station/32165-radiogolha) link an official domain, but did not yield a verified modern direct source in inspected public HTML. [Radio Shaker](https://www.radioshaker.com/radio/radio-golha) links the official domain and says it has no working stream; this describes the listing, not whether the origin plays. [Radio Browser `byname/golha` API](https://de1.api.radio-browser.info/json/stations/byname/golha) returned an empty list in this check (one node, name search only).
- **Archives, not simulcasts:** the [Golha Project history](https://golha.co.uk/en/about/programmes), [Jane Lewisohn's digitization chapter](https://books.openbookpublishers.com/10.11647/obp.0052/18.Lewisohn.xhtml), and [British Library EAP088](https://eap.bl.uk/project/EAP088) describe a searchable preservation archive of Iran National Radio's 1956–1979 programmes. It overlaps the Internet station's repertoire, but is not evidence that the archive takes over or relays Farahbakhsh's continuous scheduled service. [Golistan](https://www.golistan.org/about) is its sister archive, not evidence of an editorial successor either.

### Inferences
- Require either an official migration/simulcast statement or overlapping same-feed programme evidence, plus non-silent decoded audio, to call a candidate a successor. Neither a similar display name nor on-demand playback of the same recordings suffices.
- There is no evidence-based reason to replace the original station in the catalog with another Golha-branded feed or archive. The working explicit MMST/MMSH endpoints are the known-preserving options if the chosen client needs them.

### Gaps
- No official modern URL or migration notice turned up in the operator pages, historical homepage/help snapshots, or cited directory leads. Native mobile apps and privately published URLs were not exhaustively examined. Negative samples are point-in-time, not proof no modern successor exists anywhere.
