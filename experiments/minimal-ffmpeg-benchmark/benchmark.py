"""Compare full WinForms apps using a paced localhost MP3 and the existing WASAPI observer."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess as sp
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True  # Don't leave import artifacts in the sibling experiments.
sys.path.insert(0, str(HERE.parent / 'minimal-ffmpeg-winforms'))
# Load the sibling benchmark explicitly: this file is also named benchmark.py.
spec = spec_from_file_location('playback_bench', HERE.parent / 'playback-benchmark/benchmark.py')
bench = module_from_spec(spec)
spec.loader.exec_module(bench)
from test_winforms import USER, enumerate_windows, send

FILES = ('.radio_golha_url', '.radio_golha_settings.json', '.radio_golha_stations.json', '.radio_golha_stations.json.bak')
PEAK = 0.0001
USER.IsWindowVisible.argtypes = [w.HWND]
USER.IsWindowVisible.restype = w.BOOL


def require_disposable(profile):
    # Resolve the current account's Windows shell profile, not an overridable environment variable.
    buffer = c.create_unicode_buffer(260)
    get_folder = c.WinDLL('shell32').SHGetFolderPathW
    get_folder.argtypes = [w.HWND, c.c_int, w.HANDLE, w.DWORD, w.LPWSTR]
    if get_folder(None, 0x28, None, 0, buffer):  # CSIDL_PROFILE
        raise ValueError('Windows could not resolve the actual user profile')
    if not profile or profile.resolve() != Path(buffer.value).resolve():
        raise ValueError('LibVLC requires --disposable-profile matching the active Windows account profile')
    for name in FILES:
        if os.path.lexists(profile / name):
            raise ValueError(f'LibVLC safeguard: {name} already exists; use a fresh disposable profile')


def wait_for(process, fn, seconds):
    deadline = time.perf_counter() + seconds
    while process.poll() is None and time.perf_counter() < deadline:
        value = fn()
        if value is not None:
            return value
        time.sleep(0.025)
    raise RuntimeError(f'Timed out waiting for {fn.__name__}; process exit={process.poll()}')


def resources(entries, pids, start, end):
    per_pid = {pid: [] for pid in pids}
    for ns, event, data in entries:
        if event != 'resource' or not start <= ns <= end:
            continue
        pid, cpu, ws, private, _ = data.split()
        if int(pid) in per_pid:
            per_pid[int(pid)].append((ns, float(cpu), int(ws), int(private)))
    result = {}
    for pid, rows in per_pid.items():
        if len(rows) < 2:
            continue
        elapsed_ms = (rows[-1][0] - rows[0][0]) / 1e6
        if elapsed_ms <= 0:
            continue
        result[pid] = dict(samples=len(rows), sample_ms=round(elapsed_ms, 2),
                           cpu_pct_one_logical_core=round(100 * (rows[-1][1] - rows[0][1]) / elapsed_ms, 3),
                           median_working_set_bytes=statistics.median(r[2] for r in rows),
                           median_private_bytes=statistics.median(r[3] for r in rows))
    return result


def stages(samples, app_pid, decoder_pids):
    # If multiple decoder PIDs appeared, don't add means from non-overlapping decoder lifetimes.
    pids = {app_pid} | decoder_pids
    if samples.keys() != pids or len(decoder_pids) > 1:
        return None
    return {field: round(sum(row[field] for row in samples.values()), 3) for field in
            ('cpu_pct_one_logical_core', 'median_working_set_bytes', 'median_private_bytes')}


def vlc_modules(pid):
    command = (f'(Get-Process -Id {int(pid)}).Modules | Where-Object ModuleName -in '
               "'libvlc.dll','libvlccore.dll' | Select-Object ModuleName,FileName,"
               '@{n="Version";e={$_.FileVersionInfo.FileVersion}} | ConvertTo-Json -AsArray')
    result = sp.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command', command],
                    capture_output=True, text=True, timeout=8)
    return json.loads(result.stdout) if result.returncode == 0 and result.stdout.strip() else []


def trial(engine, executable, folder, url, observer, env, opts):
    log = folder / 'app-events.jsonl'
    command = [executable] if engine == 'libvlc' else [executable, '--test-profile', folder, '--diagnostics', log]
    launch = time.perf_counter_ns()
    app = sp.Popen(command, cwd=executable.parent, env=env)
    hwnd = None
    decoders = set()
    row = dict(engine=engine, pid=app.pid, launch_ns=launch)
    try:
        observer.send(str(app.pid))

        def window():
            return next((h for h, pid, title, kind in enumerate_windows()
                         if pid == app.pid and 'Radio Golha' in title and kind != '#32770' and USER.IsWindowVisible(h)), None)

        hwnd = wait_for(app, window, 10)
        visible = time.perf_counter_ns()
        row.update(window_ns=visible, launch_to_window_ms=bench.ms(launch, visible))

        def controls():
            children = enumerate_windows(hwnd)
            text = next((h for h, _, _, k in children if '.edit.' in k.lower() or k.lower() == 'edit'), None)
            play = next((h for h, _, t, _ in children if t == 'Play'), None)
            return (text, play) if text and play else None

        text, play = wait_for(app, controls, 4)
        # Set the URL separately so the audio clock starts at the Play request only.
        value = c.create_unicode_buffer(url)
        send(text, 0x000C, c.addressof(value))
        click = time.perf_counter_ns()
        row['play_click_ns'] = click
        send(play, 0x00F5)

        def peak():
            if observer.proc.poll() is not None:
                raise RuntimeError('WASAPI observer exited during playback')
            return next(((ns, value) for ns, value in bench.peaks(observer, 0, {app.pid})
                         if ns >= click and value > PEAK), None)

        first, level = wait_for(app, peak, opts.timeout)
        row.update(first_peak_ns=first, first_peak=level, launch_to_audio_ms=bench.ms(launch, first),
                   play_to_audio_ms=bench.ms(click, first))
        steady_start = first + 1_000_000_000
        steady_end = steady_start + int(opts.seconds * 1e9)
        while time.perf_counter_ns() < steady_end and app.poll() is None and observer.proc.poll() is None:
            if engine == 'ffmpeg' and log.exists():
                current = {item['decoderPid'] for line in log.read_text(encoding='utf-8').splitlines()
                           if line.endswith('}') and (item := json.loads(line)).get('event') == 'decoder'}
                if current != decoders:
                    decoders = current
                    observer.send(' '.join(map(str, sorted(decoders | {app.pid}))))
            time.sleep(0.1)
        samples = resources(list(observer.entries()), decoders | {app.pid}, steady_start, steady_end)
        steady_peaks = [p for ns, p in bench.peaks(observer, 0, {app.pid}) if steady_start <= ns <= steady_end]
        if app.poll() is not None or observer.proc.poll() is not None or not steady_peaks:
            raise RuntimeError('App or observer exited, or audio sampling stopped during the steady window')
        row.update(decoder_pids=sorted(decoders), steady_peak_samples=len(steady_peaks),
                   steady_nonzero_samples=sum(p > PEAK for p in steady_peaks), per_pid=samples,
                   aggregate=stages(samples, app.pid, decoders) if engine == 'libvlc' or decoders else None)
        if row['steady_nonzero_samples'] == 0:
            raise RuntimeError('No app-PID audio observed during the steady window')
        if engine == 'libvlc':
            row['loaded_vlc_modules'] = vlc_modules(app.pid)
            if not any(module['ModuleName'].lower() == 'libvlc.dll' and module['Version']
                       for module in row['loaded_vlc_modules']):
                raise RuntimeError('Could not verify the actual loaded LibVLC path and version')
    except (RuntimeError, TimeoutError, OSError, ValueError) as err:
        row['failure'] = str(err)
    finally:
        if app.poll() is None and hwnd:
            USER.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE, writes only the isolated profile
        try:
            app.wait(timeout=4)
            row['forced_exit'] = False
        except sp.TimeoutExpired:
            app.kill()  # FFmpeg's decoder job is kill-on-close.
            app.wait(timeout=4)
            row['forced_exit'] = True
        row['exit_code'] = app.returncode
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ffmpeg-app', type=Path, required=True)
    p.add_argument('--libvlc-app', type=Path)
    p.add_argument('--disposable-profile', type=Path, help='Current actual Windows profile, only in a dedicated account/VM')
    p.add_argument('--meter', type=Path, required=True, help='Bench.exe from experiments/playback-benchmark')
    p.add_argument('--tone', type=Path, required=True, help='CBR MP3, sufficiently long for timeout + steady interval')
    p.add_argument('--tone-seconds', type=float, default=45)
    p.add_argument('--trials', type=int, default=3)
    p.add_argument('--timeout', type=float, default=12)
    p.add_argument('--seconds', type=float, default=5, help='Steady sampling after 1 second warm-up')
    p.add_argument('--allow-audio', action='store_true')
    p.add_argument('--out', type=Path, default=HERE / 'runs', help='Root for a new unique result directory')
    opts = p.parse_args()
    if not opts.allow_audio:
        p.error('Audio must be explicitly authorized with --allow-audio')
    if not (1 <= opts.trials <= 30 and 1 <= opts.timeout <= 60 and 2 <= opts.seconds <= 60
            and opts.timeout + opts.seconds + 2 < opts.tone_seconds):
        p.error('Invalid trial timings or tone too short for timeout + steady interval')
    try:
        if opts.libvlc_app:
            require_disposable(opts.disposable_profile)
        ffmpeg = opts.ffmpeg_app.resolve(strict=True)
        meter = opts.meter.resolve(strict=True)
        if not (ffmpeg.parent / 'ffmpeg.exe').is_file():
            raise ValueError('Missing ffmpeg.exe sidecar')
        apps = {'ffmpeg': ffmpeg}
        if opts.libvlc_app:
            apps['libvlc'] = opts.libvlc_app.resolve(strict=True)
        payload = opts.tone.read_bytes()
        if not payload:
            raise ValueError('Empty tone')
    except (OSError, ValueError) as err:
        p.error(str(err))
    opts.out.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='winforms-', dir=opts.out.resolve()))
    print(f'Evidence: {folder}', flush=True)
    result = dict(utc=datetime.now(timezone.utc).isoformat(), system=platform.platform(), logical_cpus=os.cpu_count(),
                  tone_seconds=opts.tone_seconds, tone_sha256=hashlib.sha256(payload).hexdigest(),
                  settings=dict(trials=opts.trials, timeout=opts.timeout, steady_seconds=opts.seconds, peak_threshold=PEAK),
                  app_files={name: dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
                             for name, path in (apps | {'decoder': ffmpeg.parent / 'ffmpeg.exe', 'meter': meter}).items()},
                  libvlc_skipped=None if opts.libvlc_app else 'Unmodified production uses shared user files; requires a disposable Windows profile',
                  trials=[])
    with bench.Fixture(payload, len(payload) / opts.tone_seconds) as fixture:
        thread = threading.Thread(target=fixture.serve_forever, daemon=True)
        thread.start()
        result['fixture_url'] = url = fixture.url('controlled')
        observer = None
        try:
            for i in range(opts.trials):
                for name in (list(apps) if i % 2 == 0 else list(reversed(apps))):
                    evidence = folder / f'{i + 1:02d}-{name}'
                    evidence.mkdir()
                    env = os.environ | {'PATH': str(apps[name].parent) + os.pathsep + os.environ.get('PATH', '')}
                    observer = bench.Client([meter, 'meter'], evidence, 'meter')
                    try:
                        if observer.wait('ready', time.monotonic() + 5) is None:
                            raise RuntimeError('WASAPI meter not ready; use an interactive Windows audio session')
                        row = trial(name, apps[name], evidence, url, observer, env, opts)
                    finally:
                        observer.close()
                    result['trials'].append(row | {'repetition': i + 1})
                    print(json.dumps(result['trials'][-1]), flush=True)
        finally:
            fixture.cut()
            fixture.shutdown()
            thread.join()
            result['http_requests'] = fixture.requests
            (folder / 'results.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return int(any('failure' in row or not row.get('aggregate') or row['forced_exit'] for row in result['trials']))


if __name__ == '__main__':
    raise SystemExit(main())
