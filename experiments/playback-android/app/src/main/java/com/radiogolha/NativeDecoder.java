package com.radiogolha;

import java.nio.ByteBuffer;

/** JNI bridge for the isolated FFmpeg playback experiment. */
public final class NativeDecoder {
    static {
        System.loadLibrary("native_decoder");
    }

    static final int END = -1;
    static final int CANCELLED = -2;
    static final int INVALID = -3;
    static final int OPEN_FAILED = -4;
    static final int READ_FAILED = -5;
    static final int TIMEOUT = -6;

    private NativeDecoder() {}

    public static native long create();
    public static native int open(long handle, String url, String caFile);
    public static native int read(long handle, ByteBuffer directBuffer);
    public static native void cancel(long handle);
    public static native void close(long handle);
}
