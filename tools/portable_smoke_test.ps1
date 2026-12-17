# Portable Windows smoke test for Big fat fish.
# Recreates the delivered layout (dist + root launcher) under a fresh path,
# starts it through the root launcher, verifies startup and fresh data, then
# cleans up. Fails if an inner launcher or stale app data was packaged.
param(
    [string]$Root = (Split-Path $PSScriptRoot -Parent),
    [int]$WaitSeconds = 8
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path -LiteralPath $Root).Path
$distRoot = Join-Path $Root "dist"
$launcher = Join-Path $Root "启动Big fat fish.bat"
if (-not (Test-Path -LiteralPath $launcher)) { throw "Root launcher missing: $launcher" }

$appDir = Get-ChildItem -LiteralPath $distRoot -Directory |
    Where-Object { Get-ChildItem -LiteralPath $_.FullName -File -Filter "*.exe" -ErrorAction SilentlyContinue } |
    Select-Object -First 1
if (-not $appDir) { throw "No packaged app folder with an exe found under $distRoot" }

$exe = Get-ChildItem -LiteralPath $appDir.FullName -File -Filter "*.exe" |
    Select-Object -First 1
if (-not $exe) { throw "No exe found in $($appDir.FullName)" }
foreach ($innerName in @("启动Big fat fish.bat", "启动Big fat fish.cmd", "启动Big fat fish.lnk", "启动Big fat fish.exe")) {
    if (Test-Path -LiteralPath (Join-Path $appDir.FullName $innerName)) {
        throw "Inner launcher must not be packaged inside $($appDir.FullName): $innerName"
    }
}
if (Test-Path -LiteralPath (Join-Path $appDir.FullName "BlueFishPet")) {
    throw "Packaged app contains a stale BlueFishPet data directory"
}

# The pet uses a per-user single-instance mutex. Close the running copy first.
Get-Process -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.StartsWith($Root + "\dist\", [System.StringComparison]::OrdinalIgnoreCase) } |
    Stop-Process -Force -ErrorAction SilentlyContinue

$cacheRoot = if ($env:BLUEFISH_CACHE_DIR) { $env:BLUEFISH_CACHE_DIR } else { Join-Path $Root ".cache" }
$tempRoot = Join-Path $cacheRoot "tests"
New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null
$temp = Join-Path $tempRoot ("bluefish-portable-" + [guid]::NewGuid().ToString("N"))
$packageDir = Join-Path $temp "Big fat fish"
$copyApp = Join-Path $packageDir "dist\Big fat fish"
$copyLauncher = Join-Path $packageDir "启动Big fat fish.bat"
$freshAppData = Join-Path $temp "appdata"
New-Item -ItemType Directory -Path $packageDir, $freshAppData -Force | Out-Null
$oldAppData = $env:APPDATA
$oldData = $env:BLUEFISH_DATA_DIR
$oldNoElevate = $env:BLUEFISH_NO_ELEVATE
$env:BLUEFISH_NO_ELEVATE = "1"
$holdApp = $appDir.FullName + ".smokehold"
if (Test-Path -LiteralPath $holdApp) { throw "Stale smoke hold directory exists: $holdApp" }
try {
    Write-Host "[1/4] recreate delivery layout at a fresh path"
    $null = robocopy $appDir.FullName $copyApp /E /COPY:DAT /R:1 /W:1 /NFL /NDL /NJH /NJS
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed: $LASTEXITCODE" }
    Copy-Item -LiteralPath $launcher -Destination $copyLauncher -Force
    Copy-Item -LiteralPath (Join-Path $Root "action") -Destination (Join-Path $packageDir "action") -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $Root "SysAtlas") -Destination (Join-Path $packageDir "SysAtlas") -Recurse -Force

    Write-Host "[2/4] check packaged pet assets"
    $atlasDir = Join-Path $packageDir "SysAtlas"
    $actionJson = Join-Path $atlasDir "默认动作\actions.json"
    if (-not (Test-Path -LiteralPath $actionJson)) { throw "SysAtlas action manifest missing" }
    $actionCount = @(Get-ChildItem -LiteralPath (Join-Path $atlasDir "默认动作") -Recurse -File -Filter "*.webp").Count
    if ($actionCount -lt 10) { throw "SysAtlas action sheets missing: $actionCount" }
    foreach ($sheet in (Get-ChildItem -LiteralPath (Join-Path $atlasDir "默认动作") -Recurse -File -Filter "*.webp")) {
        $sidecar = [System.IO.Path]::ChangeExtension($sheet.FullName, ".json")
        if (-not (Test-Path -LiteralPath $sidecar)) { throw "SysAtlas sheet JSON missing: $($sheet.Name)" }
    }
    foreach ($needed in @(
            "全图标库\PC\avatar.png",
            "全图标库\图标\icon.png",
            "全图标库\图标\pet.ico")) {
        if (-not (Test-Path -LiteralPath (Join-Path $atlasDir $needed))) { throw "SysAtlas resource missing: $needed" }
    }
    foreach ($legacy in @("静态", "素材源图")) {
        if (Test-Path -LiteralPath (Join-Path $atlasDir $legacy)) { throw "Legacy SysAtlas resource still packaged: $legacy" }
    }
    if (Test-Path -LiteralPath (Join-Path $copyApp "_internal\assets")) { throw "Legacy internal assets still packaged" }
    if (-not (Test-Path -LiteralPath (Join-Path $copyApp "runtime\llama-cpp\current.txt"))) {
        throw "Bundled llama.cpp runtime missing"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $copyApp "runtime\piper\piper.exe"))) {
        throw "Bundled Piper runtime missing"
    }
    foreach ($voice in @("zh_CN-huayan-medium")) {
        if (-not (Test-Path -LiteralPath (Join-Path $copyApp "runtime\piper\voices\$voice.onnx"))) {
            throw "Bundled Piper voice missing: $voice"
        }
    }
    $bundledPython = Join-Path $copyApp "runtime\python311\python.exe"
    if (-not (Test-Path -LiteralPath $bundledPython)) {
        throw "Bundled deployment Python runtime missing: runtime\python311\python.exe"
    }
    & $bundledPython -c "import venv, ensurepip; print('bundled python ready')" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Bundled deployment Python runtime failed to start"
    }

    Write-Host "[3/4] simulate a new PC and launch through root launcher"
    # The batch launcher resolves dist relative to its own folder. Hide the
    # original app so the test proves the copied folder resolves by itself.
    Rename-Item -LiteralPath $appDir.FullName -NewName ((Split-Path -Leaf $appDir.FullName) + ".smokehold")
    $env:APPDATA = $freshAppData
    $env:BLUEFISH_DATA_DIR = Join-Path $freshAppData "BlueFishPet"
    $cmd = Start-Process -FilePath "cmd.exe" -ArgumentList "/c", ('"' + $copyLauncher + '"') -PassThru -WindowStyle Hidden
    $cmd.WaitForExit(10000) | Out-Null
    Start-Sleep -Seconds $WaitSeconds
    $running = @(Get-Process -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith($copyApp, [System.StringComparison]::OrdinalIgnoreCase) })
    if ($running.Count -eq 0) { throw "app process did not start from the copied batch launcher" }

    Write-Host "[4/4] verify fresh data and startup"
    # Program data/logs follow the portable layout: BLUEFISH_DATA_DIR first,
    # then the program folder; older builds used a BlueFishPet subfolder.
    $dataCandidates = @(
        (Join-Path $freshAppData "BlueFishPet"),
        (Join-Path $copyApp "logs"),
        (Join-Path $copyApp "data"),
        (Join-Path $copyApp "BlueFishPet\logs")
    )
    if (-not ($dataCandidates | Where-Object { Test-Path -LiteralPath $_ })) {
        throw "app process is alive but did not initialize a fresh data directory"
    }
    foreach ($appLog in @(
            (Join-Path $freshAppData "BlueFishPet\logs\app.log"),
            (Join-Path $copyApp "logs\app.log"))) {
        if (Test-Path -LiteralPath $appLog) {
            $logText = Get-Content -LiteralPath $appLog -Raw -Encoding UTF8
            if ($logText -match "TclError|Can't find a usable init\.tcl") {
                throw "Tk runtime data missing; see $appLog"
            }
        }
    }
    Write-Host "PASS: delivered layout starts on a fresh path with fresh data"
    exit 0
}
catch {
    Write-Error $_
    exit 1
}
finally {
    if (Test-Path -LiteralPath $holdApp) { Rename-Item -LiteralPath $holdApp -NewName (Split-Path -Leaf $appDir.FullName) -ErrorAction SilentlyContinue }
    if ($null -eq $oldAppData) { Remove-Item Env:APPDATA -ErrorAction SilentlyContinue }
    else { $env:APPDATA = $oldAppData }
    if ($null -eq $oldData) { Remove-Item Env:BLUEFISH_DATA_DIR -ErrorAction SilentlyContinue }
    else { $env:BLUEFISH_DATA_DIR = $oldData }
    if ($null -eq $oldNoElevate) { Remove-Item Env:BLUEFISH_NO_ELEVATE -ErrorAction SilentlyContinue }
    else { $env:BLUEFISH_NO_ELEVATE = $oldNoElevate }
    Get-Process -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith($temp, [System.StringComparison]::OrdinalIgnoreCase) } |
        Stop-Process -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
}
