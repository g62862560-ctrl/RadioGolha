# Build and verify a single-ABI minified APK for local testing, not distribution.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$NativeRoot,
    [Parameter(Mandatory)][string]$Output,
    [ValidateSet('arm64-v8a', 'x86_64')][string]$Abi = 'arm64-v8a',
    [switch]$Offline
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot/../..").Path
$nativeLib = (Resolve-Path (Join-Path $NativeRoot "$Abi/libnative_decoder.so")).Path
$Output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
$sdk = $env:ANDROID_HOME
if (-not $sdk) { $sdk = "$env:LOCALAPPDATA/Android/Sdk" }
$tools = Join-Path $sdk 'build-tools/36.0.0'
$key = Join-Path $env:USERPROFILE '.android/debug.keystore'
if (-not (Test-Path $key -PathType Leaf)) { throw 'Create the standard local SDK debug key with :app:assembleDebug first.' }
function Check-LastExit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit $LASTEXITCODE)" }
}
$stage = Join-Path ([IO.Path]::GetTempPath()) ('radiogolha-apk-' + [guid]::NewGuid().ToString('N'))
try {
    New-Item -ItemType Directory "$stage/jni/$Abi" -Force | Out-Null
    Copy-Item $nativeLib "$stage/jni/$Abi/libnative_decoder.so"
    $args = @('-p', $PSScriptRoot, "-PffmpegJniLibsDir=$stage/jni", ':app:testDebugUnitTest', ':app:assembleRelease', '--console=plain')
    if ($Offline) { $args += '--offline' }
    & "$root/android/gradlew.bat" @args
    Check-LastExit 'Gradle'
    $unsigned = "$PSScriptRoot/app/build/outputs/apk/release/app-release-unsigned.apk"
    $signed = "$stage/test.apk"
    & "$tools/apksigner.bat" sign --ks $key --ks-key-alias androiddebugkey --ks-pass pass:android --key-pass pass:android --out $signed $unsigned
    Check-LastExit 'Signing'
    & "$tools/apksigner.bat" verify $signed
    Check-LastExit 'Signature verification'
    & "$tools/zipalign.exe" -c -P 16 4 $signed
    Check-LastExit 'Zip alignment verification'
    $badging = & "$tools/aapt.exe" dump badging $signed
    Check-LastExit 'APK badging'
    if (-not ($badging -cmatch '^package: name=''com\.radiogolha\.ffmpeg'' ') -or
        ($badging -cmatch '^native-code:').Trim() -cne "native-code: '$Abi'") {
        throw 'Unexpected application ID or ABI in the APK.'
    }
    $inspection = python "$PSScriptRoot/inspect-android-artifact.py" $signed
    Check-LastExit 'ELF and payload inspection'
    $inspection | Write-Output
    $entries = @($inspection -cmatch '^  lib/')
    if ($entries.Count -ne 1 -or $entries[0] -cnotmatch "^  lib/$Abi/libnative_decoder\.so: raw=([\d,]+) ZIP=\1 LOAD=16384 offset mod 16K=0$") {
        throw 'Expected only the uncompressed, 16 KB-aligned decoder library.'
    }
    New-Item -ItemType Directory (Split-Path -Parent $Output) -Force | Out-Null
    Copy-Item $signed $Output -Force
    [pscustomobject]@{ Path = $Output; Bytes = (Get-Item $Output).Length; SHA256 = (Get-FileHash $Output).Hash.ToLowerInvariant() }
} finally {
    if (Test-Path $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
}
