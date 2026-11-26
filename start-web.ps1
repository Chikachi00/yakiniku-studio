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
$mangaLibs = Join-Path $cache 'manga-libs'
$existingPath = $env:PYTHONPATH
try {
    $extra = @($mangaLibs, $webLibs, $existingPath) | Where-Object { $_ -and (($_ -eq $existingPath) -or (Test-Path -LiteralPath $_)) }
    if ($extra) {
        $env:PYTHONPATH = $extra -join [IO.Path]::PathSeparator
    }
    & $python -X utf8 (Join-Path $root 'studio_web.py') @args
    exit $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $existingPath
}
