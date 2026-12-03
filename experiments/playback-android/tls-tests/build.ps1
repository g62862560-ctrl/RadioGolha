param(
    [Parameter(Mandatory)] [string] $Out,
    [string] $Sdk = "$env:LOCALAPPDATA/Android/Sdk",
    [string] $DebugKeystore = "$HOME/.android/debug.keystore"
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$tools = Join-Path $Sdk 'build-tools/36.0.0'
$android = Join-Path $Sdk 'platforms/android-36/android.jar'
$bridge = Join-Path $PSScriptRoot '../app/src/main/java/com/radiogolha/NativeDecoder.java'
$build = New-Item -ItemType Directory -Path $Out # Fresh output only.
$classes = New-Item -ItemType Directory -Path "$build/classes"
$stubs = New-Item -ItemType Directory -Path "$build/compile-only"
# Compile the bridge for its signatures; do not dex or package it or any native library.
javac --release 8 -d $stubs.FullName $bridge
javac --release 8 -classpath "$android;$stubs" -d $classes.FullName "$PSScriptRoot/TlsAudit.java"
& "$tools/d8.bat" --lib $android --min-api 24 --output $build.FullName "$classes/com/radiogolha/audit/tls/TlsAudit.class"
& "$tools/aapt2.exe" link -I $android --manifest "$PSScriptRoot/AndroidManifest.xml" -o "$build/raw.apk"
Push-Location $build
try {
    & "$tools/aapt.exe" add raw.apk classes.dex
} finally {
    Pop-Location
}
& "$tools/zipalign.exe" -f 4 "$build/raw.apk" "$build/aligned.apk"
& "$tools/apksigner.bat" sign --ks $DebugKeystore --ks-key-alias androiddebugkey --ks-pass pass:android --key-pass pass:android --out "$build/RadioGolha-tls-audit.apk" "$build/aligned.apk"
& "$tools/apksigner.bat" verify --print-certs "$build/RadioGolha-tls-audit.apk"
& "$tools/aapt.exe" list "$build/RadioGolha-tls-audit.apk"
