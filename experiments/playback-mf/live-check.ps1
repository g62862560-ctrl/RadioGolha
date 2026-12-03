param([string]$Bench = "$env:LOCALAPPDATA/Temp/opencode/rgwinbench")
$ErrorActionPreference = 'Stop'
$exe = Join-Path $PSScriptRoot 'bin/Release/net8.0-windows/MfRadio.exe'
$observer = Join-Path $Bench 'bin/Release/net8.0/rgwinbench.exe'
$log = Join-Path $PSScriptRoot 'bin/phase1-observer.log'
$obs = Start-Process $observer -ArgumentList 'observe 660000 any' -RedirectStandardOutput $log -RedirectStandardError "$log.err" -PassThru
$records = @()
try {
    & $exe list
    foreach ($index in 1..8) {
        $records += "preset=$index utc=$([DateTime]::UtcNow.ToString('o'))"
        $records += & $exe play $index 2 0.1
        $records += "exit=$LASTEXITCODE"
    }
}
finally {
    Stop-Process -Id $obs.Id -ErrorAction SilentlyContinue
    $obs.WaitForExit()
    $records | Set-Content (Join-Path $PSScriptRoot 'live-players.txt')
    $ids = [Collections.Generic.HashSet[string]]::new()
    foreach ($line in $records) { if ($line -match 'state opening .*worker=(\d+)') { $null = $ids.Add($Matches[1]) } }
    Get-Content $log | Where-Object { $_ -match '^\d+ SESSION (\d+) ' -and $ids.Contains($Matches[1]) } |
        Set-Content (Join-Path $PSScriptRoot 'live-session-peaks.txt')
}
$records
foreach ($index in 1..8) {
    $text = ($records -join "`n") -split '(?m)^preset='
    $workers = [regex]::Matches($text[$index], 'state opening .*worker=(\d+)') | ForEach-Object { $_.Groups[1].Value }
    $peaks = Get-Content (Join-Path $PSScriptRoot 'live-session-peaks.txt') | Where-Object { $_ -match '^\d+ SESSION (\d+) ' -and $Matches[1] -in $workers }
    "preset=$index attributed-peaks=$(@($peaks).Count)"
    if (-not $peaks) { $missing = $true }
}
if ($missing) { throw 'At least one preset lacked a PID-attributed session peak' }
