package com.radiogolha;

import java.nio.ByteBuffer;

/** JNI bridge for the isolated FFmpeg playback experiment. */
public final class NativeDecoder {
    static {
        System.loadLibrary("native_decoder");
    }

    static final int END = -1;

    private NativeDecoder() {}

    public static native long create();
    public static native int open(long handle, String url, String caFile);
    public static native int read(long handle, ByteBuffer directBuffer);
    public static native void cancel(long handle);
    public static native void close(long handle);
}
