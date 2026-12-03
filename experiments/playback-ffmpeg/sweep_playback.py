"""Fresh-process live render sweep: python sweep_playback.py APP_EXE OUTPUT_DIRECTORY."""
import json
from pathlib import Path
import subprocess
import sys

app = str(Path(sys.argv[1]).resolve())
output = Path(sys.argv[2])
output.mkdir(parents=True, exist_ok=True)
presets = json.loads(subprocess.check_output([app, 'list'], text=True, timeout=5))
assert len(presets) == 8
all_passed = True
for preset in presets + [{'name': 'Golha explicit MMST', 'url': 'mmst://www.radiogolha.net/RadioGolha'}]:
    name = preset['name']
    result = subprocess.run([app, 'play', '14', '0.1', preset['url']], capture_output=True, text=True, timeout=24)
    (output / (name + '.jsonl')).write_text(result.stdout, encoding='utf-8')
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    starts = [r['decoderPid'] for r in rows if r['event'] == 'decoder']
    ends = [r for r in rows if r['event'] == 'decoder-exit']
    peaks = [r for r in rows if r['event'] == 'meter' and r['sessionPid'] == r['pid'] and r['peak'] > 0]
    advancing = any(b['decoderPid'] == a['decoderPid'] and b['position'] > a['position']
                    for a, b in zip(peaks, peaks[1:]))
    passed = (result.returncode == 0 and advancing and starts == [r['decoderPid'] for r in ends]
              and all(r['highWaterBytes'] <= 96000 for r in ends))
    all_passed &= passed
    print(json.dumps({'preset': name, 'pass': passed, 'openingUtc': rows[0]['utc'] if rows else None,
                      'appPid': rows[0]['pid'] if rows else None, 'decoderPids': starts,
                      'firstPeakMs': peaks[0]['selectedMs'] if peaks else None,
                      'peak': max((r['peak'] for r in peaks), default=0),
                      'highWaterBytes': max((r['highWaterBytes'] for r in ends), default=0),
                      'events': sorted(set(r['event'] for r in rows)), 'exit': result.returncode}), flush=True)
sys.exit(0 if all_passed else 1)
