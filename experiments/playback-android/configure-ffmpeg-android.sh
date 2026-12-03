#!/usr/bin/env bash
# Run from a fresh FFmpeg 9.1 source tree; pass the NDK host toolchain's bin path.
set -eu
ndk_bin=$1
case "${OSTYPE:-}" in msys*) exe=.exe ;; *) exe= ;; esac
sh ./configure --target-os=android --arch=aarch64 --enable-cross-compile \
  --cc="$ndk_bin/clang$exe --target=aarch64-linux-android24" \
  --ar="$ndk_bin/llvm-ar$exe" --nm="$ndk_bin/llvm-nm$exe" \
  --ranlib="$ndk_bin/llvm-ranlib$exe" --strip="$ndk_bin/llvm-strip$exe" \
  --enable-pic --enable-small --enable-network --disable-autodetect --disable-everything \
  --disable-programs --disable-doc --disable-debug --disable-avdevice --disable-avfilter \
  --disable-swscale --disable-shared --enable-static \
  --enable-protocol=file,http,tcp,mmsh,mmst --enable-demuxer=asf,mp3,aac \
  --enable-parser=mpegaudio,aac --enable-decoder=wmav2,mp3float,aac
make -j"${JOBS:-6}"
