$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$geminiBatch = $args.Count -gt 0 -and $args[0] -eq 'batch-translate' -and ($args -match '^--gemini(=|$)')
if ($args.Count -gt 0 -and ($args[0] -eq 'gemini-audio-review' -or $geminiBatch) -and !$env:GEMINI_API_KEY -and !$env:GOOGLE_API_KEY) {
    $env:GEMINI_API_KEY = [Environment]::GetEnvironmentVariable('GEMINI_API_KEY', 'User')
}

$config = Join-Path $root 'data/cache/runtime.json'
$venvPy = Join-Path $root '.venv/Scripts/python.exe'
$python = if (Test-Path -LiteralPath $venvPy -PathType Leaf) { $venvPy } else { $null }
if (Test-Path -LiteralPath $config) {
    try {
        $local = Get-Content -LiteralPath $config -Raw -Encoding UTF8 | ConvertFrom-Json
        if (!$env:FFMPEG -and $local.ffmpeg) {
            $ff = [string]$local.ffmpeg
            if ((($ff -match '[/\\:]') -and (Test-Path -LiteralPath $ff -PathType Leaf)) -or (-not ($ff -match '[/\\:]') -and (Get-Command $ff -ErrorAction SilentlyContinue))) {
                $env:FFMPEG = $ff
            } else {
                Write-Warning "runtime.json 中的 ffmpeg 路径无效（$ff），将使用系统 PATH 中的 ffmpeg。"
            }
        }
        if (!$python -and $local.python) {
            $py = [string]$local.python
            if ((($py -match '[/\\:]') -and (Test-Path -LiteralPath $py -PathType Leaf)) -or (-not ($py -match '[/\\:]') -and (Get-Command $py -ErrorAction SilentlyContinue))) {
                $python = $py
            } else {
                Write-Warning "runtime.json 中的 python 路径无效（$py），将尝试回退到本机 Python。"
            }
        }
    } catch {
        Write-Warning "无法解析 $config，将回退到默认 Python：$($_.Exception.Message)"
    }
}
if (!$python) { $python = 'python' }

$libs = Join-Path $root 'data/cache/asr-libs'
$scriptFile = Join-Path $root 'subtitles.py'
if (Test-Path -LiteralPath $libs) {
    & $python -X utf8 -c "import sys,runpy; cached=sys.argv.pop(1); sys.path.insert(0,cached); sys.argv.pop(0); runpy.run_path(sys.argv[0],run_name='__main__')" $libs $scriptFile @args
} else {
    & $python -X utf8 $scriptFile @args
}
exit $LASTEXITCODE
