import unittest
import xml.etree.ElementTree as ET

from harness import APP, assess, find_node, log_entry, point, render_event, safe_url


class HarnessTests(unittest.TestCase):
    def test_log_has_attribution_and_does_not_infer_render_from_payload(self):
        entry = log_entry('1730000000.123  4321  4355 I RadioGolhaRender: Playing')
        self.assertEqual((entry.pid, entry.tag, entry.message), (4321, 'RadioGolhaRender', 'Playing'))
        self.assertIsNone(log_entry('--------- beginning of main'))

    def test_render_event_requires_right_pid_tag_payload_and_positive_frames(self):
        def parse(message, pid=4321, tag='RadioGolhaRender'):
            return render_event(log_entry(f'1730000000.1 {pid} 4355 I {tag}: {message}'), 4321)

        self.assertEqual(parse('rendered generation=2 frames=64'), ('rendered', 2, 64))
        self.assertEqual(parse('released generation=2'), ('released', 2, None))
        self.assertEqual(parse('stopped generation=2'), ('stopped', 2, None))
        for message in ('Playing', 'rendered generation=2 frames=0', 'released generation=2 junk'):
            self.assertIsNone(parse(message))
        self.assertIsNone(parse('rendered generation=2 frames=64', pid=4322))
        self.assertIsNone(parse('rendered generation=2 frames=64', tag='AudioTrack'))

    def test_switch_needs_old_release_and_a_new_current_render(self):
        events = [('rendered', 3, 64), ('released', 3, None), ('rendered', 4, 32)]
        self.assertEqual(assess(events, 'render', highest=3, old=3), 4)
        self.assertIsNone(assess(events[:2], 'render', highest=3, old=3))
        self.assertIsNone(assess(events[2:], 'render', highest=3, old=3))
        self.assertIsNone(assess(events + [('released', 4, None)], 'render', highest=3, old=3))
        with self.assertRaises(RuntimeError):
            assess([events[2], events[1]], 'render', highest=3, old=3)

    def test_stop_needs_both_signals_and_rejects_resurrection(self):
        events = [('stopped', 3, None), ('released', 3, None)]
        self.assertEqual(assess(events, 'stop', highest=3, old=3), 3)
        self.assertIsNone(assess(events[:1], 'stop', highest=3, old=3))
        with self.assertRaises(RuntimeError):
            assess(events + [('rendered', 4, 64)], 'stop', highest=3, old=3)

    def test_find_only_app_controls_and_unique_bounds(self):
        tree = ET.fromstring(f'''<hierarchy>
          <node package="other" resource-id="{APP}:id/play" bounds="[0,0][3,3]" />
          <node package="{APP}" resource-id="{APP}:id/play" bounds="[1,2][9,10]" />
        </hierarchy>''')
        self.assertEqual(point(find_node(tree, resource='play')), ('5', '6'))
        with self.assertRaises(RuntimeError):
            find_node(tree, resource='stop')

    def test_text_for_device_shell_rejects_shell_metacharacters(self):
        self.assertEqual(safe_url('http://127.0.0.1:8899/a.mp3'), 'http://127.0.0.1:8899/a.mp3')
        for value in ('http://a/;id', 'http://a/%3B', 'http://a/?x=1&y=2', 'http://a/ x'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                safe_url(value)


if __name__ == '__main__':
    unittest.main()
