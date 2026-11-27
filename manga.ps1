$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot
$runtime = "$repo/data/cache/runtime.json"
$venvPy = Join-Path $repo '.venv/Scripts/python.exe'
$python = if (Test-Path -LiteralPath $venvPy -PathType Leaf) { $venvPy } else { $null }
if (!$python -and (Test-Path -LiteralPath $runtime)) {
    try {
        $cfg = Get-Content -LiteralPath $runtime -Raw -Encoding utf8 | ConvertFrom-Json
        if ($cfg.python) {
            $candidate = [string]$cfg.python
            if ((($candidate -match '[/\\:]') -and (Test-Path -LiteralPath $candidate -PathType Leaf)) -or (-not ($candidate -match '[/\\:]') -and (Get-Command $candidate -ErrorAction SilentlyContinue))) {
                $python = $candidate
            } else {
                Write-Warning "runtime.json 中的 python 路径无效（$candidate），将尝试回退到本机 Python。"
            }
        }
    } catch {
        Write-Warning "无法解析 $runtime，将回退到默认 Python：$($_.Exception.Message)"
    }
}
if (!$python) { $python = 'python' }

$paths = @("$repo/data/cache/manga-libs", "$repo/data/cache/web-libs", "$repo/data/cache/asr-libs", $env:PYTHONPATH) |
    Where-Object { $_ -and (($_ -eq $env:PYTHONPATH) -or (Test-Path -LiteralPath $_)) }
$oldPath = $env:PYTHONPATH
try {
    if ($paths) {
        $env:PYTHONPATH = $paths -join [IO.Path]::PathSeparator
    }
    & $python -B -X utf8 "$repo/manga.py" @args
    exit $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $oldPath
}
