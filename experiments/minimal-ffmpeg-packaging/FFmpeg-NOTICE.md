# Third-party notice: FFmpeg 9.1

RadioGolha uses [FFmpeg](https://ffmpeg.org/) by launching the separate `ffmpeg.exe` process and reading its decoded PCM output. RadioGolha does not link to FFmpeg libraries. FFmpeg's own libraries are statically built into that executable. Keep `ffmpeg.exe` next to the app; the package does not require the system `PATH` to contain FFmpeg.

This executable contains code from the FFmpeg developers, distributed under the GNU Lesser General Public License, version 2.1 or later. No GPL, nonfree, or external codec libraries were enabled. The license text is in `FFmpeg-COPYING.LGPLv2.1`; `FFmpeg-LICENSE.md` contains upstream licensing notes. The binary and unmodified corresponding upstream source archive (`ffmpeg-9.1.tar.xz`) are identified by SHA-256 in `FFmpeg-BUILD.txt`, which also names the exact build recipe. The full source archive includes unused files under other terms; see upstream notices. No FFmpeg source patches were applied.

To rebuild with the pinned w64devkit toolchain, see `Build-FFmpeg.ps1` and the recipe named in `FFmpeg-BUILD.txt`. For the audit binary use `configure-ffmpeg-audit.sh` from inside the extracted source tree; its PE link timestamp varies. The separately generated timestamp-suppressed build uses `configure-ffmpeg.sh`.

NAudio.Core / NAudio.Wasapi 2.2.1 are distributed under their separate MIT terms (`NAudio-LICENSE.txt`). The included .NET runtime is covered by the .NET license and third-party notices shipped here.
