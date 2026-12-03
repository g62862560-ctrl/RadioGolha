#!/usr/bin/env bash
# Inputs: inspected FFmpeg 9.1 source, mbedTLS 3.6.8 source (with framework submodule), NDK r28+.
# Run with GNU make, CMake and Ninja. On Windows use Git Bash and absolute X:/ paths.
set -euo pipefail
if [ "$#" -ne 5 ]; then
  echo "Usage: $0 FFMPEG_SOURCE MBEDTLS_SOURCE ANDROID_NDK HOST_TAG ABSOLUTE_OUTPUT" >&2
  exit 2
fi
ffmpeg=$1 mbed=$2 ndk=$3 host=$4 out=$5
here=$(cd "$(dirname "$0")" && pwd)
case "$host" in windows-*) exe=.exe; here=$(cygpath -m "$here"); export MSYS2_ARG_CONV_EXCL='*' ;; *) exe= ;; esac
bin="$ndk/toolchains/llvm/prebuilt/$host/bin"
# Do not link the old probe's TLS-free objects or an unaudited external TLS backend.
if [ "$(cat "$ffmpeg/RELEASE")" != 9.1 ] ||
   ! grep -Fq 'mbedtls_ssl_set_hostname(&tls_ctx->ssl_context, shr->host)' "$ffmpeg/libavformat/tls_mbedtls.c" ||
   ! grep -Fq 'mbedtls_ssl_get_verify_result(&tls_ctx->ssl_context)' "$ffmpeg/libavformat/tls_mbedtls.c" ||
   [ "$(git -C "$mbed" rev-parse HEAD)" != 82e69999f91126589a28b70dd75b69fbcabe2711 ]; then
  echo 'Expected FFmpeg 9.1 with the audited mbedTLS client path and pinned mbedTLS 3.6.8' >&2
  exit 2
fi
for abi in ${ABIS:-arm64-v8a x86_64}; do
  case "$abi" in
    arm64-v8a) arch=aarch64; target=aarch64-linux-android24; asm=() ;;
    x86_64) arch=x86_64; target=x86_64-linux-android24; asm=(--disable-x86asm) ;;
    *) echo "Unsupported ABI: $abi" >&2; exit 2 ;;
  esac
  # Separate per-ABI work trees also keep the pre-existing FFmpeg probe untouched.
  build="$out/build/$abi"
  prefix="$build/mbed-install"
  artifact="$out/jniLibs/$abi/libnative_decoder.so"
  cmake -S "$mbed" -B "$build/mbed" -G Ninja \
    -DCMAKE_TOOLCHAIN_FILE="$ndk/build/cmake/android.toolchain.cmake" \
    -DANDROID_ABI="$abi" -DANDROID_PLATFORM=android-24 \
    -DCMAKE_BUILD_TYPE=MinSizeRel -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
    -DENABLE_PROGRAMS=OFF -DENABLE_TESTING=OFF \
    -DUSE_SHARED_MBEDTLS_LIBRARY=OFF -DUSE_STATIC_MBEDTLS_LIBRARY=ON \
    -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_INSTALL_LIBDIR=lib
  cmake --build "$build/mbed" --parallel "${JOBS:-6}"
  cmake --install "$build/mbed"
  # In-tree copies avoid POSIX mount paths in generated makefiles on Windows.
  mkdir -p "$build/src" "$out/jniLibs/$abi"
  cp -a "$ffmpeg/." "$build/src/"
  (
    cd "$build/src"
    git apply "$here/native-mmsh-no-redirect.patch"
    TMPDIR=. sh ./configure --target-os=android --arch="$arch" --enable-cross-compile \
      --cc="$bin/clang$exe --target=$target" --ar="$bin/llvm-ar$exe" \
      --nm="$bin/llvm-nm$exe" --ranlib="$bin/llvm-ranlib$exe" --strip="$bin/llvm-strip$exe" \
      --pkg-config=false --extra-cflags="-I$prefix/include" --extra-ldflags="-L$prefix/lib" \
      --enable-pic --enable-small --enable-network --disable-autodetect --disable-everything \
      --disable-programs --disable-doc --disable-debug --disable-avdevice --disable-avfilter \
      --disable-swscale --disable-shared --enable-static --enable-mbedtls --enable-version3 \
      --enable-protocol=file,http,https,tls,tcp,mmsh,mmst --enable-demuxer=asf,mp3,aac \
      --enable-parser=mpegaudio,aac --enable-decoder=wmav1,wmav2,mp3float,aac "${asm[@]}"
    make V=1 -j"${JOBS:-6}"
    "$bin/clang$exe" --target="$target" -std=c11 -Wall -Wextra -Werror -Os -fPIC -fvisibility=hidden \
      -I. -c "$here/native-decoder.c" -o "$build/native-decoder.o"
    "$bin/clang$exe" --target="$target" \
      -shared -Wl,--no-undefined,--gc-sections,--exclude-libs,ALL,-z,max-page-size=16384 \
      -Wl,-soname,libnative_decoder.so "$build/native-decoder.o" -o "$artifact" \
      libavformat/libavformat.a libavcodec/libavcodec.a libswresample/libswresample.a libavutil/libavutil.a \
      -L"$prefix/lib" -lmbedtls -lmbedx509 -lmbedcrypto -lm
    "$bin/llvm-strip$exe" --strip-unneeded "$artifact"
    "$bin/llvm-readelf$exe" --program-headers --dynamic --dyn-syms "$artifact" > "$build/native-decoder.elf.txt"
  )
done
