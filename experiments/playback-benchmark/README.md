# Playback Engine Benchmark

This directory contains the benchmark harness for comparing three playback engines:

1. LibVLC (existing production engine)
2. Media Foundation + NAudio (Phase 2A prototype)
3. Minimal FFmpeg + WASAPI (Phase 2B prototype)

## Test Matrix

The benchmark runs the following test cases:

| Test Case | Description | Metrics |
|---------|-------------|---------|
| Cold Start | Fresh process launch with no cached state | Startup time, first audio time |
| Warm Start | Process restarted with cached state | Startup time, first audio time |
| Station Switch | Rapid switching between 8 exact presets | Switch time, audio continuity |
| Stop/Resume | Stop and resume playback 100 times | Stop response time, resume time |
| 8h Soak | Continuous playback for 8 hours | Stability, resource usage, audio quality |
| Network Disconnect/Recovery | Simulate network drop and recovery | Reconnection time, audio continuity |

## Test Matrix Details

| Engine | Test Cases | Notes |
|--------|------------|-------|
| LibVLC | All test cases | Uses existing production DLLs and app-local engine if available |
| MF+NAudio | All test cases | Isolated worker process, bounded buffers, accurate state |
| FFmpeg | All test cases | Bounded PCM, WASAPI output, process supervision |

## Metrics to Measure

- Total application package size (APK/EXE)
- Installed size (disk usage)
- Startup time (ms)
- Time to first rendered audio (ms)
- Private memory consumption (MiB)
- Working set (MiB)
- CPU consumption (% of 1 logical core)
- Network consumption (bytes/sec)
- Playback reliability (success rate)
- Station compatibility (all 8 presets)
- Stop response time (ms)
- Reconnection time (ms)
- Audio quality (PCM vs. original)
- Long-duration stability (CPU/RAM trends)
- Security (TLS handling, cleartext)
- Licensing obligations (LGPL, MIT, Apache, etc.)
- Maintenance complexity (build, update, security patches)

## Setup

1. Clean Environment: Ensure no VLC Media Player is installed on test machines.
2. Build Configurations: Release mode for all engines, identical build flags and compiler settings.
3. Test Harness: PowerShell scripts for automation, measures with Windows Performance Monitor and custom logging.
4. Runs on Windows 10 and 11 (both 64-bit), clean user accounts with no background processes.

## Next Steps

1. Implement the benchmark harness
2. Run initial tests on LibVLC baseline
3. Run Phase 2A (MF+NAudio) tests
3. Run Phase 2B (FFmpeg) tests
4. Compile results into `PLAYBACK_ENGINE_COMPARISON.md`
5. Write Persian executive summary