$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$runtimeConfig = Join-Path $root 'data/cache/runtime.json'

function Test-PythonCandidate {
    param([string]$Exe, [string[]]$PrefixArgs = @())
    try {
        & $Exe @PrefixArgs --version *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Resolve-DoctorPython {
    param([string]$RootDir, [string]$RuntimePath)
    $venvPy = Join-Path $RootDir '.venv/Scripts/python.exe'
    if (Test-Path -LiteralPath $venvPy -PathType Leaf) {
        return @($venvPy)
    }
    if (Test-Path -LiteralPath $RuntimePath) {
        try {
            $cfg = Get-Content -LiteralPath $RuntimePath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($cfg.python) {
                $candidate = [string]$cfg.python
                if (($candidate -match '[/\\:]') -and (Test-Path -LiteralPath $candidate)) {
                    return @($candidate)
                }
                if (-not ($candidate -match '[/\\:]') -and (Get-Command $candidate -ErrorAction SilentlyContinue) -and (Test-PythonCandidate $candidate)) {
                    return @($candidate)
                }
            }
        } catch {
            # Let env_doctor.py report malformed runtime.json cleanly.
        }
    }
    if (Get-Command 'py' -ErrorAction SilentlyContinue) {
        if (Test-PythonCandidate 'py' @('-3.12')) { return @('py', '-3.12') }
        if (Test-PythonCandidate 'py' @('-3')) { return @('py', '-3') }
    }
    foreach ($name in @('python', 'python3')) {
        if ((Get-Command $name -ErrorAction SilentlyContinue) -and (Test-PythonCandidate $name)) {
            return @($name)
        }
    }
    return @()
}

$pyCmd = @(Resolve-DoctorPython -RootDir $root -RuntimePath $runtimeConfig)
if ($pyCmd.Count -eq 0) {
    Write-Host '[FAIL] 未找到 Python。请先安装 Python 3.12+ 并加入 PATH：https://www.python.org/downloads/' -ForegroundColor Red
    exit 1
}

$exe = $pyCmd[0]
$prefix = if ($pyCmd.Count -gt 1) { $pyCmd[1..($pyCmd.Count - 1)] } else { @() }
& $exe @prefix -X utf8 (Join-Path $root 'env_doctor.py') --root $root @args
exit $LASTEXITCODE
