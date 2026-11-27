[CmdletBinding()]
param(
    [switch]$WithManga,
    [switch]$SkipManga,
    [switch]$UseVenv,
    [switch]$NoVenv,
    [switch]$DownloadModels,
    [ValidateSet('subtitle', 'manga', 'all')]
    [string]$ModelProfile,
    [string]$HfEndpoint,
    [ValidateSet('vulkan', 'cpu', 'auto')]
    [string]$LlamaBackend = 'vulkan',
    [string]$Python,
    [string]$Ffmpeg,
    [string]$Node,
    [switch]$SkipPip,
    [switch]$SkipFrontend,
    [switch]$SkipDoctor,
    [switch]$ForceRuntime,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
$root = $PSScriptRoot
$cache = Join-Path $root 'data/cache'
$runtimePath = Join-Path $cache 'runtime.json'

# Default to isolated .venv and full (subtitle + manga) dependencies unless explicitly opted out.
$enableVenv = -not $NoVenv
$installManga = -not $SkipManga

function Normalize-PathSlash {
    param([string]$Value)
    if (-not $Value) { return $Value }
    return ($Value -replace '\\', '/')
}

function Test-ExecutablePath {
    param([string]$Candidate)
    if (-not $Candidate) { return $false }
    if ($Candidate -match '[/\\:]') {
        return (Test-Path -LiteralPath $Candidate -PathType Leaf)
    }
    return [bool](Get-Command $Candidate -ErrorAction SilentlyContinue)
}

function Resolve-PythonSpec {
    param([string]$Explicit, [object]$ExistingRuntime, [bool]$PreferExisting, [string]$RootDir, [bool]$AvoidVenv)

    function Probe-PythonExe {
        param([string]$Exe, [string[]]$PrefixArgs = @())
        try {
            $out = & $Exe @PrefixArgs -c "import json, sys; print(json.dumps([sys.executable, '.'.join(map(str, sys.version_info[:3])), sys.prefix != sys.base_prefix]))" 2>$null
            if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }
            $info = $out | ConvertFrom-Json
            if ($NoVenv -and $info[2]) { return $null }
            return [pscustomobject]@{
                Path = $info[0]
                Version = [version]$info[1]
            }
        } catch {
            return $null
        }
    }

    if ($Explicit) {
        $info = Probe-PythonExe $Explicit
        if (-not $info) { throw "指定的 Python 无法执行：$Explicit" }
        return $info
    }

    $venvPy = Join-Path $RootDir '.venv/Scripts/python.exe'
    if (-not $AvoidVenv -and (Test-Path -LiteralPath $venvPy)) {
        $info = Probe-PythonExe $venvPy
        if ($info -and $info.Version -ge [version]'3.12.0') { return $info }
    }

    if ($PreferExisting -and $ExistingRuntime -and $ExistingRuntime.python) {
        $cfg = [string]$ExistingRuntime.python
        $inVenv = $cfg.Replace('\', '/').ToLowerInvariant().StartsWith((Join-Path $RootDir '.venv').Replace('\', '/').ToLowerInvariant() + '/')
        if ((-not ($AvoidVenv -and $inVenv)) -and (Test-ExecutablePath $cfg)) {
            $info = Probe-PythonExe $cfg
            if ($info -and $info.Version -ge [version]'3.12.0') { return $info }
        }
    }

    if (Get-Command 'py' -ErrorAction SilentlyContinue) {
        foreach ($arg in @('-3.12', '-3')) {
            $info = Probe-PythonExe 'py' @($arg)
            if ($info -and $info.Version -ge [version]'3.12.0') { return $info }
        }
    }

    foreach ($cmdName in @('python', 'python3')) {
        foreach ($cmd in (Get-Command $cmdName -CommandType Application -All -ErrorAction SilentlyContinue)) {
            $info = Probe-PythonExe $cmd.Source
            if ($info -and $info.Version -ge [version]'3.12.0') { return $info }
        }
    }
    return $null
}

function Resolve-ToolPath {
    param([string]$Explicit, [string]$EnvFallback, [string]$Configured, [bool]$PreferConfigured, [string]$CommandName)
    if ($Explicit) {
        if (-not (Test-ExecutablePath $Explicit)) { throw "指定的 $CommandName 不存在：$Explicit" }
        $cmd = Get-Command $Explicit -ErrorAction SilentlyContinue
        return $(if ($cmd) { $cmd.Source } else { $Explicit })
    }
    if ($PreferConfigured -and $Configured -and (Test-ExecutablePath $Configured)) {
        return $Configured
    }
    if ($EnvFallback -and (Test-ExecutablePath $EnvFallback)) {
        return $EnvFallback
    }
    $found = Get-Command $CommandName -ErrorAction SilentlyContinue
    if ($found) { return $found.Source }
    return $null
}

function Invoke-StepCommand {
    param([string]$Label, [string]$Exe, [string[]]$CmdArgs)
    Write-Host "==> $Label" -ForegroundColor Cyan
    $rendered = "$Exe $($CmdArgs -join ' ')"
    if ($DryRun) {
        Write-Host "    [DryRun] $rendered" -ForegroundColor DarkGray
        return
    }
    & $Exe @CmdArgs
    if ($LASTEXITCODE -ne 0) {
        throw "步骤失败（退出码 $LASTEXITCODE）：$Label"
    }
}

Write-Host "烤肉工坊本机环境初始化（$root）" -ForegroundColor Green
if ($DryRun) {
    Write-Host '[DryRun] 仅预览将执行的步骤，不会写入文件或安装依赖。' -ForegroundColor Yellow
}

# 1. Load existing runtime.json if present and valid
$existingRuntime = @{}
if (Test-Path -LiteralPath $runtimePath) {
    try {
        $parsed = Get-Content -LiteralPath $runtimePath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($parsed) {
            foreach ($prop in $parsed.PSObject.Properties) {
                $existingRuntime[$prop.Name] = $prop.Value
            }
        }
    } catch {
        Write-Warning "现有 runtime.json 解析失败，将在初始化时重写：$($_.Exception.Message)"
    }
}

# 2. Resolve Python, FFmpeg, Node & npm
$preferExisting = -not $ForceRuntime
$venvDir = Join-Path $root '.venv'
$venvPy = Join-Path $venvDir 'Scripts/python.exe'
$pyInfo = Resolve-PythonSpec -Explicit $Python -ExistingRuntime ([pscustomobject]$existingRuntime) -PreferExisting $preferExisting -RootDir $root -AvoidVenv:((-not $enableVenv) -or (-not (Test-Path -LiteralPath $venvPy)))
if (-not $pyInfo) {
    throw '未找到可用的 Python 3.12+。请先安装 Python 3.12+ 并加入 PATH：https://www.python.org/downloads/'
}
if ($pyInfo.Version -lt [version]'3.12.0') {
    throw "检测到 Python $($pyInfo.Version)（$($pyInfo.Path)），低于最低要求 3.12。"
}
Write-Host "  Python : $($pyInfo.Version) ($($pyInfo.Path))"

$targetPython = $pyInfo.Path
if ($enableVenv) {
    if (-not (Test-Path -LiteralPath $venvPy)) {
        Invoke-StepCommand -Label '创建本地虚拟环境 .venv' -Exe $pyInfo.Path -CmdArgs @('-m', 'venv', $venvDir)
    }
    $targetPython = $venvPy
    Write-Host "  目标环境: $targetPython (.venv)"
}

$ffmpegExe = Resolve-ToolPath -Explicit $Ffmpeg -EnvFallback $env:FFMPEG -Configured ([string]$existingRuntime['ffmpeg']) -PreferConfigured $preferExisting -CommandName 'ffmpeg'
if ($ffmpegExe) {
    Write-Host "  FFmpeg : $ffmpegExe"
} else {
    Write-Warning '未检测到 FFmpeg。可运行 winget install Gyan.FFmpeg 安装后，再执行 .\setup.ps1 -ForceRuntime。'
}

$nodeExe = Resolve-ToolPath -Explicit $Node -EnvFallback $null -Configured ([string]$existingRuntime['node']) -PreferConfigured $preferExisting -CommandName 'node'
$npmCmd = Get-Command 'npm.cmd' -ErrorAction SilentlyContinue
if (-not $npmCmd) { $npmCmd = Get-Command 'npm' -ErrorAction SilentlyContinue }
if ($nodeExe) {
    Write-Host "  Node.js: $nodeExe"
} else {
    Write-Warning '未检测到 Node.js。构建前端和漫画 OCR 需要 Node.js LTS（winget install OpenJS.NodeJS.LTS）。'
}

# 3. Ensure standard data directories exist
$dirs = @(
    'data/input/videos',
    'data/input/audio',
    'data/input/manga',
    'data/cache/models',
    'data/cache/local-translation/llama',
    'data/cache/manga/tessdata',
    'data/output/subtitles',
    'data/output/manga'
)
Write-Host '==> 初始化 data/ 目录结构' -ForegroundColor Cyan
foreach ($rel in $dirs) {
    $full = Join-Path $root $rel
    if (-not (Test-Path -LiteralPath $full)) {
        if ($DryRun) {
            Write-Host "    [DryRun] mkdir $rel" -ForegroundColor DarkGray
        } else {
            New-Item -ItemType Directory -Path $full -Force | Out-Null
        }
    }
}

# 4. Write or merge data/cache/runtime.json
$nextRuntime = [ordered]@{}
foreach ($key in $existingRuntime.Keys) {
    $nextRuntime[$key] = $existingRuntime[$key]
}
$nextRuntime['python'] = Normalize-PathSlash $targetPython
$nextRuntime['no_venv'] = [bool]$NoVenv
if ($ffmpegExe) {
    $nextRuntime['ffmpeg'] = Normalize-PathSlash $ffmpegExe
} elseif ($nextRuntime.Contains('ffmpeg') -and -not (Test-ExecutablePath ([string]$nextRuntime['ffmpeg']))) {
    $nextRuntime.Remove('ffmpeg')
}
if ($nodeExe) {
    $nextRuntime['node'] = Normalize-PathSlash $nodeExe
} elseif ($nextRuntime.Contains('node') -and -not (Test-ExecutablePath ([string]$nextRuntime['node']))) {
    $nextRuntime.Remove('node')
}

$runtimeJsonText = ($nextRuntime | ConvertTo-Json -Depth 4) + "`n"
Write-Host '==> 写入 data/cache/runtime.json' -ForegroundColor Cyan
if ($DryRun) {
    Write-Host $runtimeJsonText -ForegroundColor DarkGray
} else {
    [System.IO.File]::WriteAllText($runtimePath, $runtimeJsonText, [System.Text.UTF8Encoding]::new($false))
}

# 5. Install Python dependencies
if (-not $SkipPip) {
    $pipArgs = @('-m', 'pip', 'install', '-r', (Join-Path $root 'requirements.txt'), '-r', (Join-Path $root 'requirements-web.txt'))
    if ($installManga) {
        $pipArgs += @('-r', (Join-Path $root 'requirements-manga.txt'))
    }
    $pipLabel = if ($installManga) { '安装字幕、网页与漫画 Python 依赖' } else { '安装字幕与网页 Python 依赖' }
    Invoke-StepCommand -Label $pipLabel -Exe $targetPython -CmdArgs $pipArgs
}

# 6. Build frontend & optional manga OCR
if (-not $SkipFrontend) {
    if (-not $npmCmd) {
        Write-Warning '跳过前端构建：未找到 npm。请安装 Node.js LTS 后重新运行 .\setup.ps1。'
    } else {
        $webDir = Join-Path $root 'web'
        $webInstall = if (Test-Path -LiteralPath (Join-Path $webDir 'package-lock.json')) { 'ci' } else { 'install' }
        Invoke-StepCommand -Label '安装前端依赖（web）' -Exe $npmCmd.Source -CmdArgs @('--prefix', $webDir, $webInstall)
        Invoke-StepCommand -Label '构建前端界面（web/dist）' -Exe $npmCmd.Source -CmdArgs @('--prefix', $webDir, 'run', 'build')
        if ($installManga) {
            $ocrDir = Join-Path $root 'manga_ocr'
            $ocrInstall = if (Test-Path -LiteralPath (Join-Path $ocrDir 'package-lock.json')) { 'ci' } else { 'install' }
            Invoke-StepCommand -Label '安装漫画 OCR 依赖（manga_ocr）' -Exe $npmCmd.Source -CmdArgs @('--prefix', $ocrDir, $ocrInstall)
        }
    }
}

# 7. Optional offline models & binaries download
if ($DownloadModels) {
    $resolvedProfile = if ($ModelProfile) { $ModelProfile } elseif ($installManga) { 'all' } else { 'subtitle' }
    $dlArgs = @('-X', 'utf8', (Join-Path $root 'download_models.py'), '--root', $root, '--profile', $resolvedProfile, '--llama-backend', $LlamaBackend)
    if ($HfEndpoint) {
        $dlArgs += @('--hf-endpoint', $HfEndpoint)
    }
    if ($DryRun) {
        $dlArgs += '--dry-run'
        Write-Host "==> 预览离线模型下载计划（profile=$resolvedProfile）" -ForegroundColor Cyan
        $previewPy = if (Test-Path -LiteralPath $targetPython) { $targetPython } else { $pyInfo.Path }
        & $previewPy @dlArgs
    } else {
        Invoke-StepCommand -Label "下载并校验离线模型（profile=$resolvedProfile）" -Exe $targetPython -CmdArgs $dlArgs
    }
}

$stopwatch.Stop()
$elapsedSec = [math]::Round($stopwatch.Elapsed.TotalSeconds, 1)
Write-Host ''
Write-Host "初始化步骤总耗时：${elapsedSec} 秒" -ForegroundColor Green
if ($SkipManga) {
    Write-Host '提示：如需启用漫画汉化工作台，可重新运行 .\setup.ps1（默认包含漫画依赖）' -ForegroundColor Yellow
}
if (-not $DownloadModels) {
    Write-Host '提示：如需自动下载离线模型与 llama.cpp，可运行 .\download-models.ps1（含漫画加 --profile all，国内可加 --hf-endpoint https://hf-mirror.com）' -ForegroundColor Yellow
}

if ($DryRun) {
    Write-Host '[DryRun] 预览完成，未改动任何文件。' -ForegroundColor Green
    exit 0
}

if (-not $SkipDoctor) {
    Write-Host ''
    & (Join-Path $root 'doctor.ps1')
    exit $LASTEXITCODE
}
exit 0
