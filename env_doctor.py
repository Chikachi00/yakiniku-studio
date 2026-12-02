"""Environment diagnostics for Yakiniku Studio (stdlib-only, safe before pip install)."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Callable


MIN_PYTHON = (3, 12)
MODEL_FILE = "HY-MT1.5-1.8B-Q4_K_M.gguf"
RECOMMENDED_FONTS = (
    ("Noto Sans SC", ("NotoSansSC-VF.ttf", "NotoSansSC[wght].ttf", "NotoSansSC-Medium.otf",
                      "NotoSansSC-Medium.ttf", "NotoSansCJKsc-Medium.otf", "SourceHanSansSC-Medium.otf",
                      "SourceHanSansSC-VF.otf")),
    ("微软雅黑", ("msyh.ttc",)),
    ("黑体", ("simhei.ttf",)),
)

CommandResult = tuple[int, str, str]
CommandRunner = Callable[[list[str], dict[str, str] | None, int], CommandResult]


@dataclass
class CheckItem:
    id: str
    category: str
    label: str
    level: str  # "required" | "recommended" | "optional"
    status: str  # "ok" | "warn" | "fail" | "info"
    detail: str
    fix: str = ""


def _run_command(cmd: list[str], env: dict[str, str] | None = None, timeout: int = 15) -> CommandResult:
    try:
        kwargs = {}
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout,
            **kwargs,
        )
        return completed.returncode, completed.stdout.strip(), completed.stderr.strip()
    except FileNotFoundError:
        return 127, "", f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"command timed out after {timeout}s"
    except OSError as exc:
        return 126, "", str(exc)


def _looks_like_path(value: str) -> bool:
    return any(sep in value for sep in ("/", "\\", ":"))


def _resolve_command(configured: str | None, fallback: str, *, which: Callable[[str], str | None] = shutil.which) -> tuple[str | None, str]:
    """Return (resolved_command_or_None, state) where state is configured|default|stale|missing."""
    raw = (configured or "").strip()
    if raw:
        if _looks_like_path(raw):
            if Path(raw).is_file():
                return raw, "configured"
            alt = which(fallback)
            return alt, "stale"
        found = which(raw)
        if found:
            return found, "configured"
        alt = which(fallback)
        return alt, "stale" if alt else "missing"
    found = which(fallback)
    return (found, "default") if found else (None, "missing")


def _parse_version(text: str) -> tuple[int, ...] | None:
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text)
    if not match:
        return None
    parts = [int(match.group(1)), int(match.group(2))]
    if match.group(3) is not None:
        parts.append(int(match.group(3)))
    return tuple(parts)


def _probe_python_modules(
    python_exe: str | None,
    module_names: list[str],
    extra_paths: list[Path],
    runner: CommandRunner,
) -> dict[str, bool]:
    existing_extra = [str(p) for p in extra_paths if p.is_dir()]
    if python_exe:
        try:
            same_python = Path(python_exe).resolve() == Path(sys.executable).resolve()
        except OSError:
            same_python = False
    else:
        same_python = True

    if same_python:
        original_path = list(sys.path)
        try:
            for item in reversed(existing_extra):
                if item not in sys.path:
                    sys.path.insert(0, item)
            return {name: importlib.util.find_spec(name) is not None for name in module_names}
        finally:
            sys.path[:] = original_path

    probe_code = (
        "import importlib.util, json, sys; "
        "extra = json.loads(sys.argv[1]); "
        "mods = json.loads(sys.argv[2]); "
        "sys.path[:0] = extra; "
        "print(json.dumps({m: importlib.util.find_spec(m) is not None for m in mods}))"
    )
    code, out, _ = runner([python_exe, "-X", "utf8", "-c", probe_code, json.dumps(existing_extra), json.dumps(module_names)], None, 15)
    if code == 0 and out:
        try:
            data = json.loads(out.splitlines()[-1])
            if isinstance(data, dict):
                return {name: bool(data.get(name, False)) for name in module_names}
        except json.JSONDecodeError:
            pass
    return {name: False for name in module_names}


def _check_whisper_dir(path: Path) -> tuple[bool, str]:
    if not path.is_dir():
        return False, f"未找到目录 {path}"
    missing = [name for name in ("model.bin", "config.json") if not (path / name).is_file()]
    if missing:
        return False, f"目录存在但缺少 {', '.join(missing)}"
    size_mb = (path / "model.bin").stat().st_size / (1024 * 1024)
    return True, f"已就绪（model.bin {size_mb:.0f} MB）"


def _check_gguf(path: Path) -> tuple[bool, str]:
    if not path.is_file():
        return False, f"未找到模型文件 {path}"
    size = path.stat().st_size
    try:
        with path.open("rb") as handle:
            magic = handle.read(4)
    except OSError as exc:
        return False, f"无法读取模型文件：{exc}"
    if magic != b"GGUF" or size < 1024:
        return False, "文件不完整或不是有效的 GGUF 模型"
    return True, f"已就绪（{size / (1024 * 1024):.0f} MB）"


def _find_fonts(font_dirs: list[Path] | None = None) -> list[str]:
    if font_dirs is None:
        font_dirs = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"]
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            font_dirs.append(Path(local_app) / "Microsoft/Windows/Fonts")
    found: list[str] = []
    for label, candidates in RECOMMENDED_FONTS:
        if any((directory / filename).is_file() for directory in font_dirs for filename in candidates):
            found.append(label)
    return found


def resolve_runtime_executable(configured: str | None, fallback: str, *, which: Callable[[str], str | None] = shutil.which) -> str:
    """Resolve a runtime.json executable path safely, falling back if blank or stale."""
    resolved, _ = _resolve_command(configured, fallback, which=which)
    return resolved or fallback


def run_diagnostics(
    root: Path,
    *,
    runner: CommandRunner = _run_command,
    which: Callable[[str], str | None] = shutil.which,
    font_dirs: list[Path] | None = None,
    default_python: str | None = None,
) -> dict:
    root = Path(root).resolve()
    cache = root / "data/cache"
    runtime_path = cache / "runtime.json"
    checks: list[CheckItem] = []

    runtime: dict = {}
    runtime_error = ""
    if runtime_path.is_file():
        try:
            parsed = json.loads(runtime_path.read_text(encoding="utf-8-sig"))
            if isinstance(parsed, dict):
                runtime = parsed
            else:
                runtime_error = "runtime.json 顶层必须是 JSON 对象"
        except (OSError, json.JSONDecodeError) as exc:
            runtime_error = f"无法解析 runtime.json：{exc}"

    # 1. runtime.json check
    stale_fields: list[str] = []
    python_cfg = runtime.get("python") if isinstance(runtime.get("python"), str) else None
    ffmpeg_cfg = runtime.get("ffmpeg") if isinstance(runtime.get("ffmpeg"), str) else None
    node_cfg = runtime.get("node") if isinstance(runtime.get("node"), str) else None

    venv_python = root / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    if python_cfg:
        python_exe, python_state = _resolve_command(python_cfg, "python", which=which)
        if python_state == "stale":
            stale_fields.append(f"python={python_cfg}")
            if venv_python.is_file():
                python_exe = str(venv_python)
            elif not python_exe:
                python_exe = default_python if default_python is not None else sys.executable
    elif venv_python.is_file():
        python_exe, python_state = str(venv_python), "default"
    else:
        fallback_py = default_python if default_python is not None else sys.executable
        python_exe = fallback_py or which("python")
        python_state = "default" if python_exe else "missing"

    ffmpeg_exe, ffmpeg_state = _resolve_command(ffmpeg_cfg or os.environ.get("FFMPEG"), "ffmpeg", which=which)
    if ffmpeg_state == "stale":
        stale_fields.append(f"ffmpeg={ffmpeg_cfg}")

    node_exe, node_state = _resolve_command(node_cfg, "node", which=which)
    if node_state == "stale":
        stale_fields.append(f"node={node_cfg}")

    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    npm_exe = which(npm_cmd) or which("npm")

    if runtime_error:
        checks.append(CheckItem(
            id="runtime_json", category="core", label="运行配置 runtime.json",
            level="required", status="fail", detail=runtime_error,
            fix="修复或删除 data/cache/runtime.json，然后运行 .\\setup.ps1 -ForceRuntime 重新生成。",
        ))
    elif stale_fields:
        checks.append(CheckItem(
            id="runtime_json", category="core", label="运行配置 runtime.json",
            level="recommended", status="warn",
            detail=f"包含当前电脑上不存在的路径：{', '.join(stale_fields)}（启动器将回退到系统 PATH）",
            fix="运行 .\\setup.ps1 -ForceRuntime 更新为本机路径。",
        ))
    elif runtime_path.is_file():
        checks.append(CheckItem(
            id="runtime_json", category="core", label="运行配置 runtime.json",
            level="optional", status="ok", detail=f"已加载 {runtime_path}",
        ))
    else:
        checks.append(CheckItem(
            id="runtime_json", category="core", label="运行配置 runtime.json",
            level="optional", status="info", detail="尚未创建，将使用系统 PATH 中的默认命令",
            fix="可运行 .\\setup.ps1 自动探测并生成 data/cache/runtime.json。",
        ))

    # 2. Python version
    py_ok = False
    if python_exe:
        code, out, err = runner([python_exe, "--version"], None, 10)
        ver = _parse_version(out or err)
        if code == 0 and ver and ver >= MIN_PYTHON:
            py_ok = True
            checks.append(CheckItem(
                id="python", category="core", label="Python 3.12+",
                level="required", status="ok",
                detail=f"{out or err}（{python_exe}）",
            ))
        elif code == 0 and ver:
            checks.append(CheckItem(
                id="python", category="core", label="Python 3.12+",
                level="required", status="fail",
                detail=f"检测到 {out or err}，低于最低要求 3.12（{python_exe}）",
                fix="安装 Python 3.12+ 并运行 .\\setup.ps1 -Python <python.exe路径> -ForceRuntime。",
            ))
        else:
            checks.append(CheckItem(
                id="python", category="core", label="Python 3.12+",
                level="required", status="fail",
                detail=f"无法执行 {python_exe}：{err or out}",
                fix="安装 Python 3.12 并加入 PATH，或通过 .\\setup.ps1 -Python 指定路径。",
            ))
    else:
        checks.append(CheckItem(
            id="python", category="core", label="Python 3.12+",
            level="required", status="fail", detail="未找到可用的 Python 解释器",
            fix="安装 Python 3.12+（https://www.python.org/downloads/）并勾选 Add to PATH。",
        ))

    # 3. FFmpeg & libx264
    ffmpeg_ok = False
    libx264_ok = False
    if ffmpeg_exe:
        code, out, err = runner([ffmpeg_exe, "-version"], None, 10)
        first_line = (out or err).splitlines()[0] if (out or err) else ""
        if code == 0:
            ffmpeg_ok = True
            enc_code, enc_out, enc_err = runner([ffmpeg_exe, "-hide_banner", "-encoders"], None, 10)
            libx264_ok = enc_code == 0 and "libx264" in (enc_out + "\n" + enc_err)
            if libx264_ok:
                checks.append(CheckItem(
                    id="ffmpeg", category="core", label="FFmpeg（含 libx264）",
                    level="required", status="ok",
                    detail=f"{first_line}（已启用 libx264）",
                ))
            else:
                checks.append(CheckItem(
                    id="ffmpeg", category="core", label="FFmpeg（含 libx264）",
                    level="required", status="warn",
                    detail=f"{first_line}（缺少 libx264，分享视频 MP4 将无法压制）",
                    fix="安装含 GPL/libx264 的 FFmpeg（如 winget install Gyan.FFmpeg），再运行 .\\setup.ps1 -ForceRuntime。",
                ))
        else:
            checks.append(CheckItem(
                id="ffmpeg", category="core", label="FFmpeg（含 libx264）",
                level="required", status="fail",
                detail=f"无法执行 {ffmpeg_exe}：{first_line or err}",
                fix="安装 FFmpeg 并加入 PATH（如 winget install Gyan.FFmpeg），或用 .\\setup.ps1 -Ffmpeg 指定路径。",
            ))
    else:
        checks.append(CheckItem(
            id="ffmpeg", category="core", label="FFmpeg（含 libx264）",
            level="required", status="fail", detail="未在 PATH 或 runtime.json 中找到 ffmpeg",
            fix="安装 FFmpeg（winget install Gyan.FFmpeg）并重启终端，或运行 .\\setup.ps1 -Ffmpeg <ffmpeg.exe>。",
        ))

    # 4. Node.js & npm
    node_ok = False
    if node_exe:
        code, out, err = runner([node_exe, "-v"], None, 10)
        if code == 0:
            node_ok = True
            npm_detail = f"，npm: {npm_exe}" if npm_exe else "（未找到 npm）"
            checks.append(CheckItem(
                id="node", category="core", label="Node.js 与 npm",
                level="recommended", status="ok" if npm_exe else "warn",
                detail=f"{out}（{node_exe}）{npm_detail}",
                fix="" if npm_exe else "重新安装 Node.js LTS 以补齐 npm。",
            ))
        else:
            checks.append(CheckItem(
                id="node", category="core", label="Node.js 与 npm",
                level="recommended", status="warn",
                detail=f"无法执行 {node_exe}：{err or out}",
                fix="安装 Node.js LTS（https://nodejs.org/），用于构建网页前端与漫画 OCR。",
            ))
    else:
        checks.append(CheckItem(
            id="node", category="core", label="Node.js 与 npm",
            level="recommended", status="warn", detail="未找到 Node.js（构建前端与漫画 OCR 需要）",
            fix="安装 Node.js LTS（winget install OpenJS.NodeJS.LTS）并重启终端。",
        ))

    # 5. Python dependency checks (batched)
    extra_lib_paths = [cache / "manga-libs", cache / "web-libs", cache / "asr-libs"]
    mod_status = _probe_python_modules(
        python_exe if py_ok else None,
        ["faster_whisper", "fastapi", "uvicorn", "PIL", "cv2", "numpy", "pypdfium2", "onnxruntime"],
        extra_lib_paths,
        runner,
    )

    asr_py_ok = mod_status["faster_whisper"]
    checks.append(CheckItem(
        id="py_asr", category="deps", label="字幕转写依赖（faster-whisper）",
        level="required", status="ok" if asr_py_ok else "fail",
        detail="faster_whisper 已安装" if asr_py_ok else "缺少 faster_whisper",
        fix="" if asr_py_ok else "运行 .\\setup.ps1 或 python -m pip install -r requirements.txt",
    ))

    web_missing = [m for m in ("fastapi", "uvicorn", "PIL") if not mod_status[m]]
    web_py_ok = not web_missing
    checks.append(CheckItem(
        id="py_web", category="deps", label="网页工作台依赖（FastAPI / Uvicorn / Pillow）",
        level="required", status="ok" if web_py_ok else "fail",
        detail="全部已安装" if web_py_ok else f"缺少：{', '.join(web_missing)}",
        fix="" if web_py_ok else "运行 .\\setup.ps1 或 python -m pip install -r requirements-web.txt",
    ))

    dist_index = root / "web/dist/index.html"
    dist_assets = root / "web/dist/assets"
    frontend_ok = dist_index.is_file() and dist_assets.is_dir() and any(dist_assets.iterdir())
    checks.append(CheckItem(
        id="web_dist", category="deps", label="网页前端构建产物（web/dist）",
        level="required", status="ok" if frontend_ok else "fail",
        detail="已构建 web/dist/index.html" if frontend_ok else "尚未构建前端页面",
        fix="" if frontend_ok else "运行 .\\setup.ps1 或 npm.cmd --prefix web ci && npm.cmd --prefix web run build",
    ))

    manga_missing = [m for m in ("cv2", "numpy", "pypdfium2", "PIL") if not mod_status[m]]
    manga_py_ok = not manga_missing
    checks.append(CheckItem(
        id="py_manga", category="deps", label="漫画 Python 依赖（可选）",
        level="optional", status="ok" if manga_py_ok else "info",
        detail="OpenCV / NumPy / pypdfium2 / Pillow 已安装" if manga_py_ok else f"未安装：{', '.join(manga_missing)}",
        fix="" if manga_py_ok else "如需漫画功能，运行 .\\setup.ps1 -WithManga 或 python -m pip install -r requirements-manga.txt",
    ))

    manga_ocr_ok = (root / "manga_ocr/node_modules/tesseract.js/package.json").is_file()
    checks.append(CheckItem(
        id="manga_ocr", category="deps", label="漫画 OCR 依赖（manga_ocr，可选）",
        level="optional", status="ok" if manga_ocr_ok else "info",
        detail="tesseract.js 已就绪" if manga_ocr_ok else "尚未安装 manga_ocr/node_modules",
        fix="" if manga_ocr_ok else "如需漫画功能，运行 .\\setup.ps1 -WithManga 或 npm.cmd --prefix manga_ocr ci",
    ))

    # 6. Local models & binaries
    whisper_ok, whisper_detail = _check_whisper_dir(cache / "models/faster-whisper-small")
    checks.append(CheckItem(
        id="model_whisper", category="models", label="主转写模型（faster-whisper-small）",
        level="recommended", status="ok" if whisper_ok else "warn",
        detail=whisper_detail if whisper_ok else "本地未缓存（首次转写将尝试联网下载）",
        fix="" if whisper_ok else "运行 .\\download-models.ps1 --only whisper，或手动下载 Systran/faster-whisper-small 到 data/cache/models/faster-whisper-small/",
    ))

    turbo_ok, turbo_detail = _check_whisper_dir(cache / "models/faster-whisper-large-v3-turbo")
    checks.append(CheckItem(
        id="model_whisper_turbo", category="models", label="高精度转写模型（Whisper large-v3-turbo，可选）",
        level="optional", status="ok" if turbo_ok else "info",
        detail=turbo_detail if turbo_ok else "未下载（可选高精度档位，不影响默认 small 转写）",
        fix="" if turbo_ok else "如需高精度多人综艺/方言转写，运行 .\\download-models.ps1 --only whisper-turbo",
    ))

    vocal_sep_path = cache / "models/vocal-sep/UVR-MDX-NET-Voc_FT.onnx"
    vocal_sep_file_ok = vocal_sep_path.is_file() and vocal_sep_path.stat().st_size > 10 * 1024 * 1024
    vocal_sep_ort_ok = mod_status["onnxruntime"]
    if vocal_sep_file_ok and vocal_sep_ort_ok:
        vsep_status = "ok"
        vsep_detail = f"已就绪（{vocal_sep_path.name}，{vocal_sep_path.stat().st_size / (1024 * 1024):.1f} MB）"
        vsep_fix = ""
    elif vocal_sep_file_ok and not vocal_sep_ort_ok:
        vsep_status = "warn"
        vsep_detail = "已放置人声分离 ONNX 模型，但缺少 onnxruntime"
        vsep_fix = "安装 onnxruntime 或完整依赖（asr-libs）后可启用 Live 离线人声分离。"
    else:
        vsep_status = "info"
        vsep_detail = "未安装（Live 演出可选按需下载）"
        vsep_fix = "如需在 Live 转写前离线分离伴奏与人声，运行 .\\download-models.ps1 --only vocal-sep"
    checks.append(CheckItem(
        id="model_vocal_sep", category="models", label="Live 人声分离模型（UVR-MDX-NET-Voc_FT，可选）",
        level="optional", status=vsep_status, detail=vsep_detail, fix=vsep_fix,
    ))

    kotoba_ok, kotoba_detail = _check_whisper_dir(cache / "models/kotoba-whisper-v2.0-faster")
    checks.append(CheckItem(
        id="model_kotoba", category="models", label="空档与对白复识模型（Kotoba v2.0）",
        level="recommended", status="ok" if kotoba_ok else "warn",
        detail=kotoba_detail if kotoba_ok else "本地未缓存（空档复识将尝试联网下载）",
        fix="" if kotoba_ok else "运行 .\\download-models.ps1 --only kotoba，或手动下载 kotoba-tech/kotoba-whisper-v2.0-faster 到 data/cache/models/kotoba-whisper-v2.0-faster/",
    ))

    llama_name = "llama-server.exe" if os.name == "nt" else "llama-server"
    llama_bin = cache / "local-translation/llama" / llama_name
    llama_ok = llama_bin.is_file()
    checks.append(CheckItem(
        id="llama_server", category="models", label="本地翻译引擎（llama-server）",
        level="recommended", status="ok" if llama_ok else "warn",
        detail=f"已就绪（{llama_bin}）" if llama_ok else f"未找到 {llama_bin}",
        fix="" if llama_ok else "运行 .\\download-models.ps1 --only llama，或从 https://github.com/ggml-org/llama.cpp/releases 解压到 data/cache/local-translation/llama/",
    ))

    hymt_ok, hymt_detail = _check_gguf(cache / "models" / MODEL_FILE)
    checks.append(CheckItem(
        id="model_hymt", category="models", label="本地翻译模型（HY-MT1.5-1.8B Q4）",
        level="recommended", status="ok" if hymt_ok else "warn",
        detail=hymt_detail,
        fix="" if hymt_ok else f"运行 .\\download-models.ps1 --only hymt，或从 https://huggingface.co/tencent/HY-MT1.5-1.8B-GGUF 保存为 data/cache/models/{MODEL_FILE}",
    ))

    overlap_path = cache / "models/pyannote-segmentation-3.0/model.int8.onnx"
    overlap_file_ok = overlap_path.is_file()
    overlap_ort_ok = mod_status["onnxruntime"]
    if overlap_file_ok and overlap_ort_ok:
        overlap_status, overlap_detail, overlap_fix = "ok", f"已就绪（{overlap_path.stat().st_size / (1024 * 1024):.1f} MB）", ""
    elif overlap_file_ok and not overlap_ort_ok:
        overlap_status = "warn"
        overlap_detail = "已放置 pyannote ONNX 模型，但缺少 onnxruntime"
        overlap_fix = "安装 onnxruntime 或完整依赖后可启用叠话检测。"
    else:
        overlap_status = "info"
        overlap_detail = "未配置（可选功能，不影响主流程）"
        overlap_fix = "如需叠话检测，可运行 .\\download-models.ps1 --only pyannote"
    checks.append(CheckItem(
        id="model_overlap", category="models", label="叠话检测模型（pyannote 3.0，可选）",
        level="optional", status=overlap_status, detail=overlap_detail, fix=overlap_fix,
    ))

    tess_dir = cache / "manga/tessdata"
    missing_tess = [name for name in ("jpn.traineddata", "jpn_vert.traineddata") if not (tess_dir / name).is_file()]
    tess_ok = not missing_tess
    checks.append(CheckItem(
        id="manga_tessdata", category="models", label="漫画日语 OCR 语言包（可选）",
        level="optional", status="ok" if tess_ok else "info",
        detail="jpn.traineddata 与 jpn_vert.traineddata 已就绪" if tess_ok else f"未放置：{', '.join(missing_tess)}",
        fix="" if tess_ok else "运行 .\\download-models.ps1 --only tessdata，或从 https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0 放入 data/cache/manga/tessdata/",
    ))

    # 7. GPU / CUDA & system fonts
    nvidia_smi = which("nvidia-smi")
    gpu_name = ""
    if nvidia_smi:
        g_code, g_out, _ = runner([nvidia_smi, "--query-gpu=name", "--format=csv,noheader"], None, 8)
        if g_code == 0 and g_out:
            gpu_name = g_out.splitlines()[0].strip()

    recheck_cuda = runtime.get("recheck_device") == "cuda"
    cuda_dll_dir = cache / "cuda-runtime"
    has_cuda_dlls = cuda_dll_dir.is_dir() and any(cuda_dll_dir.glob("*.dll"))
    if recheck_cuda:
        if gpu_name and has_cuda_dlls:
            gpu_status, gpu_detail, gpu_fix = "ok", f"已启用 CUDA 复识（{gpu_name}，检测到 cuda-runtime DLL）", ""
        elif gpu_name:
            gpu_status = "info"
            gpu_detail = f"已启用 CUDA 复识（{gpu_name}，依赖系统 CUDA/cuDNN 环境；失败时自动回退 CPU）"
            gpu_fix = ""
        else:
            gpu_status = "warn"
            gpu_detail = "runtime.json 配置了 recheck_device=cuda，但未检测到 NVIDIA GPU（运行时会回退 CPU）"
            gpu_fix = "如本机无 NVIDIA 显卡，可将 data/cache/runtime.json 中的 recheck_device 改为 cpu 或移除。"
    elif gpu_name:
        gpu_status = "info"
        gpu_detail = f"检测到 GPU：{gpu_name}（当前空档复识默认 CPU，本地翻译默认 auto）"
        gpu_fix = '如需 GPU 加速空档复识，可在 runtime.json 加入 "recheck_device": "cuda" 并准备 CUDA/cuDNN 运行库。'
    else:
        gpu_status = "info"
        gpu_detail = "未检测到 NVIDIA GPU（转写与复识将使用 CPU 模式）"
        gpu_fix = '若本地翻译启动异常，可在 runtime.json 加入 "local_translation_gpu_layers": "0"。'
    checks.append(CheckItem(
        id="gpu_cuda", category="runtime", label="GPU / 加速配置",
        level="optional", status=gpu_status, detail=gpu_detail, fix=gpu_fix,
    ))

    fonts = _find_fonts(font_dirs)
    checks.append(CheckItem(
        id="fonts", category="runtime", label="本机中文字体（分享视频 / 漫画嵌字）",
        level="recommended", status="ok" if fonts else "warn",
        detail=f"检测到：{', '.join(fonts)}" if fonts else "未检测到常见中文字体（微软雅黑 / Noto Sans SC / 黑体）",
        fix="" if fonts else "建议安装思源黑体（Noto Sans SC）以获得更好的漫画嵌字与字幕效果。",
    ))

    ready = {
        "subtitle_web": py_ok and ffmpeg_ok and asr_py_ok and web_py_ok and frontend_ok,
        "subtitle_offline_translate": py_ok and ffmpeg_ok and asr_py_ok and web_py_ok and frontend_ok and llama_ok and hymt_ok,
        "share_video": py_ok and ffmpeg_ok and libx264_ok and web_py_ok and frontend_ok and bool(fonts),
        "manga": py_ok and web_py_ok and frontend_ok and manga_py_ok and node_ok and manga_ocr_ok and llama_ok and hymt_ok and tess_ok,
    }
    summary = {
        "ok": sum(1 for item in checks if item.status == "ok"),
        "warn": sum(1 for item in checks if item.status == "warn"),
        "fail": sum(1 for item in checks if item.status == "fail"),
        "info": sum(1 for item in checks if item.status == "info"),
    }
    return {
        "root": str(root),
        "runtime_path": str(runtime_path),
        "resolved": {
            "python": python_exe,
            "ffmpeg": ffmpeg_exe,
            "node": node_exe,
            "npm": npm_exe,
        },
        "summary": summary,
        "ready": ready,
        "checks": [asdict(item) for item in checks],
    }


def format_report(report: dict) -> str:
    categories = [
        ("core", "1. 基础运行环境"),
        ("deps", "2. 依赖与前端构建"),
        ("models", "3. 本地模型与语言包"),
        ("runtime", "4. 硬件加速与字体"),
    ]
    badge = {"ok": "[OK]  ", "warn": "[WARN]", "fail": "[FAIL]", "info": "[INFO]"}
    lines = [f"烤肉工坊环境体检（{report['root']}）", "=" * 56]
    by_cat: dict[str, list[dict]] = {}
    for item in report["checks"]:
        by_cat.setdefault(item["category"], []).append(item)
    for cat_key, cat_title in categories:
        items = by_cat.get(cat_key, [])
        if not items:
            continue
        lines.append(f"\n{cat_title}")
        for item in items:
            lines.append(f"  {badge[item['status']]} {item['label']}：{item['detail']}")
            if item["fix"] and item["status"] in ("fail", "warn"):
                lines.append(f"         -> 建议：{item['fix']}")

    ready = report["ready"]
    mark = lambda ok: "就绪" if ok else "未就绪"
    lines.extend([
        "\n能力就绪摘要",
        "-" * 56,
        f"  字幕工作台（转写 / 校对 / 导出） : {mark(ready['subtitle_web'])}",
        f"  本地离线自动翻译（Hy-MT）        : {mark(ready['subtitle_offline_translate'])}",
        f"  音频分享视频（720p H.264 MP4）   : {mark(ready['share_video'])}",
        f"  漫画汉化工作台（PDF / OCR / 嵌字）: {mark(ready['manga'])}",
    ])
    summary = report["summary"]
    lines.append(
        f"\n统计：OK {summary['ok']} | WARN {summary['warn']} | FAIL {summary['fail']} | INFO {summary['info']}"
    )
    if summary["fail"] == 0 and summary["warn"] == 0:
        lines.append("全部核心与推荐项已就绪，可运行 .\\start-web.ps1 启动工作台。")
    elif summary["fail"] == 0:
        lines.append("基础工作台已可启动（.\\start-web.ps1），可按上方 [WARN] 提示补齐本地模型或组件。")
    else:
        lines.append("存在 [FAIL] 阻塞项，请先运行 .\\setup.ps1 或按上方建议修复后再启动。")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查烤肉工坊本机运行环境、依赖与离线模型。")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent, help="项目根目录")
    parser.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON 格式体检结果")
    parser.add_argument("--strict", action="store_true", help="存在 FAIL 或 WARN 时返回非零退出码")
    args = parser.parse_args(argv)

    report = run_diagnostics(args.root)
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_report(report))

    if report["summary"]["fail"] > 0:
        return 1
    if args.strict and report["summary"]["warn"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
