"""Report fixed, non-overlapping spectral windows from a stereo/mono PCM16 WAV."""
import argparse
import csv
import sys
import wave

import numpy as np


def windows(audio, rate):
    n = round(rate * 0.25)
    taper = np.hanning(n)[:, None]
    hz = np.fft.rfftfreq(n, 1 / rate)
    bands = [(abs(hz - f) <= 8) for f in (440, 880)]
    for i in range(0, len(audio) - n + 1, n):
        x = audio[i:i + n]
        rms = np.sqrt(np.mean(x ** 2))
        p = (abs(np.fft.rfft(x * taper, axis=0)) ** 2).sum(axis=1)
        peak = int(hz[1 + np.argmax(p[1:])]) if p[1:].any() else 0
        frac = [p[b].sum() / p.sum() if p.any() else 0 for b in bands]
        db = 20 * np.log10(max(rms, 1e-8))
        if db < -55:
            label = 'quiet'
        elif min(frac) >= 0.10:
            label = 'overlap'
        elif max(frac) >= 0.75:
            label = 'AB'[int(frac[1] > frac[0])]
        else:
            label = 'other'
        yield dict(start_s=round(i / rate, 6), end_s=round((i + n) / rate, 6),
                   label=label, rms_dbfs=round(db, 2), peak_hz=peak,
                   frac_440=round(frac[0], 4), frac_880=round(frac[1], 4))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wav')
    args = parser.parse_args()
    writer = None
    with wave.open(args.wav, 'rb') as wav:
        channels, rate = wav.getnchannels(), wav.getframerate()
        if wav.getsampwidth() != 2 or channels not in (1, 2) or rate < 8000:
            parser.error('expected mono/stereo PCM16 sampled at 8 kHz or higher')
        size = round(rate * 0.25)
        for start in range(0, wav.getnframes() - size + 1, size):
            buf = wav.readframes(size)
            if len(buf) != size * channels * 2:
                parser.error('truncated WAV')
            x = np.frombuffer(buf, '<i2').reshape(-1, channels).astype(float) / 32768
            row = next(windows(x, rate))
            row.update(start_s=round(start / rate, 6), end_s=round((start + size) / rate, 6))
            if writer is None:
                writer = csv.DictWriter(sys.stdout, fieldnames=row, lineterminator='\n')
                writer.writeheader()
            writer.writerow(row)
    if writer is None:
        parser.error('no complete 250 ms windows')


if __name__ == '__main__':
    main()
