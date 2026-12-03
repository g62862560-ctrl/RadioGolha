import unittest
from pathlib import Path
from unittest.mock import patch

import benchmark


class BenchmarkTests(unittest.TestCase):
    def test_resource_window_and_aggregation(self):
        entries = [(0, 'resource', '10 0 9999 9999 1'),
                   (100_000_000, 'resource', '10 10 100 50 1'),
                   (100_000_002, 'resource', '11 5 80 20 1'),
                   (300_000_000, 'resource', '10 20 120 70 1'),
                   (300_000_002, 'resource', '11 15 100 40 1'),
                   (400_000_000, 'peak', '10 0.1')]
        summary = benchmark.resources(entries, {10, 11}, 100_000_000, 300_000_002)
        self.assertEqual(benchmark.stages(summary, 10, {11}), {
            'cpu_pct_one_logical_core': 10.0,
            'median_working_set_bytes': 200.0, 'median_private_bytes': 90.0})
        self.assertIsNone(benchmark.stages(summary, 10, {11, 12}))

    def test_disposable_guard_rejects_mismatched_path(self):
        with self.assertRaisesRegex(ValueError, 'matching the active Windows account profile'):
            benchmark.require_disposable(Path(__file__).parent)

    def test_disposable_guard_rejects_preexisting_file(self):
        with patch.object(benchmark.Path, 'resolve', return_value=Path('same')):
            with patch.object(benchmark.os.path, 'lexists', return_value=True):
                with self.assertRaisesRegex(ValueError, 'already exists'):
                    benchmark.require_disposable(Path('fake'))


if __name__ == '__main__':
    unittest.main()
