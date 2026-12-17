$ErrorActionPreference = "Stop"
$root = (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent)
$src = Join-Path $root ".cache\build\dist\BigFatFish"
$dst = Join-Path $root ".cache\package\BigFatFish"
$tcl = "C:\Users\Lee\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\tcl"

if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }
New-Item -ItemType Directory -Path $dst -Force | Out-Null

Write-Host "copying build output..."
Copy-Item -LiteralPath "$src\*" -Destination $dst -Recurse -Force
foreach ($name in @("SysAtlas", "action", "runtime")) {
    Write-Host "copying $name ..."
    Copy-Item -LiteralPath (Join-Path $root $name) -Destination $dst -Recurse -Force
}
New-Item -ItemType Directory -Path (Join-Path $dst "chat") -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $root "README.md") -Destination $dst -Force
$cosyDir = Join-Path $dst "tools"
New-Item -ItemType Directory -Path $cosyDir -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $root "tools\cosyvoice_server.py") -Destination $cosyDir -Force
$funasrBat = Join-Path (Split-Path $root -Parent) "FunASRsound\启动语音识别服务.bat"
if (Test-Path -LiteralPath $funasrBat) {
    Copy-Item -LiteralPath $funasrBat -Destination $dst -Force
}
# 启动语音服务.bat 放在 CosyVoice2TTS 部署目录下。
$batPath = Join-Path (Split-Path $root -Parent) "CosyVoice2TTS\启动语音服务.bat"
if (Test-Path -LiteralPath $batPath) {
    Copy-Item -LiteralPath $batPath -Destination $dst -Force
} else {
    Write-Warning "未找到 启动语音服务.bat（应在 CosyVoice2TTS 部署目录下）"
}
$preview = Join-Path $root "预览.png"
if (Test-Path -LiteralPath $preview) { Copy-Item -LiteralPath $preview -Destination (Join-Path $dst "预览.png") -Force }

foreach ($pair in @(@("tcl8.6", "_tcl_data"), @("tk8.6", "_tk_data"))) {
    $s = Join-Path $tcl $pair[0]
    $t = Join-Path $dst ("_internal\" + $pair[1])
    if ((Test-Path -LiteralPath $s) -and -not (Test-Path -LiteralPath $t)) {
        Write-Host "tcl/tk data: $($pair[0])"
        Copy-Item -LiteralPath $s -Destination $t -Recurse -Force
    }
}

$bat = @"
@echo off
cd /d "%~dp0"
start "" "%~dp0BigFatFish.exe"
"@
Set-Content -LiteralPath (Join-Path $dst "启动大肥鱼.bat") -Value $bat -Encoding Default

$size = (Get-ChildItem -LiteralPath $dst -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host ("package: {0}" -f $dst)
Write-Host ("files: {0}  size: {1:N0} MB" -f (Get-ChildItem -LiteralPath $dst -Recurse -File).Count, ($size / 1MB))
Get-ChildItem -LiteralPath $dst -Force | Select-Object Mode, Name | Format-Table -AutoSize
