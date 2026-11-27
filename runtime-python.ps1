function Get-ProjectRuntime {
    param([string]$RootDir)
    $runtime = Join-Path $RootDir 'data/cache/runtime.json'
    if (Test-Path -LiteralPath $runtime -PathType Leaf) {
        try {
            return (Get-Content -LiteralPath $runtime -Raw -Encoding UTF8 | ConvertFrom-Json)
        } catch {
            Write-Warning "无法解析 $runtime，将尝试本机 Python：$($_.Exception.Message)"
        }
    }
}

function Test-ProjectPython {
    param([string]$Exe, [string[]]$PrefixArgs = @(), [bool]$OutsideVenv)
    try {
        if ($OutsideVenv) {
            & $Exe @PrefixArgs -c 'import sys; raise SystemExit(sys.prefix != sys.base_prefix)' *> $null
        } else {
            & $Exe @PrefixArgs --version *> $null
        }
        return $LASTEXITCODE -eq 0
    } catch {
        return $false
    }
}

function Resolve-ProjectPython {
    param([string]$RootDir, [object]$Runtime)
    $outsideVenv = $Runtime.no_venv -eq $true
    $venv = Join-Path $RootDir '.venv/Scripts/python.exe'
    if (!$outsideVenv -and (Test-Path -LiteralPath $venv -PathType Leaf) -and (Test-ProjectPython $venv)) {
        return $venv
    }
    if ($Runtime.python -and (Test-ProjectPython ([string]$Runtime.python) -OutsideVenv $outsideVenv)) {
        return [string]$Runtime.python
    }
    if (Get-Command 'py' -ErrorAction SilentlyContinue) {
        foreach ($version in @('-3.12', '-3')) {
            if (Test-ProjectPython 'py' @($version) -OutsideVenv $outsideVenv) { return @('py', $version) }
        }
    }
    foreach ($name in @('python', 'python3')) {
        foreach ($command in (Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue)) {
            if (Test-ProjectPython $command.Source -OutsideVenv $outsideVenv) { return $command.Source }
        }
    }
    throw '未找到可用的 Python。请运行 .\setup.ps1，或将 Python 3.12+ 加入 PATH。'
}
