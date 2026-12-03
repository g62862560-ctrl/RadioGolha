#!/usr/bin/env bash
# Run from the configured FFmpeg tree with the same NDK used to build the archives.
set -eu
ndk_bin=$1
case "${OSTYPE:-}" in msys*) exe=.exe ;; *) exe= ;; esac
here=$(cd "$(dirname "$0")" && pwd)
"$ndk_bin/clang$exe" --target=aarch64-linux-android24 -Os -fPIC -fvisibility=hidden -I. \
  -shared -Wl,--no-undefined,--gc-sections,--exclude-libs,ALL,-z,max-page-size=16384 \
  "$here/ffmpeg-probe.c" -o libffmpegprobe.so \
  libavformat/libavformat.a libavcodec/libavcodec.a libswresample/libswresample.a libavutil/libavutil.a -lm
"$ndk_bin/llvm-strip$exe" --strip-unneeded libffmpegprobe.so
"$ndk_bin/llvm-readelf$exe" --program-headers --dynamic --dyn-syms libffmpegprobe.so
