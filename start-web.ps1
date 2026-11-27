$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
. (Join-Path $root 'runtime-python.ps1')
$runtime = Get-ProjectRuntime $root
$pyCmd = @(Resolve-ProjectPython -RootDir $root -Runtime $runtime)
$python = $pyCmd[0]
$prefix = @($pyCmd | Select-Object -Skip 1)

$cache = Join-Path $root 'data/cache'
$webLibs = Join-Path $cache 'web-libs'
$mangaLibs = Join-Path $cache 'manga-libs'
$existingPath = $env:PYTHONPATH
try {
    $extra = @($mangaLibs, $webLibs, $existingPath) | Where-Object { $_ -and (($_ -eq $existingPath) -or (Test-Path -LiteralPath $_)) }
    if ($extra) {
        $env:PYTHONPATH = $extra -join [IO.Path]::PathSeparator
    }
    & $python @prefix -X utf8 (Join-Path $root 'studio_web.py') @args
    exit $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $existingPath
}
