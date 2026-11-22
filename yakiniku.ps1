$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$config = Join-Path $root 'data/cache/runtime.json'
if (Test-Path -LiteralPath $config) {
    $local = Get-Content -LiteralPath $config -Raw -Encoding UTF8 | ConvertFrom-Json
    if (!$env:FFMPEG) { $env:FFMPEG = $local.ffmpeg }
    $python = $local.python
} else {
    $python = 'python'
}
$libs = Join-Path $root 'data/cache/asr-libs'
$scriptFile = Join-Path $root 'subtitles.py'
& $python -X utf8 -c "import sys,runpy; cached=sys.argv.pop(1); sys.path.insert(0,cached); sys.argv.pop(0); runpy.run_path(sys.argv[0],run_name='__main__')" $libs $scriptFile @args
exit $LASTEXITCODE
