param([string]$Bench = "$env:LOCALAPPDATA/Temp/opencode/rgwinbench")
$ErrorActionPreference = 'Stop'
$exe = Join-Path $PSScriptRoot 'bin/Release/net8.0-windows/MfRadio.exe'
& $exe self-test
if ($LASTEXITCODE) { throw 'Policy self-test failed' }
$lines = & $exe play "$Bench/tone.mp3" 1 0.1
$lines
if ($LASTEXITCODE -or -not ($lines -match 'state playing') -or -not ($lines -match 'state stopped')) { throw 'Local render gate failed' }
