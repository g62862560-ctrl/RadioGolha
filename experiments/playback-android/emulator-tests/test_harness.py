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

    def test_bounded_control_target_rejects_disabled_or_nonclickable_play(self):
        from harness import control_point

        for enabled, clickable in (('false', 'true'), ('true', 'false')):
            with self.subTest(enabled=enabled, clickable=clickable), self.assertRaises(RuntimeError):
                control_point(ET.Element('node', enabled=enabled, clickable=clickable, bounds='[1,2][9,10]'))
        self.assertEqual(control_point(ET.Element('node', enabled='true', clickable='true', bounds='[1,2][9,10]')), ('5', '6'))

    def test_audio_flinger_uses_only_live_playback_rows_and_client_pid(self):
        from lifecycle_runner import playback_tracks

        dump = '''Output thread 0xab, name AudioOut_D, tid 1, type 0 (MIXER):
  3 Tracks of which 2 are active
    Type Id Active Client Session Port Id S Flags Format Chn mask SRate ST Usg CT G db L dB R dB VS dB Server FrmCnt
       S 55 yes 31705 42 15 A 0x600 00000001 00000003 48000 3 1 4 -17 -6 -6 0 000A7700 4512
         56 yes 31705 43 16 A 0x601 00000001 00000003 48000 3 1 2 -34 -1.9 -1.9 0 0003492F 4800
       S 57 no 31706 44 17 S 0x600 00000001 00000003 48000 3 1 4 -17 -6 -6 0 000A7720 4512
  Local log:
       S 58 yes 31705 45 18 A 0x600 00000001 00000003 48000 3 1 4 -17 -6 -6 0 000A7730 4512
Input thread fake:
  1 Tracks of which 1 are active
    Type Id Active Client Session Port Id S Flags Format Chn mask SRate ST Usg CT G db L dB R dB VS dB Server FrmCnt
       S 59 yes 31705 46 19 A 0x600 00000001 00000003 48000 3 1 4 -17 -6 -6 0 000A7740 4512
'''
        self.assertEqual(playback_tracks(dump, 31705), {('55', '42', '15'): (True, 0xA7700),
                                                        ('56', '43', '16'): (True, 0x3492F)})
        self.assertIsNone(playback_tracks('Permission Denial', 31705))

    def test_active_wakelocks_ignores_historical_rel_log(self):
        from lifecycle_runner import active_wakelocks

        dump = '''Wake Locks: size=0

Historical Events:
  12-03 17:44:42.024 - 10207 (com.radiogolha.ffmpeg) - REL com.radiogolha.ffmpeg:playback
'''
        self.assertNotIn('com.radiogolha.ffmpeg:playback', active_wakelocks(dump))
        active = 'Wake Locks: size=1\n  PARTIAL_WAKE_LOCK \'com.radiogolha.ffmpeg:playback\' ACQ=-1s\n'
        self.assertIn('com.radiogolha.ffmpeg:playback', active_wakelocks(active))

    def test_text_for_device_shell_rejects_shell_metacharacters(self):
        self.assertEqual(safe_url('http://127.0.0.1:8899/a.mp3'), 'http://127.0.0.1:8899/a.mp3')
        self.assertEqual(safe_url('https://navairan.com/;stream.nsv'), 'https://navairan.com/;stream.nsv')
        for value in ("http://a/';id", 'http://a/%3B', 'http://a/?x=1&y=2', 'http://a/ x'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                safe_url(value)


if __name__ == '__main__':
    unittest.main()
