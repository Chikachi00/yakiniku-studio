$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot
$runtime = "$repo/data/cache/runtime.json"
$python = if (Test-Path -LiteralPath $runtime) {
    (Get-Content -LiteralPath $runtime -Raw -Encoding utf8 | ConvertFrom-Json).python
} else { 'python' }
$paths = @("$repo/data/cache/manga-libs", "$repo/data/cache/web-libs", "$repo/data/cache/asr-libs", $env:PYTHONPATH)
$oldPath = $env:PYTHONPATH
try {
    $env:PYTHONPATH = ($paths | Where-Object { $_ }) -join [IO.Path]::PathSeparator
    & $python -B -X utf8 "$repo/manga.py" @args
    exit $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $oldPath
}
