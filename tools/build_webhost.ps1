# Compile the C# WebView2 host (no .NET SDK required; uses framework csc).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $root "tools\webview_host"
$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) { throw "csc.exe not found: $csc" }
$core = Join-Path $out "Microsoft.Web.WebView2.Core.dll"
$winforms = Join-Path $out "Microsoft.Web.WebView2.WinForms.dll"
if (-not (Test-Path $core) -or -not (Test-Path $winforms)) {
    throw "WebView2 managed DLLs missing in $out"
}
$outExe = Join-Path $out "BigFatFishWebHost.exe"
$source = Join-Path $out "WebHost.cs"
& $csc /nologo /target:exe /platform:x64 "/out:$outExe" `
    "/r:$core" "/r:$winforms" `
    /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Web.Extensions.dll `
    $source
if ($LASTEXITCODE -ne 0) { throw "WebView2 host compile failed" }
Write-Host "WebView2 host built: $(Join-Path $out 'BigFatFishWebHost.exe')"
