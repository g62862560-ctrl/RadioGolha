"""Serve exactly one immutable, generated MP3 over emulator host loopback."""

import argparse
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import time


def handler(path):
    data = path.read_bytes()

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            self.serve_body()

        def do_HEAD(self):
            self.serve_body()

        def serve_body(self):
            started = time.time()
            status = 200 if self.path == '/tone.mp3' else 404
            size = len(data) if status == 200 else 0
            sent = 0
            try:
                self.send_response(status)
                self.send_header('Content-Type', 'audio/mpeg' if size else 'text/plain')
                self.send_header('Content-Length', str(size))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                if self.command == 'GET':
                    # shortcut: one full HTTP response, no Range or live pacing; use a different fixture to test seeking or live throughput.
                    for i in range(0, size, 16384):
                        sent += self.wfile.write(data[i:i + 16384])
            except (ConnectionError, TimeoutError):
                pass  # Keep the completed-write count if the client stopped or reconnected.
            finally:
                print(json.dumps(dict(start_epoch=started, end_epoch=time.time(), method=self.command,
                                      status=status, range=self.headers.get('Range'), body_bytes=sent)), flush=True)

    return Fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mp3', type=Path)
    parser.add_argument('--port', type=int, default=8907)
    args = parser.parse_args()
    if not args.mp3.is_file() or not args.mp3.stat().st_size:
        parser.error('MP3 fixture must be a nonempty file')
    print(json.dumps(dict(fixture_sha256=sha256(args.mp3.read_bytes()).hexdigest(),
                          bytes=args.mp3.stat().st_size, port=args.port)), flush=True)
    with ThreadingHTTPServer(('127.0.0.1', args.port), handler(args.mp3)) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
