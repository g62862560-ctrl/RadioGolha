package com.radiogolha.audit.tls;

import android.app.Activity;
import android.app.Instrumentation;
import android.os.Bundle;
import android.util.Base64;
import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.net.Proxy;
import java.net.URL;
import java.nio.ByteBuffer;
import java.security.KeyStore;
import java.security.cert.CertificateFactory;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLException;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManagerFactory;
import com.radiogolha.NativeDecoder;

/** Separate signed instrumentation APK. Calls the target APK's bridge, not a copied .so. */
public final class TlsAudit extends Instrumentation {
    private static final int INVALID = -3, OPEN_FAILED = -4;
    private Bundle args;
    private final StringBuilder results = new StringBuilder();

    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        args = arguments;
        start();
    }

    @Override public void onStart() {
        Bundle out = new Bundle();
        int code = Activity.RESULT_CANCELED;
        try {
            String good = url("goodPort"), wrongName = url("wrongNamePort");
            check(!good.equals(wrongName), "fixture ports must be different");
            check(NativeDecoder.class.getClassLoader() == getTargetContext().getClassLoader(),
                  "NativeDecoder did not load from target APK");
            byte[] goodCa = Base64.decode(args.getString("fixtureCa"), Base64.DEFAULT);
            byte[] otherCa = Base64.decode(args.getString("otherCa"), Base64.DEFAULT);
            check(!java.util.Arrays.equals(goodCa, otherCa), "test roots must differ");
            SSLSocketFactory fixtureTrust = scopedTrust(goodCa), otherTrust = scopedTrust(otherCa);
            platform(good, fixtureTrust, true, "scoped matching IP/CA");
            platform(good, otherTrust, false, "scoped unrelated CA");
            platform(wrongName, fixtureTrust, false, "scoped wrong IP identity");
            platform(good, null, false, "platform default trust rejects fixture CA");
            platform(good, fixtureTrust, true, "scoped recovery");

            File goodPem = null, otherPem = null;
            try {
                goodPem = pem(goodCa);
                otherPem = pem(otherCa);
                ByteBuffer pcm = ByteBuffer.allocateDirect(3840);
                slots();
                // More than the handle-table capacity; one successful test after failures confirms recovery.
                for (int i = 0; i < 17; i++) {
                    nativeCase(good, goodPem, pcm, 0, "matching IP/CA");
                    nativeCase(good, otherPem, pcm, OPEN_FAILED, "unrelated CA");
                    nativeCase(wrongName, goodPem, pcm, OPEN_FAILED, "wrong IP identity");
                }
                nativeCase(good, goodPem, pcm, 0, "recovery");
                slots();
                results.append("\nNative: 18 matching opens with nonzero PCM, 17 unrelated-CA rejections, "
                    + "17 IP identity rejections; no rejected-handle PCM; stale IDs invalid; 16 slots reusable");
            } finally {
                if (goodPem != null) goodPem.delete();
                if (otherPem != null) otherPem.delete();
            }
            code = Activity.RESULT_OK;
        } catch (Exception | AssertionError | LinkageError failure) {
            results.append("\nFAIL: ").append(failure);
        } finally {
            out.putString(Instrumentation.REPORT_KEY_STREAMRESULT, results.toString() + "\n");
            finish(code, out);
        }
    }

    private String url(String key) {
        int port = Integer.parseInt(args.getString(key));
        check(port >= 1 && port <= 65535, "bad port");
        return "https://10.0.2.2:" + port + "/tone.mp3";
    }

    private File pem(byte[] data) throws Exception {
        File output = File.createTempFile("tls-audit-", ".pem", getTargetContext().getCacheDir());
        try (FileOutputStream stream = new FileOutputStream(output)) {
            stream.write(data);
        } catch (Exception failure) {
            output.delete();
            throw failure;
        }
        return output;
    }

    private static SSLSocketFactory scopedTrust(byte[] pem) throws Exception {
        KeyStore store = KeyStore.getInstance(KeyStore.getDefaultType());
        store.load(null, null);
        store.setCertificateEntry("fixture", CertificateFactory.getInstance("X.509")
            .generateCertificate(new ByteArrayInputStream(pem)));
        TrustManagerFactory tmf = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        tmf.init(store);
        SSLContext ssl = SSLContext.getInstance("TLS");
        ssl.init(null, tmf.getTrustManagers(), null);
        return ssl.getSocketFactory();
    }

    private void platform(String url, SSLSocketFactory socketFactory, boolean accept, String label) throws Exception {
        HttpsURLConnection conn = (HttpsURLConnection) new URL(url).openConnection(Proxy.NO_PROXY);
        if (socketFactory != null) conn.setSSLSocketFactory(socketFactory);
        // No custom HostnameVerifier, global TLS override, CA installation, or redirect.
        conn.setInstanceFollowRedirects(false);
        conn.setConnectTimeout(3000);
        conn.setReadTimeout(3000);
        conn.setRequestProperty("Connection", "close");
        try {
            int status = conn.getResponseCode();
            check(accept && status == 200, "platform " + label + " returned HTTP " + status);
            results.append("\nPlatform ").append(label).append(": HTTP 200");
        } catch (SSLException error) {
            if (accept) throw error;
            results.append("\nPlatform ").append(label).append(": ")
                .append(error.getClass().getSimpleName()).append(": ").append(error.getMessage());
        } finally {
            conn.disconnect();
        }
    }

    private static void nativeCase(String url, File pem, ByteBuffer pcm, int expected, String label) {
        long id = NativeDecoder.create();
        check(id > 0, "native create failed: " + label);
        try {
            int rc = NativeDecoder.open(id, url, pem.getAbsolutePath());
            check(rc == expected, "native " + label + ": expected " + expected + ", got " + rc);
            if (expected == 0) {
                boolean signal = false;
                for (int frame = 0; frame < 32 && !signal; frame++) {
                    int n = NativeDecoder.read(id, pcm);
                    check(n > 0 && n <= pcm.capacity() && n % 4 == 0, "expected aligned PCM; got " + n);
                    for (int i = 0; i < n; i++) signal |= pcm.get(i) != 0;
                }
                check(signal, "accepted TLS returned only silent PCM");
            } else {
                check(NativeDecoder.read(id, pcm) == INVALID, "rejected handle must remain unreadable");
            }
        } finally {
            NativeDecoder.close(id);
        }
        check(NativeDecoder.read(id, pcm) == INVALID, "stale handle still accepted");
        NativeDecoder.cancel(id);
        NativeDecoder.close(id);
    }

    private static void slots() {
        long[] ids = new long[17];
        try {
            for (int i = 0; i < ids.length; i++) {
                ids[i] = NativeDecoder.create();
                check(i == 16 ? ids[i] == 0 : ids[i] > 0, "unexpected native capacity at slot " + i);
            }
        } finally {
            for (long id : ids) NativeDecoder.close(id);
        }
    }

    private static void check(boolean condition, String detail) {
        if (!condition) throw new AssertionError(detail);
    }
}
