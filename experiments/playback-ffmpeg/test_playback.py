"""Windows integration checks: python test_playback.py APP_EXE TEST_AAC ENGINE_CHECKS_EXE (ADTS, 12–16 s)."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

app = str(Path(sys.argv[1]).resolve())
fixture = Path(sys.argv[2]).resolve()
tone = fixture.read_bytes()
requests = []


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        requests.append(self.path)
        try:
            if self.path == '/redirect':
                self.send_response(302)
                self.send_header('Location', '/tone')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            if self.path == '/unsafe-redirect':
                self.send_response(302)
                self.send_header('Location', fixture.as_uri())
                self.end_headers()
                return
            if self.path == '/open-stall':
                time.sleep(20)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'audio/aac')
            if self.path == '/eof':
                self.send_header('Content-Length', str(len(tone)))
            self.end_headers()
            self.wfile.write(tone)
            self.wfile.flush()
            if self.path != '/eof':
                time.sleep(20)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def log_message(self, *_):
        pass


kernel = ctypes.WinDLL('kernel32', use_last_error=True)
kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel.CloseHandle.argtypes = [wintypes.HANDLE]


def exited(pid, wait_ms=3000):
    with_handle = kernel.OpenProcess(0x100000, False, pid)
    if not with_handle:
        return ctypes.get_last_error() == 87  # no process with this ID
    try:
        return kernel.WaitForSingleObject(with_handle, wait_ms) == 0
    finally:
        kernel.CloseHandle(with_handle)


@contextmanager
def serve():
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


with serve() as server:
    root = f'http://127.0.0.1:{server.server_port}'

    def run(seconds, volume, *paths):
        try:
            result = subprocess.run([app, 'play', str(seconds), str(volume),
                                     *(root + p for p in paths)], capture_output=True,
                                    text=True, timeout=seconds * len(paths) + 5,
                                 env={**os.environ, 'http_proxy': 'http://127.0.0.1:1'})
        except subprocess.TimeoutExpired as e:
            raise AssertionError(f'Playback did not stop by its selection deadline: {e.stdout!r}') from e
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        print([(r['event'], r.get('elapsedMs')) for r in rows if r['event'] != 'meter'], flush=True)
        for row in rows:
            if row['event'] == 'decoder':
                assert exited(row['decoderPid']), row
        return result.returncode, rows

    code, rows = run(3, 0.1, '/redirect', '/tone')
    assert code == 0 and requests[:3] == ['/redirect', '/tone', '/tone']
    assert all(2800 <= r['elapsedMs'] <= 4500 for r in rows if r['event'] == 'stopped')
    starts = [i for i, r in enumerate(rows) if r['event'] == 'decoder']
    ends = [i for i, r in enumerate(rows) if r['event'] == 'decoder-exit']
    assert len(starts) == len(ends) == 2 and starts[0] < ends[0] < starts[1] < ends[1]
    for first, last in zip(starts, ends):
        assert any(r['event'] == 'meter' and r['sessionPid'] == r['pid'] and r['peak'] > 0
                   for r in rows[first:last]), rows
    assert all(r['highWaterBytes'] <= 96000 for r in rows if r['event'] == 'decoder-exit')

    code, rows = run(45, 0, '/open-stall')
    assert code != 0 and sum(r['event'] == 'open-timeout' for r in rows) == 2
    assert sum(r['event'] == 'decoder' for r in rows) == 2

    code, rows = run(26, 0, '/pcm-stall')
    assert any(r['event'] == 'stall-timeout' for r in rows)
    assert sum(r['event'] == 'decoder' for r in rows) == 2
    assert all(r['peak'] == 0 for r in rows if r['event'] == 'meter')
    assert rows[-1]['elapsedMs'] - rows[-1]['listeningMs'] >= 3500, rows[-1]

    code, rows = run(40, 0.1, '/eof')
    assert code == 0 and sum(r['event'] == 'decoder-eof' for r in rows) == 2
    assert sum(r['event'] == 'reconnecting' for r in rows) == 1
    assert len({r.get('decoderPid') for r in rows if r['event'] == 'meter' and r['peak'] > 0}) == 2

    code, rows = run(6, 0, '/unsafe-redirect')
    assert code != 0 and not any(r['event'] == 'render-starting' for r in rows)
    code, rows = run(6, 0, '/tone?private-marker=not-logged')
    assert code == 0 and 'private-marker' not in json.dumps(rows)
    for url in ('file:///unused.aac', 'http://user:secret@127.0.0.1/', root + '/" -f mp3'):
        rejected = subprocess.run([app, 'play', '2', '0', url], capture_output=True, text=True, timeout=5)
        assert rejected.returncode == 2 and 'decoderPid' not in rejected.stdout and 'secret' not in rejected.stderr

    def stop_player(path, trigger, hard=False):
        with subprocess.Popen([app, 'play', '30', '0', root + path], stdout=subprocess.PIPE,
                              text=True, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP) as player:
            try:
                # Consume lines until the target state; terminate on deadline even on a silent console.
                rows = []
                def stop_at_event():
                    for line in player.stdout:
                        row = json.loads(line)
                        rows.append(row)
                        if row['event'] == trigger:
                            if hard:
                                player.kill()
                            else:
                                player.send_signal(signal.CTRL_BREAK_EVENT)
                reader = threading.Thread(target=stop_at_event, daemon=True)
                reader.start()
                player.wait(6)
                reader.join(2)
                assert not reader.is_alive()
                assert any(r['event'] == trigger for r in rows), rows
                assert all(exited(r['decoderPid']) for r in rows if r['event'] == 'decoder')
                if not hard:
                    assert player.returncode == 130 and rows[-1]['event'] == 'stopped', rows
                    assert any(r['event'] == 'decoder-exit' for r in rows), rows
            finally:
                if player.poll() is None:
                    player.kill()
                    player.wait(5)

    stop_player('/open-stall', 'decoder')
    stop_player('/tone', 'rendering')
    stop_player('/open-stall', 'decoder', hard=True)
    print('PASS: deadlines, redirect policy, WASAPI PID peaks, switch ordering, bounded PCM, open/stall, retries, graceful cancellation and hard kill')
    subprocess.run([str(Path(sys.argv[3]).resolve()), root], check=True, timeout=20)
