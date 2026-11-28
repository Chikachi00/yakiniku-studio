"""FastAPI routes for the local manga proofreading workbench."""

from concurrent.futures import ThreadPoolExecutor
import copy
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
from io import BytesIO
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import RLock
from time import time_ns
import traceback
from types import SimpleNamespace
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import Body, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StrictInt

from glossary import glossary_tsv, merge_terms, parse_glossary, read_glossary, series_terms
from glossary_store import manga_term_hints
import cloud_translation
import env_doctor
import local_translation
import subtitles
import term_discovery
from web_jobs import append_log, job_diagnostics, tail_lines


MAX_PDF_BYTES = 150 * 1024 * 1024
IMAGE_KINDS = {"original", "clean", "translated", "reference"}


class NewMangaProject(BaseModel):
    ja_pdf: str = Field(min_length=1, max_length=64)
    zh_pdf: str | None = Field(default=None, max_length=64)
    name: str = Field(default="", max_length=120)
    start_page: int = Field(default=1, ge=1, le=500)
    end_page: int | None = Field(default=None, ge=1, le=500)
    direction: Literal["auto", "vertical", "horizontal"] = "auto"
    glossary_text: str = Field(default="", max_length=50000)
    glossary_id: str | None = Field(default=None, max_length=32)


class MangaGlossaryPatch(BaseModel):
    glossary_text: str = Field(default="", max_length=50000)
    glossary_id: str | None = Field(default=None, max_length=32)


class MangaConfirmCleanPatch(BaseModel):
    revision: str = Field(min_length=1, max_length=128)


class MangaRegionReplaceItem(BaseModel):
    page_index: StrictInt = Field(ge=1, le=500)
    region_id: str = Field(min_length=1, max_length=24)
    ja: str | None = Field(default=None, max_length=4000)
    zh: str | None = Field(default=None, max_length=4000)


class MangaBatchReplacePatch(BaseModel):
    revision: str = Field(min_length=1, max_length=128)
    updates: list[MangaRegionReplaceItem] = Field(min_length=1, max_length=500)


class MangaRegionPatch(BaseModel):
    revision: str = Field(min_length=1, max_length=128)
    ja: str | None = Field(default=None, max_length=4000)
    zh: str | None = Field(default=None, max_length=4000)
    enabled: bool | None = None
    direction: Literal["vertical", "horizontal"] | None = None
    note: str | None = Field(default=None, max_length=1000)
    reviewed: bool | None = None
    style_preset: str | None = Field(default=None, max_length=32)
    font_scale: float | None = Field(default=None, ge=0.6, le=1.6)


class MangaMaskStroke(BaseModel):
    mode: Literal["erase", "keep"]
    radius: float = Field(ge=1, le=120)
    points: list[tuple[float, float]] = Field(min_length=1, max_length=2000)


class MangaMaskPatch(BaseModel):
    revision: str = Field(min_length=1, max_length=128)
    strokes: list[MangaMaskStroke] = Field(min_length=1, max_length=200)


class MangaRegionRecognizeRequest(BaseModel):
    revision: str = Field(min_length=1, max_length=128)
    ocr: bool = True
    translate: bool = True
    direction: Literal["vertical", "horizontal"] | None = None
    ja_override: str | None = Field(default=None, max_length=4000)
    provider: Literal["local", "cloud"] = "local"


class MangaDrawPatch(BaseModel):
    revision: str = Field(min_length=1, max_length=128)
    action: Literal["add", "redraw", "split"]
    region_id: str | None = Field(default=None, max_length=24)
    boxes: list[tuple[StrictInt, StrictInt, StrictInt, StrictInt]] = Field(min_length=1, max_length=2)
    ink: Literal["dark", "light"] = "dark"


class MangaMovePatch(BaseModel):
    revision: str = Field(min_length=1, max_length=128)
    action: Literal["move"]
    region_id: str = Field(min_length=1, max_length=24)
    position: StrictInt = Field(ge=1, le=999)


class MangaDeletePatch(BaseModel):
    revision: str = Field(min_length=1, max_length=128)
    action: Literal["delete"]
    region_id: str = Field(min_length=1, max_length=24)


class MangaStylePatch(BaseModel):
    revision: str = Field(min_length=1, max_length=128)
    font: str = Field(min_length=1, max_length=40)
    font_size: StrictInt | None = Field(default=None, ge=14, le=120)
    fill: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    outline: Literal["auto", "always", "off"]
    outline_color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class MangaProjectRename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class MangaTermEntry(BaseModel):
    ja: str = Field(min_length=1, max_length=120)
    zh: str = Field(min_length=1, max_length=120)
    aliases: list[str] = Field(default_factory=list, max_length=12)


class MangaApplyDiscoveredTerms(BaseModel):
    terms: list[MangaTermEntry] = Field(min_length=1, max_length=60)


def _pdf_id(name):
    return hashlib.sha256(f"manga-pdf/{name}".encode("utf-8")).hexdigest()[:16]


def _safe_pdf_name(raw_name):
    base = Path(raw_name or "manga.pdf").name
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", base).strip(" .")
    if not cleaned:
        cleaned = "manga"
    if not cleaned.lower().endswith(".pdf"):
        cleaned += ".pdf"
    return cleaned[:120]


def _public_job(job):
    return {
        "id": job["id"],
        "project": job["project"],
        "name": job["name"],
        "state": job["state"],
        "label": job["label"],
        "step": job["step"],
        "completed": job["completed"],
        "total": job["total"],
        "available": job["available"],
        "error": job.get("error", ""),
    }


def _load_manga_module():
    try:
        import manga
        return manga
    except ImportError as error:
        raise HTTPException(503, "缺少漫画处理依赖（OpenCV / Pillow / pypdfium2），请先安装 manga-libs。") from error


def register_manga_routes(app, root, cache, runtime, manga_output=None, glossary_store=None):
    root = Path(root).resolve()
    cache = Path(cache).resolve()
    manga_input = root / "data/input/manga"
    manga_output = Path(manga_output).resolve() if manga_output is not None else root / "data/output/manga"
    jobs_file = manga_output / ".manga-jobs.json"
    tessdata = cache / "manga/tessdata"
    node = env_doctor.resolve_runtime_executable(runtime.get("node"), "node")
    gpu_layers = str(runtime.get("local_translation_gpu_layers") or "auto")
    lock = RLock()
    recognize_lock = RLock()
    pool = ThreadPoolExecutor(max_workers=1)

    def _load_jobs():
        if not jobs_file.is_file():
            return {}
        try:
            raw = subtitles.read(jobs_file)
        except (OSError, ValueError):
            return {}
        loaded = {}
        for key, job in (raw.items() if isinstance(raw, dict) else ()):
            if not isinstance(job, dict) or not job.get("id"):
                continue
            if job.get("state") == "running":
                job = dict(job, state="interrupted", label="任务已中断", error="工作台重启导致上次导入中断，请重新导入。")
            loaded[key] = job
        return loaded

    jobs = _load_jobs()

    def _save_jobs():
        manga_output.mkdir(parents=True, exist_ok=True)
        subtitles.save(jobs_file, jobs)

    @lru_cache(maxsize=256)
    def _cached_pdf_info(path_str, size, mtime_ns):
        manga = _load_manga_module()
        pages = manga.pdf_page_count(path_str)
        return pages

    def _pdf_files():
        if not manga_input.is_dir():
            return {}
        items = {}
        for path in sorted(manga_input.iterdir(), key=lambda p: p.name.casefold()):
            if path.is_file() and path.suffix.lower() == ".pdf" and not path.name.startswith("."):
                items[_pdf_id(path.name)] = path
        return items

    def _pdf_list():
        entries = []
        for key, path in _pdf_files().items():
            stat = path.stat()
            pages = None
            try:
                pages = _cached_pdf_info(str(path), stat.st_size, stat.st_mtime_ns)
            except Exception:
                pages = None
            entries.append({
                "id": key,
                "name": path.name,
                "size": stat.st_size,
                "pages": pages,
            })
        return entries

    def _project_dirs():
        with lock:
            running_projects = {j["project"] for j in jobs.values() if j["state"] == "running"}
        if not manga_output.is_dir():
            return {}
        found = {}
        for child in sorted(manga_output.iterdir(), key=lambda p: p.name.casefold()):
            if not child.is_dir() or child.name.startswith(".") or child.name in running_projects:
                continue
            if child.name.endswith("-review") or child.name.endswith("-check") or child.name.endswith("-validation"):
                continue
            candidate = None
            if (child / "pages.json").is_file():
                candidate = child
            elif (child / "draft/pages.json").is_file():
                candidate = child / "draft"
            if candidate is None:
                continue
            try:
                data = subtitles.read(candidate / "pages.json")
            except (OSError, ValueError):
                continue
            if data.get("schema") != 1 or not isinstance(data.get("pages"), list):
                continue
            found[child.name] = candidate
        return found

    def _project_meta(slug, folder):
        meta_path = folder / "meta.json"
        meta = subtitles.read(meta_path) if meta_path.is_file() else {}
        if not isinstance(meta, dict):
            meta = {}
        title = str(meta.get("title") or slug)
        return dict(meta, title=title)

    def _read_status_and_queue(folder, project):
        manga = _load_manga_module()
        status_path = folder / "render-status.json"
        blocked = subtitles.read(status_path).get("blocked", []) if status_path.is_file() else []
        queue = manga.collect_review_items(project, blocked)
        return blocked, queue

    def _project_summary(slug, folder):
        project = subtitles.read(folder / "pages.json")
        meta = _project_meta(slug, folder)
        _, queue = _read_status_and_queue(folder, project)
        stat = (folder / "pages.json").stat()
        return {
            "id": slug,
            "name": meta["title"],
            "pages": len(project["pages"]),
            "summary": queue["summary"],
            "has_reference": any((folder / f"{i:03}/reference.png").is_file() for i in range(1, len(project["pages"]) + 1)),
            "updated_at": stat.st_mtime,
        }

    def _project_glossary(folder):
        gpath = folder / "glossary.tsv"
        if not gpath.is_file():
            return "", []
        try:
            text = read_glossary(gpath)
            return text, parse_glossary(text)
        except (OSError, ValueError):
            return "", []

    def _serialize_project(slug, folder):
        manga = _load_manga_module()
        project = subtitles.read(folder / "pages.json")
        meta = _project_meta(slug, folder)
        blocked, queue = _read_status_and_queue(folder, project)
        g_text, g_terms = _project_glossary(folder)
        pages = []
        for idx, page in enumerate(project["pages"], 1):
            pdir = folder / f"{idx:03}"
            pages.append({
                "index": idx,
                "file": page.get("file", f"{idx:03}.png"),
                "size": page.get("size", [0, 0]),
                "has_reference": (pdir / "reference.png").is_file(),
                "has_clean": (pdir / "clean.png").is_file(),
                "has_translated": (pdir / "translated.png").is_file(),
                "missing_layout_ids": page.get("missing_layout_ids", []),
                "regions": page.get("regions", []),
            })
        return {
            "id": slug,
            "name": meta["title"],
            "meta": meta,
            "style": manga.project_style(project),
            "revision": subtitles.fingerprint(project),
            "pages": pages,
            "blocked": blocked,
            "review_queue": queue,
            "glossary_tsv": g_text,
            "term_hints": manga_term_hints(project, g_terms),
        }

    def _resolve_project(project_id):
        folder = _project_dirs().get(project_id)
        if folder is None:
            raise HTTPException(404, "找不到这个漫画工程。")
        return folder

    def _merged_manga_glossary_tsv(glossary_text: str, glossary_id: str | None) -> str:
        local_terms = parse_glossary(glossary_text) if glossary_text.strip() else []
        shared_terms = []
        if glossary_id:
            if glossary_store is None:
                raise HTTPException(404, "通用术语库不可用。")
            try:
                shared_terms = glossary_store.get_terms(glossary_id)
            except KeyError as error:
                raise HTTPException(404, "找不到所选的通用术语库。") from error
        merged = merge_terms(local_terms, shared_terms) if (local_terms or shared_terms) else []
        return glossary_tsv(merged) if merged else ""

    def _run_manga_job(job_id, slug, ja_path, zh_path, body, merged_glossary):
        manga = _load_manga_module()
        out_dir = manga_output / slug

        def update(log_message=None, log_level="info", **patch):
            with lock:
                current = jobs[job_id]
                next_job = dict(current, **patch, updated_ns=time_ns())
                if log_message:
                    next_job["logs"] = append_log(next_job, log_message, level=log_level, step=next_job.get("step", 0))
                jobs[job_id] = next_job
                _save_jobs()

        try:
            with TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                ja_pages_dir = tmp_path / "ja"
                zh_pages_dir = tmp_path / "zh"
                update(step=1, completed=0, label="正在从 PDF 提取页面", log_message="开始阶段 1/4：提取 PDF 页面")
                ja_info = manga.extract_pdf_pages(
                    ja_path, ja_pages_dir,
                    start_page=body.start_page, end_page=body.end_page,
                )
                zh_info = None
                if zh_path is not None:
                    zh_info = manga.extract_pdf_pages(
                        zh_path, zh_pages_dir,
                        start_page=body.start_page, end_page=ja_info["end_page"],
                        page_sizes=ja_info["sizes"],
                    )
                glossary_path = None
                if merged_glossary:
                    glossary_path = tmp_path / "glossary.tsv"
                    glossary_path.write_text(merged_glossary + "\n", encoding="utf-8")

                def on_progress(step, label):
                    update(step=step, completed=max(1, step - 1), label=label, log_message=f"阶段 {step}/4：{label}")

                update(step=2, completed=1, label="正在检测气泡与识别日文", log_message="开始阶段 2/4：检测气泡与 OCR 识别")
                build_args = SimpleNamespace(
                    input=ja_pages_dir,
                    out=out_dir,
                    cache=cache,
                    tessdata=tessdata,
                    node=node,
                    gpu_layers=gpu_layers,
                    glossary=glossary_path,
                    direction=body.direction,
                    reference=zh_pages_dir if zh_path is not None else None,
                    review_layout=None,
                    font=manga.DEFAULT_FONT,
                    on_progress=on_progress,
                )
                manga.build(build_args)
                if glossary_path is not None:
                    shutil.copy2(glossary_path, out_dir / "glossary.tsv")
                update(step=4, completed=3, label="正在清字与嵌字渲染", log_message="开始阶段 4/4：清字与嵌字渲染")
                manga.render(out_dir, manga.DEFAULT_FONT)
                meta = {
                    "title": body.name.strip() or ja_path.stem,
                    "ja_pdf": ja_path.name,
                    "ja_sha256": ja_info["sha256"],
                    "zh_pdf": zh_path.name if zh_path is not None else None,
                    "zh_sha256": zh_info["sha256"] if zh_info is not None else None,
                    "start_page": ja_info["start_page"],
                    "end_page": ja_info["end_page"],
                    "total_pdf_pages": ja_info["total_pages"],
                    "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }
                subtitles.save(out_dir / "meta.json", meta)
            update(
                state="done", step=4, completed=4, label="漫画初稿已就绪",
                available=True, error="", error_tail=[], log_message="全部阶段完成，漫画初稿已就绪",
            )
        except Exception as error:
            if out_dir.exists() and not (out_dir / "pages.json").is_file():
                shutil.rmtree(out_dir, ignore_errors=True)
            msg = str(error) or "漫画处理出错，请检查 PDF 与本地模型。"
            update(
                state="error", label="导入失败", error=msg,
                error_tail=tail_lines(traceback.format_exc()),
                log_message=f"导入失败：{msg}", log_level="error",
            )

    @app.get("/api/manga/library")
    def manga_library():
        manga = _load_manga_module()
        with lock:
            projects = [_project_summary(slug, folder) for slug, folder in _project_dirs().items()]
            job_list = [_public_job(job) for job in reversed(list(jobs.values()))][:10]
        projects.sort(key=lambda item: item["updated_at"], reverse=True)
        binary, model = local_translation.installed_paths(cache)
        ready = (
            binary.is_file() and model.is_file()
            and (tessdata / "jpn.traineddata").is_file()
            and (tessdata / "jpn_vert.traineddata").is_file()
        )
        return {
            "projects": projects,
            "pdfs": _pdf_list(),
            "jobs": job_list,
            "ready": ready,
            "typefaces": [{"id": key, "label": value[0]} for key, value in manga.TYPEFACES.items()
                          if manga.typeface_path(key)],
            "recommended_style": manga.recommended_style(),
            "region_style_presets": [
                {"id": key, "label": value["label"]}
                for key, value in manga.REGION_STYLE_PRESETS.items()
            ],
        }

    @app.post("/api/manga/upload")
    async def upload_manga_pdf(request: Request, filename: str = Query(default="manga.pdf", max_length=160)):
        _load_manga_module()
        body = await request.body()
        if not body:
            raise HTTPException(422, "上传文件为空。")
        if len(body) > MAX_PDF_BYTES:
            raise HTTPException(413, "单个 PDF 文件不能超过 150 MB。")
        if not body.startswith(b"%PDF-"):
            raise HTTPException(422, "仅支持有效的 PDF 文件。")
        safe_name = _safe_pdf_name(filename)
        digest = hashlib.sha256(body).hexdigest()
        manga_input.mkdir(parents=True, exist_ok=True)
        target = manga_input / safe_name
        if target.is_file():
            if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                target = manga_input / f"{target.stem}-{digest[:6]}.pdf"
                target.write_bytes(body)
        else:
            target.write_bytes(body)
        stat = target.stat()
        try:
            pages = _cached_pdf_info(str(target), stat.st_size, stat.st_mtime_ns)
        except Exception as error:
            if target.name.endswith(f"-{digest[:6]}.pdf"):
                target.unlink(missing_ok=True)
            raise HTTPException(422, "无法解析该 PDF，请确认文件未损坏且未加密。") from error
        return {
            "id": _pdf_id(target.name),
            "name": target.name,
            "size": stat.st_size,
            "pages": pages,
        }

    @app.post("/api/manga/projects", status_code=202)
    def create_manga_project(body: NewMangaProject):
        manga = _load_manga_module()
        files = _pdf_files()
        ja_path = files.get(body.ja_pdf)
        if ja_path is None:
            raise HTTPException(404, "找不到所选的日文 PDF。")
        zh_path = None
        if body.zh_pdf:
            zh_path = files.get(body.zh_pdf)
            if zh_path is None:
                raise HTTPException(404, "找不到所选的中文对照 PDF。")
            if zh_path == ja_path:
                raise HTTPException(422, "日文原版与中文对照不能选择同一个 PDF。")
        ja_total = manga.pdf_page_count(ja_path)
        end_page = ja_total if body.end_page is None else body.end_page
        if not (1 <= body.start_page <= end_page <= ja_total):
            raise HTTPException(422, f"页码范围无效：日文 PDF 共 {ja_total} 页。")
        if zh_path is not None:
            zh_total = manga.pdf_page_count(zh_path)
            if end_page > zh_total:
                raise HTTPException(422, f"中文对照 PDF 仅 {zh_total} 页，无法覆盖到第 {end_page} 页。")
        try:
            merged_glossary = _merged_manga_glossary_tsv(body.glossary_text, body.glossary_id)
        except ValueError as error:
            raise HTTPException(422, f"词表格式有误：{error}") from error
        binary, model = local_translation.installed_paths(cache)
        if not (binary.is_file() and model.is_file()):
            raise HTTPException(422, "本地翻译模型或 llama-server 尚未安装。")
        for lang in ("jpn", "jpn_vert"):
            if not (tessdata / f"{lang}.traineddata").is_file():
                raise HTTPException(422, f"缺少 OCR 模型 {lang}.traineddata。")
        with lock:
            if any(job["state"] == "running" for job in jobs.values()):
                raise HTTPException(409, "已有漫画正在导入处理，请等待当前任务完成。")
            job_id = uuid4().hex[:12]
            slug = f"manga-{job_id}"
            job = {
                "id": job_id,
                "project": slug,
                "name": body.name.strip() or ja_path.stem,
                "state": "running",
                "label": "正在准备导入任务",
                "step": 0,
                "completed": 0,
                "total": 4,
                "available": False,
                "error": "",
                "error_tail": [],
                "logs": [],
                "updated_ns": time_ns(),
            }
            job["logs"] = append_log(job, f"创建漫画导入任务：{job['name']}", step=0)
            jobs[job_id] = job
            _save_jobs()
            pool.submit(_run_manga_job, job_id, slug, ja_path, zh_path, body, merged_glossary)
            return _public_job(job)

    @app.get("/api/manga/jobs/{job_id}")
    def manga_job_status(job_id: str):
        with lock:
            job = jobs.get(job_id)
            if job is None:
                raise HTTPException(404, "未找到漫画导入任务。")
            return _public_job(job)

    @app.get("/api/manga/projects/{project_id}")
    def get_manga_project(project_id: str):
        with lock:
            folder = _resolve_project(project_id)
            return _serialize_project(project_id, folder)

    @app.patch("/api/manga/projects/{project_id}")
    def rename_manga_project(project_id: str, body: MangaProjectRename):
        cleaned = " ".join(body.title.split())
        if not cleaned:
            raise HTTPException(422, "工程名称不能为空。")
        with lock:
            folder = _resolve_project(project_id)
            meta_path = folder / "meta.json"
            meta = subtitles.read(meta_path) if meta_path.is_file() else {}
            if not isinstance(meta, dict):
                meta = {}
            meta["title"] = cleaned
            subtitles.save(meta_path, meta)
            return _project_summary(project_id, folder)

    @app.delete("/api/manga/projects/{project_id}")
    def delete_manga_project(project_id: str):
        with lock:
            if any(job["state"] == "running" and job.get("project") == project_id for job in jobs.values()):
                raise HTTPException(409, "该漫画工程正在后台处理中，无法删除。")
            _resolve_project(project_id)
            target = manga_output / project_id
            if target.is_dir():
                shutil.rmtree(target)
            return {"deleted": project_id}

    def _read_project_with_style(folder, manga, body):
        project = subtitles.read(folder / "pages.json")
        if subtitles.fingerprint(project) != body.revision:
            raise HTTPException(409, "工程已有新改动，请刷新后再设置嵌字样式。")
        if manga.typeface_path(body.font) is None:
            raise HTTPException(422, "本机缺少所选字体，请换一款字体。")
        project["style"] = body.model_dump(exclude={"revision"})
        return project

    @app.post("/api/manga/projects/{project_id}/pages/{page_index}/style-preview")
    def preview_manga_style(project_id: str, page_index: int, body: MangaStylePatch,
                            region_id: str | None = Query(default=None, max_length=24)):
        manga = _load_manga_module()
        from PIL import Image

        folder = _resolve_project(project_id)
        with lock:
            project = _read_project_with_style(folder, manga, body)
            if not 1 <= page_index <= len(project["pages"]):
                raise HTTPException(404, "页码超出范围。")
            region = next((r for r in project["pages"][page_index - 1]["regions"] if r["id"] == region_id), None)
            if region_id is not None and region is None:
                raise HTTPException(404, "找不到预览的气泡。")
            try:
                with TemporaryDirectory(prefix="manga-style-") as temp:
                    blocked = manga.render(folder, manga.DEFAULT_FONT, page_index=page_index,
                                           project=project, destination=Path(temp))
                    with Image.open(Path(temp) / f"{page_index:03}/translated.png") as image:
                        if region:
                            left, top, right, bottom = region["box"]
                            image = image.crop((max(0, left - 18), max(0, top - 18),
                                                min(image.width, right + 18), min(image.height, bottom + 18)))
                        image.thumbnail((720, 800))
                        with BytesIO() as buf:
                            image.save(buf, format="PNG")
                            preview = buf.getvalue()
            except (OSError, ValueError) as error:
                raise HTTPException(422, f"无法生成样式预览：{error}") from error
            blocked_here = (any(item["id"] == region_id for item in blocked) if region else
                            any(item["id"].startswith(f"{page_index:03}-") for item in blocked))
            return Response(content=preview, media_type="image/png", headers={
                "Cache-Control": "no-store",
                "X-Manga-Style-Blocked": "1" if blocked_here else "0",
            })

    @app.put("/api/manga/projects/{project_id}/style")
    def save_manga_style(project_id: str, body: MangaStylePatch):
        manga = _load_manga_module()
        folder = _resolve_project(project_id)
        with lock:
            project = _read_project_with_style(folder, manga, body)
            try:
                manga.render_page(folder, manga.DEFAULT_FONT, None, edited_project=project)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            except OSError as error:
                raise HTTPException(500, "无法应用整册样式，请检查工程文件后重试。") from error
            return _serialize_project(project_id, folder)

    @lru_cache(maxsize=256)
    def _render_thumb(path_str: str, size: int, mtime_ns: int) -> bytes:
        from PIL import Image
        with Image.open(path_str) as img:
            thumb = img.convert("RGB")
            thumb.thumbnail((132, 188), Image.Resampling.LANCZOS)
            buf = BytesIO()
            thumb.save(buf, format="JPEG", quality=78, optimize=True)
            return buf.getvalue()

    @app.get("/api/manga/projects/{project_id}/pages/{page_index}/thumb")
    def get_manga_page_thumb(project_id: str, page_index: int, kind: str = Query(default="translated")):
        if kind not in IMAGE_KINDS:
            raise HTTPException(404, "不支持的图像类型。")
        folder = _resolve_project(project_id)
        if page_index < 1:
            raise HTTPException(404, "页码无效。")
        path = folder / f"{page_index:03}" / f"{kind}.png"
        if not path.is_file():
            path = folder / f"{page_index:03}" / "original.png"
        if not path.is_file():
            raise HTTPException(404, "该页不存在缩略图。")
        stat = path.stat()
        payload = _render_thumb(str(path), stat.st_size, stat.st_mtime_ns)
        return Response(content=payload, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.get("/api/manga/projects/{project_id}/pages/{page_index}/image/{kind}")
    def get_manga_page_image(project_id: str, page_index: int, kind: str):
        if kind not in IMAGE_KINDS:
            raise HTTPException(404, "不支持的图像类型。")
        folder = _resolve_project(project_id)
        if page_index < 1:
            raise HTTPException(404, "页码无效。")
        path = folder / f"{page_index:03}" / f"{kind}.png"
        if not path.is_file():
            raise HTTPException(404, "该页不存在此图像。")
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/api/manga/projects/{project_id}/pages/{page_index}/regions/{region_id}/mask")
    def manga_region_mask(project_id: str, page_index: int, region_id: str):
        folder = _resolve_project(project_id)
        if page_index < 1 or not re.fullmatch(rf"{page_index:03}-[0-9]{{3}}", region_id):
            raise HTTPException(404, "找不到此气泡的清字范围。")
        path = folder / f"{page_index:03}/mask-{region_id}.png"
        if not path.is_file():
            raise HTTPException(404, "找不到此气泡的清字范围。")
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.put("/api/manga/projects/{project_id}/pages/{page_index}/regions/{region_id}/mask")
    def update_manga_region_mask(project_id: str, page_index: int, region_id: str, body: MangaMaskPatch):
        manga = _load_manga_module()
        folder = _resolve_project(project_id)
        if page_index < 1 or not re.fullmatch(rf"{page_index:03}-[0-9]{{3}}", region_id):
            raise HTTPException(404, "找不到此气泡的清字范围。")
        with lock:
            project = subtitles.read(folder / "pages.json")
            if subtitles.fingerprint(project) != body.revision:
                raise HTTPException(409, "工程已有新改动，请刷新后再保存。")
            pages = project.get("pages", [])
            if not (1 <= page_index <= len(pages)):
                raise HTTPException(404, "页码超出范围。")
            page = pages[page_index - 1]
            region = next((item for item in page.get("regions", []) if item.get("id") == region_id), None)
            if region is None:
                raise HTTPException(404, "找不到指定的气泡区域。")
            mask_path = folder / f"{page_index:03}/mask-{region_id}.png"
            if not mask_path.is_file():
                raise HTTPException(404, "找不到此气泡的清字范围。")
            try:
                from PIL import Image
                import numpy as np
                with Image.open(mask_path) as im:
                    current_mask = np.array(im.convert("L"))
                updated_mask = manga.apply_mask_strokes(
                    current_mask,
                    [s.model_dump() for s in body.strokes],
                )
                blocked = manga.render_page(
                    folder, manga.DEFAULT_FONT, page_index,
                    edited_project=project, new_masks={region_id: updated_mask},
                )
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            except OSError as error:
                raise HTTPException(500, "未能保存清字掩码并重渲染本页。") from error
            return {
                "revision": subtitles.fingerprint(project),
                "page_index": page_index,
                "region": region,
                "blocked": blocked,
                "review_queue": manga.collect_review_items(project, blocked),
            }

    @app.put("/api/manga/projects/{project_id}/pages/{page_index}/layout")
    def update_manga_layout(project_id: str, page_index: int,
                            body: MangaDrawPatch | MangaMovePatch | MangaDeletePatch = Body(discriminator="action")):
        manga = _load_manga_module()
        folder = _resolve_project(project_id)
        with lock:
            project = subtitles.read(folder / "pages.json")
            if subtitles.fingerprint(project) != body.revision:
                raise HTTPException(409, "工程已有新改动，请刷新后再保存。")
            if not 1 <= page_index <= len(project["pages"]):
                raise HTTPException(404, "页码超出范围。")
            try:
                selected, masks = manga.edit_layout(folder, project, page_index, **body.model_dump(exclude={"revision"}))
                blocked = manga.render_page(folder, manga.DEFAULT_FONT, page_index,
                                            edited_project=project, new_masks=masks)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            except OSError as error:
                raise HTTPException(500, "未能保存文字框，请检查工程文件后重试。") from error
            return {
                "revision": subtitles.fingerprint(project),
                "page_index": page_index,
                "regions": project["pages"][page_index - 1]["regions"],
                "selected_id": selected,
                "blocked": blocked,
                "review_queue": manga.collect_review_items(project, blocked),
            }

    @app.put("/api/manga/projects/{project_id}/pages/{page_index}/regions/{region_id}")
    def update_manga_region(project_id: str, page_index: int, region_id: str, body: MangaRegionPatch):
        manga = _load_manga_module()
        folder = _resolve_project(project_id)
        with lock:
            project = subtitles.read(folder / "pages.json")
            if subtitles.fingerprint(project) != body.revision:
                raise HTTPException(409, "工程已有新改动，请刷新后再保存。")
            pages = project.get("pages", [])
            if not (1 <= page_index <= len(pages)):
                raise HTTPException(404, "页码超出范围。")
            page = pages[page_index - 1]
            region = next((item for item in page.get("regions", []) if item.get("id") == region_id), None)
            if region is None:
                raise HTTPException(404, "找不到指定的气泡区域。")
            try:
                manga.apply_region_edit(
                    region,
                    ja=body.ja,
                    zh=body.zh,
                    enabled=body.enabled,
                    direction=body.direction,
                    note=body.note,
                    reviewed=body.reviewed,
                    style_preset=body.style_preset,
                    font_scale=body.font_scale,
                )
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            try:
                blocked = manga.render_page(folder, manga.DEFAULT_FONT, page_index, edited_project=project)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            except OSError as error:
                raise HTTPException(500, "未能保存改稿和成图，请检查工程文件后重试。") from error
            queue = manga.collect_review_items(project, blocked)
            return {
                "revision": subtitles.fingerprint(project),
                "page_index": page_index,
                "region": region,
                "blocked": blocked,
                "review_queue": queue,
            }

    @app.post("/api/manga/projects/{project_id}/pages/{page_index}/regions/{region_id}/recognize")
    def recognize_manga_region(project_id: str, page_index: int, region_id: str, body: MangaRegionRecognizeRequest):
        manga = _load_manga_module()
        folder = _resolve_project(project_id)
        with recognize_lock:
            with lock:
                project = subtitles.read(folder / "pages.json")
                if subtitles.fingerprint(project) != body.revision:
                    raise HTTPException(409, "工程已有新改动，请刷新后再识别。")
                pages = project.get("pages", [])
                if not (1 <= page_index <= len(pages)):
                    raise HTTPException(404, "页码超出范围。")
                page = pages[page_index - 1]
                region = next((item for item in page.get("regions", []) if item.get("id") == region_id), None)
                if region is None:
                    raise HTTPException(404, "找不到指定的气泡区域。")
                snapshot = copy.deepcopy(project)
                _, g_terms = _project_glossary(folder)
                cloud_cfg = cloud_translation.load_config(cache) if body.provider == "cloud" else None
                if body.translate and body.provider == "cloud" and cloud_cfg is None:
                    raise HTTPException(422, "请先在顶栏「模型 API」中配置在线翻译接口与密钥。")

            try:
                result = manga.ocr_and_translate_region(
                    folder, snapshot, page_index, region_id,
                    cache=cache, tessdata=tessdata, node=node, gpu_layers=gpu_layers,
                    glossary=g_terms, direction=body.direction,
                    ocr=body.ocr, translate=body.translate, ja_override=body.ja_override,
                    translate_provider=body.provider, cloud_config=cloud_cfg,
                )
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            except (RuntimeError, subprocess.SubprocessError, OSError) as error:
                raise HTTPException(502, f"单框识别或翻译失败：{error}") from error

            with lock:
                project = subtitles.read(folder / "pages.json")
                if subtitles.fingerprint(project) != body.revision:
                    raise HTTPException(409, "识别期间工程已有新改动，请刷新后重试。")
                page = project["pages"][page_index - 1]
                region = next((item for item in page.get("regions", []) if item.get("id") == region_id), None)
                if region is None:
                    raise HTTPException(404, "找不到指定的气泡区域。")
                region["ja"] = result["ja"]
                region["direction"] = result["direction"]
                if body.ocr:
                    region["confidence"] = result["confidence"]
                    if result.get("ja_primary_ocr") is not None:
                        region["ja_primary_ocr"] = result["ja_primary_ocr"]
                    if result.get("ja_raw_ocr"):
                        region["ja_raw_ocr"] = result["ja_raw_ocr"]
                    else:
                        region.pop("ja_raw_ocr", None)
                    if result.get("ja_ocr"):
                        region["ja_ocr"] = result["ja_ocr"]
                if body.translate:
                    region["zh"] = result["zh"]
                    region["note"] = result["note"]
                region["needs_review"] = result["needs_review"] or (
                    "请核对文字和清字范围，再确认启用嵌字。" if not region.get("enabled") else ""
                )
                region["reviewed"] = False
                region.pop("reviewed_at", None)
                if region.get("enabled"):
                    blocked = manga.render_page(folder, manga.DEFAULT_FONT, page_index, edited_project=project)
                else:
                    subtitles.save(folder / "pages.json", project)
                    blocked, _ = _read_status_and_queue(folder, project)
                queue = manga.collect_review_items(project, blocked)
                return {
                    "revision": subtitles.fingerprint(project),
                    "page_index": page_index,
                    "region": region,
                    "blocked": blocked,
                    "review_queue": queue,
                    "term_hints": manga_term_hints(project, g_terms),
                }

    @app.post("/api/manga/projects/{project_id}/pages/{page_index}/render")
    def rerender_manga_page(project_id: str, page_index: int):
        manga = _load_manga_module()
        folder = _resolve_project(project_id)
        with lock:
            project = subtitles.read(folder / "pages.json")
            if not (1 <= page_index <= len(project.get("pages", []))):
                raise HTTPException(404, "页码超出范围。")
            try:
                blocked = manga.render_page(folder, manga.DEFAULT_FONT, page_index)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            except OSError as error:
                raise HTTPException(500, "未能重新嵌字，请检查工程文件后重试。") from error
            queue = manga.collect_review_items(project, blocked)
            return {
                "revision": subtitles.fingerprint(project),
                "page_index": page_index,
                "blocked": blocked,
                "review_queue": queue,
            }

    @app.put("/api/manga/projects/{project_id}/glossary")
    def update_manga_glossary(project_id: str, body: MangaGlossaryPatch):
        folder = _resolve_project(project_id)
        try:
            merged = _merged_manga_glossary_tsv(body.glossary_text, body.glossary_id)
        except ValueError as error:
            raise HTTPException(422, f"词表格式有误：{error}") from error
        with lock:
            gpath = folder / "glossary.tsv"
            if merged:
                subtitles.write(gpath, merged + "\n")
            elif gpath.is_file():
                gpath.unlink()
            project = subtitles.read(folder / "pages.json")
            terms = parse_glossary(merged) if merged else []
            return {
                "glossary_tsv": merged,
                "term_hints": manga_term_hints(project, terms),
            }

    @app.get("/api/manga/projects/{project_id}/discover-terms")
    def discover_manga_project_terms(project_id: str, limit: int = Query(default=30, ge=5, le=60)):
        folder = _resolve_project(project_id)
        with lock:
            project = subtitles.read(folder / "pages.json")
            _, g_terms = _project_glossary(folder)
            candidates = term_discovery.discover_manga_terms(project, g_terms, limit=limit)
            return {"candidates": candidates, "existing_count": len(g_terms)}

    @app.post("/api/manga/projects/{project_id}/apply-discovered-terms")
    def apply_manga_discovered_terms(project_id: str, body: MangaApplyDiscoveredTerms):
        folder = _resolve_project(project_id)
        with lock:
            _, existing_terms = _project_glossary(folder)
            try:
                new_terms = series_terms([entry.model_dump() for entry in body.terms])
                merged_terms = merge_terms(new_terms, existing_terms)
                tsv = glossary_tsv(merged_terms)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            subtitles.write(folder / "glossary.tsv", tsv + "\n")
            project = subtitles.read(folder / "pages.json")
            return {
                "added_count": len(new_terms),
                "glossary_tsv": tsv,
                "term_hints": manga_term_hints(project, merged_terms),
            }

    @app.post("/api/manga/projects/{project_id}/pages/{page_index}/confirm-clean")
    def confirm_clean_manga_page(project_id: str, page_index: int, body: MangaConfirmCleanPatch):
        manga = _load_manga_module()
        folder = _resolve_project(project_id)
        with lock:
            project = subtitles.read(folder / "pages.json")
            if subtitles.fingerprint(project) != body.revision:
                raise HTTPException(409, "工程已有新改动，请刷新后再批量确认。")
            pages = project.get("pages", [])
            if not (1 <= page_index <= len(pages)):
                raise HTTPException(404, "页码超出范围。")
            blocked, _ = _read_status_and_queue(folder, project)
            page = pages[page_index - 1]
            page_file = page.get("file", f"{page_index:03}.png")
            blocked_ids = {
                item.get("id") for item in blocked
                if item.get("page") == page_file or item.get("page_index") == page_index
            }
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            confirmed = 0
            for region in page.get("regions", []):
                if region.get("reviewed"):
                    continue
                if not region.get("enabled"):
                    continue
                if region.get("needs_review"):
                    continue
                if region.get("id") in blocked_ids:
                    continue
                if not str(region.get("zh") or "").strip():
                    continue
                region["reviewed"] = True
                region["reviewed_at"] = now
                confirmed += 1
            if confirmed:
                subtitles.save(folder / "pages.json", project)
            queue = manga.collect_review_items(project, blocked)
            return {
                "revision": subtitles.fingerprint(project),
                "page_index": page_index,
                "confirmed_count": confirmed,
                "regions": page.get("regions", []),
                "blocked": blocked,
                "review_queue": queue,
            }

    @app.post("/api/manga/projects/{project_id}/batch-replace")
    def batch_replace_manga(project_id: str, body: MangaBatchReplacePatch):
        manga = _load_manga_module()
        folder = _resolve_project(project_id)
        with lock:
            project = subtitles.read(folder / "pages.json")
            if subtitles.fingerprint(project) != body.revision:
                raise HTTPException(409, "工程已有新改动，请刷新后再批量替换。")
            pages = project.get("pages", [])
            seen = set()
            resolved_items = []
            for item in body.updates:
                key = (item.page_index, item.region_id)
                if key in seen:
                    raise HTTPException(422, f"重复的气泡更新项：第 {item.page_index} 页 {item.region_id}。")
                seen.add(key)
                if not (1 <= item.page_index <= len(pages)):
                    raise HTTPException(404, f"页码超出范围：{item.page_index}。")
                if item.ja is None and item.zh is None:
                    raise HTTPException(422, f"第 {item.page_index} 页 {item.region_id} 未提供替换文本。")
                page = pages[item.page_index - 1]
                region = next((r for r in page.get("regions", []) if r.get("id") == item.region_id), None)
                if region is None:
                    raise HTTPException(404, f"找不到第 {item.page_index} 页的气泡 {item.region_id}。")
                resolved_items.append((item, region))

            affected_pages = []
            updated_count = 0
            for item, region in resolved_items:
                changed = (
                    (item.ja is not None and item.ja != region.get("ja", ""))
                    or (item.zh is not None and item.zh != region.get("zh", ""))
                )
                if not changed:
                    continue
                try:
                    manga.apply_region_edit(region, ja=item.ja, zh=item.zh)
                except ValueError as error:
                    raise HTTPException(422, str(error)) from error
                updated_count += 1
                if item.page_index not in affected_pages:
                    affected_pages.append(item.page_index)
            affected_pages.sort()

            if affected_pages:
                try:
                    blocked = manga.render_pages(folder, manga.DEFAULT_FONT, affected_pages, edited_project=project)
                except ValueError as error:
                    raise HTTPException(422, str(error)) from error
                except OSError as error:
                    raise HTTPException(500, "未能保存批量替换和成图，请检查工程文件后重试。") from error
            else:
                blocked, _ = _read_status_and_queue(folder, project)

            queue = manga.collect_review_items(project, blocked)
            _, g_terms = _project_glossary(folder)
            return {
                "revision": subtitles.fingerprint(project),
                "updated_count": updated_count,
                "affected_pages": affected_pages,
                "pages": {str(idx): pages[idx - 1].get("regions", []) for idx in affected_pages},
                "blocked": blocked,
                "review_queue": queue,
                "term_hints": manga_term_hints(project, g_terms),
            }

    @app.get("/api/manga/projects/{project_id}/export/{kind}")
    def export_manga_project(project_id: str, kind: str):
        manga = _load_manga_module()
        folder = _resolve_project(project_id)
        meta = _project_meta(project_id, folder)
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", meta["title"]).strip(" .") or project_id
        with lock:
            if kind == "pdf":
                payload = manga.export_book_pdf(folder, variant="translated")
                media_type, filename = "application/pdf", f"{stem}-汉化.pdf"
            elif kind == "clean-pdf":
                payload = manga.export_book_pdf(folder, variant="clean")
                media_type, filename = "application/pdf", f"{stem}-清字.pdf"
            elif kind == "zip":
                try:
                    payload = manga.export_book_zip(folder)
                except ValueError as error:
                    raise HTTPException(422, str(error)) from error
                media_type, filename = "application/zip", f"{stem}-漫画工程.zip"
            elif kind == "compare-zip":
                try:
                    payload = manga.export_compare_zip(folder)
                except ValueError as error:
                    raise HTTPException(422, str(error)) from error
                media_type, filename = "application/zip", f"{stem}-双拼校对.zip"
            elif kind == "long-strip":
                try:
                    media_type, payload, ext = manga.export_long_strip(folder)
                except ValueError as error:
                    raise HTTPException(422, str(error)) from error
                filename = f"{stem}-条漫长图{ext}"
            else:
                raise HTTPException(404, "不支持的导出格式。")
        encoded = quote(filename)
        fallback_ext = filename.rsplit(".", 1)[-1] if "." in filename else "bin"
        return Response(
            content=payload,
            media_type=media_type,
            headers={
                "Content-Disposition": f"attachment; filename=\"manga-export.{fallback_ext}\"; filename*=UTF-8''{encoded}",
                "Cache-Control": "no-store",
            },
        )

    def _list_diagnostics():
        with lock:
            items = [job_diagnostics(job, kind="manga") for job in jobs.values()]
        items.sort(key=lambda item: (item["state"] == "running", item.get("updated_ns", 0)), reverse=True)
        return items[:20]

    return _list_diagnostics
