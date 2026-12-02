# RadioGolha minimized FFmpeg: local Windows x64 package

## Publish locally

From the repo root, with PowerShell 7 and the x64 .NET 8 SDK:

```powershell
.\experiments\minimal-ffmpeg-packaging\Publish-Portable.ps1
```

This publishes the sibling WinForms experiment in Release for `win-x64`, self-contained, untrimmed and as a folder, with `ffmpeg.exe` next to `RadioGolha.Ffmpeg.WinForms.exe`. It uses .NET SDK 8's `--artifacts-path` so intermediate output also stays outside the checkout. The default inputs are the pinned audit binary (`ffmpeg-9.1-v2\ffmpeg.exe`) and `ffmpeg-9.1.tar.xz` beneath `$env:LOCALAPPDATA\Temp\opencode\radiogolha-ffmpeg-audit`. Use `-FfmpegExe` to select the pinned rebuild and `-SourceArchive` if the pinned source is stored elsewhere. It refuses unknown hashes. Each run creates a fresh `radiogolha-ffmpeg-portable-*` directory under `$env:LOCALAPPDATA\Temp\opencode` and reports the folder, ZIP, byte counts and ZIP SHA-256. Remove that run directory when done. Nothing is installed or uploaded. For machine-readable output, pipe the script to `ConvertTo-Json`; build progress is written to the host, not the success pipeline.

Extract the entire ZIP and run `RadioGolha.Ffmpeg.WinForms.exe` in the extracted folder; don't run it from Explorer's ZIP preview or move the app EXE alone. The folder includes the .NET runtime and the audio sidecar. It is not a single-file build. The experiment keeps a separate profile under `%LOCALAPPDATA%\RadioGolha.FfmpegExperiment` and may copy existing station/settings files into that profile on first use.

## Verify and rebuild FFmpeg 9.1

```powershell
$audit = Join-Path $env:LOCALAPPDATA 'Temp\opencode\radiogolha-ffmpeg-audit'
.\experiments\minimal-ffmpeg-packaging\Build-FFmpeg.ps1 `
    -SourceArchive "$audit\ffmpeg-9.1.tar.xz" `
    -ToolchainArchive "$audit\w64devkit-x64-2.11.0.7z.exe"
```

Omit the archive parameters to fetch the pins from upstream. Requires network for the FFmpeg PGP key and detached signature even with local archives. Requires GnuPG (`gpg.exe` on `PATH`, Git for Windows' bundled copy, or `-Gpg` with a full path). The script checks SHA-256 before extraction and verifies a `VALIDSIG` from the exact published release fingerprint `FCF986EA15E6E293A5644F10B4322F04D67658D8`, using a fresh keyring. GnuPG may print an untrusted UID warning because the keyring is intentionally empty; the fingerprint check is the trust decision. PQ signatures aren't checked. The w64devkit SFX is hash-pinned to the audit input and matches the SHA-256 in GitHub's release asset metadata; that is not a separate publisher signature verification.

| Input | SHA-256 |
| --- | --- |
| [FFmpeg 9.1 source](https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz) | `1A4D394AE63D190A526CD052EB4415C156B5C5E2DF37EFAB41A7DE0B8FDE2433` |
| [w64devkit x64 v2.11.0](https://github.com/skeeto/w64devkit/releases/tag/v2.11.0) | `54C2BB9962E8A30C8270E34C5EFC3D5FEE579F53087FA7D435B95FBBA2AF7B2B` |
| Local audited FFmpeg v2 sidecar | `17C700E82FD54302CE5E2F496377C0A7EB42CA38186A16F9C6B792B060BA39B5` |
| Fixed-timestamp rebuild sidecar | `9ECD4781D58B5E7D517C9079B169A3419B9E2DC2DC51923ECAEB5C83422AEFA5` |

The script prints the rebuilt sidecar SHA-256, leaving it and an `objdump -p` import report under the printed temp directory. The pinned toolchain uses GCC 16.2.0, GNU Make 4.4.1 and GNU Binutils 2.47.20260726. The original audit recipe has a wall-clock PE timestamp. The rebuild recipe keeps its feature set but supplies `SOURCE_DATE_EPOCH` and disables the wall-clock PE link timestamp. The rebuilt PE header uses the fixed release-signature epoch; it does not match the historical audit hash. Two fresh local rebuilds in different directories produced the same SHA-256. The pinned Make/BusyBox combination emitted `@printf: not found` in some progress lines, but both builds completed and their executables passed `-version`. The rebuild and audit binary were both 1,972,736 bytes and produced identical PCM hashes for the local ASF/WMA v2, MP3 and ADTS AAC fixtures. The ZIP itself makes no byte-for-byte reproducibility claim.

Features: ASF/WMA (v1/v2/Pro/Lossless/Voice), MP3 and ADTS AAC decode, HTTP(S) with Windows Schannel, explicit `mmst://` and `mmsh://`, and 48 kHz stereo s16le PCM output when requested by the app. No generic `mms://` protocol (the app must choose a supported transport), HLS, video decoder, ffplay or ffprobe. Audit fixtures covered MMST/MMSH, HTTP MP3/AAC and multiple WMA flavors, but the WMA Pro sample emitted audio and then exited nonzero. Public HTTPS and rejection of an untrusted cert were observed with verification enabled; not every station passes strict TLS (one audit URL failed). Do not relax certificate verification to pass a station. Live station results are time- and location-dependent.

## Measured sizes (local Windows x64, December 2, 2026)

| Artifact | Logical bytes | MiB |
| --- | ---: | ---: |
| FFmpeg v2 audit executable | 1,972,736 | 1.88 |
| Corresponding FFmpeg source archive | 12,557,532 | 11.98 |
| New untrimmed self-contained .NET WinForms publish, before FFmpeg and notices | 151,954,078 | 144.91 |
| New portable folder with audit sidecar, exact source and notices | 166,629,584 | 158.91 |
| New ZIP with audit sidecar | 80,082,836 | 76.37 |
| New ZIP with rebuilt sidecar | 80,083,194 | 76.37 |
| Existing `dist/RadioGolha.exe` compressed single-file build, excludes separately installed VLC | 65,988,330 | 62.93 |
| Installed x64 VLC tree on this audit host, with plugins and extras | 197,344,405 | 188.20 |

Measured with .NET SDK 8.0.428 and runtime packs 8.0.34. These are file lengths, not disk allocation, launch memory, or equivalent packaging shapes. The new folder avoids the separately installed VLC prerequisite, but its ZIP is larger than the old app EXE alone. Adding the entire measured VLC installation to the old EXE gives 251.13 MiB of files, not a minimum LibVLC distribution. The new app publish payload, not the audio sidecar, dominates the folder size. The local package check confirmed ZIP entry lengths and matching hashes after extracting the EXE, sidecar and source to a path containing spaces; the extracted sidecar also passed `-version`. No clean-machine playback was tested.

## Shipping gates

- This is a local experiment, not a release. On a fresh Windows x64 VM with **no** .NET Desktop Runtime, VLC, FFmpeg or toolchain installed, verify the ZIP hash, extract to a path containing spaces, launch the UI from a different working directory, and check confirmed playback, stop/restart, station switching, failed URL handling, and child-process cleanup. Use a known fixture and a currently reachable live station; verify with an actual audio endpoint. A valid ZIP and an FFmpeg `-version` smoke test do not validate this gate.
- The audit sidecar imports Windows DLLs only (`CRYPT32`, `KERNEL32`, `msvcrt`, `ncrypt`, `Secur32`, `SHELL32`, `WS2_32`); that inspection does not prove OS compatibility. Decide the supported Windows versions, test on those versions, and review Windows Defender/SmartScreen, signing, supported .NET runtime patches, FFmpeg security updates, and certificate-store behavior before distribution.
- Keep [`FFmpeg-NOTICE.md`](FFmpeg-NOTICE.md), the LGPL text, upstream licensing notes, exact corresponding source tarball and build recipe with the binary. The app launches a separate executable; FFmpeg's own static build is not a static link between the app and FFmpeg. For public distribution, review the [FFmpeg checklist](https://ffmpeg.org/legal.html), put matching source/build instructions next to the download, add About/download-page attribution, ensure no EULA restriction conflicts with LGPL rights, and review redistribution rights for the app, station metadata and codecs in the intended jurisdictions. No legal or release sign-off here.
