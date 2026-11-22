$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$cache = Join-Path $root 'data/cache'
$runtimeConfig = Join-Path $cache 'runtime.json'
$python = 'python'
if (Test-Path -LiteralPath $runtimeConfig) {
    $runtime = Get-Content -LiteralPath $runtimeConfig -Raw -Encoding UTF8 | ConvertFrom-Json
    $python = $runtime.python
}
$webLibs = Join-Path $cache 'web-libs'
$existingPath = $env:PYTHONPATH
try {
    if (Test-Path -LiteralPath $webLibs) {
        $env:PYTHONPATH = (@($webLibs, $existingPath) | Where-Object { $_ }) -join [IO.Path]::PathSeparator
    }
    & $python -X utf8 (Join-Path $root 'studio_web.py') @args
    exit $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $existingPath
}
