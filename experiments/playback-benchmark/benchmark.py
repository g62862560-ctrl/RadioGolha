"""Release CLI benchmark. Bounded cases only; no soak switch."""
import argparse
import hashlib
import json
import os
import platform
import re
import statistics
import subprocess
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
BENCH = ROOT / 'bin/Release/net8.0-windows/Bench.exe'
PEAK = 0.0001


def expand(command, url, seconds):
    return [arg.replace('{url}', url).replace('{seconds}', str(seconds)) for arg in command]


class Fixture(ThreadingHTTPServer):
    def __init__(self, payload, pace):
        super().__init__(('127.0.0.1', 0), Handler)
        self.payload, self.pace = payload, pace
        self.online = True
        self.epoch = 0
        self.requests = []

    def url(self, case):
        return f'http://127.0.0.1:{self.server_port}/{case}.mp3'

    def cut(self):
        self.online = False
        self.epoch += 1


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        fixture = self.server
        path = urlsplit(self.path).path
        epoch = fixture.epoch
        started = time.perf_counter_ns()
        status = 200 if fixture.online else 503
        record = dict(path=path, status=status, range=self.headers.get('Range'),
                      user_agent=self.headers.get('User-Agent'), started_ns=started, body_bytes=0)
        fixture.requests.append(record)
        try:
            self.send_response(status)
            if status == 200:
                self.send_header('Content-Type', 'audio/mpeg')
            self.end_headers()
            if status != 200:
                return
            for offset in range(0, len(fixture.payload), 512):
                if epoch != fixture.epoch or not fixture.online:
                    break
                time.sleep(max(0, offset / fixture.pace - 0.1 - (time.perf_counter_ns() - started) / 1e9))
                if epoch != fixture.epoch:
                    break
                chunk = fixture.payload[offset:offset + 512]
                self.wfile.write(chunk)
                record['body_bytes'] += len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        finally:
            record['ended_ns'] = time.perf_counter_ns()


class Client:
    def __init__(self, command, folder, name, profile='standard'):
        self.lines = []
        self.profile = profile
        self.workers = set()
        self.worker_cursor = 0
        with (folder / f'{name}.stderr.log').open('w', encoding='utf-8') as err:
            self.launch = time.perf_counter_ns()
            self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=err, encoding='utf-8', errors='replace', cwd=ROOT)
        self.reader = threading.Thread(target=self.read, args=(folder / f'{name}.log',), daemon=True)
        self.reader.start()
        self.cursor = 0
        self.frequency = None

    def read(self, path):
        with path.open('w', encoding='utf-8') as log, self.proc.stdout as pipe:
            for line in pipe:
                self.lines.append(line.strip())
                log.write(line)

    def send(self, command):
        self.proc.stdin.write(command + '\n')
        self.proc.stdin.flush()

    def entries(self, offset=0, end=None):
        for line in self.lines[offset:end]:
            match = re.fullmatch(r'(\d+) (.*)', line)
            if not match:
                continue
            ticks, message = match.groups()
            if self.profile == 'mf':
                # Windows Stopwatch uses the same QPC clock as the meter and perf_counter.
                self.frequency = round(1 / time.get_clock_info('perf_counter').resolution)
                message = message.partition(' ')[2]
                if message == 'shell-ready':
                    message = 'ready'
                elif message.startswith('state opening '):
                    message = 'request ' + message
                elif message.startswith('state stopped reason=cancelled'):
                    message = 'stopped'
                elif message.startswith('decoded-nonzero '):
                    message = 'decoded ' + message
            event, _, data = message.partition(' ')
            if event == 'clock':
                self.frequency = int(data)
            if self.frequency:
                yield int(ticks) * 1_000_000_000 // self.frequency, event, data

    def sync_workers(self, meter):
        if self.profile != 'mf':
            return
        offset = len(self.lines)
        worker_ids = set(self.workers)
        for line in self.lines[self.worker_cursor:offset]:
            opening = re.search(r' state opening .* worker=(\d+)', line)
            if opening:
                worker_ids.add(int(opening[1]))
        self.worker_cursor = offset
        if worker_ids != self.workers:
            self.workers = worker_ids
            meter.send(' '.join(map(str, sorted(worker_ids | {self.proc.pid}))))

    def wait(self, event, until):
        while time.monotonic() < until:
            end = len(self.lines)
            for index in range(self.cursor, end):
                for timestamp, kind, _ in self.entries(index, index + 1):
                    if kind == event:
                        self.cursor = index + 1
                        return timestamp
            self.cursor = end
            if self.proc.poll() is not None:
                break
            time.sleep(0.01)
        return None

    def close(self, quit_command=True):
        forced = False
        if quit_command and self.proc.poll() is None:
            try:
                self.send('quit')
            except OSError:
                pass
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            forced = True
            subprocess.run(['taskkill', '/PID', str(self.proc.pid), '/T', '/F'],
                           capture_output=True, timeout=5, check=False)
            if self.proc.poll() is None:
                self.proc.kill()
            self.proc.wait(timeout=2)
        self.reader.join(timeout=2)
        return dict(exit_code=self.proc.returncode, forced_exit=forced, stdout_closed=not self.reader.is_alive())


def ms(start, end):
    return round((end - start) / 1e6, 2) if start is not None and end is not None else None


def peaks(meter, offset, pids):
    samples = {}
    for ns, event, data in meter.entries(offset):
        if event == 'peak':
            pid, value = data.split()
            if int(pid) in pids:
                # Session observations for different PIDs are virtually simultaneous.
                bucket = ns // 1_000_000
                if bucket not in samples or samples[bucket][1] < float(value):
                    samples[bucket] = ns, float(value)
    return list(samples.values())


def trial(client, meter, fixture, name, timeout, restore=False):
    pid = client.proc.pid
    origin = len(meter.lines)
    row = dict(name=name, pid=pid, url=fixture.url(name))
    begun = time.perf_counter_ns()
    client.send(('play 0.2 ' if client.profile == 'mf' else 'play ') + row['url'])
    requested = client.wait('request', time.monotonic() + min(2, timeout))
    end = begun + int(timeout * 1e9)

    def wait_for_peak(after, deadline):
        while time.perf_counter_ns() < deadline and client.proc.poll() is None and meter.proc.poll() is None:
            client.sync_workers(meter)
            for ns, peak in peaks(meter, origin, client.workers | {pid}):
                if after <= ns <= deadline and peak > PEAK:
                    return ns
            time.sleep(0.025)
        return None

    first = wait_for_peak(requested or begun, end)
    row.update(parent_send_to_peak_ms=ms(begun, first), request_to_peak_ms=ms(requested, first),
               launch_to_peak_ms=ms(client.launch, first), request_ns=requested, first_peak_ns=first)
    if first is not None:
        time.sleep(0.6)
        if restore:
            row['cut_ns'] = time.perf_counter_ns()
            fixture.cut()
            try:
                time.sleep(5)
            finally:
                fixture.online = True
                row['restore_ns'] = time.perf_counter_ns()
            client.sync_workers(meter)
            outage = [(ns, peak) for ns, peak in peaks(meter, origin, client.workers | {pid})
                      if row['cut_ns'] <= ns < row['restore_ns']]
            # Require observed silence before calling a subsequent nonzero peak a recovery.
            tail = [peak for ns, peak in outage if ns >= row['restore_ns'] - 500_000_000]
            row['silence_before_restore'] = len(tail) >= 3 and max(tail) <= PEAK
            if row['silence_before_restore']:
                resumed = wait_for_peak(row['restore_ns'], row['restore_ns'] + 30_000_000_000)
                row['restore_to_peak_ms'] = ms(row['restore_ns'], resumed)
    stop_sent = time.perf_counter_ns()
    client.send('stop')
    stop = client.wait('stopped', time.monotonic() + 2)
    time.sleep(0.25)
    client.sync_workers(meter)
    after_stop = [p for t, p in peaks(meter, origin, client.workers | {pid}) if stop is not None and t > stop + 100_000_000]
    row.update(stop_ack_ms=ms(stop_sent, stop), post_stop_peaks=sum(p > PEAK for p in after_stop),
               post_stop_samples=len(after_stop))
    events = list(client.entries())
    decoded = next((t for t, event, _ in events if event == 'decoded' and (requested or begun) <= t <= stop_sent), None)
    row['request_to_decoded_ms'] = ms(requested, decoded)
    samples = [(ns, *map(float, data.split()[1:])) for ns, kind, data in meter.entries(origin)
               if kind == 'resource' and int(data.split()[0]) == pid and begun <= ns <= stop_sent]
    if samples:
        row.update(peak_ws_bytes=int(max(s[2] for s in samples)), peak_private_bytes=int(max(s[3] for s in samples)),
                   last_handles=int(samples[-1][4]), resource_samples=len(samples))
    if len(samples) >= 2:
        start, end = samples[0], samples[-1]
        row['cpu_pct_one_core'] = round((end[1] - start[1]) / ((end[0] - start[0]) / 1e6) * 100, 2)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tone', type=Path, required=True)
    parser.add_argument('--tone-seconds', type=float, default=45)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--native', type=Path)
    parser.add_argument('--manifest', type=Path, help='JSON map of adapter names to persistent command argv arrays')
    parser.add_argument('--adapter', default='vlc')
    parser.add_argument('--profile', choices=('standard', 'mf'), default='standard')
    parser.add_argument('--count', type=int, default=10)
    parser.add_argument('--stress', type=int, default=0)
    parser.add_argument('--restore', action='store_true')
    parser.add_argument('--timeout', type=float, default=10)
    parser.add_argument('--render-slot-confirmed', action='store_true')
    options = parser.parse_args()
    if not options.render_slot_confirmed:
        parser.error('Confirm an exclusive shared-device test slot before starting render tests.')
    if not (0 <= options.count <= 10 and 0 <= options.stress <= 100 and 1 <= options.timeout <= 20
            and options.tone_seconds > options.timeout):
        parser.error('case counts/durations out of bounds')
    if options.manifest:
        command = json.loads(options.manifest.read_text(encoding='utf-8'))[options.adapter]
    elif options.adapter == 'vlc' and options.native:
        command = [str(BENCH), 'vlc', str(options.native.resolve())]
    else:
        parser.error('Specify --native for VLC or --manifest for another adapter.')
    data = options.tone.read_bytes()
    if not data:
        parser.error('Fixture must not be empty')
    folder = options.output.resolve()
    if not folder.is_relative_to(ROOT):
        parser.error('Keep output under experiments/playback-benchmark')
    folder.mkdir(parents=True, exist_ok=False)
    rows = []
    summary = dict(adapter=options.adapter, command=command, elapsed_clock='QPC',
                   host=platform.platform(), logical_cpus=os.cpu_count(), count=options.count,
                   stress=options.stress, restore=options.restore, timeout=options.timeout,
                   utc=datetime.now(timezone.utc).isoformat(), tone_bytes=len(data),
                   tone_sha256=hashlib.sha256(data).hexdigest(), tone_seconds=options.tone_seconds)
    with Fixture(data, len(data) / options.tone_seconds) as fixture:
        thread = threading.Thread(target=fixture.serve_forever)
        thread.start()
        meter = None

        def group(name, cases):
            client = Client(command, folder, name, options.profile)
            current = None
            try:
                ready = client.wait('ready', time.monotonic() + 7)
                if ready is None:
                    raise RuntimeError(f'{name} startup deadline or adapter exited')
                meter.send(str(client.proc.pid))
                for case in cases:
                    current = dict(name=case, pid=client.proc.pid)
                    rows.append(current)
                    current.update(trial(client, meter, fixture, case, options.timeout, case == 'restore'),
                                   launch_to_ready_ms=ms(client.launch, ready))
                    print(json.dumps(current), flush=True)
                    if current['stop_ack_ms'] is None:
                        break
            except (OSError, RuntimeError) as error:
                if current is None:
                    current = dict(name=next(iter(cases)), pid=client.proc.pid)
                    rows.append(current)
                current['error'] = str(error)
            finally:
                try:
                    meter.send('')
                finally:
                    cleanup = client.close()
                    if current is not None:
                        current.update(cleanup)

        try:
            meter = Client([str(BENCH), 'meter'], folder, 'meter')
            if meter.wait('ready', time.monotonic() + 5) is None:
                raise RuntimeError('WASAPI meter not ready; see stderr')
            for i in range(options.count):
                name = f'cold-{i + 1:02}'
                group(name, [name])
            if options.count:
                group('warm', ['prime'] + [f'warm-{i + 1:02}' for i in range(options.count)])
            if options.stress:
                group('stress', [f'stress-{i + 1:03}' for i in range(options.stress)])
            if options.restore:
                group('restore', ['restore'])
        finally:
            if meter is not None:
                summary['meter_cleanup'] = meter.close(quit_command=False)
            fixture.cut()
            fixture.shutdown()
            thread.join()
            cases = defaultdict(list)
            for row in rows:
                case = row['name']
                requests = [r for r in fixture.requests if r['path'] == f'/{case}.mp3']
                row['requests'] = len(requests)
                row['range_requests'] = sum(r['range'] is not None for r in requests)
                row['served_body_bytes'] = sum(r['body_bytes'] for r in requests)
                cases[case.split('-')[0]].append(row)
            for kind, samples in cases.items():
                values = [r['request_to_peak_ms'] for r in samples if r.get('request_to_peak_ms') is not None]
                summary[kind] = dict(attempts=len(samples), render_observed=len(values),
                                     median_request_to_peak_ms=statistics.median(values) if values else None,
                                     stop_acknowledged=sum(r.get('stop_ack_ms') is not None for r in samples))
            summary.update(rows=rows, http=fixture.requests)
            (folder / 'results.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
