# KERNEL+ Nexus ZERO_SPEND direct Android SDK builder (Gradle cache fallback).
# An actual offline/local APK compilation path; never a substitute for release signing.
param(
    [ValidateSet(35,36)]
    [int]$CompileSdk = 36,
    [string]$SdkRoot = "$HOME\android-sdk-kernel",
    [string]$KotlinCompiler = "C:\Program Files\Android\Android Studio\plugins\Kotlin\kotlinc\bin\kotlinc.bat",
    [string]$ExpectedHead = "",
    [string]$OutRoot = ""
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Invoke-Checked([string]$Exe, [string[]]$Args, [string]$Stage) {
    if (-not (Test-Path -LiteralPath $Exe)) {
        throw "TOOL_MISSING: $Stage : $Exe"
    }
    Write-Output ("STAGE=" + $Stage)
    $priorErrorAction = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Exe @Args
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $priorErrorAction
    }
    if ($exitCode -ne 0) {
        throw "$Stage failed: exit=$exitCode"
    }
}

$source = Split-Path -Parent $MyInvocation.MyCommand.Path
$srcRoot = Split-Path -Parent $source
$manifest = Join-Path $source "app\src\main\AndroidManifest.xml"
$assets = Join-Path $source "app\src\main\assets"
$res = Join-Path $source "app\src\main\res"
$kt = Join-Path $source "app\src\main\java\com\ceralynx\kernel\nexus\MainActivity.kt"
$androidJar = Join-Path $SdkRoot "platforms\android-$CompileSdk\android.jar"
$buildTools = Join-Path $SdkRoot "build-tools\36.0.0"
$aapt2 = Join-Path $buildTools "aapt2.exe"
$d8 = Join-Path $buildTools "d8.bat"
$zipalign = Join-Path $buildTools "zipalign.exe"
$apksigner = Join-Path $buildTools "apksigner.bat"
$javahome = if ($env:JAVA_HOME) { $env:JAVA_HOME } else { "C:\Program Files\Microsoft\jdk-21.0.12.101-hotspot" }
$jar = Join-Path $javahome "bin\jar.exe"
$keytool = Join-Path $javahome "bin\keytool.exe"
$compilerHome = Split-Path -Parent (Split-Path -Parent $KotlinCompiler)
$stdlib = Join-Path $compilerHome "lib\kotlin-stdlib.jar"

if ($ExpectedHead -notmatch '^[a-f0-9]{40}$') {
    throw "ExpectedHead must be the exact 40-character canonical source commit; refuse unpinned APK"
}
$sourceGit = & git -C $srcRoot rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $sourceGit -ne $ExpectedHead) {
    throw "SOURCE_HEAD_MISMATCH: APK must use an exact checked-out canonical source commit"
}
$sourceDirty = & git -C $srcRoot status --porcelain
if ($LASTEXITCODE -ne 0 -or $sourceDirty) {
    throw "SOURCE_DIRTY: Refuse to build from modified or untracked source"
}
$checks = @($manifest, $assets, $res, $kt, $androidJar, $aapt2, $d8, $zipalign, $apksigner, $jar, $keytool, $KotlinCompiler, $stdlib)
foreach ($p in $checks) {
    if (-not (Test-Path -LiteralPath $p)) {
        throw "LOCAL_BUILD_DEPENDENCY_MISSING: $p"
    }
}

if ($OutRoot -eq "") { $OutRoot = Join-Path $HOME ("kernel-nexus-direct-build-" + $ExpectedHead.Substring(0,12) + "-api" + $CompileSdk) }
if (Test-Path -LiteralPath $OutRoot) {
    throw "OUTPUT_EXISTS: Refusing to overwrite previous build evidence: $OutRoot"
}
New-Item -ItemType Directory -Path $OutRoot | Out-Null
$classes = Join-Path $OutRoot "classes"
$dex = Join-Path $OutRoot "dex"
New-Item -ItemType Directory -Path $classes | Out-Null
New-Item -ItemType Directory -Path $dex | Out-Null
$compiled = Join-Path $OutRoot "resources.zip"
$resourceApk = Join-Path $OutRoot "resources-unsigned.apk"
$classesJar = Join-Path $OutRoot "app-classes.jar"
$withDex = Join-Path $OutRoot "unaligned-unsigned.apk"
$aligned = Join-Path $OutRoot "aligned-unsigned.apk"
$apk = Join-Path $OutRoot ("KERNEL-Nexus-" + $ExpectedHead.Substring(0,12) + "-sdk" + $CompileSdk + "-debug.apk")
$debugKey = Join-Path $HOME ".android\debug.keystore"

Write-Output "SOURCE_SHA=$ExpectedHead"
Write-Output "BUILD_TOOLCHAIN=android-sdk-cli-no-gradle"
Write-Output "COMPILE_API=$CompileSdk TARGET_API=36 PROVISIONAL_BUILD=$($CompileSdk -ne 36)"
Invoke-Checked $aapt2 @("compile", "--dir", $res, "-o", $compiled) "AAPT2_COMPILE"
Invoke-Checked $aapt2 @("link", "-o", $resourceApk, "-I", $androidJar,
    "--manifest", $manifest, "--min-sdk-version", "26", "--target-sdk-version", "36",
    "-R", $compiled, "-A", $assets) "AAPT2_LINK"
Invoke-Checked $KotlinCompiler @("-jvm-target", "17", "-classpath", $androidJar,
    "-d", $classes, $kt) "KOTLIN_COMPILE"
Invoke-Checked $jar @("cf", $classesJar, "-C", $classes, ".") "JVM_CLASSES_JAR"
Invoke-Checked $d8 @("--min-api", "26", "--lib", $androidJar,
    "--output", $dex, $classesJar, $stdlib) "D8_DEX"
Copy-Item -LiteralPath $resourceApk -Destination $withDex
Invoke-Checked $jar @("uf", $withDex, "-C", $dex, "classes.dex") "DEX_IN_APK"
Invoke-Checked $zipalign @("-f", "4", $withDex, $aligned) "ZIPALIGN"
if (-not (Test-Path -LiteralPath $debugKey)) {
    $parent = Split-Path $debugKey -Parent
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent | Out-Null }
    Invoke-Checked $keytool @("-genkeypair", "-alias", "androiddebugkey",
        "-dname", "CN=Android Debug,O=KERNEL Local,C=AU", "-keyalg", "RSA",
        "-keysize", "3072", "-validity", "365", "-storepass", "android",
        "-keypass", "android", "-keystore", $debugKey, "-noprompt") "DEBUG_KEY_GENERATE"
}
Invoke-Checked $apksigner @("sign", "--ks", $debugKey, "--ks-key-alias", "androiddebugkey",
    "--ks-pass", "pass:android", "--key-pass", "pass:android",
    "--out", $apk, $aligned) "APK_DEBUG_SIGN"
Invoke-Checked $apksigner @("verify", "--verbose", "--print-certs", $apk) "APK_SIGNATURE_VERIFY"
if (-not (Test-Path -LiteralPath $apk)) { throw "SIGNED_APK_NOT_FOUND" }
$sha = (Get-FileHash $apk -Algorithm SHA256).Hash.ToLowerInvariant()
$manifestSha = (Get-FileHash $manifest -Algorithm SHA256).Hash.ToLowerInvariant()
$ktSha = (Get-FileHash $kt -Algorithm SHA256).Hash.ToLowerInvariant()
$receipt = [ordered]@{
    schema = "kernel.nexus.direct-android-build/v1"
    source_head_claim = $ExpectedHead
    platform = "ASUS3TV-Windows-local"
    zero_spend = $true
    gradle_used = $false
    network_build_download = $false
    compile_sdk = $CompileSdk
    target_sdk = 36
    source_manifest_sha256 = $manifestSha
    kotlin_activity_sha256 = $ktSha
    artifact_file = [IO.Path]::GetFileName($apk)
    artifact_sha256 = $sha
    artifact_bytes = (Get-Item $apk).Length
    debug_signed = $true
    production_signed = $false
    installed_on_device = $false
    release_accepted = $false
}
$receiptPath = Join-Path $OutRoot "build-receipt.json"
[IO.File]::WriteAllText($receiptPath, ($receipt | ConvertTo-Json -Depth 5) + [Environment]::NewLine)
Write-Output ("BUILD_RECEIPT_SHA=" + (Get-FileHash $receiptPath -Algorithm SHA256).Hash.ToLowerInvariant())
Write-Output ("BUILD_OUTPUT=" + $apk)
Write-Output ("BUILD_SHA=" + $sha)
Write-Output "DIRECT_BUILDER_FINISHED_DEBUG_ONLY"
