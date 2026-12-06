# Launch Yakiniku Studio in Local GPU Companion Mode for hosted web frontends.
param(
    [int]$Port = 8765,
    [string]$AllowedOrigins = ""
)

$ErrorActionPreference = 'Stop'
if ($AllowedOrigins) {
    $env:YAKINIKU_ALLOWED_ORIGINS = $AllowedOrigins
}
& (Join-Path $PSScriptRoot 'start-web.ps1') --companion --port $Port
exit $LASTEXITCODE
