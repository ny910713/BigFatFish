# Safe portable update for BigFatFish.
#
# Stops the old main process and its WebView2 host first, waits for both to
# exit, then copies only program files.  User data, models, logs, chat history,
# action/SysAtlas content, model weights and the deployment README are never
# touched.  Only the three small model-catalogue metadata files are synced.
# The 2.0 main directory is also the Git source root, so webui is merged with
# /E (not mirrored): its extra tracked source templates must stay in place.
#
# Example:
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\update_pc.ps1 `
#       -Source "dist\Big fat fish" -Target "E:\Program\PetProgram\BigFatFish_v2.0" -Start
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Source,
    [Parameter(Mandatory = $true)][string]$Target,
    [switch]$Start,
    [int]$ExitTimeoutSec = 8
)

$ErrorActionPreference = "Stop"

function Resolve-FullPath([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "Path not found: $Path"
    }
    return (Resolve-Path -LiteralPath $Path).Path
}

$sourceFull = Resolve-FullPath $Source
$targetFull = Resolve-FullPath $Target
if ($sourceFull.TrimEnd('\') -ieq $targetFull.TrimEnd('\')) {
    throw "Source and target must be different folders."
}
$sourceExe = $null
foreach ($name in @("BigFatFish.exe", "Big fat fish.exe")) {
    $candidate = Join-Path $sourceFull $name
    if (Test-Path -LiteralPath $candidate) {
        $sourceExe = $candidate
        break
    }
}
$targetExe = Join-Path $targetFull "BigFatFish.exe"
$targetHost = Join-Path $targetFull "tools\webview_host\BigFatFishWebHost.exe"
if ($null -eq $sourceExe) {
    throw "Release executable not found under: $sourceFull (expected BigFatFish.exe or Big fat fish.exe)"
}
if (-not (Test-Path -LiteralPath (Join-Path $sourceFull "_internal"))) {
    throw "Release _internal folder not found under: $sourceFull"
}

function Get-InstallProcesses {
    $names = @("BigFatFish.exe", "BigFatFishWebHost.exe")
    @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -in $names -and $_.ExecutablePath
    } | Where-Object {
        $exe = $_.ExecutablePath
        $exe -ieq $targetExe -or $exe -ieq $targetHost
    })
}

function Wait-ProcessesGone {
    param([int]$Seconds)
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        $left = @(Get-InstallProcesses)
        if ($left.Count -eq 0) { return @() }
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $deadline)
    return @(Get-InstallProcesses)
}

$old = @(Get-InstallProcesses)
if ($old.Count -gt 0) {
    Write-Host ("Stopping {0} running install process(es)..." -f $old.Count)
    # Try a graceful main-window close first.  The WebView host has no
    # user-facing main window, so it is always terminated explicitly.
    foreach ($item in $old) {
        if ($item.Name -ieq "BigFatFish.exe") {
            try {
                $proc = Get-Process -Id $item.ProcessId -ErrorAction Stop
                [void]$proc.CloseMainWindow()
            } catch {
            }
        }
    }
    $deadline = (Get-Date).AddSeconds([Math]::Max(1, $ExitTimeoutSec))
    do {
        $left = @(Get-InstallProcesses | Where-Object { $_.Name -ieq "BigFatFish.exe" })
        if ($left.Count -eq 0) { break }
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $deadline)

    foreach ($item in @(Get-InstallProcesses)) {
        try {
            Stop-Process -Id $item.ProcessId -Force -ErrorAction Stop
        } catch {
            Write-Host ("Could not stop PID {0}: {1}" -f $item.ProcessId, $_.Exception.Message)
        }
    }
    $remaining = @(Wait-ProcessesGone -Seconds 6)
    if ($remaining.Count -gt 0) {
        $ids = ($remaining | ForEach-Object { $_.ProcessId }) -join ", "
        throw "Install processes are still running (PID: $ids). Close them and retry."
    }
}
Write-Host "No install process is running."

function Invoke-Robocopy {
    param([string[]]$Arguments)
    & robocopy @Arguments | Out-Null
    $code = $LASTEXITCODE
    if ($code -ge 8) {
        throw ("robocopy failed with exit code {0}: {1}" -f $code, ($Arguments -join " "))
    }
}

$programFolders = @("_internal", "runtime\python311")
foreach ($folder in $programFolders) {
    $src = Join-Path $sourceFull $folder
    $dst = Join-Path $targetFull $folder
    if (Test-Path -LiteralPath $src) {
        Write-Host "Updating $folder ..."
        Invoke-Robocopy @($src, $dst, "/MIR", "/R:1", "/W:0", "/NFL", "/NDL", "/NJH", "/NJS", "/NP")
    }
}

$sourceWebui = Join-Path $sourceFull "webui"
$targetWebui = Join-Path $targetFull "webui"
if (Test-Path -LiteralPath $sourceWebui) {
    Write-Host "Updating webui ..."
    Invoke-Robocopy @($sourceWebui, $targetWebui, "/E", "/R:1", "/W:0", "/NFL", "/NDL", "/NJH", "/NJS", "/NP")
}

$sourceTools = Join-Path $sourceFull "tools"
$targetTools = Join-Path $targetFull "tools"
if (Test-Path -LiteralPath $sourceTools) {
    Write-Host "Updating tools ..."
    Invoke-Robocopy @($sourceTools, $targetTools, "/E", "/R:1", "/W:0", "/NFL", "/NDL", "/NJH", "/NJS", "/NP")
}

# Update only the small release metadata in models\, never the user's .gguf weights.
$sourceModels = Join-Path $sourceFull "models"
$targetModels = Join-Path $targetFull "models"
if (Test-Path -LiteralPath $sourceModels) {
    if (-not (Test-Path -LiteralPath $targetModels)) {
        New-Item -ItemType Directory -Path $targetModels -Force | Out-Null
    }
    foreach ($srcModelFile in @(Get-ChildItem -LiteralPath $sourceModels -File -Force)) {
        Copy-Item -LiteralPath $srcModelFile.FullName -Destination (Join-Path $targetModels $srcModelFile.Name) -Force
    }
}

Copy-Item -LiteralPath $sourceExe -Destination $targetExe -Force
$sourceHostExe = Join-Path $sourceFull "tools\webview_host\BigFatFishWebHost.exe"
if (Test-Path -LiteralPath $sourceHostExe) {
    $targetHostDir = Split-Path -Parent $targetHost
    if (-not (Test-Path -LiteralPath $targetHostDir)) {
        New-Item -ItemType Directory -Path $targetHostDir -Force | Out-Null
    }
    Copy-Item -LiteralPath $sourceHostExe -Destination $targetHost -Force
}

$sourceHash = (Get-FileHash -LiteralPath $sourceExe -Algorithm SHA256).Hash
$targetHash = (Get-FileHash -LiteralPath $targetExe -Algorithm SHA256).Hash
if ($sourceHash -ne $targetHash) {
    throw "Executable verification failed after copy."
}
if (Test-Path -LiteralPath $sourceHostExe) {
    $hostHashA = (Get-FileHash -LiteralPath $sourceHostExe -Algorithm SHA256).Hash
    $hostHashB = (Get-FileHash -LiteralPath $targetHost -Algorithm SHA256).Hash
    if ($hostHashA -ne $hostHashB) {
        throw "WebView2 host verification failed after copy."
    }
}
Write-Host "Program files updated and verified."

if ($Start) {
    if (@(Get-InstallProcesses).Count -gt 0) {
        throw "A new install process started unexpectedly; not launching again."
    }
    Write-Host "Starting BigFatFish ..."
    Start-Process -FilePath $targetExe -WorkingDirectory $targetFull | Out-Null
}
