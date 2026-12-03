import contextlib
import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest

from fixture import handler
from http.server import ThreadingHTTPServer


class FixtureTest(unittest.TestCase):
    def test_only_exact_path_serves_identical_bytes_and_counts_get_not_head(self):
        data = bytes(range(256)) * 100
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as log:
            path = Path(folder) / 'tone.mp3'
            path.write_bytes(data)
            with ThreadingHTTPServer(('127.0.0.1', 0), handler(path)) as server:
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    for method, url, headers, status, body, size in (
                            ('HEAD', '/tone.mp3', {}, 200, b'', len(data)),
                            ('GET', '/tone.mp3', {}, 200, data, len(data)),
                            ('GET', '/tone.mp3', {'Range': 'bytes=100-'}, 200, data, len(data)),
                            ('GET', '/missing.mp3', {}, 404, b'', 0)):
                        conn = http.client.HTTPConnection(*server.server_address, timeout=3)
                        try:
                            conn.request(method, url, headers=headers)
                            response = conn.getresponse()
                            self.assertEqual((response.status, int(response.getheader('Content-Length')), response.read()),
                                             (status, size, body))
                        finally:
                            conn.close()
                finally:
                    server.shutdown()
                    thread.join()
            rows = [json.loads(line) for line in log.getvalue().splitlines()]
            self.assertCountEqual([(r['method'], r['status'], r['range'], r['body_bytes']) for r in rows],
                                  [('HEAD', 200, None, 0), ('GET', 200, None, len(data)),
                                   ('GET', 200, 'bytes=100-', len(data)), ('GET', 404, None, 0)])


if __name__ == '__main__':
    unittest.main()
