$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
. (Join-Path $root 'runtime-python.ps1')
$runtime = Get-ProjectRuntime $root
$pyCmd = @(Resolve-ProjectPython -RootDir $root -Runtime $runtime)
$python = $pyCmd[0]
$prefix = @($pyCmd | Select-Object -Skip 1)

$geminiBatch = $args.Count -gt 0 -and $args[0] -eq 'batch-translate' -and ($args -match '^--gemini(=|$)')
if ($args.Count -gt 0 -and ($args[0] -eq 'gemini-audio-review' -or $geminiBatch) -and !$env:GEMINI_API_KEY -and !$env:GOOGLE_API_KEY) {
    $env:GEMINI_API_KEY = [Environment]::GetEnvironmentVariable('GEMINI_API_KEY', 'User')
}

if (!$env:FFMPEG -and $runtime.ffmpeg) {
    $ff = [string]$runtime.ffmpeg
    if ((($ff -match '[/\\:]') -and (Test-Path -LiteralPath $ff -PathType Leaf)) -or (-not ($ff -match '[/\\:]') -and (Get-Command $ff -ErrorAction SilentlyContinue))) {
        $env:FFMPEG = $ff
    } else {
        Write-Warning "runtime.json 中的 ffmpeg 路径无效（$ff），将使用系统 PATH 中的 ffmpeg。"
    }
}

$libs = Join-Path $root 'data/cache/asr-libs'
$scriptFile = Join-Path $root 'subtitles.py'
if (Test-Path -LiteralPath $libs) {
    & $python @prefix -X utf8 -c "import sys,runpy; cached=sys.argv.pop(1); sys.path.insert(0,cached); sys.argv.pop(0); runpy.run_path(sys.argv[0],run_name='__main__')" $libs $scriptFile @args
} else {
    & $python @prefix -X utf8 $scriptFile @args
}
exit $LASTEXITCODE
