"""Download and verify offline models and binaries for Yakiniku Studio (stdlib-only)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tarfile
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import zipfile


DEFAULT_HF_ENDPOINT = "https://huggingface.co"
LLAMA_RELEASES_PAGE = "https://github.com/ggml-org/llama.cpp/releases"
LLAMA_RELEASES_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases"
PYANNOTE_ARCHIVE_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
)
TESSDATA_BASE_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0"
USER_AGENT = "yakiniku-studio-downloader/1.0"

WHISPER_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
WHISPER_TURBO_REPO = "deepdml/faster-whisper-large-v3-turbo-ct2"
WHISPER_TURBO_FILES = ("config.json", "model.bin", "preprocessor_config.json", "tokenizer.json", "vocabulary.json")
KOTOBA_FILES = ("config.json", "model.bin", "preprocessor_config.json", "tokenizer.json", "vocabulary.json")
HYMT_FILE = "HY-MT1.5-1.8B-Q4_K_M.gguf"
TESSDATA_FILES = ("jpn.traineddata", "jpn_vert.traineddata")
VOCAL_SEP_FILE = "UVR-MDX-NET-Voc_FT.onnx"
VOCAL_SEP_HF_REPO = "aaatmy/uvr-mdx-net-onnx"
VOCAL_SEP_FALLBACK_URL = (
    "https://github.com/TRvlvr/model_repo/releases/download/"
    "all_public_uvr_models/UVR-MDX-NET-Voc_FT.onnx"
)

ALL_COMPONENTS = ("whisper", "whisper-turbo", "kotoba", "hymt", "llama", "tessdata", "pyannote", "vocal-sep")
PROFILES = {
    "subtitle": ("whisper", "kotoba", "hymt", "llama"),
    "manga": ("hymt", "llama", "tessdata"),
    "all": ("whisper", "kotoba", "hymt", "llama", "tessdata", "pyannote"),
}


def hf_file_url(endpoint: str, repo_id: str, filename: str) -> str:
    base = endpoint.rstrip("/")
    return f"{base}/{repo_id}/resolve/main/{filename}"


def select_llama_asset(release_payload: dict | list, backend: str = "vulkan") -> tuple[str, str]:
    """Select the Windows x64 llama.cpp archive asset (name, download_url) from GitHub release JSON."""
    releases = release_payload if isinstance(release_payload, list) else [release_payload]
    wanted = "vulkan" if backend in ("auto", "vulkan") else "cpu"
    preferred = [f"bin-win-{wanted}-x64.zip"]
    if backend == "auto":
        preferred.append("bin-win-cpu-x64.zip")

    for release in releases:
        assets = (release or {}).get("assets") or []
        for suffix in preferred:
            for asset in assets:
                name = str(asset.get("name") or "")
                url = str(asset.get("browser_download_url") or "")
                if name.lower().endswith(suffix) and not name.lower().startswith("cudart-") and url:
                    return name, url
    raise RuntimeError(f"未在 llama.cpp 最新版本中找到 Windows x64（{wanted}）压缩包。")


def fetch_json(url: str, *, timeout: int = 20) -> dict:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, headers=headers)
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def resolve_llama_via_releases_page(backend: str = "vulkan", *, timeout: int = 20) -> tuple[str, str]:
    """Resolve latest llama.cpp Windows x64 archive from github.com release HTML (avoids API rate limits and non-binary tags)."""
    def _read_text(url: str) -> str:
        req = Request(url, headers={"User-Agent": USER_AGENT})
        with urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="ignore")

    releases_html = _read_text(LLAMA_RELEASES_PAGE)
    tags = list(dict.fromkeys(re.findall(r"/ggml-org/llama\.cpp/releases/tag/([A-Za-z0-9._-]+)", releases_html)))
    wanted = "vulkan" if backend in ("auto", "vulkan") else "cpu"
    suffixes = [f"bin-win-{wanted}-x64.zip"]
    if backend == "auto":
        suffixes.append("bin-win-cpu-x64.zip")

    for tag in tags[:6]:
        assets_html = _read_text(f"{LLAMA_RELEASES_PAGE}/expanded_assets/{tag}")
        rel_paths = list(dict.fromkeys(re.findall(r"/ggml-org/llama\.cpp/releases/download/[A-Za-z0-9._/-]+\.zip", assets_html)))
        for suffix in suffixes:
            for rel_path in rel_paths:
                name = Path(rel_path).name
                if name.lower().endswith(suffix) and not name.lower().startswith("cudart-"):
                    return name, f"https://github.com{rel_path}"
    raise RuntimeError(f"未在 llama.cpp 最近发布版本中找到 Windows x64（{wanted}）压缩包。")


def download_file(
    url: str,
    destination: Path,
    *,
    force: bool = False,
    timeout: int = 60,
    progress: Callable[[int, int | None], None] | None = None,
) -> Path:
    """Download URL to destination using a .part file with HTTP Range resume and atomic rename."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and destination.stat().st_size > 0 and not force:
        return destination

    part = destination.with_name(destination.name + ".part")
    existing = part.stat().st_size if (part.is_file() and not force) else 0
    headers = {"User-Agent": USER_AGENT}
    if existing > 0:
        headers["Range"] = f"bytes={existing}-"

    req = Request(url, headers=headers)
    try:
        resp = urlopen(req, timeout=timeout)
    except HTTPError as exc:
        if exc.code == 416 and existing > 0:
            # Server rejected range (likely stale/oversized .part); restart cleanly.
            part.unlink(missing_ok=True)
            existing = 0
            resp = urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=timeout)
        else:
            raise

    with resp:
        status = getattr(resp, "status", 200)
        mode = "ab" if (existing > 0 and status == 206) else "wb"
        written = existing if mode == "ab" else 0
        content_len = resp.headers.get("Content-Length")
        total = (written + int(content_len)) if (content_len and content_len.isdigit()) else None

        with part.open(mode) as handle:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                handle.write(chunk)
                written += len(chunk)
                if progress:
                    progress(written, total)

    os.replace(part, destination)
    return destination


def _is_valid_gguf(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size < 1024:
        return False
    with path.open("rb") as handle:
        return handle.read(4) == b"GGUF"


def _extract_llama_zip(archive: Path, target_dir: Path) -> list[str]:
    target_dir.mkdir(parents=True, exist_ok=True)
    extracted: list[str] = []
    with zipfile.ZipFile(archive, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = Path(info.filename).name
            lower = name.lower()
            if not (lower == "llama-server.exe" or lower.endswith(".dll") or lower.startswith("license")):
                continue
            dest = target_dir / name
            with zf.open(info, "r") as src, dest.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(name)
    if not (target_dir / "llama-server.exe").is_file():
        raise RuntimeError(f"压缩包 {archive.name} 中未找到 llama-server.exe。")
    return extracted


def _extract_pyannote_tar(archive: Path, target_file: Path) -> Path:
    target_file.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:bz2") as tf:
        for member in tf.getmembers():
            if member.isfile() and Path(member.name).name == "model.int8.onnx":
                extracted = tf.extractfile(member)
                if extracted is None:
                    continue
                tmp = target_file.with_name(target_file.name + ".part")
                with extracted, tmp.open("wb") as dst:
                    shutil.copyfileobj(extracted, dst)
                os.replace(tmp, target_file)
                return target_file
    raise RuntimeError(f"压缩包 {archive.name} 中未找到 model.int8.onnx。")


def resolve_components(profile: str, only: str | None) -> list[str]:
    if only:
        chosen = [item.strip().lower() for item in only.split(",") if item.strip()]
        invalid = [item for item in chosen if item not in ALL_COMPONENTS]
        if invalid:
            raise ValueError(f"未知模型组件：{', '.join(invalid)}。可选：{', '.join(ALL_COMPONENTS)}")
        return list(dict.fromkeys(chosen))
    if profile not in PROFILES:
        raise ValueError(f"未知方案：{profile}。可选：{', '.join(PROFILES)}")
    return list(PROFILES[profile])


def build_plan(
    root: Path,
    components: list[str],
    *,
    hf_endpoint: str = DEFAULT_HF_ENDPOINT,
    llama_backend: str = "vulkan",
    llama_url: str | None = None,
    json_fetcher: Callable[[str], dict] | None = None,
    redirect_resolver: Callable[[str], tuple[str, str]] = resolve_llama_via_releases_page,
) -> list[dict]:
    cache = Path(root).resolve() / "data/cache"
    plan: list[dict] = []

    if "whisper" in components:
        target = cache / "models/faster-whisper-small"
        present = all((target / f).is_file() for f in WHISPER_FILES)
        plan.append({
            "component": "whisper",
            "label": "主转写模型（faster-whisper-small）",
            "kind": "files",
            "target": str(target),
            "present": present,
            "items": [
                {"url": hf_file_url(hf_endpoint, "Systran/faster-whisper-small", name), "dest": str(target / name)}
                for name in WHISPER_FILES
            ],
        })

    if "whisper-turbo" in components:
        target = cache / "models/faster-whisper-large-v3-turbo"
        present = all((target / f).is_file() for f in WHISPER_TURBO_FILES)
        plan.append({
            "component": "whisper-turbo",
            "label": "高精度转写模型（Whisper large-v3-turbo）",
            "kind": "files",
            "target": str(target),
            "present": present,
            "items": [
                {"url": hf_file_url(hf_endpoint, WHISPER_TURBO_REPO, name), "dest": str(target / name)}
                for name in WHISPER_TURBO_FILES
            ],
        })

    if "kotoba" in components:
        target = cache / "models/kotoba-whisper-v2.0-faster"
        present = all((target / f).is_file() for f in KOTOBA_FILES)
        plan.append({
            "component": "kotoba",
            "label": "空档与对白复识模型（Kotoba v2.0）",
            "kind": "files",
            "target": str(target),
            "present": present,
            "items": [
                {"url": hf_file_url(hf_endpoint, "kotoba-tech/kotoba-whisper-v2.0-faster", name), "dest": str(target / name)}
                for name in KOTOBA_FILES
            ],
        })

    if "hymt" in components:
        target = cache / "models" / HYMT_FILE
        plan.append({
            "component": "hymt",
            "label": "本地翻译模型（HY-MT1.5-1.8B Q4_K_M）",
            "kind": "gguf",
            "target": str(target),
            "present": _is_valid_gguf(target),
            "items": [
                {"url": hf_file_url(hf_endpoint, "tencent/HY-MT1.5-1.8B-GGUF", HYMT_FILE), "dest": str(target)}
            ],
        })

    if "llama" in components:
        target = cache / "local-translation/llama"
        present = (target / "llama-server.exe").is_file()
        resolved_url = llama_url
        asset_name = Path(llama_url).name if llama_url else ""
        if not resolved_url and not present:
            if json_fetcher is not None:
                try:
                    release = json_fetcher(LLAMA_RELEASES_API)
                    asset_name, resolved_url = select_llama_asset(release, llama_backend)
                except (URLError, HTTPError, OSError, RuntimeError) as exc:
                    resolved_url = f"<自动获取最新 release 失败：{exc}>"
            else:
                try:
                    asset_name, resolved_url = redirect_resolver(llama_backend)
                except (URLError, HTTPError, OSError, RuntimeError):
                    try:
                        release = fetch_json(LLAMA_RELEASES_API)
                        asset_name, resolved_url = select_llama_asset(release, llama_backend)
                    except (URLError, HTTPError, OSError, RuntimeError) as exc:
                        resolved_url = f"<自动获取最新 release 失败：{exc}>"
        elif not resolved_url and present:
            resolved_url = f"<已就绪，重装时将查询 {LLAMA_RELEASES_API}>"
        plan.append({
            "component": "llama",
            "label": f"本地翻译引擎 llama.cpp（{llama_backend}）",
            "kind": "llama_zip",
            "target": str(target),
            "present": present,
            "items": [{"url": resolved_url, "dest": str(target / (asset_name or "llama-win.zip"))}],
        })

    if "tessdata" in components:
        target = cache / "manga/tessdata"
        present = all((target / f).is_file() for f in TESSDATA_FILES)
        plan.append({
            "component": "tessdata",
            "label": "漫画日语 OCR 语言包（Tesseract 4.1.0）",
            "kind": "files",
            "target": str(target),
            "present": present,
            "items": [
                {"url": f"{TESSDATA_BASE_URL}/{name}", "dest": str(target / name)}
                for name in TESSDATA_FILES
            ],
        })

    if "pyannote" in components:
        target = cache / "models/pyannote-segmentation-3.0/model.int8.onnx"
        plan.append({
            "component": "pyannote",
            "label": "叠话检测模型（pyannote 3.0 ONNX）",
            "kind": "pyannote_tar",
            "target": str(target),
            "present": target.is_file() and target.stat().st_size > 1024,
            "items": [{"url": PYANNOTE_ARCHIVE_URL, "dest": str(target)}],
        })

    if "vocal-sep" in components:
        target = cache / "models/vocal-sep" / VOCAL_SEP_FILE
        plan.append({
            "component": "vocal-sep",
            "label": "Live 人声分离模型（UVR-MDX-NET-Voc_FT ONNX）",
            "kind": "files",
            "target": str(target),
            "present": target.is_file() and target.stat().st_size > 10 * 1024 * 1024,
            "items": [{
                "url": hf_file_url(hf_endpoint, VOCAL_SEP_HF_REPO, VOCAL_SEP_FILE),
                "fallback_urls": [VOCAL_SEP_FALLBACK_URL],
                "dest": str(target),
            }],
        })

    return plan


def execute_plan(
    plan: list[dict],
    *,
    force: bool = False,
    dry_run: bool = False,
    downloader: Callable[..., Path] = download_file,
    printer: Callable[[str], None] = print,
) -> list[dict]:
    results: list[dict] = []
    for entry in plan:
        comp = entry["component"]
        if entry["present"] and not force:
            printer(f"[SKIP] {entry['label']} 已存在：{entry['target']}")
            results.append({"component": comp, "status": "skipped", "target": entry["target"]})
            continue
        if dry_run:
            printer(f"[PLAN] {entry['label']} -> {entry['target']}")
            for item in entry["items"]:
                printer(f"       URL: {item['url']}")
            results.append({"component": comp, "status": "planned", "target": entry["target"]})
            continue

        printer(f"[GET]  {entry['label']} -> {entry['target']}")
        kind = entry["kind"]
        if kind in ("files", "gguf"):
            for item in entry["items"]:
                dest = Path(item["dest"])
                printer(f"       下载 {dest.name} ...")
                urls = [item["url"], *item.get("fallback_urls", [])]
                last_exc: Exception | None = None
                for idx, candidate_url in enumerate(urls):
                    try:
                        if idx > 0:
                            printer(f"       主源失败，尝试备用源：{candidate_url}")
                        downloader(candidate_url, dest, force=force)
                        last_exc = None
                        break
                    except (HTTPError, URLError, OSError, RuntimeError) as exc:
                        last_exc = exc
                if last_exc is not None:
                    raise last_exc
            if kind == "gguf":
                target_path = Path(entry["target"])
                if not _is_valid_gguf(target_path):
                    raise RuntimeError(f"下载后的 {target_path.name} 不是有效的 GGUF 模型，请重试或检查镜像。")
        elif kind == "llama_zip":
            url = entry["items"][0]["url"]
            if not url.startswith(("http://", "https://")):
                raise RuntimeError(f"无法下载 llama.cpp：{url}")
            target_dir = Path(entry["target"])
            archive_path = target_dir / ".download-llama.zip"
            try:
                downloader(url, archive_path, force=True)
                extracted = _extract_llama_zip(archive_path, target_dir)
                printer(f"       已解压 {len(extracted)} 个文件到 {target_dir}")
            finally:
                archive_path.unlink(missing_ok=True)
        elif kind == "pyannote_tar":
            target_file = Path(entry["target"])
            archive_path = target_file.parent / ".download-pyannote.tar.bz2"
            try:
                downloader(entry["items"][0]["url"], archive_path, force=True)
                _extract_pyannote_tar(archive_path, target_file)
            finally:
                archive_path.unlink(missing_ok=True)
        results.append({"component": comp, "status": "downloaded", "target": entry["target"]})
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="下载并校验烤肉工坊所需的本地离线模型与运行组件。")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent, help="项目根目录")
    parser.add_argument("--profile", choices=tuple(PROFILES.keys()), default="subtitle", help="下载方案（subtitle / manga / all）")
    parser.add_argument("--only", help=f"仅下载指定组件（逗号分隔：{', '.join(ALL_COMPONENTS)}）")
    parser.add_argument(
        "--hf-endpoint",
        default=os.environ.get("HF_ENDPOINT") or DEFAULT_HF_ENDPOINT,
        help="HuggingFace 地址（国内可指定 https://hf-mirror.com 或设置 HF_ENDPOINT）",
    )
    parser.add_argument("--llama-backend", choices=("vulkan", "cpu", "auto"), default="vulkan", help="llama.cpp Windows 后端")
    parser.add_argument("--llama-url", help="手动指定 llama.cpp Windows 压缩包下载地址")
    parser.add_argument("--force", action="store_true", help="即使本地已存在也重新下载")
    parser.add_argument("--dry-run", action="store_true", help="仅预览下载计划与链接，不实际下载")
    args = parser.parse_args(argv)

    try:
        components = resolve_components(args.profile, args.only)
        plan = build_plan(
            args.root,
            components,
            hf_endpoint=args.hf_endpoint,
            llama_backend=args.llama_backend,
            llama_url=args.llama_url,
        )
        execute_plan(plan, force=args.force, dry_run=args.dry_run)
    except (ValueError, RuntimeError, HTTPError, URLError, OSError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
