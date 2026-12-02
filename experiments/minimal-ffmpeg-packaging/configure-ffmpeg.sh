#!/bin/sh
set -eu
export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=1795133900
# Keep the audit feature set, but use a fixed release epoch rather than the PE link wall clock.
sh ./configure --target-os=mingw32 --arch=x86_64 --cc=gcc \
    --enable-small --disable-autodetect --disable-everything \
    --disable-doc --disable-debug --disable-avdevice --disable-ffplay --disable-ffprobe --disable-x86asm \
    --enable-network --enable-schannel --enable-protocol=http,https,tcp,tls,mmsh,mmst,pipe,file \
    --enable-demuxer=asf,mp3,aac --enable-parser=mpegaudio,aac \
    --enable-decoder=mp3float,aac,wmav1,wmav2,wmapro,wmalossless,wmavoice \
    --enable-filter=aresample --enable-muxer=pcm_s16le --enable-encoder=pcm_s16le \
    --extra-ldflags=-Wl,--no-insert-timestamp
make -j"$1" ffmpeg.exe
strip ffmpeg.exe
