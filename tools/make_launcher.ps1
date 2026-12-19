# Create the single root .bat launcher (relative target, no shortcuts).
param(
    [string]$Root = (Split-Path $PSScriptRoot -Parent)
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path -LiteralPath $Root).Path
$dist = Get-ChildItem -LiteralPath (Join-Path $Root "dist") -Directory |
    Where-Object { Get-ChildItem -LiteralPath $_.FullName -File -Filter "*.exe" -ErrorAction SilentlyContinue } |
    Select-Object -First 1
if (-not $dist) { throw "No packaged app directory with an exe" }
$exe = Get-ChildItem -LiteralPath $dist.FullName -File -Filter "*.exe" | Select-Object -First 1
if (-not $exe) { throw "No exe found in $($dist.FullName)" }

$name = "启动Big fat fish"
$bat = Join-Path $Root ($name + ".bat")
# Remove launchers from the old .lnk/.cmd/.exe format.
foreach ($old in @(
    (Join-Path $Root ($name + ".lnk")),
    (Join-Path $Root ($name + ".cmd")),
    (Join-Path $Root ($name + ".exe"))
)) {
    if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force }
}

$appRel = "dist\" + $dist.Name
$exeName = $exe.Name
$content = @(
    "@echo off",
    "cd /d `"%~dp0$appRel`"",
    "if not exist `"$exeName`" (",
    "    echo $exeName not found.",
    "    pause",
    "    exit /b 1",
    ")",
    "start `"`" `"$exeName`""
) -join "`r`n"
[System.IO.File]::WriteAllText($bat, $content + "`r`n", [System.Text.ASCIIEncoding]::new())
Write-Host "launcher: $bat"


# Converter launcher lives in the separate 大肥鱼 BigFatFish tool folder.
$converterName = "启动转帧工具"
$converterRoot = Join-Path (Split-Path (Split-Path $Root -Parent) -Parent) "大肥鱼 BigFatFish\Webm转帧工具"
$actionDir = Join-Path $Root "action"
$converterBat = Join-Path $converterRoot ($converterName + ".bat")
$legacyConverters = @(
    (Join-Path $Root ($converterName + ".bat")),
    (Join-Path $actionDir ($converterName + ".bat")),
    (Join-Path $actionDir "启动WebM转PNG帧工具.bat"),
    (Join-Path $Root "启动We bMbP转帧工具.bat"),
    (Join-Path $Root "启动We bMbP转帧工具.cmd"),
    (Join-Path $Root "启动We bMbP转帧工具.lnk")
)
foreach ($old in $legacyConverters) {
    if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force }
}
if (-not (Test-Path -LiteralPath $converterRoot)) {
    Write-Host "converter tool not found; launcher skipped: $converterRoot"
    return
}
$converterContent = @'
@echo off
setlocal
powershell -NoProfile -Command "exit([int](-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)))"
if errorlevel 1 (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
set "ACTION_DIR=%~dp0..\..\PetProgram\BigFatFish_v2.0\action"
cd /d "%~dp0"
if not exist "WebMToPNG.exe" (
    echo WebMToPNG.exe not found.
    pause
    exit /b 1
)
start "" "WebMToPNG.exe" --action-dir "%ACTION_DIR%"
'@
$converterContent = ($converterContent -split "`r?`n") -join "`r`n"
[System.IO.File]::WriteAllText($converterBat, $converterContent + "`r`n", [System.Text.ASCIIEncoding]::new())
Write-Host "converter launcher: $converterBat"
