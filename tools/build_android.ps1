param(
    [string]$OutputDir = "",
    [switch]$SkipAssets,
    [string]$AssetsDir = ""
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$android = Join-Path $repo "android"
$app = Join-Path $android "app\src\main"
$libs = Join-Path $android "libs"
$keystoreDir = Join-Path $android "keystore"
$tools = Join-Path $repo "tools"
$build = Join-Path $android "build"
if ($AssetsDir) {
    if (-not $SkipAssets) {
        throw "AssetsDir is for a pre-staged asset directory; pass -SkipAssets as well."
    }
    if (-not (Test-Path -LiteralPath $AssetsDir)) {
        throw "Staged assets directory not found: $AssetsDir"
    }
    $assetsDir = (Resolve-Path -LiteralPath $AssetsDir).Path
} else {
    $assetsDir = Join-Path $app "assets"
}
if (-not $OutputDir) { $OutputDir = $repo }

# ------------------------------------------------------------------ tool paths
$jdk = $env:ANDROID_JDK
if (-not $jdk -and (Test-Path "E:\Program\DSH\OtherStudio\.android-build\jdk\jdk17.0.21_1")) {
    $jdk = "E:\Program\DSH\OtherStudio\.android-build\jdk\jdk17.0.21_1"
}
if (-not $jdk -and $env:JAVA_HOME) { $jdk = $env:JAVA_HOME }
if (-not $jdk -or -not (Test-Path (Join-Path $jdk "bin\javac.exe"))) {
    throw "Android JDK 17 not found. Set ANDROID_JDK to a JDK 17 install."
}
$sdk = $env:ANDROID_SDK_ROOT
if (-not $sdk -and $env:ANDROID_HOME) { $sdk = $env:ANDROID_HOME }
if (-not $sdk -and (Test-Path "E:\Program\DSH\OtherStudio\.android-build\sdk")) {
    $sdk = "E:\Program\DSH\OtherStudio\.android-build\sdk"
}
if (-not $sdk) { throw "Android SDK not found. Set ANDROID_SDK_ROOT." }
$buildTools = Join-Path $sdk "build-tools\34.0.0"
$platform = Join-Path $sdk "platforms\android-34\android.jar"
foreach ($path in @(
    (Join-Path $buildTools "aapt2.exe"),
    (Join-Path $buildTools "d8.bat"),
    (Join-Path $buildTools "zipalign.exe"),
    (Join-Path $buildTools "apksigner.bat"),
    $platform
)) {
    if (-not (Test-Path $path)) { throw "Missing Android build component: $path" }
}
$python = $env:BF_PYTHON
if (-not $python -and (Test-Path "C:\Users\Lee\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe")) {
    $python = "C:\Users\Lee\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
}
if (-not $python) { $python = "python" }

$env:JAVA_HOME = $jdk
$env:PATH = (Join-Path $jdk "bin") + ";" + $buildTools + ";" + $env:PATH

# ------------------------------------------------------------------- version
$versionFile = Join-Path $android "VERSION.json"
$version = Get-Content $versionFile -Raw -Encoding UTF8 | ConvertFrom-Json
$versionName = [string]$version.versionName
$versionCode = [int]$version.versionCode
if (-not $versionName -or $versionCode -le 0) { throw "invalid android/VERSION.json" }

Write-Host "Android version: $versionName ($versionCode)"
& $python (Join-Path $tools "android_version.py") record-minor

if (-not $SkipAssets) {
    & $python (Join-Path $tools "build_android_assets.py")
    if ($LASTEXITCODE -ne 0) { throw "asset build failed" }
}

$ttsMelo = Join-Path $assetsDir "tts\melo\model.int8.onnx"
$ttsPiper = Join-Path $assetsDir "tts\piper\zh_CN-huayan-medium.onnx"
if (-not (Test-Path $ttsMelo) -or -not (Test-Path $ttsPiper)) {
    throw "TTS model assets are missing under $assetsDir\tts"
}
if (-not (Test-Path (Join-Path $assetsDir "pet_actions\manifest.json"))) {
    throw "Pet action manifest is missing under $assetsDir\pet_actions"
}

# --------------------------------------------------------------------- clean
if (Test-Path $build) {
    Remove-Item -LiteralPath $build -Recurse -Force
}
foreach ($dir in @("gen", "classes", "dex", "res")) {
    New-Item -ItemType Directory -Force -Path (Join-Path $build $dir) | Out-Null
}

# --------------------------------------------------------------- manifest/R.java
$manifest = Get-Content (Join-Path $app "AndroidManifest.xml") -Raw -Encoding UTF8
$manifest = $manifest.Replace("__VERSION_CODE__", [string]$versionCode)
$manifest = $manifest.Replace("__VERSION_NAME__", $versionName)
$manifestFile = Join-Path $build "AndroidManifest.xml"
Set-Content -LiteralPath $manifestFile -Value $manifest -Encoding UTF8

& (Join-Path $buildTools "aapt2.exe") compile --dir (Join-Path $app "res") -o (Join-Path $build "res.zip")
if ($LASTEXITCODE -ne 0) { throw "aapt2 compile failed" }
$unsigned = Join-Path $build "app-unsigned.apk"
& (Join-Path $buildTools "aapt2.exe") link `
    -o $unsigned `
    --manifest $manifestFile `
    -I $platform `
    --java (Join-Path $build "gen") `
    -A $assetsDir `
    --min-sdk-version 29 `
    --target-sdk-version 34 `
    --version-code $versionCode `
    --version-name $versionName `
    (Join-Path $build "res.zip")
if ($LASTEXITCODE -ne 0) { throw "aapt2 link failed" }

# ---------------------------------------------------------------------- javac
$sources = New-Object System.Collections.Generic.List[string]
Get-ChildItem (Join-Path $build "gen") -Recurse -Filter "*.java" |
    ForEach-Object { $sources.Add($_.FullName) }
Get-ChildItem (Join-Path $app "java") -Recurse -Filter "*.java" |
    ForEach-Object { $sources.Add($_.FullName) }
$classpath = @(
    $platform,
    (Join-Path $libs "sherpa-onnx-classes.jar"),
    (Join-Path $libs "kotlin-stdlib-2.0.21.jar"),
    (Join-Path $libs "llama-kotlin-android-classes.jar"),
    (Join-Path $libs "zxing-core-3.5.3.jar"),
    (Join-Path $libs "pdfbox-android-2.0.27.0-classes.jar"),
    (Join-Path $libs "bcprov-jdk15to18-1.72.jar"),
    (Join-Path $libs "bcpkix-jdk15to18-1.72.jar"),
    (Join-Path $libs "bcutil-jdk15to18-1.72.jar")
) -join ";"
$javacArgs = @(
    "-encoding", "UTF-8", "-source", "8", "-target", "8",
    "-classpath", $classpath,
    "-d", (Join-Path $build "classes")
) + $sources.ToArray()
& (Join-Path $jdk "bin\javac.exe") @javacArgs
if ($LASTEXITCODE -ne 0) { throw "javac failed" }

# ------------------------------------------------------------------------ dex
$appJar = Join-Path $build "app-classes.jar"
& (Join-Path $jdk "bin\jar.exe") --create --file $appJar -C (Join-Path $build "classes") .
if ($LASTEXITCODE -ne 0) { throw "app class jar failed" }
$dexDir = Join-Path $build "dex"
& (Join-Path $buildTools "d8.bat") --release --min-api 29 `
    --lib $platform --output $dexDir `
    $appJar `
    (Join-Path $libs "sherpa-onnx-classes.jar") `
    (Join-Path $libs "kotlin-stdlib-2.0.21.jar") `
    (Join-Path $libs "llama-kotlin-android-classes.jar") `
    (Join-Path $libs "zxing-core-3.5.3.jar") `
    (Join-Path $libs "pdfbox-android-2.0.27.0-classes.jar") `
    (Join-Path $libs "bcprov-jdk15to18-1.72.jar") `
    (Join-Path $libs "bcpkix-jdk15to18-1.72.jar") `
    (Join-Path $libs "bcutil-jdk15to18-1.72.jar")
if ($LASTEXITCODE -ne 0) { throw "d8 failed" }

# ---------------------------------------------------------------------- package
& $python (Join-Path $tools "android_package.py") `
    --apk $unsigned `
    --dex-dir $dexDir `
    --libs-dir $libs `
    --abis "arm64-v8a"
if ($LASTEXITCODE -ne 0) { throw "APK packaging failed" }

# ------------------------------------------------------------------ zipalign/sign
$aligned = Join-Path $build "app-aligned.apk"
& (Join-Path $buildTools "zipalign.exe") -f -p 4 $unsigned $aligned
if ($LASTEXITCODE -ne 0) { throw "zipalign failed" }

# aapt2 may leave ONNX assets (Piper and/or the int8 English MeloTTS model)
# stored uncompressed. Recompress after the first align (which normalizes the
# zip local headers), then align again so the final signed APK remains valid
# for Android.
& $python (Join-Path $tools "android_package.py") --apk $aligned --recompress-only
if ($LASTEXITCODE -ne 0) { throw "APK asset recompression failed" }
$alignedCompact = Join-Path $build "app-aligned-compact.apk"
& (Join-Path $buildTools "zipalign.exe") -f -p 4 $aligned $alignedCompact
if ($LASTEXITCODE -ne 0) { throw "zipalign after recompression failed" }
$aligned = $alignedCompact

$properties = @{}
$propsFile = Join-Path $keystoreDir "keystore.properties"
if (-not (Test-Path $propsFile)) {
    throw "Missing android/keystore/keystore.properties. Create or restore the signing key first."
}
Get-Content $propsFile -Encoding UTF8 | ForEach-Object {
    if ($_ -match '^\s*([^#][^=]+)=(.*)$') {
        $properties[$matches[1].Trim()] = $matches[2].Trim()
    }
}
$store = Join-Path $keystoreDir $properties["storeFile"]
if (-not (Test-Path $store)) { throw "Missing signing keystore: $store" }
$final = Join-Path $build ("BigFatFish_Android_v" + $versionName + ".apk")
& (Join-Path $buildTools "apksigner.bat") sign `
    --ks $store `
    --ks-key-alias $properties["keyAlias"] `
    --ks-pass ("pass:" + $properties["storePassword"]) `
    --key-pass ("pass:" + $properties["keyPassword"]) `
    --v1-signing-enabled false `
    --v2-signing-enabled true `
    --v3-signing-enabled true `
    --out $final $aligned
if ($LASTEXITCODE -ne 0) { throw "apksigner failed" }

& (Join-Path $buildTools "apksigner.bat") verify --verbose --print-certs $final
if ($LASTEXITCODE -ne 0) { throw "APK signature verification failed" }
& (Join-Path $buildTools "zipalign.exe") -c -v 4 $final | Select-Object -Last 3

# ------------------------------------------------------------------- deliver
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$target = Join-Path $OutputDir (Split-Path -Leaf $final)
Copy-Item -LiteralPath $final -Destination $target -Force
$sha = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
$badging = & (Join-Path $buildTools "aapt.exe") dump badging $target 2>$null |
    Select-Object -First 3
$badgingText = ($badging -join "`n")
$builtAt = Get-Date -Format o
$info = @(
    "product: BigFatFish Android",
    "versionName: $versionName",
    "versionCode: $versionCode",
    "apk: $target",
    "sha256: $sha",
    "builtAt: $builtAt",
    "package: com.bigfatfish.mobile",
    "minSdk: 29",
    "targetSdk: 34",
    "note: patch version is not auto-incremented; run tools/android_version.py bump-patch --confirm only after user confirmation",
    "",
    $badgingText
) -join "`n"
Set-Content -LiteralPath (Join-Path $OutputDir "build-info.txt") -Value $info -Encoding UTF8
Write-Host "Delivered: $target"
Write-Host "SHA256: $sha"
Write-Host "Build info: $(Join-Path $OutputDir 'build-info.txt')"

# Keep the platform-specific release note alongside the shared PC notes.
& $python (Join-Path $tools "sync_version_record.py") --version $versionName
if ($LASTEXITCODE -ne 0) { throw "Android release note generation failed" }
exit 0
