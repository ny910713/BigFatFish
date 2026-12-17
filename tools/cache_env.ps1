# Source this file before development or test commands:
#   . .\tools\cache_env.ps1
# It keeps generated development/test caches in this project's .cache folder.
$Root = Split-Path $PSScriptRoot -Parent
$CacheRoot = if ($env:BLUEFISH_CACHE_DIR) { $env:BLUEFISH_CACHE_DIR } else { Join-Path $Root ".cache" }
New-Item -ItemType Directory -Path $CacheRoot -Force | Out-Null
$env:BLUEFISH_CACHE_DIR = $CacheRoot
$env:PYTHONPYCACHEPREFIX = Join-Path $CacheRoot "pycache"
$env:PIP_CACHE_DIR = Join-Path $CacheRoot "pip"
$env:TMP = Join-Path $CacheRoot "temp"
$env:TEMP = $env:TMP
New-Item -ItemType Directory -Path $env:PYTHONPYCACHEPREFIX, $env:PIP_CACHE_DIR, $env:TMP -Force | Out-Null
