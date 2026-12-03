#Requires -Version 7.0
[CmdletBinding()]
param(
    [string]$SourceArchive,
    [string]$ToolchainArchive,
    [string]$Gpg,
    [ValidateRange(1, 128)][int]$Jobs = 8
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if (!$Gpg) {
    $Gpg = (Get-Command gpg.exe -ErrorAction SilentlyContinue).Source
    if (!$Gpg) { $Gpg = "$env:ProgramFiles\Git\usr\bin\gpg.exe" }
}
$Gpg = (Get-Item -LiteralPath $Gpg).FullName

$sourceName = 'ffmpeg-9.1.tar.xz'
$sourceUrl = "https://ffmpeg.org/releases/$sourceName"
$sourceHash = '1A4D394AE63D190A526CD052EB4415C156B5C5E2DF37EFAB41A7DE0B8FDE2433'
$fingerprint = 'FCF986EA15E6E293A5644F10B4322F04D67658D8'
$kitName = 'w64devkit-x64-2.11.0.7z.exe'
$kitUrl = "https://github.com/skeeto/w64devkit/releases/download/v2.11.0/$kitName"
$kitHash = '54C2BB9962E8A30C8270E34C5EFC3D5FEE579F53087FA7D435B95FBBA2AF7B2B'
$root = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Temp\opencode'
$work = Join-Path $root "radiogolha-ffmpeg-build-$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory -Path $work | Out-Null
Write-Host "FFmpeg working directory: $work"

function Get-PinnedFile($LocalFile, $Url, $Name, $Sha256) {
    if ($LocalFile) {
        Copy-Item -LiteralPath $LocalFile -Destination (Join-Path $work $Name)
    } else {
        Invoke-WebRequest $Url -OutFile (Join-Path $work $Name)
    }
    if ((Get-FileHash -LiteralPath (Join-Path $work $Name)).Hash -ne $Sha256) {
        throw "SHA-256 mismatch: $Name"
    }
}
Get-PinnedFile $SourceArchive $sourceUrl $sourceName $sourceHash
Invoke-WebRequest "$sourceUrl.asc" -OutFile "$work\$sourceName.asc"
Invoke-WebRequest 'https://ffmpeg.org/ffmpeg-devel.asc' -OutFile "$work\ffmpeg-devel.asc"
New-Item -ItemType Directory -Path "$work\gpg-home" | Out-Null

# Relative paths work with both native Windows and Git for Windows GnuPG.
Push-Location $work
try {
    & $Gpg --no-options --homedir ./gpg-home --batch --import ffmpeg-devel.asc
    if ($LASTEXITCODE -ne 0) { throw 'Could not import FFmpeg release key.' }
    $sig = & $Gpg --no-options --homedir ./gpg-home --batch --status-fd 1 --verify "$sourceName.asc" $sourceName
    if ($LASTEXITCODE -ne 0 -or !($sig -match "^\[GNUPG:\] VALIDSIG $fingerprint ")) {
        throw 'FFmpeg release signature did not match the pinned signing fingerprint.'
    }
} finally { Pop-Location }

Get-PinnedFile $ToolchainArchive $kitUrl $kitName $kitHash
$kit = Start-Process -FilePath "$work\$kitName" -ArgumentList '-y', "-o`"$work`"" -Wait -PassThru
if ($kit.ExitCode -ne 0) { throw "w64devkit extraction failed: $($kit.ExitCode)" }
$bin = "$work\w64devkit\bin"
$oldPath = $env:PATH
$env:PATH = "$bin;$env:SystemRoot\System32;$env:SystemRoot"
try {
    & "$bin\tar.exe" -xJf "$work\$sourceName" -C $work
    if ($LASTEXITCODE -ne 0) { throw 'FFmpeg source extraction failed.' }
    Push-Location "$work\ffmpeg-9.1"
    try {
        Copy-Item -LiteralPath "$PSScriptRoot\configure-ffmpeg.sh" -Destination .
        & "$bin\sh.exe" ./configure-ffmpeg.sh $Jobs | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'FFmpeg build failed.' }
        & .\ffmpeg.exe -version | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'FFmpeg version smoke test failed.' }
        & "$bin\objdump.exe" -p .\ffmpeg.exe | Set-Content "$work\ffmpeg-pe.txt"
        if ($LASTEXITCODE -ne 0) { throw 'Could not record FFmpeg PE headers.' }
    } finally { Pop-Location }
} finally { $env:PATH = $oldPath }
Get-FileHash -LiteralPath "$work\ffmpeg-9.1\ffmpeg.exe"
