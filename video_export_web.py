"""HTTP routes and shared job state for video exports."""
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import burn_video
import caption_layout
import share_video
import subtitles
from web_jobs import media_snapshot


INTERRUPTED = {
    "share-video": "导出已中断，可以重新导出。",
    "burn-video": "压制已中断，可以重新压制。",
}


class SoftsubRequest(BaseModel):
    settings: burn_video.Settings
    container: Literal["mkv", "mp4"] = "mkv"


def register_video_export_routes(
    app, *, output, lock, ffmpeg, get_project, media_files, summary, radio_catalog, waveform, load_editing,
):
    router = APIRouter()
    pool = ThreadPoolExecutor(max_workers=1)
    running = {}
    encode_progress = {}

    def busy():
        return bool(running)

    def export_job(directory):
        latest = directory / "latest.json"
        if not latest.is_file():
            return None
        job = subtitles.read(latest)
        if job["state"] != "running":
            return job
        if running.get(job["id"]) != directory.name:
            return dict(job, state="error", error=INTERRUPTED[directory.name])
        return dict(job, **encode_progress.get(job["id"], {}))

    def submit_export(directory, job, settings, encoder, *args):
        subtitles.save(directory / "settings.json", settings.model_dump())
        subtitles.save(directory / "latest.json", job)
        running[job["id"]] = directory.name
        pool.submit(encoder, directory, job, *args)
        return job

    def report_progress(job_id, percent, eta):
        with lock:
            encode_progress[job_id] = {"progress_pct": percent, "eta_seconds": eta}

    def finish_export(directory, result):
        with lock:
            try:
                subtitles.save(directory / "latest.json", result)
            finally:
                encode_progress.pop(result["id"], None)
                running.pop(result["id"], None)

    def publish_result(temp, directory, job_id, video, sidecars):
        ready = Path(temp) / "result"
        ready.mkdir()
        video.replace(ready / "video.mp4")
        for filename, content in sidecars.items():
            subtitles.write(ready / filename, content)
        destination = directory / "renders" / job_id
        destination.parent.mkdir(parents=True, exist_ok=True)
        ready.rename(destination)

    def result_file(directory, key, name, download, missing):
        result = directory / "renders" / key / name
        if not result.is_file():
            raise HTTPException(404, missing)
        return FileResponse(result, media_type="video/mp4" if name.endswith(".mp4") else "text/plain",
                            filename=name if download else None)

    def share_context(project):
        path = get_project(project)
        files = media_files()
        info = summary(path, files)
        if not info["audio_only"]:
            raise HTTPException(422, "请选择音频工程来制作分享视频。")
        return path, path / "share-video", subtitles.read(path / "source.ja.json"), files.get(info["media"])

    series_templates_file = output / ".series-share-templates.json"
    series_covers_dir = output / ".series-share-covers"

    def _load_series_templates():
        if not series_templates_file.is_file():
            return {}
        try:
            data = subtitles.read(series_templates_file)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _project_series(project):
        catalog = radio_catalog()
        episode = catalog["episodes"].get(project)
        if not episode:
            return None, ""
        sid = episode["series_id"]
        return sid, catalog["series"].get(sid, "")

    def _merge_series_template(base_dict, tpl, directory):
        merged = dict(base_dict)
        for key in ("aspect", "scope", "credit", "credit_ms", "captions", "speakers", "dynamic_wave", "progress_bar"):
            if key in tpl:
                merged[key] = tpl[key]
        cover_key = tpl.get("cover")
        if cover_key:
            src_cover = series_covers_dir / f"{cover_key}.jpg"
            dst_cover = directory / "covers" / f"{cover_key}.jpg"
            if src_cover.is_file():
                dst_cover.parent.mkdir(parents=True, exist_ok=True)
                if not dst_cover.is_file():
                    shutil.copy2(src_cover, dst_cover)
                merged["cover"] = cover_key
            elif dst_cover.is_file():
                merged["cover"] = cover_key
        return merged

    def share_title(project, source):
        catalog = radio_catalog()
        episode = catalog["episodes"].get(project)
        if episode:
            return episode["title"] or Path(source["media"]).stem, (
                f"{catalog['series'][episode['series_id']]} · 第 {episode['number']} 集"
            )
        return Path(source["media"]).stem, ""

    def share_options(settings, source, directory):
        try:
            share_video.check_settings(settings, source, directory)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    def share_peaks(file, source, settings):
        stat = file.stat()
        start, end = share_video.effective_range(settings, source)
        return waveform(file, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, source.get("audio_track", 0),
                        start, end - start)

    def share_layout(path, source, override=None):
        raw = override
        if raw is None:
            style_file = path / "caption-layout.json"
            raw = subtitles.read(style_file) if style_file.is_file() else caption_layout.default_audio_layout()
        try:
            return caption_layout.validate(raw, source["duration_ms"])
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @router.get("/api/projects/{project}/share-video")
    def get_share(project: str):
        with lock:
            _, directory, source, _ = share_context(project)
            file = directory / "settings.json"
            start = source["start_ms"]
            series_id, series_title = _project_series(project)
            templates = _load_series_templates()
            series_tpl = templates.get(series_id) if series_id else None
            if file.is_file():
                saved = subtitles.read(file)
                saved.setdefault("scope", "clip")
                saved.setdefault("credit", "")
                saved.setdefault("credit_ms", 5000)
                settings = share_video.Settings(**saved).model_dump()
            else:
                base_settings = share_video.Settings(
                    scope="clip", start_ms=start, end_ms=start + min(source["duration_ms"], 60_000),
                    title=share_title(project, source)[0][:100], credit="", credit_ms=5000,
                    cover=None, captions="layout", speakers=True,
                ).model_dump()
                if series_tpl:
                    base_settings = _merge_series_template(base_settings, series_tpl, directory)
                settings = share_video.Settings(**base_settings).model_dump()
            return {
                "settings": settings,
                "job": export_job(directory),
                "series_id": series_id,
                "series_title": series_title,
                "has_series_template": bool(series_tpl),
            }

    @router.put("/api/projects/{project}/share-video/series-template")
    def save_share_series_template(project: str, settings: share_video.Settings):
        with lock:
            _, directory, source, _ = share_context(project)
            share_options(settings, source, directory)
            series_id, series_title = _project_series(project)
            if not series_id:
                raise HTTPException(422, "当前音频工程未归属任何广播剧系列，请先在「分集设置」中归属系列。")
            templates = _load_series_templates()
            dumped = settings.model_dump()
            tpl = {
                k: dumped[k]
                for k in ("aspect", "scope", "credit", "credit_ms", "cover", "captions", "speakers", "dynamic_wave", "progress_bar")
            }
            if settings.cover:
                src_cover = directory / "covers" / f"{settings.cover}.jpg"
                if src_cover.is_file():
                    series_covers_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_cover, series_covers_dir / f"{settings.cover}.jpg")
            templates[series_id] = tpl
            subtitles.save(series_templates_file, templates)
            return {"series_id": series_id, "series_title": series_title, "template": tpl}

    @router.post("/api/projects/{project}/share-video/apply-series-template")
    def apply_share_series_template(project: str):
        with lock:
            _, directory, source, _ = share_context(project)
            series_id, _ = _project_series(project)
            if not series_id:
                raise HTTPException(422, "当前音频工程未归属任何广播剧系列。")
            tpl = _load_series_templates().get(series_id)
            if not tpl:
                raise HTTPException(404, "该系列尚未保存默认分享视频模板。")
            file = directory / "settings.json"
            start = source["start_ms"]
            if file.is_file():
                current = share_video.Settings(**subtitles.read(file)).model_dump()
            else:
                current = share_video.Settings(
                    scope="clip", start_ms=start, end_ms=start + min(source["duration_ms"], 60_000),
                    title=share_title(project, source)[0][:100], credit="", credit_ms=5000,
                    cover=None, captions="layout", speakers=True,
                ).model_dump()
            merged = share_video.Settings(**_merge_series_template(current, tpl, directory)).model_dump()
            subtitles.save(file, merged)
            return {"settings": merged}

    @router.put("/api/projects/{project}/share-video")
    def save_share(project: str, settings: share_video.Settings):
        with lock:
            _, directory, source, _ = share_context(project)
            share_options(settings, source, directory)
            subtitles.save(directory / "settings.json", settings.model_dump())
        return settings

    @router.post("/api/projects/{project}/share-video/cover", status_code=201)
    async def upload_share_cover(project: str, request: Request):
        _, directory, _, _ = await run_in_threadpool(share_context, project)
        content = bytearray()
        async for chunk in request.stream():
            if len(content) + len(chunk) > share_video.MAX_COVER_BYTES:
                raise HTTPException(413, "封面文件最多 12 MB。")
            content.extend(chunk)
        try:
            key = await run_in_threadpool(share_video.save_cover, directory / "covers", bytes(content))
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return {"cover": key}

    @router.post("/api/projects/{project}/share-video/preview")
    def share_preview(project: str, body: share_video.Preview):
        with lock:
            path, directory, source, file = share_context(project)
            settings = body.settings
            share_options(settings, source, directory)
            if file is None:
                raise HTTPException(404, "找不到工程使用的音频。")
            layout = share_layout(path, source, body.layout)
            rows = subtitles.merged_cues(*load_editing(path), require_chinese=False)
            title, series = share_title(project, source)
        try:
            peaks = share_peaks(file, source, settings)
            timeline, active_layers = share_video.build_timeline(rows, source, settings, layout)
            base = share_video.base_image(settings, directory, title, series, peaks, has_layers=bool(active_layers))
            range_start, range_end = share_video.effective_range(settings, source)
            at = min(max(body.at_ms - range_start, 0), range_end - range_start - 1)
            state = share_video.state_at(timeline, at)
            ratio = (at / max(1, range_end - range_start)) if settings.progress_bar else None
            return Response(share_video.jpeg(share_video.compose_frame(base, state, active_layers, progress_ratio=ratio)),
                            media_type="image/jpeg", headers={"Cache-Control": "no-store"})
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except (OSError, subprocess.SubprocessError) as error:
            raise HTTPException(422, "无法读取选段音频来生成预览。") from error

    def encode_share(directory, job, file, source, snapshot, settings, layout, rows, title, series):
        result = job
        try:
            if media_snapshot(file) != snapshot:
                raise ValueError("音频源文件已修改，请重新选择素材。")
            peaks = share_peaks(file, source, settings)
            timeline, active_layers = share_video.build_timeline(rows, source, settings, layout)
            base = share_video.base_image(
                settings, directory, title, series, peaks, has_layers=bool(active_layers), for_render=True,
            )
            captions = share_video.caption_rows(rows, source, settings, layout)

            with TemporaryDirectory(prefix="render-", dir=directory) as temp:
                video = share_video.render(
                    ffmpeg, file, source.get("audio_track", 0), source, settings,
                    timeline, active_layers, base, Path(temp), on_progress=partial(report_progress, job["id"]),
                )
                if media_snapshot(file) != snapshot:
                    raise ValueError("音频源文件在导出期间已修改，请重新导出。")
                sidecars = {"captions.srt": subtitles.srt(captions, lambda row: row["text"])} if captions else {}
                publish_result(temp, directory, job["id"], video, sidecars)
            range_start, range_end = share_video.effective_range(settings, source)
            result = dict(job, state="done", has_captions=bool(captions), scope=settings.scope,
                          aspect=settings.aspect, duration_ms=range_end - range_start)
        except ValueError as error:
            result = dict(job, state="error", error=str(error))
        except (OSError, subprocess.SubprocessError):
            result = dict(job, state="error", error="视频编码失败。请检查本地素材及 FFmpeg 的 H.264 编码支持。")
        finally:
            finish_export(directory, result)

    @router.post("/api/projects/{project}/share-video/render", status_code=202)
    def start_share(project: str, settings: share_video.Settings):
        with lock:
            path, directory, source, file = share_context(project)
            share_options(settings, source, directory)
            if file is None:
                raise HTTPException(404, "找不到工程使用的音频。")
            if busy():
                raise HTTPException(409, "已有视频正在导出，请稍后重试。")
            layout = share_layout(path, source)
            rows = subtitles.merged_cues(*load_editing(path), require_chinese=False)
            title, series = share_title(project, source)
            snapshot = media_snapshot(file)
            job = dict(id=uuid4().hex[:12], state="running", has_captions=False, scope=settings.scope)
            return submit_export(directory, job, settings, encode_share, file, source, snapshot,
                                 settings, layout, rows, title, series)

    @router.get("/api/projects/{project}/share-video/status")
    def share_status(project: str):
        with lock:
            return export_job(get_project(project) / "share-video")

    @router.get("/api/projects/{project}/share-video/results/{key}/{name}")
    def share_result(project: str, key: str, name: str, download: bool = False):
        if not re.fullmatch(r"[0-9a-f]{12}", key) or name not in {"video.mp4", "captions.srt"}:
            raise HTTPException(404)
        return result_file(get_project(project) / "share-video", key, name, download, "找不到导出文件。")

    def burn_context(project):
        path = get_project(project)
        files = media_files()
        info = summary(path, files)
        if info["audio_only"]:
            raise HTTPException(422, "请选择视频工程来硬压成品视频。")
        return path, path / "burn-video", subtitles.read(path / "source.ja.json"), files.get(info["media"])

    def burn_layout(path, source):
        style_file = path / "caption-layout.json"
        if style_file.is_file():
            try:
                return caption_layout.validate(subtitles.read(style_file), source["duration_ms"])
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
        return caption_layout.default_video_layout()

    @router.get("/api/projects/{project}/burn-video")
    def get_burn(project: str):
        with lock:
            _, directory, source, _ = burn_context(project)
            file = directory / "settings.json"
            start = source["start_ms"]
            if file.is_file():
                saved = subtitles.read(file)
                settings = burn_video.Settings(**saved).model_dump()
            else:
                settings = burn_video.Settings(
                    scope="clip", start_ms=start, end_ms=start + min(source["duration_ms"], 30_000),
                    captions="layout", crf=20,
                ).model_dump()
            return {"settings": settings, "job": export_job(directory)}

    @router.put("/api/projects/{project}/burn-video")
    def save_burn(project: str, settings: burn_video.Settings):
        with lock:
            _, directory, source, _ = burn_context(project)
            try:
                burn_video.check_settings(settings, source)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            subtitles.save(directory / "settings.json", settings.model_dump())
        return settings

    def encode_burn(directory, job, file, source, snapshot, settings, layout, rows):
        result = job
        try:
            if media_snapshot(file) != snapshot:
                raise ValueError("视频源文件已修改，请重新选择素材。")
            with TemporaryDirectory(prefix="burn-", dir=directory) as temp:
                video_out, (width, height) = burn_video.render(
                    ffmpeg, file, source.get("audio_track", 0), source, settings, layout, rows, Path(temp),
                    on_progress=partial(report_progress, job["id"]),
                )
                if media_snapshot(file) != snapshot:
                    raise ValueError("视频源文件在压制期间已修改，请重新压制。")
                ass_text = caption_layout.render_ass(rows, source, layout)
                publish_result(temp, directory, job["id"], video_out, {"ja-zh.ass": ass_text})
            range_start, range_end = burn_video.effective_range(settings, source)
            result = dict(
                job, state="done", scope=settings.scope, width=width, height=height,
                duration_ms=range_end - range_start, has_ass=True,
            )
        except ValueError as error:
            result = dict(job, state="error", error=str(error))
        except (OSError, subprocess.SubprocessError):
            result = dict(job, state="error", error="视频硬压失败。请检查本地视频文件及 FFmpeg 编码支持。")
        finally:
            finish_export(directory, result)

    @router.post("/api/projects/{project}/burn-video/softsub")
    def export_softsub_video(project: str, body: SoftsubRequest):
        with lock:
            path, directory, source, file = burn_context(project)
            try:
                burn_video.check_settings(body.settings, source)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            if file is None:
                raise HTTPException(404, "找不到工程使用的视频文件。")
            layout = burn_layout(path, source)
            rows = subtitles.merged_cues(*load_editing(path), require_chinese=False)
        directory.mkdir(parents=True, exist_ok=True)
        try:
            with TemporaryDirectory(prefix="softsub-", dir=directory) as temp:
                out_path = burn_video.mux_softsub(
                    ffmpeg, file, source.get("audio_track", 0), source, body.settings, layout, rows,
                    Path(temp), container=body.container,
                )
                payload = out_path.read_bytes()
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except (OSError, subprocess.SubprocessError) as error:
            raise HTTPException(422, "软字幕封装失败，请检查原视频编码与 FFmpeg。") from error
        ext = body.container
        media_type = "video/x-matroska" if ext == "mkv" else "video/mp4"
        return Response(
            content=payload,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{project}-softsub.{ext}"',
                "Cache-Control": "no-store",
            },
        )

    @router.post("/api/projects/{project}/burn-video/render", status_code=202)
    def start_burn(project: str, settings: burn_video.Settings):
        with lock:
            path, directory, source, file = burn_context(project)
            try:
                burn_video.check_settings(settings, source)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            if file is None:
                raise HTTPException(404, "找不到工程使用的视频文件。")
            if busy():
                raise HTTPException(409, "已有视频正在压制，请稍后重试。")
            layout = burn_layout(path, source)
            rows = subtitles.merged_cues(*load_editing(path), require_chinese=False)
            snapshot = media_snapshot(file)
            job = dict(id=uuid4().hex[:12], state="running", scope=settings.scope, has_ass=False)
            directory.mkdir(parents=True, exist_ok=True)
            return submit_export(directory, job, settings, encode_burn, file, source, snapshot,
                                 settings, layout, rows)

    @router.get("/api/projects/{project}/burn-video/status")
    def burn_status(project: str):
        with lock:
            _, directory, _, _ = burn_context(project)
            return export_job(directory)

    @router.get("/api/projects/{project}/burn-video/results/{key}/{name}")
    def burn_result(project: str, key: str, name: str, download: bool = False):
        if not re.fullmatch(r"[0-9a-f]{12}", key) or name not in {"video.mp4", "ja-zh.ass"}:
            raise HTTPException(404)
        _, directory, _, _ = burn_context(project)
        return result_file(directory, key, name, download, "找不到压制成品文件。")

    app.include_router(router)
    return busy
