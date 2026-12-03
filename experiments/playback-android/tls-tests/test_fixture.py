"""Host self-check for the isolated fixture; never connects to Android."""

import os
from pathlib import Path
import socket
import ssl
import tempfile
import threading
import unittest

from fixture import Server, issue


class FixtureTest(unittest.TestCase):
    def test_only_matching_trust_and_identity_receive_audio(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work) / 'certs'
            issue(root, os.environ.get('OPENSSL', 'openssl'))
            good_ca = str(root / 'fixture-ca.pem')
            other_ca = str(root / 'other-ca.pem')
            for leaf, leaf_ip in [('matching', '10.0.2.2'), ('wrong-name', '10.0.2.3')]:
                with Server(0, root, leaf, b'fixture-body') as server:
                    thread = threading.Thread(target=server.serve_forever)
                    thread.start()
                    try:
                        def fetch(ca, expected_ip):
                            trust = ssl.create_default_context(cafile=ca)
                            with socket.create_connection(('127.0.0.1', server.server_port), timeout=3) as sock:
                                with trust.wrap_socket(sock, server_hostname=expected_ip) as conn:
                                    conn.sendall(b'GET /tone.mp3 HTTP/1.0\r\n\r\n')
                                    with conn.makefile('rb') as reply:
                                        return reply.read()

                        self.assertTrue(fetch(good_ca, leaf_ip).endswith(b'\r\n\r\nfixture-body'))
                        with self.assertRaises(ssl.SSLCertVerificationError) as wrong_ca:
                            fetch(other_ca, leaf_ip)
                        self.assertIn('issuer', wrong_ca.exception.verify_message)
                        with self.assertRaises(ssl.SSLCertVerificationError) as wrong_ip:
                            fetch(good_ca, '10.0.2.4')
                        self.assertIn('IP address mismatch', wrong_ip.exception.verify_message)
                    finally:
                        server.shutdown()
                        thread.join()


if __name__ == '__main__':
    unittest.main()
