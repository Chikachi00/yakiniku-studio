"""Serve the local subtitle workbench. Run this on the loopback interface."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import RLock
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

import subtitles
from cue_split import MIN_PART_MS, apply_split, split_hints
from glossary import parse_glossary, read_glossary
from web_jobs import JobStore, has_draft, media_snapshot, public_job


class NewProject(BaseModel):
    media: str
    start: float = Field(ge=0, le=86400, allow_inf_nan=False)
    duration: float = Field(ge=10, le=1800, allow_inf_nan=False)
    neon: bool = False


class Edit(BaseModel):
    id: str
    ja: str = Field(min_length=1, max_length=4000)
    zh: str = Field(max_length=4000)
    note: str = Field(max_length=4000)
    resolved: bool = False


class Edits(BaseModel):
    revision: str
    cues: list[Edit] = Field(max_length=20000)


class Candidate(BaseModel):
    revision: str
    id: str


class SplitText(BaseModel):
    ja: str = Field(min_length=1, max_length=4000)
    zh: str = Field(max_length=4000)


class SplitRequest(BaseModel):
    revision: str
    id: str
    at_ms: int
    left: SplitText
    right: SplitText


MEDIA_TYPES = {".mp4", ".webm", ".m4v", ".mp3", ".wav"}
EXPORTS = {"ja.srt", "zh-Hans.srt", "ja-zh.srt", "ja-zh.ass"}


def media_id(path):
    return hashlib.sha256(path.name.encode()).hexdigest()[:16]


def create_app(root, output=None):
    root = root.resolve()
    output = (output or root / "data/output/subtitles").resolve()
    media_dir = root / "data/input/videos"
    cache = root / "data/cache"
    runtime_path = cache / "runtime.json"
    runtime = subtitles.read(runtime_path) if runtime_path.is_file() else {}
    ffmpeg = runtime.get("ffmpeg", os.environ.get("FFMPEG", "ffmpeg"))
    python = runtime.get("python", sys.executable)
    dist = Path(__file__).resolve().parent / "web/dist"
    store = JobStore(output)
    jobs = store.jobs
    pool = ThreadPoolExecutor(max_workers=1)
    lock = RLock()
    app = FastAPI(title="烤肉工坊")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    def media_files():
        return {media_id(f): f for f in sorted(media_dir.glob("*"))
                if f.is_file() and f.suffix.lower() in MEDIA_TYPES}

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

    def summary(path):
        source = subtitles.read(path / "source.ja.json")
        media = next((key for key, f in media_files().items() if f.name == source["media"]), None)
        return dict(id=path.name, media=media, name=source["media"], start=source["start_ms"],
                    end=source["start_ms"] + source["duration_ms"], model=source["model"])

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

    @app.get("/api/library")
    def library():
        with lock:
            projects = [summary(path) for path in project_paths().values()]
            unfinished = [public_job(job) for job in store.recoverable()]
        projects.sort(key=lambda row: (row["id"] != "aqours-year2-02m00s-v2", row["id"]))
        return dict(projects=projects, jobs=unfinished, videos=[dict(id=key, name=f.name) for key, f in media_files().items()])

    @app.get("/api/media/{key}")
    def media(key: str):
        file = media_files().get(key)
        if file is None:
            raise HTTPException(404, "未找到原片。")
        return FileResponse(file)

    @app.get("/api/poster/{project}")
    def poster(project: str):
        info = summary(get_project(project))
        file = media_files().get(info["media"])
        if file is None or file.suffix.lower() in {".mp3", ".wav"}:
            raise HTTPException(404)
        try:
            shot = subprocess.run([ffmpeg, "-nostdin", "-loglevel", "error", "-threads", "2",
                                   "-ss", str(info["start"] / 1000 + 1.5), "-i", str(file),
                                   "-frames:v", "1", "-vf", "scale=960:-2", "-f", "mjpeg", "pipe:1"],
                                  capture_output=True, timeout=15, check=True)
        except (OSError, subprocess.SubprocessError) as error:
            raise HTTPException(422, "无法读取预览画面。") from error
        return Response(shot.stdout, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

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
            return dict(**summary(path), revision=subtitles.fingerprint(edits), cues=[
                dict(id=row["id"], start=row["start_ms"], end=row["end_ms"],
                     ja=row["ja"], zh=row["zh"], note=note_by_id[row["id"]],
                     flag=flags.get(row["id"], ""), resolved=row["id"] in resolved,
                     suggestion=correction_for(row, reviews.get(row["id"])))
                for row in merged
            ], candidates=review_candidates(path, merged))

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
            resolved = set(edits.get("web_resolved", []))
            for change in body.cues:
                row = by_id.get(change.id)
                if row is None or not change.ja.strip():
                    raise HTTPException(422, "字幕 ID 或日语内容无效。")
                row["ja_edit" if "ja_edit" in row else "ja"] = " ".join(change.ja.splitlines()).strip()
                row["zh"] = " ".join(change.zh.splitlines()).strip()
                row["note"] = change.note.strip()
                if change.resolved:
                    resolved.add(change.id)
                else:
                    resolved.discard(change.id)
            edits["web_resolved"] = sorted(resolved)
            subtitles.merged_cues(rows, edits, require_chinese=False)
            save_editing(path, edits)
            return {"revision": subtitles.fingerprint(edits)}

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
    def download(project: str, name: str):
        if name not in EXPORTS:
            raise HTTPException(404)
        with lock:
            path = get_project(project)
            rows, edits = load_editing(path)
            if name == "ja.srt":
                merged = subtitles.merged_cues(rows, edits, require_chinese=False)
                content = subtitles.srt(merged, lambda cue: cue["ja"]).encode()
            else:
                directory = save_editing(path, edits)
                try:
                    subtitles.export(SimpleNamespace(out=directory))
                except ValueError as error:
                    raise HTTPException(422, "还有字幕缺少中文。请补齐后导出。") from error
                content = (directory / name).read_bytes()
        return Response(content, media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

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
            current = manual_text[edit["id"]]
            if not current["zh"] and candidate and current["ja"] == candidate["ja"]:
                edit["zh"] = candidate["zh"]
                updates = True
        if updates:
            save_editing(folder, manual_edits)

    def run_pipeline(job_id, file):
        with lock:
            job = jobs[job_id]
        body = NewProject.model_validate(job["request"])
        folder = output / job["project"]
        script = Path(__file__).with_name("subtitles.py")
        env = os.environ.copy()
        libs = str(cache / "asr-libs")
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [libs, env.get("PYTHONPATH")]))
        env["FFMPEG"] = ffmpeg
        glossary = job.get("glossary", "")
        glossary_path = store.directory / f"{job_id}.glossary.tsv"
        glossary_args = ["--glossary", str(glossary_path)] if glossary else []
        recheck_args = ["recheck-gaps", str(file), "--short-gaps",
                        "--model", local_model("kotoba-whisper-v2.0-faster", "kotoba-tech/kotoba-whisper-v2.0-faster"),
                        *glossary_args]
        overlap_model = cache / "models" / "pyannote-segmentation-3.0" / "model.int8.onnx"
        if overlap_model.is_file():
            recheck_args.extend(["--overlap-model", str(overlap_model)])
        steps = [
            ("正在转写日语", ["transcribe", str(file), "--start", str(body.start), "--duration", str(body.duration),
                             "--model", local_model("faster-whisper-small", "small")]),
            ("正在复识漏句", recheck_args),
        ]
        if body.neon:
            steps.extend([
                ("正在用 Neon 翻译", ["neon-review", *glossary_args]),
                ("正在生成双语初稿", ["neon-export", "--decisions", str(folder / "neon-review/decisions.template.json")]),
            ])

        def run_step(args, destination):
            result = subprocess.run([python, "-X", "utf8", str(script), *args, "--out", str(destination)],
                                    capture_output=True, encoding="utf8", errors="replace", env=env)
            if result.returncode:
                lines = (result.stderr or result.stdout).strip().splitlines()
                raise RuntimeError(lines[-1] if lines else "字幕处理命令退出。")

        try:
            if media_snapshot(file) != job["input"]:
                raise ValueError("原片已被替换或修改。请恢复原文件，或为新文件创建工程。")
            if glossary:
                subtitles.write(glossary_path, glossary)
            for index in range(job["completed"], len(steps)):
                label, args = steps[index]
                with lock:
                    job = store.save(job, label=label, step=index + 1)
                if args[0] == "transcribe":
                    # Commit the entire first draft together. A partial run lives outside the project directory.
                    if folder.exists():
                        subtitles.load_project(folder)
                    else:
                        with TemporaryDirectory(prefix="transcribe-", dir=store.directory) as temp:
                            draft = Path(temp) / "draft"
                            run_step(args, draft)
                            subtitles.load_project(draft)
                            draft.rename(folder)
                else:
                    run_step(args, folder)
                    if args[0] == "neon-export":
                        merge_retried_translation(folder)
                with lock:
                    job = store.save(job, completed=index + 1, available=True)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            with lock:
                store.save(job, state="error", error=str(error), available=has_draft(folder))
        else:
            with lock:
                store.save(job, state="done", label="字幕初稿已生成", available=True)

    def local_model(name, fallback):
        model = cache / "models" / name
        return str(model) if model.is_dir() else fallback

    @app.post("/api/jobs", status_code=202)
    def start(body: NewProject):
        file = media_files().get(body.media)
        if file is None:
            raise HTTPException(404, "请先选择原片。")
        with lock:
            if any(job["state"] == "running" for job in jobs.values()):
                raise HTTPException(409, "已有一个视频正在处理。")
            key = uuid4().hex[:12]
            job = dict(id=key, project=f"web-{key}", media_name=file.name, request=body.model_dump(),
                       input=media_snapshot(file), state="running", label="正在准备音轨", error="",
                       step=0, completed=0, total=4 if body.neon else 2, available=False)
            glossary_path = file.with_suffix(".glossary.tsv")
            if glossary_path.is_file():
                try:
                    glossary = read_glossary(glossary_path)
                    if parse_glossary(glossary):
                        job["glossary"] = glossary
                except (OSError, ValueError) as error:
                    raise HTTPException(422, f"无法读取同名词表。{error}") from error
            store.save(job)
            pool.submit(run_pipeline, key, file)
            return public_job(job)

    @app.post("/api/jobs/{key}/retry", status_code=202)
    def retry(key: str):
        with lock:
            job = jobs.get(key)
            if job is None:
                raise HTTPException(404, "未找到处理任务。")
            if job["state"] not in {"interrupted", "error"} or any(j["state"] == "running" for j in jobs.values()):
                raise HTTPException(409, "当前无法继续该任务，可能已有视频正在处理。")
            file = media_files().get(job["request"]["media"])
            if file is None:
                raise HTTPException(404, "请把原片放回本地媒体库。")
            if media_snapshot(file) != job["input"]:
                raise HTTPException(409, "原片已被修改。请为新文件创建工程。")
            job = store.save(job, state="running", label="正在继续处理", error="")
            pool.submit(run_pipeline, key, file)
            return public_job(job)

    @app.get("/api/jobs/{key}")
    def status(key: str):
        with lock:
            if key not in jobs:
                raise HTTPException(404, "未找到处理任务。")
            return public_job(jobs[key])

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
