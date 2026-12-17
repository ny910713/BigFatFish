$ErrorActionPreference = "Continue"
$Root = (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent)
$Cache = Join-Path $Root ".cache\build"
$Py = "C:\Users\Lee\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
$Hooks = Join-Path $Cache "pyinstaller-runtime"

New-Item -ItemType Directory -Path $Cache -Force | Out-Null
if (Test-Path -LiteralPath $Hooks) { Remove-Item -LiteralPath $Hooks -Recurse -Force }
New-Item -ItemType Directory -Path $Hooks -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $Root "vendor\PyInstaller") -Destination (Join-Path $Hooks "PyInstaller") -Recurse -Force
Copy-Item -LiteralPath (Join-Path $Root "vendor\_pyinstaller_hooks_contrib") -Destination (Join-Path $Hooks "_pyinstaller_hooks_contrib") -Recurse -Force

$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONPATH = "$Hooks;$Root\vendor\pylibs;$Root\vendor;$Root\vendor\pylibs\pywin32_system32;$Root\vendor\pylibs\win32;$Root\vendor\pylibs\win32\lib"
$env:PATH = "$Root\vendor\pylibs\pywin32_system32;" + $env:PATH

Set-Location -LiteralPath $Root
& $Py -m PyInstaller --noconfirm --clean --windowed --onedir --name BigFatFish `
    --icon (Join-Path $Root "SysAtlas\全图标库\图标\pet.ico") `
    --version-file (Join-Path $Root "tools\version_info.txt") `
    --paths (Join-Path $Root "vendor\pylibs") `
    --collect-all imageio_ffmpeg --collect-all pypdf --collect-all openpyxl `
    --exclude-module numpy --exclude-module pandas --exclude-module matplotlib `
    --workpath (Join-Path $Cache "work") --specpath (Join-Path $Cache "spec") `
    --distpath (Join-Path $Cache "dist") main.py *> (Join-Path $Cache "pyinstaller.log")

$code = $LASTEXITCODE
Write-Host "---- tail ----"
Get-Content -LiteralPath (Join-Path $Cache "pyinstaller.log") -Tail 18
Write-Host "PyInstaller exit: $code"
if ($code -ne 0) { exit $code }

$out = Join-Path $Cache "dist\BigFatFish"
Write-Host "output: $out"
Get-ChildItem -LiteralPath $out | Select-Object Name, Length | Format-Table -AutoSize
exit 0

