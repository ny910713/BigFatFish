$ErrorActionPreference = "Stop"
$src = "E:\Program\DSH\Cache\build\dist\BigFatFish"
$dst = "E:\Program\DSH\Cache\package\BigFatFish"
$root = "E:\Program\DSH\BigFatFish"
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
