$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
. (Join-Path $root 'runtime-python.ps1')
$runtime = Get-ProjectRuntime $root
$pyCmd = @(Resolve-ProjectPython -RootDir $root -Runtime $runtime)
$python = $pyCmd[0]
$prefix = @($pyCmd | Select-Object -Skip 1)

& $python @prefix -X utf8 (Join-Path $root 'download_models.py') --root $root @args
exit $LASTEXITCODE
