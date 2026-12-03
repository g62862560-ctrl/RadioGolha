"""Additive lifecycle automation over the existing FFmpeg harness.

Runs the real playback path through harness.Run, then gates each lifecycle
scenario with device dumpsys/AudioFlinger/proc evidence. Nothing here touches
app source, production code, or git; all verdicts are additive evidence files.
"""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from types import SimpleNamespace

from harness import APP, ACTIVITY, MARKER, Run, assess, control_point


def playback_tracks(dump, pid):
    tracks = {}
    output = table = seen = False
    for line in dump.splitlines():
        if line.startswith(('Output thread ', 'Input thread ', 'Record thread ')):
            output, table = line.startswith('Output thread '), False
        if not output:
            continue
        if re.match(r'^\s*\d+ Tracks of which \d+ are active$', line):
            seen, table = True, True
            continue
        if not table or re.match(r'^\s*Type\s+Id\s+Active\s+Client\s+', line):
            continue
        row = line.split()
        if row and not row[0].isdecimal():
            row = row[1:]
        if (len(row) < 19 or row[1] not in ('yes', 'no') or
                not all(x.isdecimal() for x in (row[0], row[2], row[3], row[4])) or
                not re.fullmatch(r'[0-9A-Fa-f]+', row[17])):
            table = False
            continue
        if int(row[2]) == pid:
            tracks[(row[0], row[3], row[4])] = (row[1] == 'yes', int(row[17], 16))
    return tracks if seen else None


def slot_free(run):
    try:
        return run.adb('get-state').strip() == 'device' and run.args.serial.startswith('emulator-')
    except Exception:
        return False


def display_state(run):
    power = run.adb('shell', 'dumpsys', 'power')
    m = re.search(r'(?m)^\s*mWakefulness=(\w+)', power)
    return m.group(1) if m else 'unknown'


def keyguard_showing(run):
    policy = run.adb('shell', 'dumpsys', 'window', 'policy')
    return bool(re.search(r'\bmShowingLockscreen\s*=\s*true\b|\bshowing=true\b', policy))


def on_home(run):
    acts = run.adb('shell', 'dumpsys', 'activity', 'activities')
    resumed = [l for l in acts.splitlines() if 'ResumedActivity:' in l]
    return bool(resumed) and all(APP not in l for l in resumed)


def app_track(run):
    dump = run.adb('shell', 'dumpsys', 'media.audio_flinger')
    return playback_tracks(dump, run.check_pid())


def focus_stack(run):
    audio = run.adb('shell', 'dumpsys', 'audio')
    m = re.search(r'Audio Focus stack entries[^\n]*:\n((?:[^\n]*(?:\n(?!\s*$)[^\n]+)*))', audio)
    return m.group(1) if m else ''


def notification_present(run):
    notif = run.adb('shell', 'dumpsys', 'notification')
    current = notif.split('Historical notifications')[0].split('Toast Queue')[0]
    return bool(re.search(rf'NotificationRecord\([^\n]*\bpkg={re.escape(APP)}\b', current))


def foreground_service(run):
    svc = run.adb('shell', 'dumpsys', 'activity', 'services', APP)
    return bool(re.search(r'(?m)^\s*isForeground\s*=\s*true\b', svc))


def media_session_active(run):
    sess = run.adb('shell', 'dumpsys', 'media_session')
    return bool(re.search(rf'(?m)^\s+RadioGolha {re.escape(APP)}/[^\n]+\n(?: {{6,}}[^\n]*\n)*? {{6,}}active\s*=\s*true\b', sess))


def active_wakelocks(power_dump):
    m = re.search(r'(?m)^Wake Locks: size=\d+\n((?:  [^\n]+\n)*)', power_dump)
    return m.group(1) if m else ''


def foreground_power(run):
    power = run.adb('shell', 'dumpsys', 'power')
    run.save('after-stop-power.txt', power)
    return f'{APP}:playback' in active_wakelocks(power)


def shade_tap(run, label):
    run.adb('shell', 'cmd', 'statusbar', 'expand-notifications')
    time.sleep(1.5)
    tree = run.ui()
    if not any(n.get('package') == 'com.android.systemui' for n in tree.iter('node')):
        run.adb('shell', 'input', 'swipe', '540', '20', '540', '1400', '300')
        time.sleep(1.5)
        tree = run.ui()
    run.save(f'shade-{label.lower()}.xml', ET.tostring(tree, encoding='unicode'))
    nodes = [n for n in tree.iter('node') if n.get('package') == 'com.android.systemui']
    targets = [n for n in nodes
               if n.get('clickable') == 'true' and label in (n.get('text', '').strip(), n.get('content-desc', '').strip())]
    if len(targets) != 1:
        raise RuntimeError(f'SystemUI did not expose one unambiguous {label} control (found {len(targets)}); see shade-{label.lower()}.xml')
    x, y = control_point(targets[0])
    run.index += 1
    token = f'{run.run_id}_{run.index}'
    run.report(case='shade', action='systemui-' + label, marker=token, pid=run.check_pid())
    run.adb('shell', f'log -p i -t {MARKER} {token} && input tap {x} {y}')
    return token


class NotRun(RuntimeError):
    pass


class Lifecycle:
    def __init__(self, args):
        self.args = args
        self.run = Run(args)
        self.out = args.out
        self.generation = None

    def report(self, **record):
        self.run.report(**record)

    def snapshot_proc(self, label):
        pid = self.run.check_pid()
        self.run.sample(label, full=True)
        fds = self.run.adb('shell', f'ls -1 /proc/{pid}/fd 2>/dev/null | wc -l || true').strip()
        if not fds or fds == '0':
            fds = 'N/A (permission denied)'
        self.run.save(f'{label}-fds.txt', f'pid={pid} fd_count={fds}\n')
        return fds

    def progress(self, name):
        before = app_track(self.run)
        events = []
        deadline = time.monotonic() + self.args.observe
        while time.monotonic() < deadline:
            if self.run.collect(deadline, events):
                raise RuntimeError(f'{name}: playback generation changed: {events}')
        after = app_track(self.run)
        if not before or not after or len(before) != 1 or len(after) != 1 or before.keys() != after.keys():
            raise RuntimeError(f'{name}: expected one stable app track; {before} -> {after}')
        (_, start), (_, end) = next(iter(before.values())), next(iter(after.values()))
        if not (end > start):
            raise RuntimeError(f'{name}: active track did not advance: {before} -> {after}')
        self.report(case=name, verdict='progress', framework_frames_delta=end - start, window_s=self.args.observe)

    def run_gate(self, name, fn):
        try:
            fn()
            self.report(case=name, verdict='pass')
            return True
        except NotRun as exc:
            self.report(case=name, verdict='not-run', reason=str(exc))
            return False
        except (RuntimeError, subprocess.SubprocessError, ET.ParseError) as exc:
            self.report(case=name, verdict='fail', error=str(exc))
            return False

    def gate_home_and_foreground_app(self):
        self.run.adb('shell', 'input', 'keyevent', 'KEYCODE_HOME')
        time.sleep(1)
        if not on_home(self.run):
            raise RuntimeError('Home did not show launcher/resumed non-app activity')
        self.progress('home')
        # Launch Settings as another foreground app
        self.run.adb('shell', 'am', 'start', '-W', '-a', 'android.settings.SETTINGS')
        time.sleep(1)
        if not on_home(self.run):
            raise RuntimeError('Another app (Settings) did not take foreground')
        self.progress('other-app-fg')
        self.run.adb('shell', 'am', 'start', '-W', '-n', ACTIVITY)
        if self.run.text(self.run.ui(), 'status') != 'Playing':
            raise RuntimeError('App did not return to Playing after foreground switch')

    def gate_screen_off_and_lock(self):
        try:
            self.run.adb('shell', 'input', 'keyevent', '223')  # KEYCODE_SLEEP
            time.sleep(2)
            state = display_state(self.run)
            if state not in ('Asleep', 'Dozing', 'OFF'):
                raise RuntimeError(f'Display did not sleep after KEYCODE_SLEEP (223): mWakefulness={state}')
            self.progress('screen-off')
        finally:
            self.run.adb('shell', 'input', 'keyevent', 'KEYCODE_WAKEUP')
            time.sleep(2)
        state = display_state(self.run)
        if state not in ('Awake', 'ON'):
            raise RuntimeError(f'Display did not wake after KEYCODE_WAKEUP: mWakefulness={state}')
        locked = keyguard_showing(self.run)
        self.run.save('screen-wake-policy.txt', self.run.adb('shell', 'dumpsys', 'window', 'policy'))
        self.run.adb('shell', 'wm', 'dismiss-keyguard')
        self.run.adb('shell', 'am', 'start', '-W', '-n', ACTIVITY)
        if self.run.text(self.run.ui(), 'status') != 'Playing':
            raise RuntimeError('App did not return to Playing after screen-off/wake')
        if not locked:
            self.report(case='screen-lock-note', note='Keyguard not showing on this image (swipe lock may be disabled)')

    def gate_deviceidle_and_battery_saver(self):
        prev_low_power = self.run.adb('shell', 'settings', 'get', 'global', 'low_power').strip()
        try:
            idle_out = self.run.adb('shell', 'dumpsys', 'deviceidle', 'force-idle')
            self.run.save('deviceidle-force.txt', idle_out)
            self.run.adb('shell', 'settings', 'put', 'global', 'low_power', '1')
            time.sleep(2)
            self.progress('doze-battery-saver')
        finally:
            self.run.adb('shell', 'dumpsys', 'deviceidle', 'unforce')
            if prev_low_power in ('0', '1'):
                self.run.adb('shell', 'settings', 'put', 'global', 'low_power', prev_low_power)
            else:
                self.run.adb('shell', 'settings', 'delete', 'global', 'low_power')

    def gate_network_recovery(self):
        try:
            self.run.adb('shell', 'svc', 'wifi', 'disable')
            self.run.adb('shell', 'svc', 'data', 'disable')
            time.sleep(3)
        finally:
            self.run.adb('shell', 'svc', 'wifi', 'enable')
            self.run.adb('shell', 'svc', 'data', 'enable')
        # ConnectivityManager.onAvailable cancels and restarts the stream; wait for the new render or steady Playing.
        deadline = time.monotonic() + self.args.timeout
        events = []
        settled_at = time.monotonic() + 5
        while time.monotonic() < deadline:
            obs = self.run.collect(min(deadline, settled_at), events)
            if obs:
                kind, gen, _ = obs[1]
                if kind == 'rendered':
                    self.generation = gen
                    break
            elif time.monotonic() >= settled_at and self.run.text(self.run.ui(), 'status') == 'Playing':
                break
        else:
            raise RuntimeError(f'Network restore did not recover Playing within {self.args.timeout}s; events={events}')
        self.progress('network-restored')

    def pause_verify(self):
        events = []
        released = ('released', self.generation, None)
        deadline = time.monotonic() + self.args.timeout
        while released not in events and time.monotonic() < deadline:
            self.run.collect(deadline, events)
            assess(events, 'pause', self.run.highest, None)
        if released not in events:
            raise RuntimeError(f'Pause did not release generation {self.generation}; events={events}')
        sess = self.run.adb('shell', 'dumpsys', 'media_session')
        self.run.save('paused-media_session.txt', sess)
        rg_block = re.search(rf'(?m)^\s+RadioGolha {re.escape(APP)}/[^\n]+\n((?: {{6,}}[^\n]*\n)+)', sess)
        if not (rg_block and re.search(r'\bactive\s*=\s*true\b', rg_block[1]) and
                re.search(r'state=PlaybackState \{state=(?:PAUSED\(2\)|2\b)', rg_block[1])):
            raise RuntimeError('RadioGolha media session did not report active/Paused')
        if app_track(self.run):
            raise RuntimeError('App AudioFlinger track survived Pause')

    def resume_verify(self):
        events = []
        rendered = None
        deadline = time.monotonic() + self.args.timeout
        while rendered is None and time.monotonic() < deadline:
            obs = self.run.collect(deadline, events)
            if obs and obs[1][0] == 'rendered':
                rendered = obs[1][1]
        if rendered is None:
            raise RuntimeError(f'Resume did not render a new generation; events={events}')
        self.generation = rendered

    def gate_notification(self):
        try:
            shade_tap(self.run, 'Pause')
            self.pause_verify()
            shade_tap(self.run, 'Play')
            self.resume_verify()
            self.progress('notification-resumed')
        finally:
            self.run.adb('shell', 'cmd', 'statusbar', 'collapse')

    def gate_media_controls(self):
        if self.run.text(self.run.ui(), 'status') != 'Playing':
            self.generation = self.run.play('media-fixture', self.run.set_url(self.args.fixtures[0]))
        while not self.run.lines.empty():
            self.run.collect(time.monotonic(), [])
        self.generation = self.run.highest
        self.run.adb('shell', 'cmd', 'media_session', 'dispatch', 'pause')
        self.pause_verify()
        self.run.adb('shell', 'cmd', 'media_session', 'dispatch', 'play')
        self.resume_verify()
        self.progress('media-play')
        # next/previous switch presets (note: leaves fixture URL for preset URL, so verify render)
        self.run.adb('shell', 'cmd', 'media_session', 'dispatch', 'next')
        self.resume_verify()
        self.run.adb('shell', 'cmd', 'media_session', 'dispatch', 'previous')
        self.resume_verify()
        # restore fixture URL via UI stop + play after media stop
        self.run.adb('shell', 'cmd', 'media_session', 'dispatch', 'stop')
        events = []
        deadline = time.monotonic() + self.args.timeout
        stopped = released = False
        while not (stopped and released) and time.monotonic() < deadline:
            obs = self.run.collect(deadline, events)
            if obs and obs[1][0] == 'stopped' and obs[1][1] == self.generation:
                stopped = True
            if obs and obs[1][0] == 'released' and obs[1][1] == self.generation:
                released = True
        if not (stopped and released):
            raise RuntimeError(f'Media Stop did not stop/release generation {self.generation}; events={events}')
        if self.run.text(self.run.ui(), 'status') != 'Stopped':
            raise RuntimeError('Media Stop did not leave UI Stopped')

    def gate_audio_focus(self):
        # Ensure we are playing fixture
        if self.run.text(self.run.ui(), 'status') != 'Playing':
            self.generation = self.run.play('focus-fixture', self.run.set_url(self.args.fixtures[0]))
        before = focus_stack(self.run)
        self.run.save('focus-before.txt', before)
        if APP not in before:
            raise RuntimeError('RadioGolha not in audio focus stack while playing')
        # Try cmd audio focus test if supported on this Android build
        out = self.run.adb('shell', 'cmd audio help 2>&1 || true')
        self.run.save('cmd-audio-help.txt', out)
        if 'request-focus' not in out and 'focus' not in out.lower():
            raise NotRun('cmd audio focus test not available on this guest; focus-before.txt recorded')
        raise NotRun('No automated competing audio focus test tool verified; focus-before.txt recorded')

    def gate_stop_cleanup(self):
        if self.run.text(self.run.ui(), 'status') != 'Playing':
            self.generation = self.run.play('cleanup-fixture', self.run.set_url(self.args.fixtures[0]))
        self.snapshot_proc('during')
        self.run.stop('lifecycle-stop', self.generation)
        self.snapshot_proc('after-stop')
        if app_track(self.run):
            raise RuntimeError('AudioFlinger playback track present after Stop')
        if APP in focus_stack(self.run):
            raise RuntimeError('RadioGolha present in audio focus stack after Stop')
        if foreground_power(self.run):
            raise RuntimeError('RadioGolha playback wakelock held after Stop')
        if notification_present(self.run):
            raise RuntimeError('RadioGolha notification present after Stop')
        if foreground_service(self.run):
            raise RuntimeError('RadioGolha foreground service running after Stop')
        if media_session_active(self.run):
            raise RuntimeError('RadioGolha media session active after Stop')

    def run_all(self):
        self.run.start()
        self.snapshot_proc('before')
        self.generation = self.run.play('fixture', self.run.set_url(self.args.fixtures[0]))
        self.progress('foreground')
        self.run_gate('home_and_foreground_app', self.gate_home_and_foreground_app)
        self.run_gate('screen_off_and_lock', self.gate_screen_off_and_lock)
        self.run_gate('deviceidle_and_battery_saver', self.gate_deviceidle_and_battery_saver)
        self.run_gate('network_recovery', self.gate_network_recovery)
        self.run_gate('notification_controls', self.gate_notification)
        self.run_gate('media_controls', self.gate_media_controls)
        self.run_gate('audio_focus', self.gate_audio_focus)
        self.run_gate('stop_cleanup', self.gate_stop_cleanup)
        self.run.report(mode='lifecycle', verdict='done')


def build_args(serial, artifact, fixtures, out, observe, adb='adb', timeout=30, quiet=2):
    return SimpleNamespace(mode='lifecycle', serial=serial, out=out, artifact=artifact, adb=adb,
                           timeout=timeout, quiet=quiet, fixtures=list(fixtures), transitions=2,
                           soak_url=None, hours=8, sample_seconds=300, observe=observe)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', required=True)
    parser.add_argument('--artifact', required=True)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--fixtures', nargs=2, required=True)
    parser.add_argument('--observe', type=float, default=10, help='seconds to observe each gate')
    parser.add_argument('--adb', default='adb')
    args = parser.parse_args()
    if not re.fullmatch(r'emulator-\d+', args.serial):
        parser.error('--serial must be an explicit emulator serial')
    args.out.mkdir(parents=True, exist_ok=False)
    lc_args = build_args(args.serial, args.artifact, args.fixtures, args.out, args.observe, args.adb)
    lc = Lifecycle(lc_args)
    try:
        if not slot_free(lc.run):
            lc.report(mode='lifecycle', verdict='not-run', reason='emulator slot unavailable')
            return 0
        lc.run_all()
        return 0
    except (RuntimeError, OSError, ET.ParseError) as exc:
        lc.report(mode='lifecycle', verdict='fail', error=str(exc))
        return 1
    finally:
        try:
            lc.run.close()
        except Exception:
            pass


if __name__ == '__main__':
    sys.exit(main())
