"""Drive only the full RadioGolha FFmpeg app on an explicitly selected emulator."""

import argparse
import json
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from typing import NamedTuple

APP = 'com.radiogolha.ffmpeg'
ACTIVITY = APP + '/com.radiogolha.MainActivity'
TAG = 'RadioGolhaRender'
MARKER = 'RadioGolhaTest'
SEEDS = Path(__file__).resolve().parents[3] / 'src/RadioGolha/radios.json'


class LogEntry(NamedTuple):
    stamp: float
    pid: int
    tag: str
    message: str


def log_entry(line):
    m = re.fullmatch(r'\s*(\d+\.\d+)\s+(\d+)\s+\d+\s+[VDIWEFAS]\s+([\w.-]+)\s*:\s*(.*?)\s*', line)
    if m:
        return LogEntry(float(m[1]), int(m[2]), m[3], m[4])
    return None


def render_event(entry, pid):
    if entry and entry.pid == pid and entry.tag == TAG:
        if m := re.fullmatch(r'rendered generation=(\d+) frames=([1-9]\d*)', entry.message):
            return 'rendered', int(m[1]), int(m[2])
        if m := re.fullmatch(r'(stopped|released) generation=(\d+)', entry.message):
            return m[1], int(m[2]), None
    return None


def assess(events, action, highest, old):
    if action == 'render':
        ended = {gen for kind, gen, _ in events if kind == 'released'}
        if old is not None and old not in ended:
            return None
        if old is not None:
            release_at = next(i for i, e in enumerate(events) if e[:2] == ('released', old))
            if any(k == 'rendered' and g > highest for k, g, _ in events[:release_at]):
                raise RuntimeError('New AudioTrack rendered before previous generation released')
        return next((g for k, g, _ in events if k == 'rendered' and g > highest and g not in ended), None)
    if any(k == 'rendered' for k, _, _ in events):
        raise RuntimeError(f'Unexpected render after {action}')
    if action == 'stop':
        stopped = {g for k, g, _ in events if k == 'stopped' and g >= highest}
        released = {g for k, g, _ in events if k == 'released' and g >= highest}
        if stopped & released:
            return max(stopped & released)
    return None


def text_matches(value, text):
    value = value.strip()
    return value == text or value.endswith(' ' + text)


def find_node(tree, resource=None, text=None):
    nodes = [n for n in tree.iter('node') if n.get('package') == APP
             and (resource is None or n.get('resource-id') in (f'{APP}:id/{resource}', f'com.radiogolha:id/{resource}'))
             and (text is None or text_matches(n.get('text', ''), text))]
    if len(nodes) != 1:
        raise RuntimeError(f'Expected one visible node for {resource or text}, found {len(nodes)}')
    return nodes[0]


def point(node):
    m = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds', ''))
    if not m or int(m[1]) >= int(m[3]) or int(m[2]) >= int(m[4]):
        raise RuntimeError('UI node has invalid or empty bounds')
    return str((int(m[1]) + int(m[3])) // 2), str((int(m[2]) + int(m[4])) // 2)


def control_point(node):
    if node.get('enabled') != 'true' or node.get('clickable') != 'true':
        raise RuntimeError('UI control is disabled or not clickable')
    return point(node)


def safe_url(value):
    # adb input text interprets % sequences; exact XML read-back guards against IME transformations.
    if not re.fullmatch(r'[-A-Za-z0-9._:/;]+', value):
        raise ValueError('Use a simple fixture URL without credentials, queries, or escapes')
    return value


class Run:
    def __init__(self, args):
        self.args = args
        self.out = args.out
        self.base = [args.adb, '-s', args.serial]
        self.run_id = uuid.uuid4().hex[:12]
        self.lines = queue.Queue()
        self.highest = 0
        self.index = 0
        self.pid = None
        self.reader = None
        self.logger = None
        self.remote_xml = f'/sdcard/radiogolha-{self.run_id}.xml'

    def adb(self, *args, timeout=25):
        p = subprocess.run(self.base + list(args), capture_output=True, encoding='utf-8', errors='replace', timeout=timeout)
        if p.returncode:
            detail = p.stderr.strip() or p.stdout.strip()[-1000:]
            raise RuntimeError(f'adb {args[:3]} (exit {p.returncode}): {detail}')
        return p.stdout

    def save(self, name, text):
        (self.out / name).write_text(text, encoding='utf-8')

    def report(self, **record):
        record = dict(host_utc_epoch=time.time(), **record)
        with (self.out / 'results.jsonl').open('a', encoding='utf-8') as file:
            print(json.dumps(record), file=file)
        print(json.dumps(record), flush=True)

    def start(self):
        if self.adb('get-state').strip() != 'device' or not self.args.serial.startswith('emulator-'):
            raise RuntimeError('Select a booted emulator explicitly')
        if self.adb('shell', 'getprop', 'sys.boot_completed').strip() != '1':
            raise RuntimeError('Emulator has not finished booting')
        self.save('package.txt', self.adb('shell', 'dumpsys', 'package', APP))
        self.save('device.txt', self.adb('shell', 'getprop', 'ro.build.fingerprint') +
                  self.adb('shell', 'getprop', 'ro.product.cpu.abilist') +
                  self.adb('shell', 'getconf', 'PAGE_SIZE'))
        self.report(mode=self.args.mode, serial=self.args.serial, artifact=self.args.artifact,
                    tap_timeout_s=self.args.timeout, quiet_s=self.args.quiet)
        result = self.adb('shell', 'am', 'start', '-W', '-S', '-n', ACTIVITY)
        self.save('launch.txt', result)
        if 'Status: ok' not in result:
            raise RuntimeError('Failed to launch full app; see launch.txt')
        self.pid = self.check_pid()
        self.logger = subprocess.Popen(self.base + ['logcat', '-b', 'main', '-v', 'epoch',
                                       f'{TAG}:I', 'RadioGolhaAudioTrack:D', f'{MARKER}:I', '*:S'], stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
        self.reader = threading.Thread(target=self.read_logs, daemon=True)
        self.reader.start()
        deadline = time.monotonic() + 15
        tree = None
        while time.monotonic() < deadline:
            try:
                tree = self.ui()
                find_node(tree, resource='favorites_only')
                find_node(tree, resource='autoplay_select')
                find_node(tree, resource='autoplay_startup')
                break
            except (RuntimeError, subprocess.SubprocessError, ET.ParseError):
                time.sleep(0.5)
        if tree is None:
            raise RuntimeError('App UI did not settle after launch')
        for control in ('favorites_only', 'autoplay_select', 'autoplay_startup'):
            if find_node(tree, resource=control).get('checked') != 'false':
                raise RuntimeError(f'Disable {control} before running the harness')
        if self.text(tree, 'status') not in ('Ready', 'Stopped'):
            raise RuntimeError('Expected idle app; disable startup autoplay before launch')

    def read_logs(self):
        with (self.out / 'events.log').open('w', encoding='utf-8', buffering=1) as file:
            for line in self.logger.stdout:
                file.write(line)
                if entry := log_entry(line):
                    self.lines.put(entry)
        self.lines.put(None)

    def check_pid(self):
        raw = self.adb('shell', 'pidof', APP).strip()
        if not raw.isdigit() or (self.pid is not None and int(raw) != self.pid):
            raise RuntimeError(f'Expected one unchanged application PID, got {raw!r}')
        return int(raw)

    def ui(self):
        last_error = ''
        for attempt in range(4):
            dump = self.adb('shell', f'rm -f {self.remote_xml} && uiautomator dump {self.remote_xml} 2>&1')
            if 'dumped to:' in dump.lower():
                try:
                    xml = self.adb('exec-out', 'cat', self.remote_xml)
                    self.save('last-ui.xml', xml)
                    return ET.fromstring(xml)
                except (RuntimeError, ET.ParseError) as exc:
                    last_error = str(exc)
            else:
                last_error = dump.strip()
            time.sleep(0.5 if attempt == 0 else 1.0)
        raise RuntimeError(f'UIAutomator dump failed: {last_error}')

    @staticmethod
    def text(tree, resource):
        return find_node(tree, resource=resource).get('text', '')

    def ime_visible(self):
        state = self.adb('shell', 'dumpsys input_method')
        shown = re.findall(r'\bmInputShown=(true|false)\b', state)
        if not shown:
            raise RuntimeError('Cannot verify IME visibility on this emulator image')
        return 'true' in shown

    def set_url(self, url):
        url = safe_url(url)
        tree = self.ui()
        field = find_node(tree, resource='url')
        if field.get('text') != url:
            x, y = point(field)
            # End then delete each existing character: Ctrl+A handling varies between emulator IMEs.
            length = len(field.get('text', '').encode('utf-16-le')) // 2
            self.adb('shell', f"input tap {x} {y} && input keyevent KEYCODE_MOVE_END " +
                     'KEYCODE_DEL ' * length + f"&& input text '{url}'")
            tree = self.ui()
        if self.text(tree, 'url') != url:
            raise RuntimeError('Typed URL did not round-trip through the UI')
        return tree

    def select_station(self, name, url):
        tree = self.ui()
        if self.text(tree, 'url') != url:
            self.set_url(url)
            tree = self.ui()
        if self.text(tree, 'url') != url:
            raise RuntimeError(f'Preset {name} did not select its exact seed URL')
        return tree

    def begin(self, name, tree, control, reject_pending_render=False):
        expected_url = self.text(tree, 'url') if control == 'play' else None
        if self.ime_visible():
            self.adb('shell', 'input', 'keyevent', 'KEYCODE_BACK')
            tree = self.ui()
            if self.ime_visible():
                raise RuntimeError(f'{name}: keyboard still obscures app; no {control} tap sent')
        self.save(f'ui-{self.index + 1:03d}.xml', ET.tostring(tree, encoding='unicode'))
        if expected_url is not None and self.text(tree, 'url') != expected_url:
            raise RuntimeError(f'{name}: URL changed before Play; no tap sent')
        try:
            x, y = control_point(find_node(tree, resource=control))
        except RuntimeError as exc:
            raise RuntimeError(f'{name}: no {control} tap sent: {exc}') from exc
        self.index += 1
        token = f'{self.run_id}_{self.index}'
        self.report(case=name, action=control, marker=token, pid=self.check_pid())
        # Same device shell gives marker-before-input ordering without clearing shared log buffers.
        self.adb('shell', f'log -p i -t {MARKER} {token} && input tap {x} {y}')
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            entry = self.next_log(deadline)
            if entry and entry.tag == MARKER and entry.message == token:
                return entry.stamp, self.highest
            if event := render_event(entry, self.pid):
                self.highest = max(self.highest, event[1])
                if reject_pending_render and event[0] == 'rendered':
                    raise RuntimeError(f'{name}: render occurred before the stop marker: {event}')
        raise RuntimeError(f'Device log marker {token} not observed; render cannot be attributed')
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            entry = self.next_log(deadline)
            if entry and entry.tag == MARKER and entry.message == token:
                return entry.stamp, self.highest
            if event := render_event(entry, self.pid):
                self.highest = max(self.highest, event[1])
                if reject_pending_render and event[0] == 'rendered':
                    raise RuntimeError(f'{name}: render occurred before the stop marker: {event}')
        raise RuntimeError(f'Device log marker {token} not observed; render cannot be attributed')

    def next_log(self, deadline):
        try:
            entry = self.lines.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            return None
        if entry is None:
            raise RuntimeError('logcat stream closed unexpectedly')
        return entry

    def collect(self, deadline, events):
        entry = self.next_log(deadline)
        event = render_event(entry, self.pid)
        if event:
            events.append(event)
            self.highest = max(self.highest, event[1])
            return entry.stamp, event
        return None

    def wait(self, name, action, marker, old=None):
        start, highest = marker
        events = []
        deadline = time.monotonic() + self.args.timeout
        while time.monotonic() < deadline:
            observation = self.collect(deadline, events)
            result = assess(events, action, highest, old)
            if result is not None:
                if action == 'stop':
                    quiet_to = time.monotonic() + self.args.quiet
                    while time.monotonic() < quiet_to:
                        self.collect(quiet_to, events)
                        assess(events, action, highest, old)
                self.check_pid()
                self.report(case=name, verdict=action, generation=result,
                            device_elapsed_s=round(observation[0] - start, 3), events=events)
                return result
        raise RuntimeError(f'{name}: timed out awaiting {action}; generation={old}, events={events}')

    def play(self, name, tree, old=None):
        return self.wait(name, 'render', self.begin(name, tree, 'play'), old)

    def stop(self, name, generation):
        result = self.wait(name, 'stop', self.begin(name, self.ui(), 'stop'), generation)
        status = self.text(self.ui(), 'status')
        if status != 'Stopped':
            raise RuntimeError(f'{name}: stop left UI status {status!r}')
        return result

    def live(self):
        stations = json.loads(SEEDS.read_text(encoding='utf-8-sig'))
        if len(stations) != 8 or len({s['url'] for s in stations}) != 8:
            raise RuntimeError('Expected exactly eight distinct station seeds')
        failed = []
        for station in stations:
            name = station['name']
            try:
                generation = self.play(name, self.select_station(name, station['url']))
                self.stop(name, generation)
            except (RuntimeError, subprocess.SubprocessError, ET.ParseError) as exc:
                failed.append(name)
                self.report(case=name, verdict='fail', error=str(exc))
                # Recover in-app and preserve the failure; never count a late render for the next station.
                self.check_pid()
                self.cancel_and_verify(name)
        if failed:
            raise RuntimeError(f'Live stations failed: {", ".join(failed)}')

    def controlled(self):
        a, b = self.args.fixtures
        generation = self.play('warmup-A', self.set_url(a))
        for i in range(1, self.args.transitions + 1):
            name = f'{i:03d}-{("B" if i % 2 else "A")}'
            if i % 2 == 0:
                self.stop(name + '-before', generation)
                generation = self.play(name + '-stop-start', self.set_url(a))
            else:
                generation = self.play(name + '-direct-switch', self.set_url(b), generation)
        self.stop('controlled-final', generation)

    def cancel_and_verify(self, name, bad=False):
        self.begin(name + '-cancel', self.ui(), 'stop', reject_pending_render=bad)
        status = self.text(self.ui(), 'status')
        if status != 'Stopped':
            raise RuntimeError(f'{name}: cancellation left UI status {status!r}')
        events = []
        deadline = time.monotonic() + self.args.quiet
        while time.monotonic() < deadline:
            observation = self.collect(deadline, events)
            assess(events, 'cancel', self.highest, None)
            if observation and observation[1][0] == 'stopped':
                _, gen, _ = observation[1]
                release_deadline = time.monotonic() + self.args.timeout
                while ('released', gen, None) not in events and time.monotonic() < release_deadline:
                    self.collect(release_deadline, events)
                    assess(events, 'cancel', self.highest, None)
                if ('released', gen, None) not in events:
                    raise RuntimeError(f'{name}: cancelled generation {gen} did not release')
                deadline = time.monotonic() + self.args.quiet
        self.check_pid()
        self.report(case=name, verdict='cancelled', status=status, events=events)

    def bad(self):
        a, _ = self.args.fixtures
        for name, url, expected in (
                ('unsupported', 'ftp://example.invalid/audio.mp3', 'Use HTTP, HTTPS'),
                ('malformed', 'http:/invalid', 'Use HTTP, HTTPS'),
                ('http-404', self.args.bad_http, 'Stream unavailable; reconnecting')):
            self.begin(name, self.set_url(url), 'play')
            events = []
            deadline = time.monotonic() + self.args.timeout
            while True:
                status = self.text(self.ui(), 'status')
                if status.startswith(expected):
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError(f'{name}: unexpected status {status!r}')
            deadline = time.monotonic() + self.args.quiet
            while time.monotonic() < deadline:
                self.collect(deadline, events)
                assess(events, 'bad input', self.highest, None)
            self.report(case=name, verdict='no-render', status=status, events=events)
            self.cancel_and_verify(name, bad=True)
            generation = self.play(name + '-recovery', self.set_url(a))
            self.stop(name + '-recovery', generation)

    def sample(self, name, full=False):
        pid = self.check_pid()
        for file, cmd in {'meminfo': ['dumpsys', 'meminfo', str(pid)],
                          'top': ['top', '-b', '-n', '1', '-p', str(pid)],
                          'threads': ['ps', '-T', '-p', str(pid)]}.items():
            self.save(f'{name}-{file}.txt', self.adb('shell', *cmd))
        if full:
            for service in ('batterystats', 'audio', 'media.audio_flinger', 'media_session'):
                extra = [APP] if service == 'batterystats' else []
                self.save(f'{name}-{service}.txt', self.adb('shell', 'dumpsys', service, *extra))
        self.report(case=name, verdict='sample', pid=pid)

    def soak(self):
        self.sample('before', full=True)
        generation = self.play('soak', self.set_url(self.args.soak_url))
        deadline = time.monotonic() + self.args.hours * 3600
        next_sample = time.monotonic()
        index = 0
        while time.monotonic() < deadline:
            if time.monotonic() >= next_sample:
                tree = self.ui()
                if self.text(tree, 'status') != 'Playing':
                    raise RuntimeError(f'Soak generation {generation} is not Playing at sample {index}')
                self.sample(f'sample-{index:04d}')
                index += 1
                next_sample = time.monotonic() + self.args.sample_seconds
            events = []
            if self.collect(min(deadline, next_sample), events):
                raise RuntimeError(f'Soak generation {generation} interrupted: {events}')
        self.sample('playing-end', full=True)
        self.stop('soak-stop', generation)
        self.sample('after', full=True)

    def close(self):
        if self.pid is not None:
            for command in (('am', 'force-stop', APP), ('rm', '-f', self.remote_xml)):
                try:
                    self.adb('shell', *command)
                except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                    print(f'Cleanup warning: {exc}', file=sys.stderr)
        if self.logger:
            self.logger.terminate()
            try:
                self.logger.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.logger.kill()
                self.logger.wait()
            self.reader.join(timeout=5)
            self.logger.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('live', 'controlled', 'bad', 'soak'))
    parser.add_argument('--serial', required=True)
    parser.add_argument('--out', required=True, type=Path, help='new evidence directory')
    parser.add_argument('--artifact', required=True, help='SHA-256 of installed APK; operator supplied')
    parser.add_argument('--adb', default='adb')
    parser.add_argument('--timeout', type=float, default=30, help='render/stop timeout in seconds')
    parser.add_argument('--quiet', type=float, default=2, help='quiet observation in seconds')
    parser.add_argument('--fixtures', nargs=2, metavar=('A', 'B'), type=safe_url)
    parser.add_argument('--bad-http', type=safe_url, help='controlled HTTP URL guaranteed to return 404')
    parser.add_argument('--transitions', type=int, default=100)
    parser.add_argument('--soak-url', type=safe_url)
    parser.add_argument('--hours', type=float, default=8)
    parser.add_argument('--sample-seconds', type=float, default=300)
    args = parser.parse_args()
    if not re.fullmatch(r'[0-9A-Fa-f]{64}', args.artifact):
        parser.error('--artifact must be a SHA-256 hex digest')
    if not re.fullmatch(r'emulator-\d+', args.serial):
        parser.error('--serial must be an explicit emulator serial')
    if not all(0 < n < float('inf') for n in (args.timeout, args.quiet, args.transitions, args.hours, args.sample_seconds)):
        parser.error('timing values and transition count must be positive and finite')
    if args.mode in ('controlled', 'bad') and (not args.fixtures or args.fixtures[0] == args.fixtures[1]):
        parser.error('use two distinct --fixtures URLs')
    if args.mode == 'bad' and not args.bad_http:
        parser.error('bad mode needs --bad-http')
    if args.mode == 'soak' and not args.soak_url:
        parser.error('soak mode needs --soak-url')
    args.out.mkdir(parents=True, exist_ok=False)
    run = Run(args)
    try:
        run.start()
        getattr(run, args.mode)()
        run.report(mode=args.mode, verdict='pass')
        return 0
    except (RuntimeError, OSError, subprocess.SubprocessError, ET.ParseError) as exc:
        run.report(mode=args.mode, verdict='fail', error=str(exc))
        return 1
    finally:
        run.close()


if __name__ == '__main__':
    sys.exit(main())
