"""Ephemeral loopback HTTPS fixture: correct IP SAN and mismatched IP SAN."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import ssl
import subprocess
import threading


def issue(root, openssl):
    root.mkdir()  # Fresh directory only; never overwrite existing certs.

    def run(*args):
        subprocess.run([openssl, *args], cwd=root, check=True, capture_output=True)

    for ca in ('fixture-ca', 'other-ca'):
        run('req', '-new', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2',
            '-subj', f'/CN={ca}', '-addext', 'basicConstraints=critical,CA:TRUE',
            '-addext', 'keyUsage=critical,keyCertSign,cRLSign', '-keyout', f'{ca}.key',
            '-out', f'{ca}.pem')
    for name, ip in [('matching', '10.0.2.2'), ('wrong-name', '10.0.2.3')]:
        (root / f'{name}.ext').write_text('basicConstraints=critical,CA:FALSE\n'
            'keyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n'
            f'subjectAltName=IP:{ip}\n', encoding='ascii')
        run('req', '-new', '-newkey', 'rsa:2048', '-nodes', '-subj', f'/CN={ip}',
            '-keyout', f'{name}.key', '-out', f'{name}.csr')
        run('x509', '-req', '-in', f'{name}.csr', '-CA', 'fixture-ca.pem', '-CAkey',
            'fixture-ca.key', '-CAcreateserial', '-days', '2', '-sha256', '-extfile',
            f'{name}.ext', '-out', f'{name}.pem')
        run('verify', '-CAfile', 'fixture-ca.pem', '-verify_ip', ip, f'{name}.pem')


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, root, name, audio):
        self.name, self.audio = name, audio
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.minimum_version = self.tls.maximum_version = ssl.TLSVersion.TLSv1_2
        self.tls.load_cert_chain(root / f'{name}.pem', root / f'{name}.key')
        super().__init__(('127.0.0.1', port), Handler)

    def process_request_thread(self, request, address):
        print(f'{self.name} tcp peer={address[1]}', flush=True)
        try:
            request.settimeout(4)
            with self.tls.wrap_socket(request, server_side=True) as conn:
                print(f'{self.name} handshake-ok peer={address[1]}', flush=True)
                self.finish_request(conn, address)
        except (ssl.SSLError, OSError) as exc:
            print(f'{self.name} connection-closed peer={address[1]} {type(exc).__name__}', flush=True)
        finally:
            request.close()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        # Never serve the cert directory or any file requested by the client.
        if self.path != '/tone.mp3':
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'audio/mpeg')
        self.send_header('Content-Length', str(len(self.server.audio)))
        self.end_headers()
        self.wfile.write(self.server.audio)

    def log_message(self, fmt, *args):
        print(f'{self.server.name} http peer={self.client_address[1]} {fmt % args}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cert_dir', type=Path)
    parser.add_argument('audio', type=Path, help='Known finite non-silent MP3, e.g. a two-second sine')
    parser.add_argument('--openssl', default='openssl')
    parser.add_argument('--ports', type=int, nargs=2, default=(18443, 18444))
    args = parser.parse_args()
    if args.ports[0] == args.ports[1] or any(not 1 <= p <= 65535 for p in args.ports):
        parser.error('select two distinct TCP ports from 1 to 65535')
    with args.audio.open('rb') as f:
        audio = f.read(1024 * 1024 + 1)
    if not 0 < len(audio) <= 1024 * 1024:
        parser.error('fixture MP3 must be between 1 byte and 1 MiB')
    issue(args.cert_dir, args.openssl)
    with Server(args.ports[0], args.cert_dir, 'matching', audio) as good, \
         Server(args.ports[1], args.cert_dir, 'wrong-name', audio) as bad:
        thread = threading.Thread(target=bad.serve_forever, daemon=True)
        thread.start()
        print(f'Ready: host loopback {good.server_port}, {bad.server_port}', flush=True)
        try:
            good.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            bad.shutdown()
            thread.join()


if __name__ == '__main__':
    main()
