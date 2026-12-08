param(
    [Parameter(Mandatory = $true)][string]$Target
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Target = [IO.Path]::GetFullPath($Target)
$cache = Join-Path $Target 'cache\src'
New-Item -ItemType Directory -Path $cache -Force | Out-Null

$mainZip = Join-Path $env:TEMP 'BigFatFish-CosyVoice-main.zip'
$matchaZip = Join-Path $env:TEMP 'BigFatFish-Matcha-TTS-main.zip'

Write-Host '[source] downloading CosyVoice...'
Invoke-WebRequest -Uri 'https://github.com/FunAudioLLM/CosyVoice/archive/refs/heads/main.zip' -OutFile $mainZip -TimeoutSec 300
Write-Host '[source] downloading Matcha-TTS...'
Invoke-WebRequest -Uri 'https://github.com/shivammehta25/Matcha-TTS/archive/refs/heads/main.zip' -OutFile $matchaZip -TimeoutSec 300

$mainDir = Join-Path $cache 'CosyVoice-main'
$matchaDir = Join-Path $cache 'Matcha-TTS-main'
if (Test-Path $mainDir) { Remove-Item -LiteralPath $mainDir -Recurse -Force }
if (Test-Path $matchaDir) { Remove-Item -LiteralPath $matchaDir -Recurse -Force }
Expand-Archive -LiteralPath $mainZip -DestinationPath $cache -Force
Expand-Archive -LiteralPath $matchaZip -DestinationPath $cache -Force

$cosy = Join-Path $Target 'CosyVoice'
if (Test-Path $cosy) { Remove-Item -LiteralPath $cosy -Recurse -Force }
Move-Item -LiteralPath $mainDir -Destination $cosy

$third = Join-Path $cosy 'third_party'
New-Item -ItemType Directory -Path $third -Force | Out-Null
$matcha = Join-Path $third 'Matcha-TTS'
if (Test-Path $matcha) { Remove-Item -LiteralPath $matcha -Recurse -Force }
Move-Item -LiteralPath $matchaDir -Destination $matcha

Write-Host '[source] CosyVoice source ready.'
