"""Serve the local subtitle workbench. Run this on the loopback interface."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import RLock
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4
from zipfile import ZipFile

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.concurrency import run_in_threadpool

import audio_media
import burn_video
import caption_layout
import caption_presets
import cloud_translation
import dialogue_review
import env_doctor
import live_scene
import local_translation
import manga_web
import manual_review
import semantic_review
import share_video
import speaker_cluster
import subtitle_import
import subtitle_repair
import subtitles
import term_discovery
import video_export_web
import vocal_separation
from cue_split import MIN_PART_MS, apply_delete, apply_insert, apply_merge, apply_restore, apply_split, split_hints
from glossary import cue_term_hints, glossary_tsv, local_correction, merge_terms, parse_glossary, read_glossary, series_terms
from glossary_store import GlossaryStore
from web_jobs import JobStore, append_log, has_draft, job_diagnostics, media_snapshot, public_job, tail_lines


MAX_AUDIO_SECONDS = share_video.MAX_FULL_MS // 1000
MAX_VIDEO_SECONDS = MAX_AUDIO_SECONDS
MAX_MEDIA_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024
LOCAL_DRAFT_READY = 3


def _safe_media_name(raw_name: str) -> str:
    base = Path(raw_name or "media.mp4").name
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", base).strip(" .")
    if not cleaned:
        cleaned = "media.mp4"
    return cleaned[:140]


class EpisodeSelection(BaseModel):
    series_id: str = Field(min_length=1, max_length=32)
    number: int = Field(ge=0, le=9999, strict=True)
    title: str = Field(default="", max_length=120)


class NewProject(BaseModel):
    media: str
    start: float = Field(ge=0, le=86400, allow_inf_nan=False)
    duration: float = Field(ge=1, le=MAX_AUDIO_SECONDS, allow_inf_nan=False)
    entire_audio: bool = False
    neon: bool = False
    local_translation: bool = False
    cloud_translation: bool = False
    asr_model: Literal["small", "large-v3-turbo"] = "small"
    scene: Literal["livestream", "live"] = "livestream"
    radio_episode: EpisodeSelection | None = None
    glossary_id: str | None = Field(default=None, max_length=32)
    glossary_ids: list[str] = Field(default_factory=list, max_length=12)
    reference_lyrics: str = Field(default="", max_length=80000)
    default_lyric: bool = False
    vocal_sep: bool = False
    caption_preset_id: str | None = Field(default=None, max_length=32)


class Edit(BaseModel):
    id: str
    ja: str = Field(min_length=1, max_length=4000)
    zh: str = Field(max_length=4000)
    note: str = Field(max_length=4000)
    resolved: bool = False
    speaker: str | None = Field(default=None, max_length=60)
    segment_type: Literal["dialogue", "lyric"] | None = None
    start: int | None = Field(default=None, ge=0, strict=True)
    end: int | None = Field(default=None, ge=1, strict=True)


class Edits(BaseModel):
    revision: str
    cues: list[Edit] = Field(max_length=20000)


class RadioEpisode(BaseModel):
    series_id: str | None = Field(default=None, max_length=32)
    series_title: str = Field(min_length=1, max_length=80)
    number: int = Field(ge=0, le=9999, strict=True)
    title: str = Field(default="", max_length=120)


class RadioEpisodeChange(BaseModel):
    revision: str
    episode: RadioEpisode | None


class SpeakerClusterRequest(BaseModel):
    speakers: int = Field(default=2, ge=2, le=4, strict=True)


class GlossaryEntry(BaseModel):
    ja: str = Field(min_length=1, max_length=120)
    zh: str = Field(min_length=1, max_length=120)
    aliases: list[str] = Field(default_factory=list, max_length=12)


class GlossaryChange(BaseModel):
    revision: str
    terms: list[GlossaryEntry] = Field(max_length=80)


class SharedGlossaryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    terms: list[GlossaryEntry] | None = Field(default=None, max_length=80)
    tsv: str | None = Field(default=None, max_length=24000)


class SharedGlossaryUpdate(BaseModel):
    revision: str = Field(min_length=1, max_length=128)
    name: str | None = Field(default=None, min_length=1, max_length=80)
    terms: list[GlossaryEntry] | None = Field(default=None, max_length=80)
    tsv: str | None = Field(default=None, max_length=24000)


class Candidate(BaseModel):
    revision: str
    id: str


class InsertCueRequest(BaseModel):
    revision: str
    start_ms: int = Field(ge=0, strict=True)
    end_ms: int = Field(ge=1, strict=True)
    ja: str = Field(default="", max_length=4000)
    zh: str = Field(default="", max_length=4000)


class SplitText(BaseModel):
    ja: str = Field(min_length=1, max_length=4000)
    zh: str = Field(max_length=4000)


class SplitRequest(BaseModel):
    revision: str
    id: str
    at_ms: int
    left: SplitText
    right: SplitText


class MergeRequest(BaseModel):
    revision: str
    id: str
    next_id: str | None = None


class CueActionRequest(BaseModel):
    revision: str
    id: str


class RetranslateRequest(BaseModel):
    revision: str
    ids: list[str] = Field(min_length=1, max_length=60)
    provider: Literal["local", "cloud"] = "local"


class LlmConfigPayload(BaseModel):
    provider: Literal["openai", "gemini"] = "openai"
    base_url: str = Field(default="", max_length=300)
    model: str = Field(min_length=1, max_length=120)
    api_key: str = Field(default="", max_length=300)
    timeout_s: int = Field(default=60, ge=5, le=180, strict=True)


class ProjectRename(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    scene: Literal["livestream", "live"] | None = None


class LyricsAlignRequest(BaseModel):
    revision: str
    lyrics: str = Field(default="", max_length=80000)
    min_similarity: float = Field(default=0.42, ge=0.2, le=0.95)
    apply: bool = False
    selected_ids: list[str] | None = Field(default=None, max_length=5000)
    mark_lyric: bool = True
    apply_zh: bool = True
    apply_speaker: bool = True


class ProjectGlossariesRequest(BaseModel):
    glossary_ids: list[str] = Field(default_factory=list, max_length=12)


class CaptionPresetPayload(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    layout: dict


class ImportSubtitlesRequest(BaseModel):
    media: str
    filename: str = Field(default="import.srt", max_length=180)
    content: str = Field(min_length=1, max_length=4_000_000)
    title: str = Field(default="", max_length=120)
    scene: Literal["livestream", "live"] = "livestream"
    glossary_ids: list[str] = Field(default_factory=list, max_length=12)
    caption_preset_id: str | None = Field(default=None, max_length=32)


class ShiftTimingRequest(BaseModel):
    revision: str
    offset_ms: int = Field(ge=-3_600_000, le=3_600_000, strict=True)
    ids: list[str] | None = Field(default=None, max_length=20000)


class RebindMediaRequest(BaseModel):
    media: str


class SegmentTypeBatchRequest(BaseModel):
    revision: str
    ids: list[str] = Field(min_length=1, max_length=5000)
    segment_type: Literal["dialogue", "lyric"]


class CleanLyricPunctRequest(BaseModel):
    revision: str
    ids: list[str] | None = Field(default=None, max_length=5000)


class ApplyDiscoveredTermsRequest(BaseModel):
    revision: str
    terms: list[GlossaryEntry] = Field(min_length=1, max_length=60)
    target: Literal["shared", "series"] = "shared"
    glossary_id: str | None = Field(default=None, max_length=32)
    glossary_name: str = Field(default="", max_length=80)
    apply_ja_fixes: bool = True


class ReviewTarget(BaseModel):
    revision: str
    id: str = Field(min_length=1, max_length=100)
    candidate: bool = False


class ReviewPacket(ReviewTarget):
    frame: bool = False


class ReviewImport(ReviewTarget):
    text: str = Field(min_length=1, max_length=24000)
    apply: bool = False


LEGACY_AUDIO_TYPES = {".mp3", ".wav"}
MEDIA_TYPES = {".mp4", ".webm", ".m4v"} | LEGACY_AUDIO_TYPES
EXPORTS = {"ja.srt", "zh-Hans.srt", "ja-zh.srt", "ja-zh.ass"}


def media_id(path, *, audio=False):
    name = f"audio/{path.name}" if audio else path.name
    return hashlib.sha256(name.encode()).hexdigest()[:16]


def create_app(root, output=None):
    root = root.resolve()
    output = (output or root / "data/output/subtitles").resolve()
    media_dir = root / "data/input/videos"
    audio_dir = root / "data/input/audio"
    cache = root / "data/cache"
    runtime_path = cache / "runtime.json"
    runtime = subtitles.read(runtime_path) if runtime_path.is_file() else {}
    ffmpeg = env_doctor.resolve_runtime_executable(runtime.get("ffmpeg") or os.environ.get("FFMPEG"), "ffmpeg")
    python = env_doctor.resolve_runtime_executable(runtime.get("python"), sys.executable)
    cuda_recheck = runtime.get("recheck_device") == "cuda"
    llama_server, translation_model = local_translation.installed_paths(cache)
    translation_gpu_layers = str(runtime.get("local_translation_gpu_layers") or "auto")
    dist = Path(__file__).resolve().parent / "web/dist"
    store = JobStore(output)
    jobs = store.jobs
    pool = ThreadPoolExecutor(max_workers=1)
    dialogue_running = set()
    lock = RLock()
    preview_lock = RLock()
    retranslate_lock = RLock()
    radio_file = output / ".radio-series.json"
    glossary_store = GlossaryStore(output.parent)
    preset_store = caption_presets.CaptionPresetStore(output / ".caption-presets.json")
    app = FastAPI(title="烤肉工坊")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @lru_cache(maxsize=1024)
    def probe_audio(file, size, modified, changed):
        return audio_media.can_decode(ffmpeg, file)

    @lru_cache(maxsize=64)
    def waveform(file, size, modified, changed, track, start, duration):
        return audio_media.waveform_peaks(ffmpeg, file, track, start, duration)

    def media_files(unreadable=None):
        files = {media_id(f): f for f in sorted(media_dir.glob("*"))
                 if f.is_file() and f.suffix.lower() in MEDIA_TYPES}
        for file in sorted(audio_dir.iterdir()) if audio_dir.is_dir() else ():
            if file.name.startswith(".") or file.name.lower().endswith(".glossary.tsv") or not file.is_file():
                continue
            try:
                stat = file.stat()
            except FileNotFoundError:
                continue
            if probe_audio(file, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns):
                files[media_id(file, audio=True)] = file
            elif unreadable is not None:
                unreadable.append(file.name)
        return files

    def is_audio(file):
        return file.parent == audio_dir or file.suffix.lower() in LEGACY_AUDIO_TYPES

    def source_media_id(source, files):
        key = source.get("media_id")
        if key:
            return key if key in files else None
        return next((media for media, file in files.items() if file.name == source["media"]), None)

    def project_paths():
        with lock:
            pending = {job["project"] for job in jobs.values() if job["state"] == "running"}
            return {f.parent.name: f.parent for f in sorted(output.glob("*/source.ja.json"))
                    if f.parent.name not in pending and has_draft(f.parent)}

    def get_project(project):
        path = project_paths().get(project)
        if path is None:
            raise HTTPException(404, "找不到这个字幕工程。")
        return path

    def editing_dir(path):
        for name in ("web-edits", "neon-reviewed"):
            sub = path / name
            if (sub / "translation.json").is_file():
                return sub
        return path

    def load_editing(path):
        directory = editing_dir(path)
        return subtitles.load_project(directory)

    def save_editing(path, edits):
        directory = path / "web-edits"
        if not (directory / "source.ja.json").is_file():
            subtitles.save(directory / "source.ja.json", subtitles.read(path / "source.ja.json"))
        subtitles.save(directory / "translation.json", edits)
        return directory

    def neon_review_rows(path):
        comparison = path / "neon-review/comparison.json"
        if not comparison.is_file():
            return {}
        return {row["id"]: row for row in subtitles.read(comparison)["cues"] if row.get("neon_note")}

    def correction_for(row, review):
        if not review or any(row[key] != review.get(key) for key in ("ja", "start_ms", "end_ms")):
            return None
        if row["zh"] not in ("", review.get("previous"), review.get("neon")):
            return None
        suggestion = subtitles.neon_suggestion(review.get("suggestion"))
        return suggestion if suggestion != {"ja": row["ja"], "zh": row["zh"]} else None

    def project_media_id(path, source, files):
        meta_path = path / "meta.json"
        if meta_path.is_file():
            try:
                meta = subtitles.read(meta_path)
                if isinstance(meta, dict) and meta.get("media_id"):
                    key = str(meta["media_id"])
                    return key if key in files else None
            except (OSError, ValueError):
                pass
        return source_media_id(source, files)

    def summary(path, files=None):
        source = subtitles.read(path / "source.ja.json")
        files = media_files() if files is None else files
        media = project_media_id(path, source, files)
        audio_only = is_audio(files[media]) if media is not None else (
            bool(source.get("media_id")) or Path(source["media"]).suffix.lower() in LEGACY_AUDIO_TYPES
        )
        meta_path = path / "meta.json"
        custom_title = ""
        meta_scene = None
        meta_media_name = ""
        if meta_path.is_file():
            try:
                meta = subtitles.read(meta_path)
                if isinstance(meta, dict):
                    custom_title = str(meta.get("title") or "").strip()
                    meta_media_name = str(meta.get("media_name") or "").strip()
                    if meta.get("scene") in live_scene.SCENES:
                        meta_scene = meta["scene"]
            except (OSError, ValueError):
                custom_title = ""
        scene = live_scene.normalize_scene(meta_scene or source.get("scene"))
        return dict(id=path.name, media=media, name=meta_media_name or source["media"], title=custom_title,
                    scene=scene, has_reference_lyrics=(path / "reference-lyrics.txt").is_file(),
                    audio_only=audio_only, audio_track=source.get("audio_track", 0), start=source["start_ms"],
                    end=source["start_ms"] + source["duration_ms"], model=source["model"])

    def radio_catalog():
        return subtitles.read(radio_file) if radio_file.is_file() else {"series": {}, "episodes": {}}

    def public_catalog(catalog):
        return dict(**catalog, revision=subtitles.fingerprint(catalog))

    def glossary_path(series_id):
        if not re.fullmatch(r"[0-9a-f]{32}", series_id):
            raise HTTPException(404, "找不到该系列。")
        return output / ".series-glossaries" / f"{series_id}.tsv"

    def read_series_terms(series_id):
        file = glossary_path(series_id)
        return parse_glossary(read_glossary(file)) if file.is_file() else []

    def effective_terms(file, series_id=None, glossary_ids=None, scene="livestream"):
        local = file.with_suffix(".glossary.tsv") if file is not None else None
        terms = parse_glossary(read_glossary(local)) if local is not None and local.is_file() else []
        if series_id:
            terms = merge_terms(terms, read_series_terms(series_id))
        if isinstance(glossary_ids, str):
            id_list = [glossary_ids] if glossary_ids else []
        else:
            id_list = [gid for gid in (glossary_ids or ()) if isinstance(gid, str) and gid]
        for gid in dict.fromkeys(id_list):
            try:
                shared = glossary_store.get_terms(gid)
            except KeyError:
                shared = []
            if shared:
                terms = merge_terms(terms, shared)
        scene_terms = live_scene.builtin_terms(scene)
        if scene_terms:
            terms = merge_terms(terms, scene_terms)
        return terms

    def project_glossary_ids(path):
        marker = path / ".project-glossary.json"
        if marker.is_file():
            try:
                data = subtitles.read(marker)
                if isinstance(data, dict):
                    ids = []
                    if isinstance(data.get("glossary_ids"), list):
                        ids.extend(g for g in data["glossary_ids"] if isinstance(g, str) and g)
                    if isinstance(data.get("glossary_id"), str) and data["glossary_id"]:
                        ids.append(data["glossary_id"])
                    return list(dict.fromkeys(ids))
            except (OSError, ValueError):
                return []
        return []

    def project_glossary_id(path):
        ids = project_glossary_ids(path)
        return ids[0] if ids else None

    def term_hints(path, merged, info=None):
        episode = radio_catalog()["episodes"].get(path.name)
        shared_ids = project_glossary_ids(path)
        proj_info = info or summary(path)
        scene = proj_info.get("scene", "livestream")
        if not episode and not shared_ids and scene != "live":
            return {}
        files = media_files()
        media = proj_info["media"]
        try:
            terms = effective_terms(files.get(media), episode["series_id"] if episode else None, shared_ids, scene=scene)
        except (OSError, ValueError):
            # Optional hints must not block opening or saving the subtitle project.
            return {}
        return cue_term_hints(merged, terms)

    def project_terms(path, info=None):
        files = media_files()
        proj_info = info or summary(path, files)
        media = proj_info["media"]
        episode = radio_catalog()["episodes"].get(path.name)
        shared_ids = project_glossary_ids(path)
        scene = proj_info.get("scene", "livestream")
        try:
            return effective_terms(files.get(media), episode["series_id"] if episode else None, shared_ids, scene=scene)
        except (OSError, ValueError):
            return []

    def review_candidates(path, merged):
        report = path / "gap-review/candidates.json"
        if not report.is_file():
            return []
        used = {cue["id"] for cue in merged}
        result = []
        for candidate in subtitles.read(report)["cues"]:
            if candidate["id"] in used:
                continue
            start, end = candidate["start_ms"], candidate["end_ms"]
            overlap = [cue for cue in merged if cue["start_ms"] < end and start < cue["end_ms"]]
            parent = max(overlap, key=lambda cue: min(end, cue["end_ms"]) - max(start, cue["start_ms"]), default=None)
            result.append(dict(id=candidate["id"], start=start, end=end, ja=candidate["ja"],
                               kind=candidate.get("kind", "gap"), cue_id=parent["id"] if parent else None))
        return result

    def dialogue_scan(path):
        state = path / "dialogue-review/status.json"
        if not state.is_file():
            return {"state": "idle"}
        result = subtitles.read(state)
        if result["state"] == "running" and path.name not in dialogue_running:
            return {"state": "error", "error": "分析已中断，可以重试。"}
        return result

    def dialogue_findings(path, merged):
        evidence = path / "dialogue-review/evidence.json"
        legacy = path / "independent-asr.json"
        sources = []
        if legacy.is_file():
            sources.append({"segments": [dict(ja=row["ja"], start_ms=round(row["start"] * 1000),
                                              end_ms=round(row["end"] * 1000)) for row in subtitles.read(legacy)]})
        if evidence.is_file():
            sources.append(subtitles.read(evidence))
        if not sources:
            return []
        by_kind = {}
        for data in sources:
            for hit in dialogue_review.hits(merged, data):
                by_kind.setdefault((hit["kind"], hit["cue_id"]), hit)
        hits = list(by_kind.values())
        for overlap in sources[-1].get("overlaps", []):
            first, last = overlap["start_ms"], overlap["end_ms"]
            match = max(merged, key=lambda cue: min(last, cue["end_ms"]) - max(first, cue["start_ms"]), default=None)
            if match is not None and first < match["end_ms"] and match["start_ms"] < last:
                hits.append(dict(id=f"dialogue-overlap-{first}-{last}", start=first, end=last, ja="",
                                 kind="overlap", cue_id=match["id"]))
        return sorted(hits, key=lambda hit: hit["start"])

    def run_dialogue(path, file, source, snapshot, model):
        directory = path / "dialogue-review"
        result = {"state": "done"}
        try:
            with TemporaryDirectory(dir=directory) as temp:
                draft = Path(temp) / "evidence.json"
                args = [python, "-X", "utf8", str(Path(__file__).with_name("dialogue_review.py")), str(file),
                        "--track", str(source.get("audio_track", 0)), "--start", str(source["start_ms"]),
                        "--duration", str(source["duration_ms"]), "--ffmpeg", ffmpeg, "--model", str(model),
                        "--out", str(draft)]
                overlap = cache / "models/pyannote-segmentation-3.0/model.int8.onnx"
                if overlap.is_file():
                    args.extend(("--overlap", str(overlap)))
                env = os.environ.copy()
                env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(cache / "asr-libs"), env.get("PYTHONPATH")]))
                env["HF_HUB_OFFLINE"] = "1"
                timeout = max(1200, round(source["duration_ms"] / 1000) + 600)
                if cuda_recheck:
                    gpu_env = dict(env, PATH=str(cache / "cuda-runtime") + os.pathsep + env.get("PATH", ""))
                    run = subprocess.run([*args, "--device", "cuda"], env=gpu_env, capture_output=True, timeout=timeout)
                if not cuda_recheck or run.returncode:
                    subprocess.run([*args, "--device", "cpu"], env=env, capture_output=True, check=True, timeout=timeout)
                if media_snapshot(file) != snapshot:
                    raise ValueError("分析期间音频源文件已修改，请重新分析。")
                with lock:
                    draft.replace(directory / "evidence.json")
        except ValueError as error:
            result = {"state": "error", "error": str(error)}
        except (OSError, subprocess.SubprocessError):
            result = {"state": "error", "error": "对白分析失败，请检查本地模型和音频后重试。"}
        finally:
            with lock:
                try:
                    subtitles.save(directory / "status.json", result)
                finally:
                    dialogue_running.discard(path.name)

    @app.post("/api/projects/{project}/dialogue-review", status_code=202)
    def start_dialogue(project: str):
        with lock:
            path = get_project(project)
            files = media_files()
            info = summary(path, files)
            file = files.get(info["media"])
            if file is None or not info["audio_only"]:
                raise HTTPException(422, "请选择可播放的音频工程。")
            if dialogue_running or any(job["state"] == "running" for job in jobs.values()):
                raise HTTPException(409, "已有转写或对白分析任务在运行。")
            source = subtitles.read(path / "source.ja.json")
            if not 0 < source["duration_ms"] <= MAX_AUDIO_SECONDS * 1000:
                raise HTTPException(422, "请选择最长 2 小时的音频工程。")
            if "media_size" in source and file.stat().st_size != source["media_size"]:
                raise HTTPException(409, "音频文件已变动，请恢复原文件后重试。")
            model = cache / "models/kotoba-whisper-v2.0-faster"
            if not model.is_dir():
                raise HTTPException(422, "未安装本地 Kotoba 复识模型。")
            status = {"state": "running"}
            subtitles.save(path / "dialogue-review/status.json", status)
            dialogue_running.add(project)
            pool.submit(run_dialogue, path, file, source, media_snapshot(file), model)
            return status

    @app.get("/api/projects/{project}/dialogue-review")
    def get_dialogue(project: str):
        with lock:
            path = get_project(project)
            merged = subtitles.merged_cues(*load_editing(path), require_chinese=False)
            return {"scan": dialogue_scan(path), "findings": dialogue_findings(path, merged)}

    @app.get("/api/projects/{project}/speaker-clusters")
    def get_speaker_clusters(project: str):
        with lock:
            path = get_project(project)
            cache_file = path / "speaker-clusters.json"
            if cache_file.is_file():
                return subtitles.read(cache_file)
            return {"groups": [], "assignments": {}, "low_confidence_count": 0}

    @app.post("/api/projects/{project}/speaker-clusters")
    async def compute_speaker_clusters(project: str, body: SpeakerClusterRequest):
        with lock:
            path = get_project(project)
            files = media_files()
            info = summary(path, files)
            file = files.get(info["media"])
            if file is None or not info["audio_only"]:
                raise HTTPException(422, "仅支持可播放的音频工程进行说话人候选分组。")
            source = subtitles.read(path / "source.ja.json")
            merged = subtitles.merged_cues(*load_editing(path), require_chinese=False)
        if len(merged) < 2:
            raise HTTPException(422, "字幕条数不足，至少需要 2 条字幕才能分组。")
        try:
            result = await run_in_threadpool(
                speaker_cluster.cluster_project,
                ffmpeg, file, source.get("audio_track", 0), source, merged,
                n_speakers=body.speakers,
            )
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            raise HTTPException(422, f"说话人分组失败：{error}") from error
        with lock:
            subtitles.save(path / "speaker-clusters.json", result)
        return result

    @app.get("/api/library")
    def library():
        unreadable = []
        files = media_files(unreadable)
        with lock:
            projects = [summary(path, files) for path in project_paths().values()]
            unfinished = [public_job(job) for job in store.recoverable()]
            radio = public_catalog(radio_catalog())
        projects.sort(key=lambda row: (row["id"] != "aqours-year2-02m00s-v2", row["id"]))
        cloud_cfg = cloud_translation.load_config(cache)
        return dict(projects=projects, jobs=unfinished, radio=radio,
                    local_translation=llama_server.is_file() and translation_model.is_file(),
                    whisper_turbo=(cache / "models/faster-whisper-large-v3-turbo/model.bin").is_file(),
                    vocal_sep=vocal_separation.is_installed(cache),
                    cloud_translation=cloud_cfg is not None,
                    cloud_model=cloud_cfg["model"] if cloud_cfg else "",
                    videos=[dict(id=key, name=f.name, audio_only=is_audio(f)) for key, f in files.items()],
                    unreadable_audio=unreadable)

    @app.get("/api/llm-config")
    def get_llm_config():
        with lock:
            return cloud_translation.public_config(cloud_translation.load_config(cache))

    @app.put("/api/llm-config")
    def save_llm_config(body: LlmConfigPayload):
        with lock:
            existing = cloud_translation.load_config(cache)
            raw = body.model_dump()
            if not raw["api_key"].strip() and existing:
                raw["api_key"] = existing["api_key"]
            try:
                saved = cloud_translation.save_config(cache, raw)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            return cloud_translation.public_config(saved)

    @app.delete("/api/llm-config")
    def remove_llm_config():
        with lock:
            cloud_translation.delete_config(cache)
            return cloud_translation.public_config(None)

    @app.post("/api/llm-config/test")
    def test_llm_config(body: LlmConfigPayload):
        with lock:
            existing = cloud_translation.load_config(cache)
            raw = body.model_dump()
            if not raw["api_key"].strip() and existing:
                raw["api_key"] = existing["api_key"]
        try:
            return cloud_translation.test_connection(raw)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(502, str(error)) from error

    @app.put("/api/projects/{project}/radio-episode")
    def save_radio_episode(project: str, body: RadioEpisodeChange):
        with lock:
            if not summary(get_project(project))["audio_only"]:
                raise HTTPException(422, "请选择音频工程来设置广播剧分集。")
            catalog = radio_catalog()
            if subtitles.fingerprint(catalog) != body.revision:
                raise HTTPException(409, "系列已更新。请核对最新的系列名称和集数后重新保存。")
            episode = body.episode
            series = catalog["series"]
            if episode is None:
                catalog["episodes"].pop(project, None)
            else:
                title = " ".join(episode.series_title.split())
                if not title:
                    raise HTTPException(422, "请输入系列名称。")
                series_id = episode.series_id
                if series_id is not None and series_id not in series:
                    raise HTTPException(422, "找不到所选系列，请重新选择。")
                if any(key != series_id and name.casefold() == title.casefold() for key, name in series.items()):
                    raise HTTPException(422, "已存在同名系列，请选择已有系列。")
                series_id = series_id or uuid4().hex
                series[series_id] = title
                catalog["episodes"][project] = dict(series_id=series_id, number=episode.number,
                                                     title=" ".join(episode.title.split()))
            subtitles.save(radio_file, catalog)
            return public_catalog(catalog)

    @app.get("/api/radio-series/{series_id}/glossary")
    def get_series_glossary(series_id: str):
        with lock:
            series = radio_catalog()["series"]
            if series_id not in series:
                raise HTTPException(404, "找不到该系列。")
            terms = read_series_terms(series_id)
            return {"terms": terms, "revision": subtitles.fingerprint(terms)}

    @app.put("/api/radio-series/{series_id}/glossary")
    def update_series_glossary(series_id: str, body: GlossaryChange):
        with lock:
            previous = get_series_glossary(series_id)
            if body.revision != previous["revision"]:
                raise HTTPException(409, "系列词表已更新，请重新加载后再编辑。")
            try:
                terms = series_terms([entry.model_dump() for entry in body.terms])
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            subtitles.write(glossary_path(series_id), glossary_tsv(terms))
            return {"terms": terms, "revision": subtitles.fingerprint(terms)}

    @app.get("/api/projects/{project}/term-hints")
    def get_term_hints(project: str):
        with lock:
            path = get_project(project)
            merged = subtitles.merged_cues(*load_editing(path), require_chinese=False)
            return term_hints(path, merged)

    @app.get("/api/projects/{project}/discover-terms")
    def discover_project_terms(project: str, limit: int = Query(default=30, ge=5, le=60)):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            merged = subtitles.merged_cues(rows, edits, require_chinese=False)
            existing = project_terms(path)
            episode = radio_catalog()["episodes"].get(path.name)
            candidates = term_discovery.discover_subtitle_terms(merged, existing, limit=limit)
            return {
                "candidates": candidates,
                "existing_count": len(existing),
                "has_series": bool(episode),
                "series_id": episode["series_id"] if episode else None,
                "glossary_id": project_glossary_id(path),
            }

    @app.post("/api/projects/{project}/apply-discovered-terms")
    def apply_discovered_project_terms(project: str, body: ApplyDiscoveredTermsRequest):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            try:
                new_terms = series_terms([entry.model_dump() for entry in body.terms])
            except ValueError as error:
                raise HTTPException(422, str(error)) from error

            saved_glossary_id = project_glossary_id(path)
            if body.target == "series":
                episode = radio_catalog()["episodes"].get(path.name)
                if not episode:
                    raise HTTPException(422, "当前工程尚未归属广播剧系列，请选择保存到通用术语库。")
                sid = episode["series_id"]
                existing_series = read_series_terms(sid)
                try:
                    merged_series = merge_terms(new_terms, existing_series)
                    tsv = glossary_tsv(merged_series)
                except ValueError as error:
                    raise HTTPException(422, str(error)) from error
                subtitles.write(glossary_path(sid), tsv)
            else:
                gid = body.glossary_id or saved_glossary_id
                try:
                    if gid and glossary_store.get(gid) is not None:
                        current_g = glossary_store.get(gid)
                        existing_shared = glossary_store.get_terms(gid)
                        merged_shared = merge_terms(new_terms, existing_shared)
                        glossary_store.update(gid, revision=current_g["revision"], terms=merged_shared)
                    else:
                        info = summary(path)
                        gname = body.glossary_name.strip() or f"{info.get('title') or Path(info['name']).stem[:24]} 词表"
                        created = glossary_store.create(gname[:80], terms=new_terms)
                        gid = created["id"]
                except (KeyError, PermissionError, ValueError) as error:
                    raise HTTPException(422, str(error)) from error
                merged_gids = list(dict.fromkeys([gid, *project_glossary_ids(path)]))
                subtitles.save(path / ".project-glossary.json", {
                    "glossary_id": merged_gids[0],
                    "glossary_ids": merged_gids,
                })
                saved_glossary_id = gid

            replaced_ids: list[str] = []
            if body.apply_ja_fixes:
                merged = subtitles.merged_cues(rows, edits, require_chinese=False)
                edit_by_id = {item["id"]: item for item in edits["cues"] + edits.get("insertions", [])}
                resolved = set(edits.get("web_resolved", []))
                for cue in merged:
                    corrected, changes = local_correction(cue["ja"], new_terms)
                    if changes and corrected != cue["ja"]:
                        row = edit_by_id.get(cue["id"])
                        if row is not None:
                            row["ja_edit" if "ja_edit" in row else "ja"] = corrected
                            resolved.discard(cue["id"])
                            replaced_ids.append(cue["id"])
                if replaced_ids:
                    edits["web_resolved"] = sorted(resolved)
                    subtitles.merged_cues(rows, edits, require_chinese=False)
                    save_editing(path, edits)

            return {
                "added_count": len(new_terms),
                "glossary_id": saved_glossary_id,
                "replaced_ids": replaced_ids,
                "project": details(project),
            }

    @app.get("/api/glossaries")
    def list_shared_glossaries():
        with lock:
            return {
                **glossary_store.list_payload(),
                "builtin_glossaries": live_scene.builtin_glossaries_payload(),
            }

    @app.put("/api/projects/{project}/glossaries")
    def update_project_glossaries(project: str, body: ProjectGlossariesRequest):
        with lock:
            path = get_project(project)
            selected_gids = list(dict.fromkeys(g for g in body.glossary_ids if g))
            for gid in selected_gids:
                if glossary_store.get(gid) is None:
                    raise HTTPException(404, "找不到所选的通用术语库。")
            marker = path / ".project-glossary.json"
            if selected_gids:
                subtitles.save(marker, {
                    "glossary_id": selected_gids[0],
                    "glossary_ids": selected_gids,
                })
            else:
                marker.unlink(missing_ok=True)
            rows, edits = load_editing(path)
            merged = subtitles.merged_cues(rows, edits, require_chinese=False)
            return {
                "glossary_ids": selected_gids,
                "term_hints": term_hints(path, merged),
            }

    @app.post("/api/glossaries", status_code=201)
    def create_shared_glossary(body: SharedGlossaryCreate):
        with lock:
            try:
                terms = [entry.model_dump() for entry in body.terms] if body.terms is not None else None
                return glossary_store.create(body.name, terms=terms, tsv=body.tsv)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error

    @app.put("/api/glossaries/{glossary_id}")
    def update_shared_glossary(glossary_id: str, body: SharedGlossaryUpdate):
        with lock:
            try:
                terms = [entry.model_dump() for entry in body.terms] if body.terms is not None else None
                return glossary_store.update(
                    glossary_id,
                    revision=body.revision,
                    name=body.name,
                    terms=terms,
                    tsv=body.tsv,
                )
            except KeyError as error:
                raise HTTPException(404, "找不到该术语库。") from error
            except PermissionError as error:
                raise HTTPException(409, str(error)) from error
            except ValueError as error:
                raise HTTPException(422, str(error)) from error

    @app.delete("/api/glossaries/{glossary_id}", status_code=204)
    def delete_shared_glossary(glossary_id: str):
        with lock:
            try:
                glossary_store.delete(glossary_id)
            except KeyError as error:
                raise HTTPException(404, "找不到该术语库。") from error
            return Response(status_code=204)

    @app.get("/api/caption-presets")
    def list_caption_presets():
        with lock:
            return {"presets": preset_store.list_presets()}

    @app.post("/api/caption-presets", status_code=201)
    def create_caption_preset(body: CaptionPresetPayload):
        with lock:
            try:
                return preset_store.create(body.name, body.layout)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error

    @app.put("/api/caption-presets/{preset_id}")
    def update_caption_preset(preset_id: str, body: CaptionPresetPayload):
        with lock:
            try:
                return preset_store.update(preset_id, name=body.name, layout=body.layout)
            except KeyError as error:
                raise HTTPException(404, "找不到该样式预设。") from error
            except ValueError as error:
                raise HTTPException(422, str(error)) from error

    @app.delete("/api/caption-presets/{preset_id}", status_code=204)
    def delete_caption_preset(preset_id: str):
        with lock:
            try:
                preset_store.delete(preset_id)
            except KeyError as error:
                raise HTTPException(404, "找不到该样式预设。") from error
            return Response(status_code=204)

    @app.post("/api/projects/import-subtitles", status_code=201)
    def import_external_subtitles(body: ImportSubtitlesRequest):
        files = media_files()
        file = files.get(body.media)
        if file is None:
            raise HTTPException(404, "请先选择本地音视频素材。")
        try:
            parsed = subtitle_import.parse_subtitles(body.content, body.filename)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        selected_gids = list(dict.fromkeys(g for g in body.glossary_ids if g))
        with lock:
            for gid in selected_gids:
                if glossary_store.get(gid) is None:
                    raise HTTPException(404, "找不到所选的通用术语库。")
            preset = preset_store.get(body.caption_preset_id) if body.caption_preset_id else None
            if body.caption_preset_id and preset is None:
                raise HTTPException(404, "找不到所选的字幕样式预设。")
            max_end_ms = max(c["end_ms"] for c in parsed)
            try:
                probed_ms = round(audio_media.duration_seconds(ffmpeg, file) * 1000)
                duration_ms = max(probed_ms, max_end_ms)
            except (OSError, subprocess.SubprocessError, ValueError):
                duration_ms = max_end_ms + 1000
            key = f"imp-{uuid4().hex[:10]}"
            folder = output / key
            folder.mkdir(parents=True, exist_ok=True)
            audio = is_audio(file)
            scene = live_scene.normalize_scene("livestream" if audio else body.scene)
            source = {
                "schema": 1,
                "media": file.name,
                "media_size": file.stat().st_size,
                "audio_track": 0,
                "start_ms": 0,
                "duration_ms": duration_ms,
                "model": "imported-subtitles",
                "language": "ja",
                "prompt": "",
                "cues": [
                    {"id": c["id"], "start_ms": c["start_ms"], "end_ms": c["end_ms"], "ja": c["ja"]}
                    for c in parsed
                ],
            }
            if scene == "live":
                source["scene"] = "live"
            if audio:
                source["media_id"] = body.media
            subtitles.save(folder / "source.ja.json", source)
            edit_cues = []
            for c in parsed:
                item = {"id": c["id"], "ja_edit": "", "zh": c["zh"], "note": ""}
                if c["speaker"]:
                    item["speaker"] = c["speaker"]
                if c["segment_type"] == "lyric":
                    item["segment_type"] = "lyric"
                edit_cues.append(item)
            edits = {
                "schema": 1,
                "source_hash": subtitles.fingerprint(source),
                "cues": edit_cues,
            }
            subtitles.save(folder / "translation.json", edits)
            meta = {"scene": scene}
            clean_title = " ".join(body.title.split()).strip()
            if clean_title:
                meta["title"] = clean_title
            subtitles.save(folder / "meta.json", meta)
            if selected_gids:
                subtitles.save(folder / ".project-glossary.json", {
                    "glossary_id": selected_gids[0],
                    "glossary_ids": selected_gids,
                })
            if preset is not None:
                subtitles.save(folder / "caption-layout.json", preset["layout"])
            elif scene == "live" and not audio:
                subtitles.save(folder / "caption-layout.json", caption_layout.default_live_video_layout())
            return {"id": key, "imported_cues": len(parsed), "project": details(key)}

    @app.put("/api/projects/{project}/media")
    def rebind_project_media(project: str, body: RebindMediaRequest):
        with lock:
            path = get_project(project)
            files = media_files()
            file = files.get(body.media)
            if file is None:
                raise HTTPException(404, "找不到所选的本地音视频素材。")
            meta_path = path / "meta.json"
            meta = subtitles.read(meta_path) if meta_path.is_file() else {}
            if not isinstance(meta, dict):
                meta = {}
            meta["media_id"] = body.media
            meta["media_name"] = file.name
            subtitles.save(meta_path, meta)
            return {"project": details(project)}

    @app.post("/api/projects/{project}/shift-timing")
    def shift_project_timing(project: str, body: ShiftTimingRequest):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            target_ids = set(body.ids) if body.ids is not None else None
            deleted = set(edits.get("deleted", []))
            source_by_id = {r["id"]: r for r in rows}
            shifted = 0
            for row in edits["cues"] + edits.get("insertions", []):
                cid = row["id"]
                if cid in deleted:
                    continue
                if target_ids is not None and cid not in target_ids:
                    continue
                src = source_by_id.get(cid)
                cur_s = row.get("start_ms", src["start_ms"] if src else 0)
                cur_e = row.get("end_ms", src["end_ms"] if src else cur_s + MIN_PART_MS)
                dur = max(MIN_PART_MS, cur_e - cur_s)
                new_s = max(0, cur_s + body.offset_ms)
                row["start_ms"] = new_s
                row["end_ms"] = new_s + dur
                shifted += 1
            if shifted:
                subtitles.merged_cues(rows, edits, require_chinese=False)
                save_editing(path, edits)
            return {"shifted": shifted, "project": details(project)}

    video_export_busy = video_export_web.register_video_export_routes(
        app, output=output, lock=lock, ffmpeg=ffmpeg, get_project=get_project, media_files=media_files,
        summary=summary, radio_catalog=radio_catalog, waveform=waveform, load_editing=load_editing,
    )

    @app.get("/api/media/{key}")
    def media(key: str, track: int = Query(default=0, ge=0)):
        file = media_files().get(key)
        if file is None:
            raise HTTPException(404, "未找到原片。")
        if file.parent == audio_dir or (track and is_audio(file)):
            try:
                stat = file.stat()
                version = f"{key}-{stat.st_size}-{stat.st_mtime_ns}-{stat.st_ctime_ns}"
                if track:
                    version += f"-track{track}"
                preview = cache / "audio-previews" / f"{version}.m4a"
                with preview_lock:
                    audio_media.prepare_preview(ffmpeg, file, preview, track=track)
            except (OSError, subprocess.SubprocessError) as error:
                raise HTTPException(422, "无法生成音频预览，请检查音频文件和 FFmpeg。") from error
            return FileResponse(preview, media_type="audio/mp4")
        return FileResponse(file)

    @app.post("/api/media/upload", status_code=201)
    async def upload_media(
        request: Request,
        filename: str = Query(default="media.mp4", max_length=180),
        kind: Literal["auto", "video", "audio"] = Query(default="auto"),
    ):
        safe_name = _safe_media_name(filename)
        ext = Path(safe_name).suffix.lower()
        is_aud = kind == "audio" or (kind == "auto" and ext not in {".mp4", ".webm", ".m4v"})
        dest_dir = audio_dir if is_aud else media_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        temp_path = dest_dir / f".upload-{uuid4().hex[:12]}{ext or '.tmp'}"
        hasher = hashlib.sha256()
        total_bytes = 0
        try:
            with temp_path.open("wb") as fp:
                async for chunk in request.stream():
                    if not chunk:
                        continue
                    total_bytes += len(chunk)
                    if total_bytes > MAX_MEDIA_UPLOAD_BYTES:
                        raise HTTPException(413, "单个素材文件不能超过 2 GB。")
                    hasher.update(chunk)
                    fp.write(chunk)
            if total_bytes == 0:
                raise HTTPException(422, "上传文件为空。")
            decodable = await run_in_threadpool(audio_media.can_decode, ffmpeg, temp_path)
            if not decodable and not is_aud:
                try:
                    await run_in_threadpool(burn_video.video_dimensions, ffmpeg, temp_path)
                    decodable = True
                except ValueError:
                    decodable = False
            if not decodable:
                raise HTTPException(422, "无法解码该音视频文件，请确认文件未损坏且格式受支持。")
            digest = hasher.hexdigest()
            target = dest_dir / safe_name
            if target.is_file():
                existing_hash = hashlib.sha256()
                with target.open("rb") as existing_fp:
                    for block in iter(lambda: existing_fp.read(1024 * 1024), b""):
                        existing_hash.update(block)
                if existing_hash.hexdigest() == digest:
                    temp_path.unlink(missing_ok=True)
                else:
                    target = dest_dir / f"{target.stem}-{digest[:6]}{target.suffix}"
                    os.replace(temp_path, target)
            else:
                os.replace(temp_path, target)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise
        return {
            "id": media_id(target, audio=is_aud),
            "name": target.name,
            "audio_only": is_aud,
            "size": target.stat().st_size,
        }

    @app.patch("/api/projects/{project}")
    def rename_project(project: str, body: ProjectRename):
        with lock:
            path = get_project(project)
            meta_path = path / "meta.json"
            meta = subtitles.read(meta_path) if meta_path.is_file() else {}
            if not isinstance(meta, dict):
                meta = {}
            if body.title is not None:
                cleaned = " ".join(body.title.split())
                if cleaned:
                    meta["title"] = cleaned
                else:
                    meta.pop("title", None)
            if body.scene is not None:
                meta["scene"] = live_scene.normalize_scene(body.scene)
            subtitles.save(meta_path, meta)
            return summary(path)

    @app.delete("/api/projects/{project}")
    def delete_project(project: str):
        with lock:
            path = get_project(project)
            if project in dialogue_running or any(j["state"] == "running" and j["project"] == project for j in jobs.values()):
                raise HTTPException(409, "该工程有后台任务正在运行，请等待完成后再删除。")
            if video_export_busy():
                raise HTTPException(409, "当前有视频压制任务正在运行，请稍后再删除工程。")
            shutil.rmtree(path)
            catalog = radio_catalog()
            if project in catalog.get("episodes", {}):
                catalog["episodes"].pop(project, None)
                subtitles.save(radio_file, catalog)
            return {"deleted": project}

    @app.get("/api/poster/{project}")
    def poster(project: str):
        files = media_files()
        info = summary(get_project(project), files)
        file = files.get(info["media"])
        if file is None or info["audio_only"]:
            raise HTTPException(404)
        try:
            shot = subprocess.run([ffmpeg, "-nostdin", "-loglevel", "error", "-threads", "2",
                                   "-ss", str(info["start"] / 1000 + 1.5), "-i", str(file),
                                   "-frames:v", "1", "-vf", "scale=960:-2", "-f", "mjpeg", "pipe:1"],
                                  capture_output=True, timeout=15, check=True)
        except (OSError, subprocess.SubprocessError) as error:
            raise HTTPException(422, "无法读取预览画面。") from error
        return Response(shot.stdout, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/api/projects/{project}/waveform")
    def project_waveform(project: str):
        path = get_project(project)
        source = subtitles.read(path / "source.ja.json")
        files = media_files()
        file = files.get(project_media_id(path, source, files))
        if file is None:
            raise HTTPException(404, "找不到工程的音视频素材。")
        try:
            stat = file.stat()
            peaks = waveform(file, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns,
                             source.get("audio_track", 0), source["start_ms"], source["duration_ms"])
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise HTTPException(422, "无法读取音频波形。") from error
        return {"peaks": peaks}

    @app.get("/api/projects/{project}")
    def details(project: str):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            merged = subtitles.merged_cues(rows, edits, require_chinese=False)
            reviews = neon_review_rows(path)
            flags = {cue_id: item["neon_note"] for cue_id, item in reviews.items()}
            for issue in edits.get("review", {}).get("unresolved", []):
                for cue_id in issue["ids"]:
                    flags.setdefault(cue_id, issue["detail"])
            note_by_id = {item["id"]: item.get("note", "") for item in edits["cues"] + edits.get("insertions", [])}
            resolved = set(edits.get("web_resolved", []))
            deleted_ids = set(edits.get("deleted", []))
            deleted_cues = []
            if deleted_ids:
                source_by_id = {r["id"]: r for r in rows}
                for item in edits["cues"] + edits.get("insertions", []):
                    if item["id"] not in deleted_ids:
                        continue
                    src = source_by_id.get(item["id"])
                    start_ms = item.get("start_ms", src["start_ms"] if src else 0)
                    end_ms = item.get("end_ms", src["end_ms"] if src else start_ms + MIN_PART_MS)
                    ja = (item.get("ja_edit") or "").strip() if "ja_edit" in item else item.get("ja", "").strip()
                    if not ja and src:
                        ja = src["ja"]
                    deleted_cues.append(dict(id=item["id"], start=start_ms, end=end_ms, ja=ja, zh=item.get("zh", "").strip()))
                deleted_cues.sort(key=lambda item: item["start"])
            style_file = path / "caption-layout.json"
            info = summary(path)
            return dict(**info, revision=subtitles.fingerprint(edits),
                        glossary_ids=project_glossary_ids(path),
                        caption_layout=subtitles.read(style_file) if style_file.is_file() else None, cues=[
                dict(id=row["id"], start=row["start_ms"], end=row["end_ms"],
                     ja=row["ja"], zh=row["zh"], note=note_by_id[row["id"]], speaker=row.get("speaker", ""),
                     segment_type="lyric" if row.get("segment_type") == "lyric" else "dialogue",
                     flag=flags.get(row["id"], ""), resolved=row["id"] in resolved,
                     suggestion=correction_for(row, reviews.get(row["id"])))
                for row in merged
            ], deleted_cues=deleted_cues, candidates=review_candidates(path, merged),
                dialogue=dialogue_findings(path, merged) if info["audio_only"] else [],
                dialogue_scan=dialogue_scan(path) if info["audio_only"] else {"state": "idle"},
                term_hints=term_hints(path, merged, info), semantic=semantic_review.findings(merged))

    @app.put("/api/projects/{project}/caption-layout")
    def save_caption_layout(project: str, body: dict):
        with lock:
            path = get_project(project)
            source = subtitles.read(path / "source.ja.json")
            try:
                layout = caption_layout.validate(body, source["duration_ms"])
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            subtitles.save(path / "caption-layout.json", layout)
        return layout

    def ensure_revision(edits, revision):
        if subtitles.fingerprint(edits) != revision:
            raise HTTPException(409, "工程已被修改。请重新打开工程，再保存更改。")

    @app.put("/api/projects/{project}")
    def update(project: str, body: Edits):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            by_id = {item["id"]: item for item in edits["cues"] + edits.get("insertions", [])}
            source_by_id = {r["id"]: r for r in rows}
            deleted = set(edits.get("deleted", []))
            resolved = set(edits.get("web_resolved", []))
            for change in body.cues:
                row = by_id.get(change.id)
                if row is None or change.id in deleted or not change.ja.strip():
                    raise HTTPException(422, "字幕 ID 或日语内容无效。")
                row["ja_edit" if "ja_edit" in row else "ja"] = " ".join(change.ja.splitlines()).strip()
                row["zh"] = " ".join(change.zh.splitlines()).strip()
                row["note"] = change.note.strip()
                if change.start is not None or change.end is not None:
                    src = source_by_id.get(change.id)
                    start_ms = change.start if change.start is not None else row.get("start_ms", src["start_ms"] if src else 0)
                    end_ms = change.end if change.end is not None else row.get("end_ms", src["end_ms"] if src else 0)
                    if start_ms < 0 or end_ms - start_ms < MIN_PART_MS:
                        raise HTTPException(422, f"字幕起止时间无效，时长至少需 {MIN_PART_MS} 毫秒。")
                    row["start_ms"] = start_ms
                    row["end_ms"] = end_ms
                if change.speaker is not None:
                    speaker = " ".join(change.speaker.split())
                    if speaker:
                        row["speaker"] = speaker
                    else:
                        row.pop("speaker", None)
                if change.segment_type is not None:
                    if change.segment_type == "lyric":
                        row["segment_type"] = "lyric"
                    else:
                        row.pop("segment_type", None)
                if change.resolved:
                    resolved.add(change.id)
                else:
                    resolved.discard(change.id)
            edits["web_resolved"] = sorted(resolved)
            try:
                merged = subtitles.merged_cues(rows, edits, require_chinese=False)
            except ValueError as error:
                raise HTTPException(422, f"字幕时间轴或内容无效：{error}") from error
            save_editing(path, edits)
            return {"revision": subtitles.fingerprint(edits), "dialogue": dialogue_findings(path, merged),
                    "term_hints": term_hints(path, merged), "semantic": semantic_review.findings(merged)}

    @app.get("/api/projects/{project}/split-hints/{cue_id}")
    def hints(project: str, cue_id: str):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            merged = subtitles.merged_cues(rows, edits, require_chinese=False)
            cue = next((item for item in merged if item["id"] == cue_id), None)
            if cue is None:
                raise HTTPException(404, "找不到这条字幕。")
            original = cue.get("split_from", cue_id)
            words = next((row.get("words", []) for row in rows if row["id"] == original), [])
            reference = path / "independent-asr.json"
            alternate = [round(row["start"] * 1000) for row in subtitles.read(reference)] if reference.is_file() else []
            return {"hints": split_hints(cue, words, alternate), "min_part_ms": MIN_PART_MS}

    @app.post("/api/projects/{project}/split")
    def split(project: str, body: SplitRequest):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            new_id = f"split-{uuid4().hex[:12]}"
            def one_line(part):
                return {key: " ".join(text.splitlines()).strip() for key, text in part.model_dump().items()}
            try:
                apply_split(rows, edits, body.id, body.at_ms, one_line(body.left), one_line(body.right), new_id)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            save_editing(path, edits)
            return {"id": new_id, "project": details(project)}

    @app.post("/api/projects/{project}/merge")
    def merge_cue(project: str, body: MergeRequest):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            try:
                kept_id = apply_merge(rows, edits, body.id, body.next_id)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            save_editing(path, edits)
            return {"id": kept_id, "project": details(project)}

    @app.post("/api/projects/{project}/delete-cue")
    def delete_cue(project: str, body: CueActionRequest):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            try:
                next_id = apply_delete(rows, edits, body.id)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            save_editing(path, edits)
            return {"id": next_id, "project": details(project)}

    @app.post("/api/projects/{project}/restore-cue")
    def restore_cue(project: str, body: CueActionRequest):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            try:
                restored_id = apply_restore(rows, edits, body.id)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            save_editing(path, edits)
            return {"id": restored_id, "project": details(project)}

    @app.post("/api/projects/{project}/insert-cue")
    def insert_cue(project: str, body: InsertCueRequest):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            new_id = f"manual-{uuid4().hex[:12]}"
            try:
                apply_insert(rows, edits, body.start_ms, body.end_ms, new_id, body.ja, body.zh)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            save_editing(path, edits)
            return {"id": new_id, "project": details(project)}

    @app.get("/api/projects/{project}/lyrics")
    def get_project_lyrics(project: str):
        with lock:
            path = get_project(project)
            lyrics_file = path / "reference-lyrics.txt"
            text = lyrics_file.read_text(encoding="utf-8") if lyrics_file.is_file() else ""
            return {"lyrics": text, "songs": live_scene.parse_reference_lyrics(text)}

    @app.post("/api/projects/{project}/lyrics/align")
    def align_project_lyrics(project: str, body: LyricsAlignRequest):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            source = subtitles.read(path / "source.ja.json")
            lyrics_text = (body.lyrics or "").strip()
            lyrics_file = path / "reference-lyrics.txt"
            if lyrics_text:
                subtitles.write(lyrics_file, lyrics_text + "\n")
            merged = subtitles.merged_cues(rows, edits, require_chinese=False)
            matches = live_scene.align_cues_with_lyrics(merged, lyrics_text, min_similarity=body.min_similarity)
            song_cards = live_scene.song_title_cards(
                matches,
                project_start_ms=int(source.get("start_ms", 0)),
                project_duration_ms=int(source.get("duration_ms", 0)),
            )
            if not body.apply:
                return {
                    "matches": matches,
                    "songs": live_scene.parse_reference_lyrics(lyrics_text),
                    "song_cards": song_cards,
                }

            selected_set = set(body.selected_ids) if body.selected_ids is not None else {m["id"] for m in matches}
            edit_by_id = {item["id"]: item for item in edits["cues"] + edits.get("insertions", [])}
            resolved = set(edits.get("web_resolved", []))
            applied_ids: list[str] = []
            filled_zh_ids: list[str] = []
            filled_speaker_ids: list[str] = []
            for m in matches:
                cid = m["id"]
                if cid not in selected_set:
                    continue
                row = edit_by_id.get(cid)
                if row is None:
                    continue
                row["ja_edit" if "ja_edit" in row else "ja"] = m["matched_ja"]
                if body.apply_zh and m.get("matched_zh"):
                    row["zh"] = m["matched_zh"]
                    filled_zh_ids.append(cid)
                if body.apply_speaker and m.get("matched_speaker"):
                    row["speaker"] = m["matched_speaker"]
                    filled_speaker_ids.append(cid)
                if body.mark_lyric:
                    row["segment_type"] = "lyric"
                resolved.discard(cid)
                applied_ids.append(cid)
            if applied_ids:
                edits["web_resolved"] = sorted(resolved)
                subtitles.merged_cues(rows, edits, require_chinese=False)
                save_editing(path, edits)
            return {
                "applied_ids": applied_ids,
                "filled_zh_ids": filled_zh_ids,
                "filled_speaker_ids": filled_speaker_ids,
                "matches": matches,
                "song_cards": song_cards,
                "project": details(project),
            }

    @app.post("/api/projects/{project}/segment-types")
    def update_segment_types(project: str, body: SegmentTypeBatchRequest):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            edit_by_id = {item["id"]: item for item in edits["cues"] + edits.get("insertions", [])}
            updated = 0
            for cid in dict.fromkeys(body.ids):
                row = edit_by_id.get(cid)
                if row is None:
                    continue
                if body.segment_type == "lyric":
                    row["segment_type"] = "lyric"
                else:
                    row.pop("segment_type", None)
                updated += 1
            subtitles.merged_cues(rows, edits, require_chinese=False)
            save_editing(path, edits)
            return {"updated": updated, "project": details(project)}

    @app.post("/api/projects/{project}/clean-lyric-punctuation")
    def clean_project_lyric_punctuation(project: str, body: CleanLyricPunctRequest):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            target_set = set(body.ids) if body.ids is not None else None
            cleaned_count = 0
            for row in edits["cues"] + edits.get("insertions", []):
                if target_set is not None:
                    if row["id"] not in target_set:
                        continue
                elif row.get("segment_type") != "lyric":
                    continue
                zh = row.get("zh", "")
                if not zh.strip():
                    continue
                new_zh = live_scene.clean_lyric_punctuation(zh)
                if new_zh != zh:
                    row["zh"] = new_zh
                    cleaned_count += 1
            if cleaned_count:
                subtitles.merged_cues(rows, edits, require_chinese=False)
                save_editing(path, edits)
            return {"cleaned": cleaned_count, "project": details(project)}

    @app.post("/api/projects/{project}/retranslate")
    def retranslate_cues(project: str, body: RetranslateRequest):
        use_cloud = body.provider == "cloud"
        cloud_cfg = None
        if use_cloud:
            cloud_cfg = cloud_translation.load_config(cache)
            if cloud_cfg is None:
                raise HTTPException(422, "请先在顶栏「模型 API」中配置在线翻译接口与密钥。")
        elif not (llama_server.is_file() and translation_model.is_file()):
            raise HTTPException(422, "本地翻译模型或运行程序尚未安装。")
        with retranslate_lock:
            with lock:
                if not use_cloud and (dialogue_running or any(j["state"] == "running" for j in jobs.values())):
                    raise HTTPException(409, "已有转写或翻译任务正在运行，请稍后再局部重译。")
                path = get_project(project)
                rows, edits = load_editing(path)
                ensure_revision(edits, body.revision)
                merged = subtitles.merged_cues(rows, edits, require_chinese=False)
                by_id = {cue["id"]: cue for cue in merged}
                target_ids = list(dict.fromkeys(body.ids))
                if any(cue_id not in by_id for cue_id in target_ids):
                    raise HTTPException(422, "包含无效或已删除的字幕 ID。")
                target_cues = [
                    dict(
                        id=cid, ja=by_id[cid]["ja"], start_ms=by_id[cid]["start_ms"], end_ms=by_id[cid]["end_ms"],
                        **({"segment_type": "lyric"} if by_id[cid].get("segment_type") == "lyric" else {}),
                    )
                    for cid in target_ids
                ]
                proj_info = summary(path)
                proj_scene = proj_info.get("scene", "livestream")
                terms = project_terms(path, proj_info)

            try:
                if use_cloud:
                    translated = cloud_translation.translate_subtitle_subset(
                        cloud_cfg, merged, target_ids, terms, batch_size=12, context_radius=5, scene=proj_scene,
                    )
                else:
                    with local_translation.server(llama_server, translation_model, translation_gpu_layers) as complete:
                        translated = local_translation.translate(
                            complete,
                            dict(request_id=f"retranslate-{uuid4().hex[:8]}", cues=target_cues, context=[], glossary=terms),
                            enforce_terms=bool(terms),
                            kind="subtitle",
                            scene=proj_scene,
                        )
            except (RuntimeError, ValueError) as error:
                raise HTTPException(502, str(error)) from error

            with lock:
                rows, edits = load_editing(path)
                ensure_revision(edits, body.revision)
                edit_by_id = {item["id"]: item for item in edits["cues"] + edits.get("insertions", [])}
                resolved = set(edits.get("web_resolved", []))
                for item in translated["cues"]:
                    row = edit_by_id.get(item["id"])
                    if row is None:
                        continue
                    row["zh"] = " ".join(item["zh"].splitlines()).strip()
                    row["note"] = item.get("note", "").strip()
                    resolved.discard(item["id"])
                edits["web_resolved"] = sorted(resolved)
                subtitles.merged_cues(rows, edits, require_chinese=False)
                save_editing(path, edits)
                return {"updated": translated["cues"], "project": details(project)}

    @app.post("/api/projects/{project}/candidates")
    def accept_candidate(project: str, body: Candidate):
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            ensure_revision(edits, body.revision)
            report = path / "gap-review/candidates.json"
            candidate = next((r for r in subtitles.read(report)["cues"] if r["id"] == body.id), None) if report.is_file() else None
            if candidate is None:
                raise HTTPException(404, "找不到这条复识候选。")
            if candidate.get("kind") == "overlap":
                raise HTTPException(409, "叠话提示需要回听原声，请在原句中校对。")
            for cue in subtitles.merged_cues(rows, edits, require_chinese=False):
                if cue["start_ms"] < candidate["end_ms"] and candidate["start_ms"] < cue["end_ms"]:
                    raise HTTPException(409, "这条候选与已存在的字幕重叠，请先确认时间轴。")
            edits.setdefault("insertions", []).append(dict(candidate, zh="", note="复识候选已加入，待补中文。"))
            save_editing(path, edits)
        return details(project)

    @app.post("/api/projects/{project}/export/{name}")
    def download(project: str, name: str, layout: dict | None = None):
        if name not in EXPORTS:
            raise HTTPException(404)
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            style_file = path / "caption-layout.json"
            if name == "ja-zh.ass" and (layout is not None or style_file.is_file()):
                source = subtitles.read(path / "source.ja.json")
                try:
                    style = layout if layout is not None else subtitles.read(style_file)
                    result = caption_layout.render_ass(subtitles.merged_cues(rows, edits, require_chinese=False),
                                                       source, style)
                except ValueError as error:
                    raise HTTPException(422, str(error)) from error
                subtitles.write(save_editing(path, edits) / name, result)
                content = result.encode()
            elif name == "ja.srt":
                merged = subtitles.merged_cues(rows, edits, require_chinese=False)
                content = subtitles.srt(merged, lambda cue: cue["ja"]).encode()
            else:
                directory = save_editing(path, edits)
                try:
                    subtitles.export(SimpleNamespace(out=directory,
                                                     layout=subtitles.read(style_file) if style_file.is_file() else None))
                except ValueError as error:
                    raise HTTPException(422, "还有字幕缺少中文。请补齐后导出。") from error
                content = (directory / name).read_bytes()
        return Response(content, media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    def review_context(project, body):
        path = get_project(project)
        rows, edits = load_editing(path)
        ensure_revision(edits, body.revision)
        source = subtitles.read(path / "source.ja.json")
        merged = subtitles.merged_cues(rows, edits, require_chinese=False)
        by_id = {cue["id"]: cue for cue in merged}
        if body.candidate:
            item = next((cue for cue in review_candidates(path, merged) if cue["id"] == body.id), None)
            if item is None:
                raise HTTPException(404, "找不到这条复识候选。")
            target = dict(id=item["id"], start_ms=item["start"], end_ms=item["end"], ja=item["ja"], zh="")
            kind, destination = item["kind"], item["cue_id"]
        else:
            target = by_id.get(body.id)
            if target is None:
                raise HTTPException(404, "找不到这条字幕。")
            kind, destination = "cue", body.id
        try:
            scene = manual_review.exchange(project, source, target, kind, destination, merged)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return path, source, rows, edits, scene, by_id.get(destination)

    @app.post("/api/projects/{project}/gemini-review/packet")
    def gemini_packet(project: str, body: ReviewPacket):
        with lock:
            _, source, _, _, scene, _ = review_context(project, body)
            files = media_files()
            media = files.get(source_media_id(source, files))
            if media is None or ("media_size" in source and media.stat().st_size != source["media_size"]):
                raise HTTPException(409, "请在本地媒体库放回这份工程所用的原片。")
            if body.frame and is_audio(media):
                raise HTTPException(422, "这个工程使用音轨，校对包可以附带音频。")
        start = scene["clip_start_ms"] / 1000
        duration = (scene["clip_end_ms"] - scene["clip_start_ms"]) / 1000
        payload = BytesIO()
        try:
            with TemporaryDirectory(prefix="gemini-review-") as temp, ZipFile(payload, "w") as packet:
                wav = Path(temp) / "audio.wav"
                subtitles.extract_audio(media, ffmpeg, source.get("audio_track", 0), start, duration, wav)
                if wav.stat().st_size < 100:
                    raise HTTPException(422, "这个区间没有可用的音频。")
                packet.write(wav, "audio.wav")
                packet.writestr("prompt.txt", manual_review.prompt(scene))
                packet.writestr("context.json", json.dumps(scene, ensure_ascii=False, indent=2))
                if body.frame:
                    target = scene["target"]
                    at = (target["start_ms"] + target["end_ms"]) / 2000
                    picture = subprocess.run([ffmpeg, "-nostdin", "-loglevel", "error", "-ss", str(at),
                                              "-i", str(media), "-frames:v", "1", "-vf", "scale=960:-2",
                                              "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
                                             capture_output=True, timeout=15, check=True)
                    if not picture.stdout:
                        raise HTTPException(422, "这段原片没有可用画面，请取消附加截图后重试。")
                    packet.writestr("frame.jpg", picture.stdout)
        except (OSError, subprocess.SubprocessError) as error:
            raise HTTPException(422, "无法截取校对素材，请检查本地原片和音轨。") from error
        filename = f"gemini-review-{scene['target']['start_ms']}.zip"
        return Response(payload.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.post("/api/projects/{project}/gemini-review/import")
    def gemini_import(project: str, body: ReviewImport):
        with lock:
            path, _, rows, edits, scene, current = review_context(project, body)
            try:
                result = manual_review.parse_suggestion(body.text, scene)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            original = manual_review.cue_text(current or scene["target"])
            proposed = {key: result[key] or original[key] for key in ("ja", "zh")}
            if current is None:
                can_apply = scene["kind"] != "overlap" and bool(result["ja"])
            else:
                can_apply = bool(result["note"]) or any(proposed[key] != original[key] for key in ("ja", "zh"))
            preview = dict(original=original, proposed=proposed, note=result["note"],
                           uncertain=result["uncertain"], insertion=current is None, can_apply=can_apply)
            if not body.apply:
                return preview
            if not can_apply:
                raise HTTPException(422, "这条建议没有可采纳的内容。")

            resolved = set(edits.get("web_resolved", []))
            cue_id = original["id"]
            if current is None:
                row = dict(original, **proposed, note=result["note"])
                edits.setdefault("insertions", []).append(row)
            else:
                row = next(row for row in edits["cues"] + edits.get("insertions", []) if row["id"] == cue_id)
                row["ja_edit" if "ja_edit" in row else "ja"] = proposed["ja"]
                row["zh"] = proposed["zh"]
                if result["note"]:
                    note = "Gemini 网页复核：" + result["note"]
                    existing = row.get("note", "")
                    if note not in existing.splitlines():
                        row["note"] = (existing + "\n" + note).strip()[-4000:]
            if result["uncertain"] or not proposed["zh"]:
                resolved.discard(cue_id)
            elif result["ja"] or result["zh"]:
                resolved.add(cue_id)
            edits["web_resolved"] = sorted(resolved)
            subtitles.merged_cues(rows, edits, require_chinese=False)
            save_editing(path, edits)
            return {"project": details(project), "id": cue_id}

    def merge_retried_translation(folder):
        if editing_dir(folder).name != "web-edits":
            return
        manual_rows, manual_edits = load_editing(folder)
        auto_rows, auto_edits = subtitles.load_project(folder / "neon-reviewed")
        manual_text = {row["id"]: row for row in subtitles.merged_cues(manual_rows, manual_edits, require_chinese=False)}
        translated = {row["id"]: row for row in subtitles.merged_cues(auto_rows, auto_edits)}
        updates = False
        for edit in manual_edits["cues"] + manual_edits.get("insertions", []):
            candidate = translated.get(edit["id"])
            current = manual_text.get(edit["id"])
            if current is None:
                continue
            if not current["zh"] and candidate and current["ja"] == candidate["ja"]:
                edit["zh"] = candidate["zh"]
                updates = True
        if updates:
            save_editing(folder, manual_edits)

    def publish_local_translation(folder, translation_run):
        draft = translation_run / "translated"
        translated_rows, translated_edits = subtitles.load_project(draft)
        translated_notes = {item["id"]: item["note"] for item in translated_edits["cues"]}
        translated = {row["id"]: row for row in subtitles.merged_cues(translated_rows, translated_edits)}
        with lock:
            rows, edits = load_editing(folder)
            repair_file = translation_run / "repaired-edits.json"
            if repair_file.is_file():
                repaired = subtitles.read(repair_file)
                if repaired["source_hash"] != edits["source_hash"]:
                    raise ValueError("自动修订与当前日语底稿不匹配。")
                subtitle_repair.merge_repairs(rows, edits, repaired,
                                              subtitles.merged_cues(rows, edits, require_chinese=False))
            merged = {row["id"]: row for row in subtitles.merged_cues(rows, edits, require_chinese=False)}
            unresolved = edits.setdefault("review", {}).setdefault("unresolved", [])
            flagged_ids = {cue_id for issue in unresolved for cue_id in issue["ids"]}
            for edit in edits["cues"] + edits.get("insertions", []):
                cue_id = edit["id"]
                current = merged.get(cue_id)
                if current is None:
                    continue
                candidate = translated.get(cue_id)
                if current["zh"] or not candidate or any(
                        current[key] != candidate[key] for key in ("ja", "start_ms", "end_ms")):
                    continue
                edit["zh"] = candidate["zh"]
                flags = [translated_notes[cue_id]]
                if (current.get("avg_logprob", 0) < -0.75 or current.get("no_speech_prob", 0) > 0.55
                        or re.search(r"(.{2,16})\1{3,}", current["ja"])):
                    flags.append("日语转写存在低置信度或重复，请回听。")
                reasons = " ".join(filter(None, flags))
                if reasons:
                    edit["note"] = "\n".join(dict.fromkeys(filter(None, [edit.get("note"), reasons])))
                    if cue_id not in flagged_ids:
                        unresolved.append(dict(ids=[cue_id], detail=reasons))
            directory = save_editing(folder, edits)
            if any(not row["zh"] for row in subtitles.merged_cues(rows, edits, require_chinese=False)):
                raise ValueError("有手动修改或补入的字幕缺少中文。补译这些条目后可继续导出。")
            subtitles.export(SimpleNamespace(out=directory))

    def run_pipeline(job_id, file):
        with lock:
            job = jobs[job_id]
        body = NewProject.model_validate(job["request"])
        folder = output / job["project"]
        run_version = (job.get("local_translation_version") if job["completed"] >= LOCAL_DRAFT_READY
                       else local_translation.PROMPT_VERSION)
        # Old completed stages can still publish their existing draft. An unfinished
        # translation uses a directory tied to the current prompt, keeping the old batches intact.
        translation_run = folder / (f"local-translation-v{run_version}" if run_version is not None else "local-translation")
        script = Path(__file__).with_name("subtitles.py")
        env = os.environ.copy()
        libs = str(cache / "asr-libs")
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [libs, env.get("PYTHONPATH")]))
        env["FFMPEG"] = ffmpeg
        cuda_env = env
        cuda_runtime = cache / "cuda-runtime"
        if cuda_recheck and cuda_runtime.is_dir():
            cuda_env = dict(env, PATH=os.pathsep.join(filter(None, [str(cuda_runtime), env.get("PATH")])))
        glossary = job.get("glossary", "")
        glossary_path = store.directory / f"{job_id}.glossary.tsv"
        glossary_args = ["--glossary", str(glossary_path)] if glossary else []
        recheck_args = ["recheck-gaps", str(file), "--short-gaps",
                        "--model", local_model("kotoba-whisper-v2.0-faster", "kotoba-tech/kotoba-whisper-v2.0-faster"),
                        *glossary_args]
        repair_args = ["--repair"] if job.get("local_repair") else []
        if repair_args:
            recheck_args.extend(["--confirm-model", local_model("faster-whisper-small", "small")])
        overlap_model = cache / "models" / "pyannote-segmentation-3.0" / "model.int8.onnx"
        if overlap_model.is_file():
            recheck_args.extend(["--overlap-model", str(overlap_model)])
        chunk_dir = store.directory / f"{job_id}-transcribe-chunks"
        use_turbo = getattr(body, "asr_model", "small") == "large-v3-turbo"
        proj_scene = live_scene.normalize_scene(getattr(body, "scene", "livestream"))
        scene_args = ["--scene", proj_scene] if proj_scene != "livestream" else []
        use_vocal_sep = (
            bool(getattr(body, "vocal_sep", False))
            and proj_scene == "live"
            and vocal_separation.is_installed(cache)
        )
        vocal_sep_args = ["--vocal-sep-model", str(vocal_separation.default_model_path(cache))] if use_vocal_sep else []
        lyric_prompt = live_scene.extract_lyric_prompt_terms(getattr(body, "reference_lyrics", "")) if proj_scene == "live" else ""
        prompt_args = ["--prompt", lyric_prompt] if lyric_prompt else []
        asr_model_arg = (
            local_model("faster-whisper-large-v3-turbo", "deepdml/faster-whisper-large-v3-turbo-ct2")
            if use_turbo else local_model("faster-whisper-small", "small")
        )
        if use_vocal_sep and use_turbo:
            transcribe_label = "正在分离人声并高精度转写日语（large-v3-turbo）"
        elif use_vocal_sep:
            transcribe_label = "正在分离人声并转写日语"
        elif use_turbo:
            transcribe_label = "正在高精度转写日语（large-v3-turbo）"
        else:
            transcribe_label = "正在转写日语"
        steps = [
            (transcribe_label,
             ["transcribe", str(file), "--start", str(body.start), "--duration", str(body.duration),
              *(["--media-id", body.media] if file.parent == audio_dir else []),
              "--checkpoint-dir", str(chunk_dir),
              "--model", asr_model_arg, *scene_args, *vocal_sep_args, *prompt_args, *glossary_args]),
            ("正在用 GPU 复识漏句" if cuda_recheck else "正在复识漏句", recheck_args),
        ]
        if body.neon:
            steps.extend([
                ("正在用 Neon 翻译", ["neon-review", *glossary_args]),
                ("正在生成双语初稿", ["neon-export", "--decisions", str(folder / "neon-review/decisions.template.json")]),
            ])
        elif body.local_translation:
            steps.extend([
                ("正在本地分批翻译", ["batch-translate", "--run", str(translation_run),
                                  "--local-model", str(translation_model), "--llama-server", str(llama_server),
                                  "--gpu-layers", translation_gpu_layers, "--batch-size", "12", *repair_args,
                                  *scene_args, *glossary_args]),
                ("正在校验并导出双语字幕", ["publish-local"]),
            ])
        elif body.cloud_translation:
            cloud_run = folder / f"cloud-translation-v{cloud_translation.PROMPT_VERSION}"
            translation_run = cloud_run
            steps.extend([
                ("正在用在线 API 上下文翻译", ["batch-translate", "--run", str(cloud_run),
                                          "--cloud-config", str(cloud_translation.config_path(cache)),
                                          "--batch-size", "12", *repair_args, *scene_args, *glossary_args]),
                ("正在校验并导出双语字幕", ["publish-local"]),
            ])

        last_output = []

        def run_step(args, destination, process_env=env):
            result = subprocess.run([python, "-X", "utf8", str(script), *args, "--out", str(destination)],
                                    capture_output=True, encoding="utf8", errors="replace", env=process_env)
            if result.returncode:
                raw_out = (result.stderr or result.stdout or "").strip()
                last_output[:] = tail_lines(raw_out)
                lines = raw_out.splitlines()
                raise RuntimeError(lines[-1] if lines else "字幕处理命令退出。")

        try:
            if media_snapshot(file) != job["input"]:
                raise ValueError("原片已被替换或修改。请恢复原文件，或为新文件创建工程。")
            if glossary:
                subtitles.write(glossary_path, glossary)
            for index in range(job["completed"], len(steps)):
                label, args = steps[index]
                with lock:
                    job = store.save(
                        job,
                        label=label,
                        step=index + 1,
                        logs=append_log(job, f"开始阶段 {index + 1}/{len(steps)}：{label}", step=index + 1),
                    )
                if args[0] == "transcribe":
                    # Commit the entire first draft together. A partial run lives outside the project directory
                    # while per-chunk checkpoints persist in chunk_dir for resumable long-audio transcription.
                    if folder.exists():
                        subtitles.load_project(folder)
                    else:
                        with TemporaryDirectory(prefix="transcribe-", dir=store.directory) as temp:
                            draft = Path(temp) / "draft"
                            if use_turbo and cuda_recheck:
                                try:
                                    run_step([*args, "--device", "cuda"], draft, cuda_env)
                                except RuntimeError as error:
                                    with lock:
                                        job = store.save(
                                            job,
                                            label="GPU 转写失败，自动回退 CPU 转写",
                                            logs=append_log(job, f"GPU 转写失败（{error}），回退 CPU", level="warn", step=index + 1),
                                        )
                                    run_step(args, draft)
                            else:
                                run_step(args, draft)
                            subtitles.load_project(draft)
                            draft.rename(folder)
                        shutil.rmtree(chunk_dir, ignore_errors=True)
                elif args[0] == "publish-local":
                    publish_local_translation(folder, translation_run)
                elif args[0] == "recheck-gaps" and cuda_recheck:
                    try:
                        run_step([*args, "--device", "cuda"], folder, cuda_env)
                    except RuntimeError as error:
                        with lock:
                            job = store.save(
                                job,
                                label="GPU 复识未完成，正在用 CPU 复识",
                                recheck_cuda_error=str(error),
                                logs=append_log(job, f"GPU 复识失败（{error}），自动回退 CPU", level="warn", step=index + 1),
                            )
                        run_step(args, folder)
                else:
                    run_step(args, folder)
                    if args[0] == "neon-export":
                        merge_retried_translation(folder)
                with lock:
                    if args[0] == "transcribe" and body.radio_episode:
                        catalog = radio_catalog()
                        if job["project"] not in catalog["episodes"]:
                            episode = body.radio_episode.model_dump()
                            episode["title"] = " ".join(episode["title"].split())
                            catalog["episodes"][job["project"]] = episode
                            subtitles.save(radio_file, catalog)
                    if args[0] == "transcribe" and folder.is_dir():
                        selected_gids = list(dict.fromkeys([
                            *(body.glossary_ids or []),
                            *([body.glossary_id] if body.glossary_id else []),
                        ]))
                        if selected_gids:
                            subtitles.save(folder / ".project-glossary.json", {
                                "glossary_id": selected_gids[0],
                                "glossary_ids": selected_gids,
                            })
                        preset_id = getattr(body, "caption_preset_id", None)
                        if preset_id:
                            chosen_preset = preset_store.get(preset_id)
                            if chosen_preset is not None:
                                subtitles.save(folder / "caption-layout.json", chosen_preset["layout"])
                        if proj_scene == "live":
                            meta_path = folder / "meta.json"
                            meta = subtitles.read(meta_path) if meta_path.is_file() else {}
                            if not isinstance(meta, dict):
                                meta = {}
                            meta["scene"] = "live"
                            subtitles.save(meta_path, meta)
                            if not (folder / "caption-layout.json").is_file() and not is_audio(file):
                                subtitles.save(folder / "caption-layout.json", caption_layout.default_live_video_layout())
                            ref_lyrics = (getattr(body, "reference_lyrics", "") or "").strip()
                            if ref_lyrics:
                                subtitles.write(folder / "reference-lyrics.txt", ref_lyrics + "\n")
                            if getattr(body, "default_lyric", False) or ref_lyrics:
                                rows_init, edits_init = subtitles.load_project(folder)
                                changed_init = False
                                if getattr(body, "default_lyric", False):
                                    for item in edits_init["cues"]:
                                        item["segment_type"] = "lyric"
                                    changed_init = True
                                if ref_lyrics:
                                    merged_init = subtitles.merged_cues(rows_init, edits_init, require_chinese=False)
                                    auto_matches = live_scene.align_cues_with_lyrics(merged_init, ref_lyrics, min_similarity=0.62)
                                    by_id_init = {item["id"]: item for item in edits_init["cues"]}
                                    for m in auto_matches:
                                        row_i = by_id_init.get(m["id"])
                                        if row_i is not None:
                                            row_i["ja_edit"] = m["matched_ja"]
                                            row_i["segment_type"] = "lyric"
                                            changed_init = True
                                if changed_init:
                                    subtitles.save(folder / "translation.json", edits_init)
                    fields = {"local_translation_version": run_version} if args[0] == "batch-translate" else {}
                    job = store.save(
                        job,
                        completed=index + 1,
                        available=True,
                        logs=append_log(job, f"完成阶段 {index + 1}/{len(steps)}：{label}", step=index + 1),
                        **fields,
                    )
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            with lock:
                store.save(
                    job,
                    state="error",
                    error=str(error),
                    error_tail=list(last_output) or tail_lines(str(error)),
                    available=has_draft(folder),
                    logs=append_log(job, f"处理出错：{error}", level="error"),
                )
        else:
            with lock:
                store.save(
                    job,
                    state="done",
                    label="字幕初稿已生成",
                    error="",
                    error_tail=[],
                    available=True,
                    logs=append_log(job, "全部阶段完成，字幕初稿已生成"),
                )

    def local_model(name, fallback):
        model = cache / "models" / name
        return str(model) if model.is_dir() else fallback

    @app.post("/api/jobs", status_code=202)
    def start(body: NewProject):
        file = media_files().get(body.media)
        if file is None:
            raise HTTPException(404, "请先选择原片。")
        audio = is_audio(file)
        if body.entire_audio:
            if not audio:
                raise HTTPException(422, "仅音频素材支持处理整段。")
            try:
                duration = audio_media.duration_seconds(ffmpeg, file)
            except (OSError, subprocess.SubprocessError, ValueError) as error:
                raise HTTPException(422, "无法读取音频时长，请手动填写处理范围。") from error
            if not 1 <= duration <= MAX_AUDIO_SECONDS:
                raise HTTPException(422, "完整音频需在 1 秒至 2 小时内。")
            body = body.model_copy(update={"start": 0, "duration": duration})
        elif body.duration < 10 or (not audio and body.duration > MAX_VIDEO_SECONDS):
            raise HTTPException(422, "选段支持 10 秒至 2 小时。")
        if sum(bool(x) for x in (body.neon, body.local_translation, body.cloud_translation)) > 1:
            raise HTTPException(422, "只能选择一种翻译方式。")
        if body.local_translation and not (llama_server.is_file() and translation_model.is_file()):
            raise HTTPException(422, "本地翻译模型或运行程序尚未安装。")
        if body.cloud_translation and cloud_translation.load_config(cache) is None:
            raise HTTPException(422, "请先在顶栏「模型 API」中配置在线翻译接口与密钥。")
        if body.asr_model == "large-v3-turbo" and not (cache / "models/faster-whisper-large-v3-turbo/model.bin").is_file():
            raise HTTPException(422, "尚未安装高精度转写模型（large-v3-turbo），请先运行 .\\download-models.ps1 --only whisper-turbo。")
        if body.vocal_sep and not vocal_separation.is_installed(cache):
            raise HTTPException(422, "尚未安装人声分离模型（UVR-MDX-NET-Voc_FT），请先运行 .\\download-models.ps1 --only vocal-sep。")
        with lock:
            if dialogue_running or any(job["state"] == "running" for job in jobs.values()):
                raise HTTPException(409, "已有一个素材正在处理。")
            episode = body.radio_episode
            if episode and (not is_audio(file) or episode.series_id not in radio_catalog()["series"]):
                raise HTTPException(422, "请选择可用于这个音频工程的系列。")
            selected_gids = list(dict.fromkeys([
                *(body.glossary_ids or []),
                *([body.glossary_id] if body.glossary_id else []),
            ]))
            for gid in selected_gids:
                if glossary_store.get(gid) is None:
                    raise HTTPException(404, "找不到所选的通用术语库。")
            key = uuid4().hex[:12]
            job = dict(id=key, project=f"web-{key}", media_name=file.name, request=body.model_dump(),
                       input=media_snapshot(file), state="running", label="正在准备音轨", error="",
                       error_tail=[], logs=[], step=0, completed=0,
                       total=4 if body.neon or body.local_translation or body.cloud_translation else 2, available=False,
                       local_repair=body.local_translation or body.cloud_translation)
            job["logs"] = append_log(job, f"创建字幕任务：{file.name}", step=0)
            try:
                glossary = glossary_tsv(effective_terms(
                    file, episode.series_id if episode else None, selected_gids, scene=body.scene,
                ))
                if glossary:
                    job["glossary"] = glossary
            except (OSError, ValueError) as error:
                raise HTTPException(422, f"无法使用词表。{error}") from error
            store.save(job)
            pool.submit(run_pipeline, key, file)
            return public_job(job)

    @app.post("/api/jobs/{key}/retry", status_code=202)
    def retry(key: str):
        with lock:
            job = jobs.get(key)
            if job is None:
                raise HTTPException(404, "未找到处理任务。")
            if (job["state"] not in {"interrupted", "error"} or dialogue_running
                    or any(j["state"] == "running" for j in jobs.values())):
                raise HTTPException(409, "当前无法继续该任务，可能已有素材正在处理。")
            file = media_files().get(job["request"]["media"])
            if file is None:
                raise HTTPException(404, "请把原片放回本地媒体库。")
            if media_snapshot(file) != job["input"]:
                raise HTTPException(409, "原片已被修改。请为新文件创建工程。")
            job = store.save(
                job,
                state="running",
                label="正在继续处理",
                error="",
                error_tail=[],
                logs=append_log(job, f"从已完成阶段 {job['completed']}/{job['total']} 继续处理"),
            )
            pool.submit(run_pipeline, key, file)
            return public_job(job)

    @app.get("/api/jobs/{key}")
    def status(key: str):
        with lock:
            if key not in jobs:
                raise HTTPException(404, "未找到处理任务。")
            return public_job(jobs[key])

    manga_out = output.parent / "manga" if output != (root / "data/output/subtitles").resolve() else root / "data/output/manga"
    manga_diagnostics = manga_web.register_manga_routes(
        app, root, cache, runtime, manga_output=manga_out, glossary_store=glossary_store,
    )

    @app.get("/api/diagnostics")
    async def get_diagnostics():
        return await run_in_threadpool(env_doctor.run_diagnostics, root)

    @app.get("/api/jobs")
    def list_all_jobs():
        with lock:
            sub_items = [job_diagnostics(item, kind="subtitle") for item in store.recent(20)]
        manga_items = manga_diagnostics() if callable(manga_diagnostics) else []
        combined = sorted(
            [*sub_items, *manga_items],
            key=lambda item: (item["state"] == "running", item.get("updated_ns", 0)),
            reverse=True,
        )[:25]
        return {"jobs": combined}

    @app.get("/api/jobs/{key}/logs")
    def get_job_logs(key: str):
        with lock:
            if key in jobs:
                return job_diagnostics(jobs[key], kind="subtitle")
        if callable(manga_diagnostics):
            for item in manga_diagnostics():
                if item["id"] == key:
                    return item
        raise HTTPException(404, "未找到处理任务。")

    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/")
    def index():
        if not (dist / "index.html").is_file():
            raise HTTPException(503, "网页还未构建，请在 web 目录运行 npm run build。")
        return FileResponse(dist / "index.html")

    return app


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    uvicorn.run(create_app(args.root, args.output), host="127.0.0.1", port=args.port)
