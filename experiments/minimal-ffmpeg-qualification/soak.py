"""Exercise the complete portable app and record continuous render, CPU, and memory."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
from datetime import datetime

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'minimal-ffmpeg-winforms'))
from test_winforms import KERNEL, USER, enumerate_windows, exited, play_station, send, wait_for

PSAPI = c.WinDLL('psapi', use_last_error=True)
KERNEL.GetProcessTimes.argtypes = [w.HANDLE] + [c.POINTER(w.FILETIME)] * 4
KERNEL.SetThreadExecutionState.argtypes = [w.DWORD]
KERNEL.SetThreadExecutionState.restype = w.DWORD


class Memory(c.Structure):
    _fields_ = [('size', w.DWORD), ('faults', w.DWORD)] + [(n, c.c_size_t) for n in (
        'peak_ws', 'ws', 'qp_peak', 'qp', 'qnp_peak', 'qnp', 'pagefile', 'peak_pagefile', 'private')]


PSAPI.GetProcessMemoryInfo.argtypes = [w.HANDLE, c.POINTER(Memory), w.DWORD]


def counters(handle):
    stamps = [w.FILETIME() for _ in range(4)]
    if not KERNEL.GetProcessTimes(handle, *(c.byref(x) for x in stamps)):
        raise c.WinError(c.get_last_error())
    cpu = sum((x.dwHighDateTime << 32) + x.dwLowDateTime for x in stamps[2:]) / 10_000_000
    mem = Memory(size=c.sizeof(Memory))
    if PSAPI.GetProcessMemoryInfo(handle, c.byref(mem), mem.size):
        return cpu, mem.ws, mem.private
    return cpu, 0, 0  # Terminated processes still expose final CPU through the retained handle.


def controls(pid):
    for hwnd, owner, title, _ in enumerate_windows():
        if owner == pid and 'Radio Golha' in title:
            children = enumerate_windows(hwnd)
            text = next((h for h, _, _, k in children if '.edit.' in k.lower() or k.lower() == 'edit'), None)
            play = next((h for h, _, t, _ in children if t == 'Play'), None)
            volume = next((h for h, _, _, k in children if 'msctls_trackbar32' in k.lower()), None)
            if text and play and volume:
                return hwnd, text, play, volume
    return None


def summary(samples, max_gap, count, retries, elapsed):
    if not samples:
        return {}
    span = samples[-1]['elapsed_s'] - samples[0]['elapsed_s']
    return dict(elapsed_s=round(elapsed, 2), positive_peaks=count, retries=retries,
                max_peak_gap_s=round(max_gap, 3), resource_samples=len(samples),
                cpu_pct_one_logical_core=round(100 * (samples[-1]['cpu_s'] - samples[0]['cpu_s']) / span, 3) if span else None,
                **{f'{key}_{stat}': value for key in ('working_bytes', 'private_bytes') for stat, value in (
                    ('median', statistics.median(s[key] for s in samples)), ('max', max(s[key] for s in samples)),
                    ('last_minus_first', samples[-1][key] - samples[0][key]))})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('app', type=Path)
    p.add_argument('url')
    p.add_argument('output', type=Path, help='New output directory; do not put it in the git checkout')
    p.add_argument('--seconds', type=int, default=28800)
    p.add_argument('--sample-seconds', type=int, default=15)
    p.add_argument('--peak-gap-seconds', type=float, default=5)
    p.add_argument('--keep-awake', action='store_true', help='Prevent idle sleep only while this process runs')
    p.add_argument('--volume', type=int, default=10, help='Initial app gain in percent (nonzero for peak verification)')
    args = p.parse_args()
    if args.seconds < 1 or args.sample_seconds < 1 or args.peak_gap_seconds <= 0 or not 1 <= args.volume <= 100:
        p.error('Positive durations and a volume between 1 and 100 are required')
    app, folder = args.app.resolve(), args.output.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    log = folder / 'app.jsonl'
    (folder / 'run.json').write_text(json.dumps(dict(system=platform.platform(),
        app_sha256=hashlib.sha256(app.read_bytes()).hexdigest(),
        decoder_sha256=hashlib.sha256(app.with_name('ffmpeg.exe').read_bytes()).hexdigest(),
        requested_seconds=args.seconds, peak_gap_seconds=args.peak_gap_seconds, volume_pct=args.volume), indent=2), encoding='utf-8')
    if args.keep_awake and not KERNEL.SetThreadExecutionState(0x80000001):
        raise c.WinError(c.get_last_error())
    process = None
    hwnd = None
    handles, decoder_pids, samples = {}, set(), []
    count = retries = offset = 0
    max_gap = 0.0
    first_tick = last_peak = first_peak = last_peak_tick = None
    failure = None
    start = time.monotonic()

    def track(pid):
        handle = KERNEL.OpenProcess(0x1000 | 0x0400 | 0x0010, False, pid)
        if not handle:
            raise c.WinError(c.get_last_error())
        handles[pid] = handle

    try:
        process = subprocess.Popen([app, '--test-profile', folder / 'profile', '--diagnostics', log])
        track(process.pid)
        hwnd, text, play, slider = wait_for(lambda: controls(process.pid), 15)
        # Keyboard input changes the managed Value and fires the normal volume event.
        send(slider, 0x0100, wparam=0x24)  # Home
        for _ in range(args.volume // 10):
            send(slider, 0x0100, wparam=0x21)  # Page Up
        for _ in range(args.volume % 10):
            send(slider, 0x0100, wparam=0x27)  # Right
        play_station(args.url, text, play)
        wait_for(log.is_file, 5)
        with log.open('rb') as events, (folder / 'resources.jsonl').open('w', encoding='utf-8', buffering=1) as output:
            next_sample = time.monotonic()
            while process.poll() is None:
                tick = time.monotonic()
                events.seek(offset)
                for line in events:
                    if not line.endswith(b'\n'):
                        break
                    offset += len(line)
                    row = json.loads(line)
                    if row['event'] == 'decoder':
                        pid = row['decoderPid']
                        if pid in decoder_pids:
                            raise RuntimeError(f'Decoder PID reuse invalidates CPU accounting: {pid}')
                        track(pid)
                        decoder_pids.add(pid)
                    elif row['event'] == 'reconnecting':
                        retries += 1
                    elif row['event'] == 'meter' and row.get('sessionPid') == process.pid and row.get('peak', 0) > 0.0001:
                        stamp = datetime.fromisoformat(row['utc']).timestamp()
                        if last_peak is not None:
                            max_gap = max(max_gap, stamp - last_peak)
                        else:
                            first_tick = tick
                            first_peak = stamp
                        last_peak = stamp
                        last_peak_tick = tick
                        count += 1
                if first_tick is None and tick - start > 30:
                    raise RuntimeError('No attributable nonzero audio within 30 seconds')
                if first_tick is not None and (retries or max_gap > args.peak_gap_seconds or tick - last_peak_tick > args.peak_gap_seconds):
                    raise RuntimeError('Continuous-render criterion missed before the soak deadline')
                if first_tick is not None and (tick >= next_sample or tick - first_tick >= args.seconds):
                    send(hwnd, 0)  # Check that the WinForms message pump still responds.
                    cpu, working, private = map(sum, zip(*(counters(h) for h in handles.values())))
                    sample = dict(elapsed_s=tick - first_tick, cpu_s=cpu, working_bytes=working, private_bytes=private,
                                  tracked_pids=len(handles), retries=retries, positive_peaks=count)
                    samples.append(sample)
                    print(json.dumps(sample), file=output)
                    next_sample = tick + args.sample_seconds
                    if tick - first_tick >= args.seconds:
                        if last_peak - first_peak < args.seconds - args.peak_gap_seconds:
                            raise RuntimeError('Continuous-render criterion missed')
                        break
                time.sleep(0.10)
            else:
                raise RuntimeError(f'App exited before the soak completed: {process.returncode}')
    except (RuntimeError, TimeoutError, OSError, ValueError) as err:
        failure = str(err)
    finally:
        if process is not None:
            if hwnd and process.poll() is None:
                USER.PostMessageW(hwnd, 0x0010, 0, 0)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                failure = failure or 'App needed forced shutdown'
            if process.returncode or not all(exited(pid) for pid in decoder_pids):
                failure = failure or 'Unexpected exit or decoder still alive'
        for handle in handles.values():
            KERNEL.CloseHandle(handle)
        if args.keep_awake:
            KERNEL.SetThreadExecutionState(0x80000000)
        result = summary(samples, max_gap, count, retries, (samples[-1]['elapsed_s'] if not failure and samples else time.monotonic() - (first_tick or start)))
        result.update(status='failed' if failure else 'passed', failure=failure)
        (folder / 'summary.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(result), flush=True)
    return int(bool(failure))


if __name__ == '__main__':
    raise SystemExit(main())
