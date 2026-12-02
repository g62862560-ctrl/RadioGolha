"""Drive the real WinForms app on an interactive Windows audio session. Python stdlib only."""
import argparse
import ctypes as c
from datetime import datetime
from ctypes import wintypes as w
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class StallHandler(BaseHTTPRequestHandler):
    release = threading.Event()

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_GET(self):
        self.release.wait(15)

    def log_message(self, *_):
        pass

USER = c.WinDLL('user32', use_last_error=True)
CALLBACK = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
USER.EnumWindows.argtypes = [CALLBACK, w.LPARAM]
USER.EnumChildWindows.argtypes = [w.HWND, CALLBACK, w.LPARAM]
USER.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
USER.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
USER.GetClassNameW.argtypes = USER.GetWindowTextW.argtypes
USER.SendMessageTimeoutW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT,
                                     w.UINT, c.POINTER(c.c_size_t)]
USER.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
KERNEL = c.WinDLL('kernel32', use_last_error=True)
KERNEL.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
KERNEL.OpenProcess.restype = w.HANDLE
KERNEL.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
KERNEL.CloseHandle.argtypes = [w.HANDLE]


def exited(pid):
    handle = KERNEL.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return c.get_last_error() == 87  # no process with this ID
    try:
        return KERNEL.WaitForSingleObject(handle, 0) == 0
    finally:
        KERNEL.CloseHandle(handle)


def wait_for(fn, timeout):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        value = fn()
        if value:
            return value
        time.sleep(0.05)
    raise TimeoutError(f'No expected result after {timeout} seconds')


def enumerate_windows(parent=None):
    result = []

    @CALLBACK
    def collect(hwnd, _):
        pid = w.DWORD()
        USER.GetWindowThreadProcessId(hwnd, c.byref(pid))
        text, kind = c.create_unicode_buffer(256), c.create_unicode_buffer(256)
        USER.GetWindowTextW(hwnd, text, len(text))
        USER.GetClassNameW(hwnd, kind, len(kind))
        result.append((hwnd, pid.value, text.value, kind.value))
        return True

    if parent:
        USER.EnumChildWindows(parent, collect, 0)
    else:
        USER.EnumWindows(collect, 0)
    return result


def send(hwnd, msg, argument=0, *, wparam=0):
    result = c.c_size_t()
    if not USER.SendMessageTimeoutW(hwnd, msg, wparam, argument, 2, 1000, c.byref(result)):
        raise TimeoutError(f'WinForms did not handle message {msg:#x} within one second')


def play_station(url, text, play):
    value = c.create_unicode_buffer(url)
    send(text, 0x000C, c.addressof(value))  # WM_SETTEXT
    send(play, 0x00F5)  # BM_CLICK


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app', type=Path)
    parser.add_argument('--url', action='append', help='Override the built-in eight stations')
    parser.add_argument('--timeout', type=float, default=25)
    parser.add_argument('--results', type=Path)
    parser.add_argument('--cycles', type=int, default=0, help='Blocked-open switch/stop cycles on a local fixture')
    parser.add_argument('--recovery-mp3', type=Path, help='Local MP3 fixture for connection loss and recovery')
    parser.add_argument('--soak-seconds', type=int, default=0, help='Hold exactly one stream and sample render continuity')
    options = parser.parse_args()
    presets = json.loads((Path(__file__).resolve().parents[2] / 'src/RadioGolha/radios.json').read_text(encoding='utf-8-sig'))
    stations = [(row['name'], row['url']) for row in presets] if not options.url else [(f'URL {i}', u) for i, u in enumerate(options.url, 1)]
    if options.soak_seconds and len(stations) != 1:
        parser.error('--soak-seconds requires exactly one --url')
    results = []
    with tempfile.TemporaryDirectory(prefix='rg-winforms-') as scratch:
        folder = Path(scratch)
        log = folder / 'events.jsonl'
        start = time.monotonic()
        process = subprocess.Popen([options.app.resolve(), '--test-profile', folder, '--diagnostics', log])
        window = None
        try:
            window = wait_for(lambda: next((h for h, pid, t, _ in enumerate_windows() if pid == process.pid and 'Radio Golha' in t), None), 10)
            launch_ms = round(1000 * (time.monotonic() - start))
            def controls():
                children = enumerate_windows(window)
                text = next((h for h, _, _, k in children if '.edit.' in k.lower() or k.lower() == 'edit'), None)
                play = next((h for h, _, t, _ in children if t == 'Play'), None)
                stop = next((h for h, _, t, _ in children if t == 'Stop'), None)
                return (text, play, stop) if all((text, play, stop)) else None

            try:
                text, play, stop = wait_for(controls, 3)
            except TimeoutError as err:
                raise RuntimeError(f'Controls not found: {enumerate_windows(window)}') from err

            def rows():
                return [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines() if line.endswith('}')]

            play_station('file:///not-an-audio-stream', text, play)
            wait_for(lambda: any(r['event'] == 'ui-invalid-url' for r in rows()), 3)
            assert not any(r['event'] == 'decoder' for r in rows()), 'Invalid URL launched the decoder'

            for name, url in stations:
                offset = len(rows())
                start = time.monotonic()
                play_station(url, text, play)
                report = {'station': name, 'pid': process.pid, 'window_ms': launch_ms}
                try:
                    peak = wait_for(lambda: next((r for r in rows()[offset:] if r.get('event') == 'meter' and
                                    r.get('sessionPid') == process.pid and r.get('peak', 0) > 0), None), options.timeout)
                    report.update(first_audio_ms=round(1000 * (time.monotonic() - start)), peak=peak['peak'])
                except TimeoutError as err:
                    report['failure'] = str(err)
                if options.soak_seconds and 'peak' in report:
                    soak_start = time.monotonic()
                    while time.monotonic() - soak_start < options.soak_seconds and process.poll() is None:
                        time.sleep(min(5, max(0, options.soak_seconds - (time.monotonic() - soak_start))))
                        send(window, 0x0000)  # WM_NULL, ensure the UI is pumping messages
                    events = rows()[offset:]
                    rendered = [r for r in events if r['event'] == 'meter' and
                                r.get('sessionPid') == process.pid and r.get('peak', 0) > 0]
                    stamps = [datetime.fromisoformat(r['utc']).timestamp() for r in rendered]
                    max_gap = max((b - a for a, b in zip(stamps, stamps[1:])), default=0)
                    span = stamps[-1] - stamps[0]
                    retries = sum(r['event'] == 'reconnecting' for r in events)
                    report.update(soak_seconds=options.soak_seconds, render_span_s=round(span, 2),
                                  max_positive_meter_gap_s=round(max_gap, 2), retries=retries)
                    if span < options.soak_seconds - 5 or max_gap > 5 or retries:
                        report['failure'] = 'Continuous-render criterion was not met'
                stop_offset = len(rows())
                start = time.monotonic()
                send(stop, 0x00F5)
                try:
                    wait_for(lambda: any(r['event'] == 'ui-stopped' for r in rows()[stop_offset:]), 3)
                    report['stop_ms'] = round(1000 * (time.monotonic() - start))
                except TimeoutError:
                    report['stop_failure'] = 'No terminal event within three seconds'
                decoder_pids = {r['decoderPid'] for r in rows()[offset:] if r['event'] == 'decoder'}
                assert all(exited(pid) for pid in decoder_pids), decoder_pids
                results.append(report)
                print(json.dumps(report, ensure_ascii=True), flush=True)

            if options.recovery_mp3:
                clip = options.recovery_mp3.read_bytes()
                disconnect = threading.Event()
                restored = threading.Event()

                class StreamHandler(StallHandler):
                    def do_GET(self):
                        if disconnect.is_set() and not restored.is_set():
                            self.send_error(503)
                            return
                        self.send_response(200)
                        self.send_header('Content-Type', 'audio/mpeg')
                        self.end_headers()
                        while not disconnect.is_set() or restored.is_set():
                            self.wfile.write(clip)
                            if disconnect.wait(0.4) and not restored.is_set():
                                break
                            if restored.is_set():
                                time.sleep(0.4)

                def positive(row):
                    return row.get('event') == 'meter' and row.get('sessionPid') == process.pid and row.get('peak', 0) > 0

                with ThreadingHTTPServer(('127.0.0.1', 0), StreamHandler) as server:
                    thread = threading.Thread(target=server.serve_forever, daemon=True)
                    thread.start()
                    try:
                        offset = len(rows())
                        play_station(f'http://127.0.0.1:{server.server_port}/tone', text, play)
                        first = wait_for(lambda: next((r for r in rows()[offset:] if positive(r)), None), 10)
                        disconnect.set()
                        wait_for(lambda: sum(r['event'] == 'decoder-exit' for r in rows()[offset:]) >= 2, 15)
                        start = time.monotonic()
                        restored.set()
                        wait_for(lambda: any(positive(r) and r['decoderPid'] != first['decoderPid'] for r in rows()[offset:]), 15)
                        results.append({'controlled_http_outage_recovery_ms': round(1000 * (time.monotonic() - start))})
                        print(json.dumps(results[-1]), flush=True)
                        stop_offset = len(rows())
                        send(stop, 0x00F5)
                        wait_for(lambda: any(r['event'] == 'ui-stopped' for r in rows()[stop_offset:]), 3)
                    finally:
                        server.shutdown()

            if options.cycles:
                with ThreadingHTTPServer(('127.0.0.1', 0), StallHandler) as server:
                    thread = threading.Thread(target=server.serve_forever, daemon=True)
                    thread.start()
                    try:
                        stop_times = []
                        base = f'http://127.0.0.1:{server.server_port}'
                        for _ in range(options.cycles):
                            offset = len(rows())
                            play_station(base + '/first', text, play)
                            wait_for(lambda: sum(r['event'] == 'decoder' for r in rows()[offset:]) >= 1, 3)
                            play_station(base + '/second', text, play)
                            wait_for(lambda: sum(r['event'] == 'decoder' for r in rows()[offset:]) >= 2, 3)
                            start = time.monotonic()
                            send(stop, 0x00F5)
                            wait_for(lambda: any(r['event'] == 'ui-stopped' for r in rows()[offset:]), 3)
                            stop_times.append(round(1000 * (time.monotonic() - start)))
                            launched = {r['decoderPid'] for r in rows()[offset:] if r['event'] == 'decoder'}
                            reaped = {r['decoderPid'] for r in rows()[offset:] if r['event'] == 'decoder-exit'}
                            assert launched == reaped and all(exited(pid) for pid in launched), (launched, reaped)
                        results.append({'blocked_cycles': len(stop_times), 'stop_ms': max(stop_times)})
                        print(json.dumps(results[-1]), flush=True)
                    finally:
                        StallHandler.release.set()
                        server.shutdown()
        finally:
            if window:
                USER.PostMessageW(window, 0x0010, 0, 0)  # WM_CLOSE
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                print('FAIL: app needed forced shutdown', flush=True)
                results.append({'failure': 'Forced shutdown'})
            if options.results:
                options.results.write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    return int(any('failure' in row or 'stop_failure' in row or row.get('stop_ms', 0) > 2000 for row in results))


if __name__ == '__main__':
    raise SystemExit(main())
