$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$cache = Join-Path $root 'data/cache'
$runtimeConfig = Join-Path $cache 'runtime.json'

function Resolve-LauncherPython {
    param([string]$RootDir, [string]$RuntimePath)
    $venvPy = Join-Path $RootDir '.venv/Scripts/python.exe'
    if (Test-Path -LiteralPath $venvPy -PathType Leaf) {
        return $venvPy
    }
    if (Test-Path -LiteralPath $RuntimePath) {
        try {
            $runtime = Get-Content -LiteralPath $RuntimePath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($runtime.python) {
                $candidate = [string]$runtime.python
                if (($candidate -match '[/\\:]') -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
                    return $candidate
                }
                if (-not ($candidate -match '[/\\:]') -and (Get-Command $candidate -ErrorAction SilentlyContinue)) {
                    return $candidate
                }
                Write-Warning "runtime.json 中的 python 路径无效（$candidate），将尝试回退到本机 Python。可运行 .\setup.ps1 -ForceRuntime 修复。"
            }
        } catch {
            Write-Warning "无法解析 $RuntimePath，将回退到默认 Python：$($_.Exception.Message)"
        }
    }
    return 'python'
}

$python = Resolve-LauncherPython -RootDir $root -RuntimePath $runtimeConfig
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
