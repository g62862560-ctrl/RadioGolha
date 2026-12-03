"""Focused localhost regressions using the Phase 1 MP3 fixture, not a Phase C harness."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import os
import queue
import re
import subprocess
import sys
import threading
import time

root = Path(__file__).resolve().parent
bench = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(os.environ['LOCALAPPDATA']) / 'Temp/opencode/rgwinbench'
tone = (bench / 'tone.mp3').read_bytes()
exe = root / 'bin/Release/net8.0-windows/MfRadio.exe'
opening = threading.Event()
reading = threading.Event()
finished = threading.Event()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/hang-open.mp3':
            opening.set()
            finished.wait(90)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'audio/mpeg')
        self.end_headers()
        if self.path == '/hang-read.mp3':
            self.wfile.write(tone[:len(tone) * 8 // 45])
            reading.set()
            finished.wait(90)


server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{server.server_port}'
proc = subprocess.Popen([exe, 'shell'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
lines = queue.Queue()


def collect():
    for line in proc.stdout:
        print(line.rstrip(), flush=True)
        lines.put(line)


def wait(pattern, timeout=30):
    until = time.monotonic() + timeout
    while True:
        line = lines.get(timeout=max(0, until - time.monotonic()))
        if m := re.search(pattern, line):
            return m


def send(command):
    print(f'> {command}', flush=True)
    proc.stdin.write(command + '\n')
    proc.stdin.flush()


def reap(pid):
    m = wait(rf'worker-reaped worker={pid} exit=\S+ killed=(\w+) stop-ms=(\d+)', 3)
    assert int(m[2]) < 2000, m[0]


threading.Thread(target=collect, daemon=True).start()
try:
    wait('shell-ready')
    send(f'play 0.1 {base}/hang-open.mp3')
    first = wait(r'state opening .*worker=(\d+)')[1]
    assert opening.wait(8), 'MF did not reach blocked opening server'
    send(f'play 0.1 {bench / "tone.mp3"}')
    reap(first)
    wait('state stopped reason=cancelled')
    second = wait(r'state playing worker=(\d+)')[1]
    assert first != second
    send('stop')
    reap(second)
    wait('state stopped reason=cancelled')

    send(f'play 0.1 {base}/hang-read.mp3')
    third = wait(r'state playing worker=(\d+)')[1]
    assert reading.is_set()
    wait('state buffering', 15)
    wait('watchdog reason=stall', 12)
    reap(third)
    wait('state retrying next=2')
    fourth = wait(r'state opening attempt=2 worker=(\d+)')[1]
    send('stop')
    reap(fourth)
    wait('state stopped reason=cancelled')

    send(f'play 0.1 {base}/hang-read.mp3')
    fifth = wait(r'state playing worker=(\d+)')[1]
    wait('state buffering', 15)
    send('stop')
    reap(fifth)
    wait('state stopped reason=cancelled')

    send(f'play 0.1 {base}/empty.mp3')
    for i in range(1, 4):
        wait(f'state opening attempt={i}')
        wait('worker-reaped')
    wait('state failed reason=attempts-exhausted')
    send('quit')
    assert proc.wait(3) == 0
    print('controlled regressions passed')
finally:
    if proc.poll() is None:
        proc.stdin.close()
        try:
            proc.wait(3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(3)
    finished.set()
    server.shutdown()
