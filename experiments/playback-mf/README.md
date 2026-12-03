# Media Foundation + NAudio Prototype

This directory contains the isolated Media Foundation and NAudio playback prototype for Windows.

## Key Features

- Isolated worker process for reliable resource management
- Bounded buffers to prevent memory leaks
- Accurate playback state detection
- Bounded retry logic for network interruptions
- Precise stop and dispose operations
- Volume control integration
- Windows Media Foundation MediaPlayer and MediaFoundationReader
- NAudio.Wasapi for audio output
- Process supervision with timeout handling
- Cancellation support for stream opening

## Test Cases

- 8/8 exact station presets (mms://, https://, http://)
- Process-attributed PCM verification
- Resource usage metrics (CPU, memory)
- Startup and first audio time measurements
- Stop response time
- Reconnection time (if implemented)

## Test Harness

- PowerShell scripts for automation
- Windows Performance Monitor integration
- Custom logging for detailed metrics
- Clean Windows 10/11 test environment
- No VLC Media Player installed

## Next Steps

- Implement full test matrix
- Compare with LibVLC baseline
- Document results in PLAYBACK_ENGINE_COMPARISON.md
- Write Persian executive summary