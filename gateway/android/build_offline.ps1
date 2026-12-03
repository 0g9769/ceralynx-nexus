# KERNEL+ Nexus — ZERO_SPEND Windows owner-host offline Android compile.
# Never triggers deployment, installation, signing, account changes or paid services.
param([string]$SourceSha = 'UNVERIFIED')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$sdk = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
if (!(Test-Path (Join-Path $sdk 'platforms\android-36\android.jar'))) {throw 'Missing Android SDK 36: fail-closed, no network fallback.'}
if (!(Test-Path (Join-Path $sdk 'build-tools\36.0.0'))) {throw 'Missing Android Build Tools 36: fail-closed.'}
$env:ANDROID_HOME = $sdk
$env:ANDROID_SDK_ROOT = $sdk
$gradle = Get-ChildItem (Join-Path $env:USERPROFILE '.gradle\wrapper\dists') -Recurse -Filter gradle.bat -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match 'gradle-9\.(6|7)' } | Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
if (!$gradle) {throw 'No cached compatible Gradle 9.x executable; fail-closed.'}
Push-Location $root
try {
    & $gradle --offline --no-daemon :app:assembleDebug
    if ($LASTEXITCODE -ne 0) {throw "Self-hosted Gradle failed exit=$LASTEXITCODE"}
    $apk = Join-Path $root 'app\build\outputs\apk\debug\app-debug.apk'
    if (!(Test-Path $apk)) {throw 'Expected APK missing'}
    $digest = (Get-FileHash -Algorithm SHA256 $apk).Hash.ToLowerInvariant()
    $receipt = [ordered]@{schema='kernel-nexus-build-candidate/v1';status='BUILT_NOT_DEVICE_VERIFIED';sourceSha=$SourceSha;apkSha256=$digest;builder=$env:COMPUTERNAME;runner='self-hosted';zeroSpend=$true;producedAt=(Get-Date).ToUniversalTime().ToString('o');deviceQa='UNVERIFIED';signer='DEBUG_ONLY'}
    ($receipt|ConvertTo-Json -Depth 5) | Set-Content -Encoding UTF8 (Join-Path $root 'build-candidate-receipt.json')
    Write-Host ('APK SHA256 '+$digest)
} finally {Pop-Location}
