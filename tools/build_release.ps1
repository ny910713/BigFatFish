# One release = one patch increment, then the PC portable build is created.
# The patch component may be multi-digit (1.3.9 -> 1.3.10); it never rolls
# over into the minor component unless -Version explicitly requests that.
# Do not run this twice for a single release.
param(
    [switch]$SkipPC,
    [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$env:PYTHONDONTWRITEBYTECODE = "1"
$Root = (Split-Path $PSScriptRoot -Parent)
$CacheRoot = if ($env:BLUEFISH_CACHE_DIR) { $env:BLUEFISH_CACHE_DIR } else { Join-Path $Root ".cache" }
New-Item -ItemType Directory -Path $CacheRoot -Force | Out-Null
$env:PYTHONPYCACHEPREFIX = Join-Path $CacheRoot "pycache"
$env:PIP_CACHE_DIR = Join-Path $CacheRoot "pip"
$env:BLUEFISH_CACHE_DIR = $CacheRoot
$env:TMP = Join-Path $CacheRoot "temp"
$env:TEMP = $env:TMP
New-Item -ItemType Directory -Path $env:PYTHONPYCACHEPREFIX, $env:PIP_CACHE_DIR, $env:TMP -Force | Out-Null
$Python = "C:\Users\Lee\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"

if (-not (Test-Path $Python)) { throw "缺少 Python: $Python" }

if ($Version) {
    & $Python (Join-Path $Root "tools\bump_patch_version.py") --set $Version
} else {
    & $Python (Join-Path $Root "tools\bump_patch_version.py")
}
if ($LASTEXITCODE -ne 0) { throw "版本号更新失败" }

$appText = Get-Content -LiteralPath (Join-Path $Root "app\paths.py") -Encoding UTF8 -Raw
if ($appText -notmatch 'APP_VERSION\s*=\s*"([^"]+)"') { throw "无法读取新版本号" }
$Version = $Matches[1]

Write-Host "Release version: v$Version" -ForegroundColor Cyan

if (-not $SkipPC) {
    # Close running copies from dist so the build output can be replaced.
    Get-Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ProcessName -in @('大肥鱼','BlueFishPet') -or
        ($_.Path -and $_.Path.StartsWith((Join-Path $Root "dist") + "\", [System.StringComparison]::OrdinalIgnoreCase))
    } | Stop-Process -Force -ErrorAction SilentlyContinue
    $Logs = Join-Path $CacheRoot "logs"
    $BuildCache = Join-Path $CacheRoot "build\pyinstaller"
    $SpecDir = Join-Path $CacheRoot "build"
    New-Item -ItemType Directory -Path $BuildCache, $SpecDir -Force | Out-Null
    foreach ($path in @((Join-Path $Root "dist\Big fat fish"), (Join-Path $Root "dist\BigFatFishBuild"), (Join-Path $Root "build"))) {
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
    }
    $Pywin32Dlls = Join-Path $Root "vendor\pylibs\pywin32_system32"
    $Pywin32Win32 = Join-Path $Root "vendor\pylibs\win32"
    $Pywin32Win32Lib = Join-Path $Root "vendor\pylibs\win32\lib"
    $env:PATH = $Pywin32Dlls + ";" + $env:PATH
    $env:PYTHONPATH = (Join-Path $Root "vendor\pylibs") + ";" + (Join-Path $Root "vendor") + ";" + $Pywin32Dlls + ";" + $Pywin32Win32 + ";" + $Pywin32Win32Lib
    # PyInstaller's standard hooks are not discovered when its package lives
    # under a path containing brackets; run from a bracket-free copy.
    $HooksHome = Join-Path $CacheRoot "build\pyinstaller-runtime"
    if (Test-Path -LiteralPath $HooksHome) { Remove-Item -LiteralPath $HooksHome -Recurse -Force }
    New-Item -ItemType Directory -Path $HooksHome -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $Root "vendor\PyInstaller") -Destination (Join-Path $HooksHome "PyInstaller") -Recurse -Force
    $Contrib = Join-Path $Root "vendor\_pyinstaller_hooks_contrib"
    if (Test-Path -LiteralPath $Contrib) {
        Copy-Item -LiteralPath $Contrib -Destination (Join-Path $HooksHome "_pyinstaller_hooks_contrib") -Recurse -Force
    }
    $env:PYTHONPATH = $HooksHome + ";" + $env:PYTHONPATH
    Push-Location -LiteralPath $Root
    try {
        & (Join-Path $Root "tools\build_webhost.ps1")
        if ($LASTEXITCODE -ne 0) { throw "WebView2 宿主构建失败" }
        & $Python -m PyInstaller --noconfirm --clean --windowed --onedir --name BigFatFishBuild `
            --icon (Join-Path $Root "SysAtlas\全图标库\图标\pet.ico") `
            --version-file (Join-Path $Root "tools\version_info.txt") `
            --paths (Join-Path $Root "vendor\pylibs") `
            --collect-all imageio_ffmpeg --collect-all pypdf --collect-all openpyxl `
            --exclude-module numpy --exclude-module pandas --exclude-module matplotlib `
            --workpath $BuildCache --specpath $SpecDir main.py
        if ($LASTEXITCODE -ne 0) { throw "PC PyInstaller 构建失败" }
        & $Python (Join-Path $Root "tools\finalize_dist.py")
        if ($LASTEXITCODE -ne 0) { throw "PC 发布收尾失败" }
    } finally {
        Pop-Location
    }
}

& $Python (Join-Path $Root "tools\sync_icon_library.py")
& $Python (Join-Path $Root "tools\enforce_root_layout.py")
# Official program stays at dist\Big fat fish; no external publish copy.
Write-Host "Release build complete: v$Version" -ForegroundColor Green
