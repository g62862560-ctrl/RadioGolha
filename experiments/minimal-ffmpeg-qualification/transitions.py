"""Switch the audited Windows portable through rendered streams via its actual WinForms controls."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'minimal-ffmpeg-winforms'))
from test_winforms import (StallHandler, USER, c, enumerate_windows, exited,
                           play_station, send, wait_for)


PRESETS = Path(__file__).resolve().parents[2] / 'src/RadioGolha/radios.json'
APP = 'RadioGolha.Ffmpeg.WinForms.exe'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def make_fixtures(folder, encoder):
    fixtures = {}
    for suffix, codec, mux, frequency, media, flags in (
        ('mp3', 'libmp3lame', 'mp3', 440, 'audio/mpeg', ['-write_xing', '0', '-id3v2_version', '0']),
        ('aac', 'aac', 'adts', 660, 'audio/aac', []),
    ):
        target = folder / suffix
        subprocess.run([encoder, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
                        f'sine=frequency={frequency}:sample_rate=48000', '-t', '3', '-b:a', '96k',
                        '-c:a', codec, '-f', mux, *flags, str(target)], check=True)
        fixtures['/tone.' + suffix] = (target.read_bytes(), media, frequency)
    return fixtures


def first_rows_after_launch(rows, app_pid):
    launches = [row for row in rows if row['event'] == 'decoder']
    if len(launches) != 1:
        return None
    launch = launches[0]
    pid = launch['decoderPid']
    after = rows[rows.index(launch) + 1:]
    rendered = next((r for r in after if r['event'] == 'rendering' and r['decoderPid'] == pid
                     and r['pid'] == app_pid and r['position'] > 0), None)
    if not rendered:
        return None
    meter = [r for r in after[after.index(rendered) + 1:] if r['event'] == 'meter' and
             r['pid'] == app_pid == r['sessionPid'] and r['decoderPid'] == pid and r['peak'] > 0]
    if len(meter) >= 2 and meter[0]['position'] < meter[-1]['position'] and not any(
            r['event'] == 'decoder-exit' and r['decoderPid'] == pid for r in after):
        return launch, rendered, meter[0], meter[-1]
    return None


def run_suite(app, profile, stations, requests, timeout, report):
    profile.mkdir()
    (profile / '.radio_golha_stations.json').write_text(json.dumps(stations), encoding='utf-8')
    log = profile / 'events.jsonl'
    process = subprocess.Popen([app, '--test-profile', profile, '--diagnostics', log])
    report.update(app_pid=process.pid, stages=[])
    window = None
    seen = set()
    previous = None
    previous_name = None

    def rows():
        if process.poll() is not None and not log.exists():
            raise RuntimeError(f'app exited {process.returncode} before emitting diagnostics')
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines() if line.endswith('}')]

    try:
        window = wait_for(lambda: next((h for h, pid, t, _ in enumerate_windows()
                                       if pid == process.pid and 'Radio Golha' in t), None), 10)
        children = enumerate_windows(window)
        text = next(h for h, _, _, k in children if '.edit.' in k.lower() or k.lower() == 'edit')
        play = next(h for h, _, t, _ in children if t == 'Play')
        for stage, station in enumerate(stations[i] for i in requests):
            offset = len(rows())
            request_offset = len(report.get('http_requests', []))
            step = {'transition': stage, 'from': previous_name, 'to': station['name'], 'url': station['url']}
            report['stages'].append(step)
            if previous is not None:
                assert not exited(previous), f'prior decoder {previous} exited before switch'
            start = time.monotonic()
            step['play_request_utc'] = datetime.now(timezone.utc).isoformat()
            play_station(station['url'], text, play)
            try:
                launch, rendered, first, last = wait_for(
                    lambda: first_rows_after_launch(rows()[offset:], process.pid), timeout)
                step['confirmed_ms'] = round((time.monotonic() - start) * 1000)
                step['events'] = rows()[offset:]
                pid = launch['decoderPid']
                assert pid not in seen and not exited(pid), f'new decoder {pid} not unique and active'
                assert datetime.fromisoformat(launch['utc']) >= datetime.fromisoformat(step['play_request_utc'])
                if previous is not None:
                    old_exit = next((r for r in step['events'] if r['event'] == 'decoder-exit'
                                     and r['decoderPid'] == previous), None)
                    assert old_exit and exited(previous), f'prior decoder {previous} was not reaped'
                    assert step['events'].index(old_exit) < step['events'].index(launch), 'overlapping decoders'
                    step['prior_decoder_os_exited'] = True
                assert not any(r['event'] in {'reconnecting', 'ui-stopped', 'ui-playback-failed'}
                               for r in step['events']), 'unexpected retry, Stop or failure during switch'
                if 'http_requests' in report:
                    assert [r['path'] for r in report['http_requests'][request_offset:]] == [
                        '/' + station['url'].rsplit('/', 1)[-1]], 'unexpected fixture request(s)'
                step.update(decoder_pid=pid, render_ms=rendered['selectedMs'],
                            first_positive_ms=first['selectedMs'], positive_peaks=[first['peak'], last['peak']],
                            positive_positions=[first['position'], last['position']], passed=True)
                seen.add(pid)
                previous, previous_name = pid, station['name']
                if stage % 10 == 0:
                    print(f'{stage}: {station["name"]} {step["confirmed_ms"]}ms', flush=True)
            except (TimeoutError, AssertionError) as err:
                step.update(failure=str(err), events=rows()[offset:])
                break
    finally:
        before_close = len(rows())
        close_start = time.monotonic()
        if window:
            USER.PostMessageW(window, 0x0010, 0, 0)  # WM_CLOSE while last stream is active
        forced = False
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            forced = True
            process.kill()
            process.wait()
        events = rows()
        launches = Counter(r['decoderPid'] for r in events if r['event'] == 'decoder')
        reaped = Counter(r['decoderPid'] for r in events if r['event'] == 'decoder-exit')
        still_running = [pid for pid in launches if not exited(pid)]
        tail = events[before_close:]
        clean = (not forced and process.returncode == 0 and not still_running and launches == reaped
                 and any(r['event'] == 'ui-stopped' for r in tail))
        report['exit'] = dict(app_exit_code=process.returncode, forced=forced, clean=clean,
                              close_ms=round((time.monotonic() - close_start) * 1000),
                              launched=sum(launches.values()), reaped=sum(reaped.values()),
                              surviving_decoder_pids=still_running, events=tail)
        report['passed_transitions'] = sum(bool(r.get('passed')) and r['transition'] > 0
                                           for r in report['stages'])
        report['passed'] = clean and len(seen) == len(requests)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package_manifest', type=Path, help='Audited final-package.json with extracted Folder and Zip')
    parser.add_argument('--results', type=Path, required=True)
    parser.add_argument('--count', type=int, default=100)
    parser.add_argument('--encoder', default='ffmpeg', help='Full FFmpeg used only for fixture generation')
    parser.add_argument('--live-preset', type=int, action='append', help='Run separate 1-based preset sequence')
    parser.add_argument('--live-only', action='store_true', help='Append only live results to existing JSON')
    args = parser.parse_args()
    if args.count < 1 or (args.live_only and not args.live_preset):
        parser.error('positive --count required; --live-only requires --live-preset')
    presets = json.loads(PRESETS.read_text(encoding='utf-8-sig'))
    if args.live_preset and (any(i < 1 or i > len(presets) for i in args.live_preset) or
                             any(a == b for a, b in zip(args.live_preset, args.live_preset[1:]))):
        parser.error('--live-preset must use valid distinct consecutive station indices')
    manifest = json.loads(args.package_manifest.read_text(encoding='utf-8-sig'))
    folder = Path(manifest['Folder'])
    app = folder / APP
    signature = dict(zip_sha256=digest(Path(manifest['Zip'])), app_sha256=digest(app),
                     decoder_sha256=digest(folder / 'ffmpeg.exe'))
    assert signature['zip_sha256'].upper() == manifest['ZipSha256'].upper(), 'ZIP digest mismatch'
    report = json.loads(args.results.read_text(encoding='utf-8')) if args.live_only else {
        'package': signature, 'started_utc': datetime.now(timezone.utc).isoformat()}
    assert report['package'] == signature, 'cannot append evidence from a different package'

    def save():
        args.results.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    with tempfile.TemporaryDirectory(prefix='rg-render-switch-') as scratch:
        scratch = Path(scratch)
        if not args.live_only:
            fixtures = make_fixtures(scratch, args.encoder)
            controlled = report['controlled'] = dict(requested_transitions=args.count, http_requests=[], fixtures={
                path: dict(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data), content_type=media,
                           tone_hz=frequency)
                for path, (data, media, frequency) in fixtures.items()})
            closing = threading.Event()

            class Handler(StallHandler):
                def do_GET(self):
                    if self.path not in fixtures:
                        self.send_error(404)
                        return
                    controlled['http_requests'].append(dict(path=self.path, utc=datetime.now(timezone.utc).isoformat()))
                    data, media, _ = fixtures[self.path]
                    self.send_response(200)
                    self.send_header('Content-Type', media)
                    self.end_headers()
                    self.wfile.write(data)  # Seed three seconds so FFmpeg can probe without a startup stall.
                    while not closing.is_set():
                        for i in range(30):
                            if closing.wait(0.1):
                                return
                            self.wfile.write(data[i * len(data) // 30:(i + 1) * len(data) // 30])

            try:
                with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
                    thread = threading.Thread(target=server.serve_forever, daemon=True)
                    thread.start()
                    base = f'http://127.0.0.1:{server.server_port}'
                    stations = [dict(name=f'Loopback {path.rsplit(".", 1)[1].upper()}', url=base + path)
                                for path in fixtures]
                    try:
                        run_suite(app, scratch / 'controlled', stations, [i % 2 for i in range(args.count + 1)],
                                  8, controlled)
                    finally:
                        closing.set()
                        server.shutdown()
            finally:
                save()
        if args.live_preset:
            try:
                live = report['live'] = dict(preset_indices=args.live_preset,
                                             started_utc=datetime.now(timezone.utc).isoformat())
                run_suite(app, scratch / 'live', presets, [i - 1 for i in args.live_preset], 18, live)
            finally:
                save()
    return int(any(not report[k]['passed'] for k in ('controlled', 'live') if k in report))


if __name__ == '__main__':
    raise SystemExit(main())
