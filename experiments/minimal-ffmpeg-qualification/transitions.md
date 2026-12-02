# Portable WinForms transition qualification

Raw evidence: [transitions.json](transitions.json). Runner: [transitions.py](transitions.py).

## Method

- Launched the audited extracted, self-contained Windows portable, not a build-tree app or the console player. The runner verified the ZIP SHA-256 from `final-package.json`. An independent byte-for-byte hash check matched the extracted app executable, app DLL and bundled decoder to their ZIP entries.
- Used a fresh `--test-profile` for each suite. The two controlled stations were added to the isolated station-list file. The previous WinForms helper entered the URL and clicked **Play**, without clicking **Stop** between stations. This exercised the WinForms URL/Play path, not Add Station or selector auto-play.
- First rendered a baseline station, then switched directly with the previous decoder still alive. Each new decoder had to be fresh, log positive WASAPI position, and produce two nonzero app-session meter samples with advancing position and matching app and decoder PIDs. Each old decoder had to log exit before the next launch and be confirmed exited by Windows. The last station was closed using `WM_CLOSE`; the test required a zero-code non-forced app exit, `ui-stopped`, matched decoder launch/exit events and no surviving decoder PIDs.
- The controlled pair was 440 Hz MP3 and 660 Hz ADTS AAC, hosted by two routes on one localhost server. Each connection got a three-second startup seed to avoid probe stalls, then nominal real-time pacing at 100 ms per chunk. This is a repeatable codec switch test, **not 100 live preset switches**, and is not an end-to-end listening, external loopback or gapless playback test.

## Reproduce

From the repository root, in an interactive Windows audio session with Python and full FFmpeg on `PATH` (the latter only generates fixtures):

```powershell
python -B experiments/minimal-ffmpeg-qualification/transitions.py <final-package.json> --results experiments/minimal-ffmpeg-qualification/transitions.json --live-preset 2 --live-preset 3 --live-preset 4
```
