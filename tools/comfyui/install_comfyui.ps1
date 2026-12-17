# ComfyUI portable setup for BigFatFish.
#
# Run through ComfyUI.bat in the program root.  The script downloads a pinned
# official ComfyUI portable release, the Animagine XL 4.0 checkpoint and the
# dafeiyu v24 LoRA, verifies their SHA-256 digests and starts ComfyUI.
# Existing user files and extra models inside ComfyUI-LoRA are preserved.
[CmdletBinding()]
param(
    [string]$Target = "",
    [switch]$NoStart,
    [switch]$Yes,
    [switch]$PlanOnly
)

$ErrorActionPreference = "Stop"

$ComfyVersion = "0.47.0"
$ComfyArchiveName = "ComfyUI_windows_portable_nvidia.7z"
$ComfyArchiveUrl = "https://github.com/Comfy-Org/ComfyUI/releases/download/v0.47.0/ComfyUI_windows_portable_nvidia.7z"
$ComfyArchiveSize = 2107960067
$ComfyArchiveSha256 = "8ab3f3f22161689436befe60fcc127a306577ab4eec3b524d0ef6ecd1aed8153"

$CheckpointName = "animagine-xl-4.0.safetensors"
$CheckpointSize = 6938434056
$CheckpointSha256 = "1d5b43ff75b6ab598502d4c779d2fbfa3dceca51c60c3b609640a60772333916"
$CheckpointUrls = @(
    "https://hf-mirror.com/cagliostrolab/animagine-xl-4.0/resolve/main/animagine-xl-4.0.safetensors",
    "https://huggingface.co/cagliostrolab/animagine-xl-4.0/resolve/main/animagine-xl-4.0.safetensors"
)

$LoraName = "dafeiyu_v24.safetensors"
$LoraSize = 456485352
$LoraSha256 = "abfa73922ac61b387eae7cf495b1b1a6a0ef9e6fdd924dd659221f1c43fe9089"
$LoraUrl = "https://github.com/Y8962314/dsh-draw-meme/releases/download/v1.1.0/dafeiyu_v24.safetensors"

$ToolsDir = Split-Path -Parent $PSScriptRoot
$ProgramRoot = Split-Path -Parent $ToolsDir

function Get-DefaultTarget {
    $parent = Split-Path -Parent $ProgramRoot
    $grand = Split-Path -Parent $parent
    $petTarget = $null
    if ($grand) {
        $petRoot = Join-Path $grand "PetProgram"
        $petTarget = Join-Path $petRoot "ComfyUI-LoRA"
    }
    $localTarget = Join-Path $parent "ComfyUI-LoRA"
    $runtimeTarget = Join-Path $ProgramRoot "runtime\comfyui"

    $existing = @()
    if ($petTarget) { $existing += $petTarget }
    $existing += $localTarget
    $existing += $runtimeTarget
    foreach ($candidate in $existing) {
        if (Test-Path -LiteralPath $candidate -PathType Container) {
            return $candidate
        }
    }
    if ($petTarget -and $grand -and (Test-Path -LiteralPath (Join-Path $grand "PetProgram") -PathType Container)) {
        return $petTarget
    }
    return $localTarget
}

function Resolve-RequestedTarget {
    param([string]$Explicit)
    if ($Explicit) {
        $value = $Explicit
    } else {
        $value = $null
        foreach ($name in @("BLUEFISH_COMFYUI_HOME", "COMFYUI_HOME")) {
            $fromEnv = [Environment]::GetEnvironmentVariable($name)
            if ($fromEnv) {
                $value = $fromEnv
                break
            }
        }
        if (-not $value) {
            return [IO.Path]::GetFullPath((Get-DefaultTarget))
        }
    }
    if (-not [IO.Path]::IsPathRooted($value)) {
        $value = Join-Path $ProgramRoot $value
    }
    return [IO.Path]::GetFullPath($value)
}

function Get-NearestExistingDirectory {
    param([string]$Path)
    $current = $Path
    while ($current -and -not (Test-Path -LiteralPath $current -PathType Container)) {
        $parent = Split-Path -Parent $current
        if (-not $parent -or $parent -eq $current) {
            break
        }
        $current = $parent
    }
    return $current
}

function Get-FreeSpaceGb {
    param([string]$Path)
    try {
        $root = [IO.Path]::GetPathRoot($Path)
        if (-not $root) { return $null }
        $drive = New-Object System.IO.DriveInfo($root)
        return [Math]::Round(([double]$drive.AvailableFreeSpace / 1GB), 2)
    } catch {
        return $null
    }
}

function Get-AssetStatus {
    param(
        [string]$Path,
        [long]$ExpectedSize
    )
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return "missing"
    }
    $length = (Get-Item -LiteralPath $Path).Length
    if ($length -eq $ExpectedSize) {
        return "present"
    }
    return ("size mismatch ({0:N0} bytes)" -f $length)
}

function Test-Sha256 {
    param(
        [string]$Path,
        [string]$Expected
    )
    try {
        $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
        return ($actual -eq $Expected)
    } catch {
        return $false
    }
}

function Format-Gb {
    param([long]$Bytes)
    return ("{0:N2} GB" -f ([double]$Bytes / 1GB))
}

function Invoke-DownloadAsset {
    param(
        [string[]]$Urls,
        [string]$Destination,
        [long]$ExpectedSize,
        [string]$ExpectedSha256,
        [string]$Label
    )
    $directory = Split-Path -Parent $Destination
    if ($directory) {
        New-Item -ItemType Directory -Path $directory -Force | Out-Null
    }

    if (Test-Path -LiteralPath $Destination -PathType Leaf) {
        $existing = (Get-Item -LiteralPath $Destination).Length
        if ($existing -eq $ExpectedSize) {
            Write-Host ("  {0} already present." -f $Label)
            return
        }
        Write-Host ("  {0} exists but has a different size; it will be checked/replaced." -f $Label)
    }

    $part = $Destination + ".part"
    if (Test-Path -LiteralPath $part -PathType Leaf) {
        $partSize = (Get-Item -LiteralPath $part).Length
        if ($partSize -gt $ExpectedSize) {
            Remove-Item -LiteralPath $part -Force
        } elseif ($partSize -eq $ExpectedSize) {
            if (Test-Sha256 -Path $part -Expected $ExpectedSha256) {
                Move-Item -LiteralPath $part -Destination $Destination -Force
                Write-Host ("  {0} verified from a previous download." -f $Label)
                return
            }
            Remove-Item -LiteralPath $part -Force
        }
    }

    $curl = Join-Path $env:SystemRoot "System32\curl.exe"
    if (-not (Test-Path -LiteralPath $curl -PathType Leaf)) {
        throw "curl.exe was not found. Windows 10 1803 or later is required."
    }

    foreach ($url in $Urls) {
        Write-Host ("  Downloading {0}..." -f $Label)
        Write-Host ("  {0}" -f $url)
        $verified = $false

        for ($attempt = 1; $attempt -le 4; $attempt++) {
            $partExists = Test-Path -LiteralPath $part -PathType Leaf
            if ($partExists) {
                $partSize = (Get-Item -LiteralPath $part).Length
                if ($partSize -gt $ExpectedSize) {
                    Remove-Item -LiteralPath $part -Force
                    $partExists = $false
                } elseif ($partSize -eq $ExpectedSize) {
                    if (Test-Sha256 -Path $part -Expected $ExpectedSha256) {
                        Move-Item -LiteralPath $part -Destination $Destination -Force
                        Write-Host ("  {0} verified." -f $Label)
                        $verified = $true
                        break
                    }
                    Remove-Item -LiteralPath $part -Force
                    $partExists = $false
                }
            }

            $arguments = @("--location", "--fail", "--retry", "3", "--retry-delay", "5", "--connect-timeout", "30")
            if ([Console]::IsOutputRedirected) {
                $arguments += "--no-progress-meter"
            } else {
                $arguments += "--progress-bar"
            }
            if ($partExists) {
                $arguments += @("--continue-at", "-")
            }
            $arguments += @("--output", $part, $url)

            & $curl @arguments
            $code = $LASTEXITCODE

            if ($code -eq 0) {
                if (-not (Test-Path -LiteralPath $part -PathType Leaf)) {
                    Write-Host "  curl finished but no partial file was written."
                } else {
                    $actualSize = (Get-Item -LiteralPath $part).Length
                    if ($actualSize -eq $ExpectedSize) {
                        if (Test-Sha256 -Path $part -Expected $ExpectedSha256) {
                            Move-Item -LiteralPath $part -Destination $Destination -Force
                            Write-Host ("  {0} verified." -f $Label)
                            $verified = $true
                            break
                        }
                        Write-Host "  SHA-256 mismatch; discarding the download."
                        Remove-Item -LiteralPath $part -Force
                    } else {
                        Write-Host ("  Downloaded size {0:N0} does not match expected {1:N0}." -f $actualSize, $ExpectedSize)
                        if ($actualSize -gt $ExpectedSize) {
                            Remove-Item -LiteralPath $part -Force
                        }
                    }
                }
            } else {
                Write-Host ("  curl exited with code {0}." -f $code)
                if ($code -eq 33) {
                    Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
                }
            }

            if ($attempt -lt 4) {
                Write-Host ("  Retrying ({0}/4)..." -f ($attempt + 1))
                Start-Sleep -Seconds 4
            }
        }

        if ($verified) {
            return
        }
        Write-Host ("  Could not download from: {0}" -f $url)
    }

    throw ("Failed to download {0}. Check network access and free disk space, then run ComfyUI.bat again." -f $Label)
}

function Find-ComfyPortableRoot {
    param([string]$Root)
    $candidates = @($Root)
    $children = @(Get-ChildItem -LiteralPath $Root -Directory -ErrorAction SilentlyContinue)
    foreach ($child in $children) {
        $candidates += $child.FullName
        foreach ($grand in @(Get-ChildItem -LiteralPath $child.FullName -Directory -ErrorAction SilentlyContinue)) {
            $candidates += $grand.FullName
        }
    }
    foreach ($candidate in $candidates) {
        $python = Join-Path $candidate "python_embeded\python.exe"
        $main = Join-Path $candidate "ComfyUI\main.py"
        if ((Test-Path -LiteralPath $python -PathType Leaf) -and (Test-Path -LiteralPath $main -PathType Leaf)) {
            return $candidate
        }
    }
    return $null
}

function Get-SevenZipExtractor {
    $candidates = @((Join-Path $PSScriptRoot "7zr.exe"))
    if ($env:ProgramFiles) {
        $candidates += (Join-Path $env:ProgramFiles "7-Zip\7z.exe")
    }
    if (${env:ProgramFiles(x86)}) {
        $candidates += (Join-Path ${env:ProgramFiles(x86)} "7-Zip\7z.exe")
    }
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return $candidate
        }
    }
    foreach ($name in @("7z.exe", "7zr.exe")) {
        $command = Get-Command $name -ErrorAction SilentlyContinue
        if ($command) { return $command.Source }
    }
    throw "7zr.exe was not found. Keep the tools\comfyui folder intact and try again."
}

function Start-ComfyUI {
    param([string]$Root)
    $python = Join-Path $Root "python_embeded\python.exe"
    $main = Join-Path $Root "ComfyUI\main.py"

    function Test-LocalPort {
        $client = New-Object System.Net.Sockets.TcpClient
        try {
            $result = $client.BeginConnect("127.0.0.1", 8188, $null, $null)
            if (-not $result.AsyncWaitHandle.WaitOne(600)) { return $false }
            $client.EndConnect($result)
            return $true
        } catch {
            return $false
        } finally {
            $client.Close()
        }
    }

    function Test-ComfyOnline {
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:8188/system_stats" -UseBasicParsing -TimeoutSec 3
            return ($response.StatusCode -eq 200)
        } catch {
            return $false
        }
    }

    if (Test-LocalPort) {
        if (Test-ComfyOnline) {
            Write-Host "ComfyUI is already running at http://127.0.0.1:8188"
        } else {
            Write-Host "Port 8188 is already in use, possibly by a ComfyUI instance that is still starting."
            Write-Host "Not starting a second instance."
        }
        if (-not $Yes) {
            [void](Read-Host "Press Enter to close")
        }
        return
    }

    $cache = Join-Path $Root "cache"
    $folders = @{
        "TORCHINDUCTOR_CACHE_DIR" = Join-Path $cache "torchinductor"
        "TRITON_CACHE_DIR" = Join-Path $cache "triton"
        "TORCH_EXTENSIONS_DIR" = Join-Path $cache "torch_extensions"
        "CUDA_CACHE_PATH" = Join-Path $cache "cuda"
        "TORCH_HOME" = Join-Path $cache "torch"
        "HF_HOME" = Join-Path $cache "huggingface"
        "HUGGINGFACE_HUB_CACHE" = Join-Path $cache "huggingface\hub"
        "PYTHONPYCACHEPREFIX" = Join-Path $cache "pycache"
        "MPLCONFIGDIR" = Join-Path $cache "matplotlib"
        "XDG_CACHE_HOME" = Join-Path $cache "xdg"
        "COMFY_TEMP" = Join-Path $cache "temp"
    }
    foreach ($entry in $folders.GetEnumerator()) {
        New-Item -ItemType Directory -Path $entry.Value -Force | Out-Null
        Set-Item -Path ("Env:" + $entry.Key) -Value $entry.Value
    }
    $env:PYTHONIOENCODING = "utf-8"

    Write-Host ""
    Write-Host "Starting ComfyUI at http://127.0.0.1:8188"
    Write-Host "Keep this window open while using image generation. Close it to stop ComfyUI."
    Write-Host ""
    Set-Location -LiteralPath $Root
    & $python -s $main --listen 127.0.0.1 --port 8188 --temp-directory $folders["COMFY_TEMP"]
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        throw ("ComfyUI exited with code {0}." -f $code)
    }
    Write-Host "ComfyUI stopped."
}

try {
    if (-not (Test-Path -LiteralPath (Join-Path $ProgramRoot "tools") -PathType Container)) {
        throw "Run ComfyUI.bat from the BigFatFish program folder."
    }
    $targetPath = Resolve-RequestedTarget -Explicit $Target
    if (Test-Path -LiteralPath $targetPath -PathType Leaf) {
        throw ("Target is a file, not a folder: {0}" -f $targetPath)
    }

    $corePython = Join-Path $targetPath "python_embeded\python.exe"
    $coreMain = Join-Path $targetPath "ComfyUI\main.py"
    $coreReady = ((Test-Path -LiteralPath $corePython -PathType Leaf) -and
                  (Test-Path -LiteralPath $coreMain -PathType Leaf))
    $checkpointPath = Join-Path $targetPath ("ComfyUI\models\checkpoints\" + $CheckpointName)
    $loraPath = Join-Path $targetPath ("ComfyUI\models\loras\" + $LoraName)
    $checkpointState = Get-AssetStatus -Path $checkpointPath -ExpectedSize $CheckpointSize
    $loraState = Get-AssetStatus -Path $loraPath -ExpectedSize $LoraSize

    $downloadBytes = 0
    $downloadPlan = @()
    if (-not $coreReady) {
        $downloadBytes += $ComfyArchiveSize
        $downloadPlan += ("ComfyUI v{0} portable NVIDIA: {1}" -f $ComfyVersion, (Format-Gb $ComfyArchiveSize))
    }
    if ($checkpointState -ne "present") {
        $downloadBytes += $CheckpointSize
        $downloadPlan += ("Animagine XL 4.0 checkpoint: {0}" -f (Format-Gb $CheckpointSize))
    }
    if ($loraState -ne "present") {
        $downloadBytes += $LoraSize
        $downloadPlan += ("dafeiyu v24 LoRA: {0}" -f (Format-Gb $LoraSize))
    }

    $nearest = Get-NearestExistingDirectory -Path $targetPath
    $freeGb = Get-FreeSpaceGb -Path $nearest
    $requiredGb = 0
    if (-not $coreReady) {
        $requiredGb = 15
    } elseif ($downloadBytes -gt 0) {
        $requiredGb = [Math]::Ceiling(([double]$downloadBytes / 1GB) + 1.0)
    }

    Write-Host "============================================================"
    Write-Host ("  BigFatFish - ComfyUI v{0} setup" -f $ComfyVersion)
    Write-Host "============================================================"
    Write-Host ("Target: {0}" -f $targetPath)
    Write-Host ("ComfyUI core: {0}" -f $(if ($coreReady) { "installed" } else { "not installed" }))
    Write-Host ("Animagine XL 4.0: {0}" -f $checkpointState)
    Write-Host ("dafeiyu v24 LoRA: {0}" -f $loraState)
    if ($downloadBytes -gt 0) {
        Write-Host "Planned downloads:"
        foreach ($line in $downloadPlan) {
            Write-Host ("  - {0}" -f $line)
        }
    }
    if ($null -ne $freeGb) {
        Write-Host ("Free space near target: {0} GB" -f $freeGb)
        if ($requiredGb -gt 0) {
            Write-Host ("Recommended free space: about {0} GB" -f $requiredGb)
        }
    }

    if ($PlanOnly) {
        Write-Host ""
        Write-Host "Plan only: nothing was downloaded or changed."
        exit 0
    }

    if ($requiredGb -gt 0 -and $null -ne $freeGb -and $freeGb -lt $requiredGb) {
        throw ("Not enough free disk space. Need about {0} GB, found {1} GB." -f $requiredGb, $freeGb)
    }

    if ($downloadBytes -gt 0 -and -not $Yes) {
        Write-Host ""
        Write-Host "Internet access is required. The download may be several GB."
        $answer = Read-Host "Continue? [Y/n]"
        if ($answer -and $answer -notmatch "^(?i:y|yes)$") {
            Write-Host "Cancelled."
            exit 0
        }
    }

    $gpuNames = @()
    try {
        $gpuNames = @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
    } catch {
    }
    if (@($gpuNames | Where-Object { $_ -match "NVIDIA" }).Count -eq 0) {
        Write-Host "[!] No NVIDIA GPU was detected. The NVIDIA portable package is still installed, but local generation may be slow or unavailable."
    }

    if (-not $coreReady) {
        Write-Host ""
        Write-Host ("[1/3] Installing ComfyUI v{0} portable..." -f $ComfyVersion)
        $targetParent = Split-Path -Parent $targetPath
        if (-not $targetParent) {
            throw "Target must not be a drive root."
        }
        New-Item -ItemType Directory -Path $targetParent -Force | Out-Null
        $workRoot = Join-Path $targetParent "ComfyUI-LoRA.install"
        if ($workRoot.TrimEnd('\') -ieq $targetPath.TrimEnd('\')) {
            throw "Internal work folder clashes with the target folder."
        }
        $workMarker = Join-Path $workRoot ".bigfatfish-comfyui-install"
        if ((Test-Path -LiteralPath $workRoot -PathType Container) -and
            -not (Test-Path -LiteralPath $workMarker -PathType Leaf)) {
            throw ("Refusing to reuse an unrecognized work folder: {0}" -f $workRoot)
        }
        New-Item -ItemType Directory -Path $workRoot -Force | Out-Null
        Set-Content -LiteralPath $workMarker -Value "BigFatFish ComfyUI installer work folder" -Encoding Ascii
        $archivePath = Join-Path $workRoot $ComfyArchiveName
        Invoke-DownloadAsset -Urls @($ComfyArchiveUrl) -Destination $archivePath `
            -ExpectedSize $ComfyArchiveSize -ExpectedSha256 $ComfyArchiveSha256 `
            -Label ("ComfyUI v{0} portable" -f $ComfyVersion)

        $extractor = Get-SevenZipExtractor
        $stage = Join-Path $workRoot "staging"
        if (Test-Path -LiteralPath $stage) {
            Remove-Item -LiteralPath $stage -Recurse -Force
        }
        New-Item -ItemType Directory -Path $stage -Force | Out-Null
        Write-Host "Extracting ComfyUI portable package..."
        & $extractor x $archivePath ("-o" + $stage) -y
        if ($LASTEXITCODE -ne 0) {
            throw ("7z extraction failed with code {0}. The archive is kept at {1}." -f $LASTEXITCODE, $workRoot)
        }
        $portableRoot = Find-ComfyPortableRoot -Root $stage
        if (-not $portableRoot) {
            throw ("The portable package did not contain python_embeded and ComfyUI. Extract folder: {0}" -f $stage)
        }
        New-Item -ItemType Directory -Path $targetPath -Force | Out-Null
        Write-Host ("Copying ComfyUI files into {0} ..." -f $targetPath)
        $robocopy = Join-Path $env:SystemRoot "System32\robocopy.exe"
        if (-not (Test-Path -LiteralPath $robocopy -PathType Leaf)) {
            throw "robocopy.exe was not found."
        }
        & $robocopy $portableRoot $targetPath /E /IS /R:1 /W:0 /NFL /NDL /NJH /NJS /NP | Out-Null
        $copyCode = $LASTEXITCODE
        if ($copyCode -ge 8) {
            throw ("Unable to copy the ComfyUI files (robocopy exit code {0})." -f $copyCode)
        }
        if (-not ((Test-Path -LiteralPath $corePython -PathType Leaf) -and
                  (Test-Path -LiteralPath $coreMain -PathType Leaf))) {
            throw "ComfyUI installation did not produce python_embeded\python.exe and ComfyUI\main.py."
        }
        try {
            Remove-Item -LiteralPath $workRoot -Recurse -Force
        } catch {
            Write-Host ("[!] Could not remove temporary folder {0}: {1}" -f $workRoot, $_.Exception.Message)
        }
        $coreReady = $true
        Write-Host "ComfyUI core installed."
    } else {
        Write-Host "ComfyUI core is already installed."
    }

    if ($checkpointState -ne "present") {
        Write-Host ""
        Write-Host "[2/3] Installing Animagine XL 4.0 checkpoint..."
        Invoke-DownloadAsset -Urls $CheckpointUrls -Destination $checkpointPath `
            -ExpectedSize $CheckpointSize -ExpectedSha256 $CheckpointSha256 `
            -Label "Animagine XL 4.0 checkpoint"
    } else {
        Write-Host "Animagine XL 4.0 checkpoint is already installed."
    }

    if ($loraState -ne "present") {
        Write-Host ""
        Write-Host "[3/3] Installing dafeiyu v24 LoRA..."
        Invoke-DownloadAsset -Urls @($LoraUrl) -Destination $loraPath `
            -ExpectedSize $LoraSize -ExpectedSha256 $LoraSha256 `
            -Label "dafeiyu v24 LoRA"
        Write-Host "LoRA source: https://github.com/Y8962314/dsh-draw-meme/releases/tag/v1.1.0"
    } else {
        Write-Host "dafeiyu v24 LoRA is already installed."
    }

    Write-Host ""
    if ($NoStart) {
        Write-Host "ComfyUI setup is complete. Start it later with ComfyUI.bat or from BigFatFish settings."
        if (-not $Yes) {
            [void](Read-Host "Press Enter to close")
        }
        exit 0
    }

    Start-ComfyUI -Root $targetPath
    exit 0
} catch {
    Write-Host ""
    Write-Host ("[X] " + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
