param(
    [Parameter(Mandatory = $true)][ValidateSet('play_pause', 'play', 'pause', 'next', 'prev')][string]$Action,
    [Parameter(Mandatory = $true)][string]$Aliases
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime] | Out-Null

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($operation, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    $task.Wait()
    return $task.Result
}

$manager = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$sessions = @($manager.GetSessions())
$aliases = @($Aliases -split '[,;]+' | ForEach-Object {
    $v = $_.Trim().ToLowerInvariant() -replace '[^a-z0-9]', ''
    if ($v) { $v }
})

$chosen = $null
foreach ($session in $sessions) {
    $aumid = [string]$session.SourceAppUserModelId
    $norm = $aumid.ToLowerInvariant() -replace '[^a-z0-9]', ''
    foreach ($alias in $aliases) {
        if ($norm.Contains($alias)) { $chosen = $session; break }
    }
    if ($chosen) { break }
}

$sessionNames = @($sessions | ForEach-Object { [string]$_.SourceAppUserModelId })
if (-not $chosen) {
    @{ ok = $false; error = 'no_smtc_session'; sessions = $sessionNames } | ConvertTo-Json -Compress
    exit 2
}

try {
    switch ($Action) {
        'play_pause' { $op = $chosen.TryTogglePlayPauseAsync() }
        'play' { $op = $chosen.TryPlayAsync() }
        'pause' { $op = $chosen.TryPauseAsync() }
        'next' { $op = $chosen.TrySkipNextAsync() }
        'prev' { $op = $chosen.TrySkipPreviousAsync() }
    }
    $ok = Await $op ([bool])
    @{ ok = [bool]$ok; app = [string]$chosen.SourceAppUserModelId; action = $Action; sessions = $sessionNames } | ConvertTo-Json -Compress
    if ($ok) { exit 0 } else { exit 3 }
} catch {
    @{ ok = $false; error = $_.Exception.Message; app = [string]$chosen.SourceAppUserModelId; sessions = $sessionNames } | ConvertTo-Json -Compress
    exit 4
}
