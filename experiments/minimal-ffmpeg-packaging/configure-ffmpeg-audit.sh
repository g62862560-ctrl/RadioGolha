#!/bin/sh
set -eu
# Historical audit recipe (the binary retains its original link timestamp).
sh ./configure --target-os=mingw32 --arch=x86_64 --cc=gcc --enable-small --disable-autodetect --disable-everything --disable-doc --disable-debug --disable-avdevice --disable-ffplay --disable-ffprobe --disable-x86asm --enable-network --enable-schannel --enable-protocol=http,https,tcp,tls,mmsh,mmst,pipe,file --enable-demuxer=asf,mp3,aac --enable-parser=mpegaudio,aac --enable-decoder=mp3float,aac,wmav1,wmav2,wmapro,wmalossless,wmavoice --enable-filter=aresample --enable-muxer=pcm_s16le --enable-encoder=pcm_s16le
make -j8
strip ffmpeg.exe
