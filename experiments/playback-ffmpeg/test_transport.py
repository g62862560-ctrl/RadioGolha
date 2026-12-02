"""Loopback-only decoder tests; never opens an audio endpoint. See README for inputs."""

import argparse
import os
import ssl
import subprocess
import tempfile
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("checks", type=Path)
parser.add_argument("media", type=Path, nargs="+", help="non-silent inputs, e.g. tone.aac tone.mp3 tone.asf")
parser.add_argument("--tls", type=Path, nargs=2, metavar=("CERT", "KEY"), required=True,
                    help="untrusted localhost PEM cert and key")
parser.add_argument("--trusted-tls", type=Path, nargs=2, metavar=("CERT", "KEY"),
                    help="optional already-trusted DNS:localhost (no IP SAN) PEM pair for a test VM")
args = parser.parse_args()
media = [path.read_bytes() for path in args.media]
hits = Counter()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        hits[self.server.server_port, self.path] += 1
        if self.path.startswith("/media/"):
            data = media[int(self.path.rsplit("/", 1)[1])]
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ssl.SSLEOFError):
                pass  # The silent decoder stops after its bounded PCM sample.
        else:
            self.send_response(302)
            self.send_header("Location", redirects[self.path])
            self.end_headers()


def start(cert=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if cert:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(*cert)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    servers.append(server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_port


def check(url, expected, env):
    run = subprocess.run([str(checks), "decode", url], env=env, cwd=temp, capture_output=True,
                         text=True, timeout=16)
    assert run.returncode == 0 and run.stdout.strip().startswith(expected), (url, run.returncode, run.stdout, run.stderr)


servers = []
try:
    plain = start()
    bad_tls = start(args.tls)
    trusted = start(args.trusted_tls) if args.trusted_tls else None
    http = f"http://127.0.0.1:{plain}"
    bad = f"https://localhost:{bad_tls}"
    redirects = {
        "/relative": "/media/0",
        "/untrusted-upgrade": bad + "/media/0",
        "/downgrade": http + "/media/0",
        "/unsupported": "file:///not-a-network-stream",
        "/one": "/two", "/two": "/three", "/three": "/media/0", "/four": "/one",
    }
    with tempfile.TemporaryDirectory() as temp:
        report = Path(temp, "unexpected-report.log")
        # Use a relative report name to keep FFREPORT's colon-separated option syntax unambiguous.
        env = dict(os.environ, FFREPORT="file=unexpected-report.log:level=32", http_proxy="http://127.0.0.1:1")
        original = Path.cwd()
        for path in args.media:
            print(f"Checking decode: {path.name}")
        checks = args.checks.resolve()
        try:
            os.chdir(temp)
            args.checks = checks
            for index in range(len(media)):
                check(f"{http}/media/{index}", "pcm", env)
            check(http + "/relative", "pcm", env)
            check(http + "/one", "pcm", env)
            before = hits[plain, "/media/0"]
            check(http + "/four", "no-pcm", env)
            check(http + "/unsupported", "no-pcm", env)
            check(bad + "/media/0", "no-pcm", env)
            check(http + "/untrusted-upgrade", "no-pcm", env)
            assert not hits[bad_tls, "/media/0"]
            if trusted:
                good = f"https://localhost:{trusted}"
                wrong_host = f"https://127.0.0.1:{trusted}"
                redirects.update({"/upgrade": good + "/media/0", "/wrong-host": wrong_host + "/media/0"})
                check(good + "/media/0", "pcm", env)
                check(http + "/upgrade", "pcm", env)
                check(wrong_host + "/media/0", "no-pcm", env)
                check(http + "/wrong-host", "no-pcm", env)
                check(good + "/downgrade", "no-pcm", env)
                assert hits[trusted, "/media/0"] == 2 and hits[trusted, "/downgrade"] == 1
            assert hits[plain, "/media/0"] == before
            assert not report.exists(), "Decoder inherited FFREPORT and wrote a raw diagnostic file"
        finally:
            os.chdir(original)
finally:
    for server in servers:
        server.shutdown()
        server.server_close()

print("PASS: silent loopback decoding, proxy/report filtering, redirect limit, unsupported scheme and untrusted TLS")
if args.trusted_tls:
    print("PASS: trusted HTTPS, HTTP upgrade, wrong hostname (direct and after upgrade), HTTPS downgrade rejection")
