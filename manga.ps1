$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
. (Join-Path $root 'runtime-python.ps1')
$runtime = Get-ProjectRuntime $root
$pyCmd = @(Resolve-ProjectPython -RootDir $root -Runtime $runtime)
$python = $pyCmd[0]
$prefix = @($pyCmd | Select-Object -Skip 1)

$paths = @("$root/data/cache/manga-libs", "$root/data/cache/web-libs", "$root/data/cache/asr-libs", $env:PYTHONPATH) |
    Where-Object { $_ -and (($_ -eq $env:PYTHONPATH) -or (Test-Path -LiteralPath $_)) }
$oldPath = $env:PYTHONPATH
try {
    if ($paths) {
        $env:PYTHONPATH = $paths -join [IO.Path]::PathSeparator
    }
    & $python @prefix -B -X utf8 "$root/manga.py" @args
    exit $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $oldPath
}
