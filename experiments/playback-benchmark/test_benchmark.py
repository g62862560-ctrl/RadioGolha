import http.client
import threading
import unittest
from contextlib import contextmanager
from urllib.parse import urlsplit

from benchmark import Fixture, expand


@contextmanager
def running_fixture():
    with Fixture(b'0123456789' * 100, pace=100_000) as fixture:
        thread = threading.Thread(target=fixture.serve_forever)
        thread.start()
        try:
            yield fixture
        finally:
            fixture.shutdown()
            thread.join()


class BenchmarkTests(unittest.TestCase):
    def test_arguments_stay_separate(self):
        self.assertEqual(expand(['app.exe', '{url}', '--seconds={seconds}'], 'http://localhost/a b', 2),
                         ['app.exe', 'http://localhost/a b', '--seconds=2'])

    def test_controlled_outage_and_restore(self):
        with running_fixture() as fixture:
            url = urlsplit(fixture.url('restore'))
            with_status = []
            for online in [False, True]:
                fixture.online = online
                conn = http.client.HTTPConnection(url.hostname, url.port, timeout=1)
                try:
                    conn.request('GET', url.path, headers={'Range': 'bytes=4-'})
                    response = conn.getresponse()
                    with_status.append(response.status)
                    body = response.read()
                    self.assertEqual(body, fixture.payload if online else b'')
                finally:
                    conn.close()
            self.assertEqual(with_status, [503, 200])
            self.assertEqual([r['range'] for r in fixture.requests], ['bytes=4-', 'bytes=4-'])
            self.assertEqual([r['body_bytes'] for r in fixture.requests], [0, 1000])


if __name__ == '__main__':
    unittest.main()
