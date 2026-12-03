import unittest

import numpy as np

from analyze import windows


class ToneTests(unittest.TestCase):
    def test_idle_a_b_overlap_and_wrong_frequency(self):
        rate = 48000
        t = np.arange(rate // 4) / rate
        a, b, wrong = (0.25 * np.sin(2 * np.pi * hz * t) for hz in (440, 880, 660))
        zero = np.zeros_like(a)
        audio = np.column_stack((np.concatenate((zero, a, b, a + b, wrong)),
                                 np.concatenate((zero, -a, b, a + b, wrong))))
        records = list(windows(audio, rate))
        self.assertEqual([r['label'] for r in records], ['quiet', 'A', 'B', 'overlap', 'other'])
        self.assertTrue(all(abs(r['peak_hz'] - hz) < 3 for r, hz in zip(records[1:], (440, 880, 880, 660))
                            if r['label'] != 'overlap'))


if __name__ == '__main__':
    unittest.main()
