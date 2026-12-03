# Incremental Android decoder: build and integration

This experiment is separate from the existing JNI probe. The app loads `native_decoder`, built as `jniLibs/<abi>/libnative_decoder.so` for arm64-v8a and x86_64 (Android API 24+). FFmpeg 9.1 provides ASF/WMA v1 and v2, MP3 and ADTS AAC. WMA Pro, Lossless and Voice are not included.

## Build

Use the official FFmpeg 9.1 release source archive (`ffmpeg-9.1.tar.xz`, SHA-256 `1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433`; verify the upstream signature), Git with the mbedTLS `mbedtls-3.6.8` tag at `82e69999f91126589a28b70dd75b69fbcabe2711` and framework submodule `ced31491c5ec907a6be533512f19dc1779230ac1`, NDK `28.2.13676358`, CMake 3.22.1, Ninja 1.10.2, and GNU Make 4.4.1. On Windows run Git Bash with the SDK CMake directory and w64devkit 2.11.0 `bin` first on PATH. Use absolute paths without spaces for sources, NDK and output.

```bash
# Git Bash, from the repository root. Start with a clean FFmpeg release tree.
base=C:/Users/asus/AppData/Local/Temp/opencode/rg-android-jni
sdk=C:/Users/asus/AppData/Local/Android/Sdk
export PATH="$(cygpath -u "$sdk/cmake/3.22.1/bin"):$(cygpath -u "$base/../radiogolha-ffmpeg-audit/w64devkit/bin"):$PATH"
git clone --branch mbedtls-3.6.8 --depth 1 --recurse-submodules --shallow-submodules \
  https://github.com/Mbed-TLS/mbedtls.git "$base/mbedtls"
tar --force-local -xf "$base/../radiogolha-ffmpeg-audit/ffmpeg-9.1.tar.xz" -C "$base"
JOBS=9 bash experiments/playback-android/build-native-decoder.sh \
  "$base/ffmpeg-9.1" "$base/mbedtls" "$sdk/ndk/28.2.13676358" windows-x86_64 "$base/out"
```

Set `ABIS=arm64-v8a` or `ABIS=x86_64` for one target. The build copies FFmpeg into `out/build/<abi>/src`, applies the recorded MMSH patch there, and statically links the four FFmpeg and three mbedTLS archives. It retains `out/build/<abi>/native-decoder.o`, the FFmpeg source/config/archive tree and `out/build/<abi>/mbed-install/lib/*.a`. The script's final link/strip commands reproduced both delivered files byte-for-byte from those same objects and archives. Compatible replacement FFmpeg archives can be substituted in that command; changed FFmpeg headers or configuration may require recompiling the JNI object. A different FFmpeg source version was not tested. This is not a claim of full build reproducibility or fulfillment of redistribution terms. The enabled mbedTLS 3 configuration makes FFmpeg report LGPL version 3 or later; distribution needs the corresponding sources, notices and relink/installation terms reviewed separately.

## Local build evidence

| ABI | Bytes | SHA-256 |
| --- | ---: | --- |
| arm64-v8a | 1,847,792 | `dfcad53b04c4ea073f96123a7fb5e15baa5b07aeb9b88339090fbbe91bdcd551` |
| x86_64 | 1,853,344 | `081da28d59acbf288092abc53e90692ff0ae05eb6bf42e16336cb5d4a9b8f00f` |

Every `PT_LOAD` aligns to `0x4000`; dynamic dependencies are only `libm.so`, `libdl.so`, and `libc.so`. The dynamic symbol table exports `JNI_OnLoad` and the five named JNI methods. A clean x86_64 build using the script matched the delivered SHA-256. ELF alignment alone does not validate APK ZIP alignment or loading and playback on a 16 KB Android device.

A Windows JVM loopback run used the same JNI C source, FFmpeg feature set and mbedTLS pin. AAC, MP3, WMA v1 and WMA v2 produced non-silent, frame-aligned PCM and clean EOF. The TLS fixture accepted a trusted `localhost` certificate and rejected both the same certificate at the wrong identity (`127.0.0.1`) and an unrelated CA. Direct HTTP, HTTPS and initial MMSH redirects all failed without requesting the redirect target. Invalid direct buffers/stale handles were rejected; a stalled HTTP open returned cancellation in 46 ms. This covers host-side decoder behavior, not Android playback or TLS runtime.

## Host resampler regression test

Compile `native-decoder-test.c` as a standalone program (it includes `native-decoder.c`) using a host compiler, JDK JNI headers, and a host build of the same FFmpeg feature set. For GCC on Windows with the local layout above (`$base` is `rg-android-jni`):

```powershell
$base = "$env:LOCALAPPDATA/Temp/opencode/rg-android-jni"
$ff = "$base/host/src" # Configured FFmpeg 9.1 source with host static archives
$jdk = Split-Path (Split-Path (Get-Command javac).Source)
$test = "$base/native-decoder-test.exe"
gcc -std=c11 -O2 -Wall -Wextra -Werror -pthread "-I$jdk/include" "-I$jdk/include/win32" "-I$ff" `
    experiments/playback-android/native-decoder-test.c `
    "$ff/libavformat/libavformat.a" "$ff/libavcodec/libavcodec.a" `
    "$ff/libswresample/libswresample.a" "$ff/libavutil/libavutil.a" `
    "-L$base/host/mbed-install/lib" -lmbedtls -lmbedx509 -lmbedcrypto -lws2_32 -lbcrypt -o $test
if ($LASTEXITCODE -eq 0) { & $test }
```

The test exercises the observed 5,632-sample, 16 kHz Radio Golha frame: it needs 16,896 output frames at 48 kHz, before resampler headroom, so it exceeded the old 16,384-frame buffer. It also checks the maximum accepted input expansion, ordinary 48 kHz input, final sample counts, and rejection above the input limit.

## JNI and transport

Static methods on `com.radiogolha.NativeDecoder`: `long create()`, `int open(long, String, String)`, `int read(long, ByteBuffer)`, `void cancel(long)`, `void close(long)`. Zero means successful open (or failed allocation from `create`). `read` writes from the beginning of a writable direct buffer or slice, ignores position and limit, and returns a positive multiple of four bytes: signed 16-bit little-endian PCM, 48 kHz stereo. Status values are `-1` EOF, `-2` cancellation, `-3` invalid argument or state, `-4` open failure, and `-5` read/decode failure. Handles are single-use; `open` and `read` serialize per handle, and `cancel` or `close` can interrupt either from another thread. Call `close` even after failed open. Deadlines are 10 seconds for open and 6 seconds per fresh read; FFmpeg's blocking system DNS lookup is not covered by its interrupt callback.

The caller must validate station URLs before JNI. Absolute paths are reserved for app-private fixture playback, not user-entered station URLs. The network protocol allowlists are per entry scheme and do not include local files, direct TCP entry, or input playlists. A separate nested demuxer open is denied. Direct HTTP/HTTPS and both MMSH HTTP requests reject redirects: redirect resolution and any exceptional HTTPS-to-HTTP policy belong in the app. MMST and MMSH are unencrypted. Bare `mms://` needs an explicit app-side mapping.

HTTPS requires an app-private absolute PEM CA bundle path and uses statically linked mbedTLS, not Android platform TLS. The FFmpeg backend parses that bundle, sets the expected host in `mbedtls_ssl_set_hostname`, and rejects any nonzero `mbedtls_ssl_get_verify_result` before exposing stream data. Keep Android's platform trust checks for any app-side redirect resolution; native does not automatically inherit Android Network Security Config, user trust settings, or pinning.
