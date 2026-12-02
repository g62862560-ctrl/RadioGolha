package example.radioprobe;

import android.app.Activity;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.os.Bundle;
import android.util.Log;
import android.widget.Button;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;

/** Fixed-input, one-second decode/render probe. Not a service or general URI player. */
public final class Probe extends Activity {
    static { System.loadLibrary("ffmpegprobe"); }
    private static native byte[] decode(String url);
    private static final String TAG = "PhaseDProbe";
    private static final int RATE = 48000;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Button run = new Button(this);
        run.setText("Run one-second audio probe");
        setContentView(run);
        run.setOnClickListener(v -> {
            run.setEnabled(false);
            new Thread(() -> {
                try {
                    String test = getIntent().getStringExtra("test");
                    String input;
                    if ("mmst".equals(test)) input = "mmst://www.radiogolha.net/RadioGolha";
                    else if ("mmsh".equals(test)) input = "mmsh://www.radiogolha.net:8080/RadioGolha";
                    else if ("mp3".equals(test)) input = copyAsset("tone.mp3");
                    else if ("aac".equals(test)) input = copyAsset("tone.aac");
                    else input = copyAsset("tone.asf");
                    play(decode(input));
                } catch (IOException | RuntimeException | AssertionError e) {
                    Log.e(TAG, "Probe failed", e);
                } finally {
                    runOnUiThread(() -> run.setEnabled(true));
                }
            }, "phase-d-probe").start();
        });
    }

    private String copyAsset(String name) throws IOException {
        File output = new File(getCacheDir(), name);
        try (InputStream in = getAssets().open(name); FileOutputStream out = new FileOutputStream(output)) {
            byte[] buf = new byte[8192];
            for (int n; (n = in.read(buf)) != -1;) out.write(buf, 0, n);
        }
        return output.getAbsolutePath();
    }

    private static void play(byte[] pcm) {
        if (pcm == null || pcm.length != RATE * 4) throw new AssertionError("Expected one second of PCM");
        int peak = 0;
        for (int i = 0; i < pcm.length; i += 2) {
            peak = Math.max(peak, Math.abs((short) ((pcm[i] & 255) | pcm[i + 1] << 8)));
        }
        if (peak == 0) throw new AssertionError("PCM is silent");
        AudioTrack track = new AudioTrack.Builder()
            .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build())
            .setAudioFormat(new AudioFormat.Builder().setSampleRate(RATE)
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_STEREO).build())
            .setTransferMode(AudioTrack.MODE_STATIC).setBufferSizeInBytes(pcm.length).build();
        try {
            int written = track.write(pcm, 0, pcm.length);
            if (written != pcm.length) throw new AssertionError("AudioTrack wrote " + written);
            track.play();
            // shortcut: finite static sample only; replace with a streaming writer for lifecycle tests.
            long deadline = android.os.SystemClock.elapsedRealtime() + 3000;
            while (track.getPlaybackHeadPosition() < RATE && android.os.SystemClock.elapsedRealtime() < deadline) {
                android.os.SystemClock.sleep(20);
            }
            if (track.getPlaybackHeadPosition() < RATE) throw new AssertionError("Playback head did not drain");
            Log.i(TAG, "decoded=" + pcm.length + " peak=" + peak + " playbackFrames=" + track.getPlaybackHeadPosition());
        } finally { track.release(); }
    }
}
