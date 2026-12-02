#Requires -Version 7.0
[CmdletBinding()]
param(
    [string]$FfmpegExe,
    [string]$SourceArchive,
    [ValidateSet('Folder', 'SingleFile', 'SingleFileCompressed')]
    [string]$Layout = 'Folder'
)
$ErrorActionPreference = 'Stop'
$root = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Temp\opencode'
$audit = Join-Path $root 'radiogolha-ffmpeg-audit'
if (!$FfmpegExe) { $FfmpegExe = "$audit\ffmpeg-9.1-v2\ffmpeg.exe" }
if (!$SourceArchive) { $SourceArchive = "$audit\ffmpeg-9.1.tar.xz" }
$project = Join-Path $PSScriptRoot '..\minimal-ffmpeg-winforms\RadioGolha.Ffmpeg.WinForms.csproj'
if (!(Test-Path -LiteralPath $project -PathType Leaf)) { throw "WinForms project not found: $project" }
$exeHash = (Get-FileHash -LiteralPath $FfmpegExe).Hash
$sourceHash = (Get-FileHash -LiteralPath $SourceArchive).Hash
if ($sourceHash -ne '1A4D394AE63D190A526CD052EB4415C156B5C5E2DF37EFAB41A7DE0B8FDE2433') {
    throw 'FFmpeg source archive does not match the pinned 9.1 SHA-256.'
}
$recipe = switch ($exeHash) {
    '17C700E82FD54302CE5E2F496377C0A7EB42CA38186A16F9C6B792B060BA39B5' { 'configure-ffmpeg-audit.sh' }
    '9ECD4781D58B5E7D517C9079B169A3419B9E2DC2DC51923ECAEB5C83422AEFA5' { 'configure-ffmpeg.sh' }
    default { throw 'Unrecognized FFmpeg SHA-256; do not package an unverified binary.' }
}

$work = Join-Path $root "radiogolha-ffmpeg-portable-$([guid]::NewGuid().ToString('N'))"
$singleFile = $Layout -ne 'Folder'
$compressed = $Layout -eq 'SingleFileCompressed'
$name = 'RadioGolha.Ffmpeg-win-x64'
if ($singleFile) { $name += "-$($Layout.ToLowerInvariant())" }
$folder = Join-Path $work $name
$zip = "$folder.zip"
New-Item -ItemType Directory -Path $folder | Out-Null
Write-Host "Portable working directory: $work"
$dotnet = (Get-Command dotnet.exe).Source
& $dotnet publish $project -c Release -r win-x64 --self-contained true --artifacts-path "$work\build" `
    "-p:PublishSingleFile=$singleFile" "-p:IncludeNativeLibrariesForSelfExtract=$singleFile" `
    "-p:EnableCompressionInSingleFile=$compressed" -p:PublishTrimmed=false -p:DebugType=None -o $folder | Out-Host
if ($LASTEXITCODE -ne 0) { throw 'dotnet publish failed.' }
$appExe = 'RadioGolha.Ffmpeg.WinForms.exe'
if (!(Test-Path -LiteralPath "$folder\$appExe" -PathType Leaf)) { throw "Missing publish output: $appExe" }
if ($singleFile) {
    $loose = @(Get-ChildItem -LiteralPath $folder -File -Recurse -Force | Where-Object Name -ne $appExe)
    if ($loose.Count) { throw "Unexpected loose single-file publish output: $($loose.Name -join ', ')" }
} else {
    foreach ($file in 'coreclr.dll', 'System.Windows.Forms.dll') {
        if (!(Test-Path -LiteralPath "$folder\$file" -PathType Leaf)) { throw "Missing publish output: $file" }
    }
}
if (Test-Path -LiteralPath "$folder\ffmpeg.exe") { throw 'Unexpected FFmpeg in project publish output.' }
$appBytes = (Get-ChildItem -LiteralPath $folder -File -Recurse -Force | Measure-Object Length -Sum).Sum
Copy-Item -LiteralPath $FfmpegExe -Destination "$folder\ffmpeg.exe"
if ((Get-FileHash -LiteralPath "$folder\ffmpeg.exe").Hash -ne $exeHash) { throw 'Sidecar copy hash mismatch.' }
$ffmpegVersion = & "$folder\ffmpeg.exe" -version
if ($LASTEXITCODE -ne 0 -or $ffmpegVersion[0] -notmatch '^ffmpeg version 9\.1 ') {
    throw 'Packaged FFmpeg version check failed.'
}

$notices = Join-Path $folder 'ThirdParty'
New-Item -ItemType Directory -Path $notices | Out-Null
foreach ($file in 'FFmpeg-NOTICE.md','FFmpeg-COPYING.LGPLv2.1','FFmpeg-LICENSE.md','NAudio-LICENSE.txt', 'Build-FFmpeg.ps1', 'configure-ffmpeg.sh', 'configure-ffmpeg-audit.sh') {
    Copy-Item -LiteralPath "$PSScriptRoot\$file" -Destination $notices
}
Copy-Item -LiteralPath $SourceArchive -Destination "$notices\ffmpeg-9.1.tar.xz"
if ((Get-FileHash -LiteralPath "$notices\ffmpeg-9.1.tar.xz").Hash -ne $sourceHash) { throw 'Source copy hash mismatch.' }
foreach ($file in 'LICENSE.txt','ThirdPartyNotices.txt') {
    Copy-Item -LiteralPath "$(Split-Path $dotnet)\$file" -Destination "$notices\dotnet-$file"
}
@("FFmpeg executable SHA-256: $exeHash", "FFmpeg source SHA-256: $sourceHash", "FFmpeg recipe: $recipe", '', $ffmpegVersion) |
    Set-Content -LiteralPath "$notices\FFmpeg-BUILD.txt"

# Preserve the source tree layout used by the WinForms project, without bin/obj or local profiles.
$appSource = Join-Path $folder 'Source'
$repo = (Resolve-Path -LiteralPath "$PSScriptRoot\..\..").Path
$sourceFiles = @(
    Get-ChildItem -LiteralPath (Split-Path $project) -File | Where-Object Extension -in '.cs', '.csproj'
    Get-ChildItem -LiteralPath "$repo\experiments\playback-ffmpeg" -Filter '*.cs' -File | Where-Object Name -ne 'Program.cs'
    Get-Item -LiteralPath @('RadioStation.cs', 'StationDialog.cs', 'TextProgressBar.cs', 'radios.json').ForEach({ "$repo\src\RadioGolha\$_" })
)
foreach ($file in $sourceFiles) {
    $destination = Join-Path $appSource ([IO.Path]::GetRelativePath($repo, $file.FullName))
    New-Item -ItemType Directory -Force -Path (Split-Path $destination) | Out-Null
    Copy-Item -LiteralPath $file.FullName -Destination $destination
}

[IO.Compression.ZipFile]::CreateFromDirectory($folder, $zip, [IO.Compression.CompressionLevel]::Optimal, $true)
$files = @(Get-ChildItem -LiteralPath $folder -File -Recurse -Force)
$folderBytes = ($files | Measure-Object Length -Sum).Sum
$archive = [IO.Compression.ZipFile]::OpenRead($zip)
try {
    foreach ($file in $files) {
        $entryName = "$name/$([IO.Path]::GetRelativePath($folder, $file.FullName).Replace('\', '/'))"
        $entry = $archive.GetEntry($entryName)
        if (!$entry -or $entry.Length -ne $file.Length) { throw "Missing or wrong-sized ZIP entry: $entryName" }
        $stream = $entry.Open()
        try {
            if ((Get-FileHash -InputStream $stream).Hash -ne (Get-FileHash -LiteralPath $file.FullName).Hash) {
                throw "ZIP entry hash mismatch: $entryName"
            }
        } finally { $stream.Dispose() }
    }
} finally { $archive.Dispose() }
[pscustomobject]@{
    Layout = $Layout
    Folder = $folder
    Zip = $zip
    AppPublishBytes = $appBytes
    FfmpegExeBytes = (Get-Item -LiteralPath "$folder\ffmpeg.exe").Length
    SourceArchiveBytes = (Get-Item -LiteralPath "$notices\ffmpeg-9.1.tar.xz").Length
    FolderLogicalBytes = $folderBytes
    ZipBytes = (Get-Item -LiteralPath $zip).Length
    ZipSha256 = (Get-FileHash -LiteralPath $zip).Hash
}
