"""Windows integration checks: python test_playback.py APP_EXE TEST_AAC (ADTS, >= 12 s)."""
import ctypes
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

app = str(Path(sys.argv[1]).resolve())
tone = Path(sys.argv[2]).read_bytes()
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
            if self.path == '/open-stall':
                time.sleep(20)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'audio/aac')
            self.end_headers()
            self.wfile.write(tone)
            self.wfile.flush()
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


with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = f'http://127.0.0.1:{server.server_port}'

    def run(seconds, volume, *paths):
        result = subprocess.run([app, 'play', str(seconds), str(volume),
                                 *(root + p for p in paths)], capture_output=True,
                                text=True, timeout=seconds * len(paths) + 10)
        print(result.stdout, result.stderr, sep='', flush=True)
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        for row in rows:
            if row['event'] == 'decoder':
                assert exited(row['decoderPid']), row
        return result.returncode, rows

    code, rows = run(3, 0.1, '/redirect', '/tone')
    assert code == 0 and '/redirect' in requests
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

    with subprocess.Popen([app, 'play', '30', '0', root + '/open-stall'],
                          stdout=subprocess.PIPE, text=True) as player:
        try:
            for line in player.stdout:
                row = json.loads(line)
                if row['event'] == 'decoder':
                    decoder = row['decoderPid']
                    assert not exited(decoder, 0)
                    player.kill()
                    player.wait(5)
                    assert exited(decoder)
                    break
            else:
                raise AssertionError('No decoder PID from player')
        finally:
            if player.poll() is None:
                player.kill()
    print('PASS: redirect, WASAPI PID peaks, switch ordering, bounded PCM, open/stall, reconnect, hard kill')
