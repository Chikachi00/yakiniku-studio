"""HTTP routes for external subtitle import, media rebinding, timing shift, and Live lyrics alignment."""
import subprocess
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import audio_media
import caption_layout
import live_scene
import subtitle_import
import subtitles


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


class LyricsAlignRequest(BaseModel):
    revision: str
    lyrics: str = Field(default="", max_length=80000)
    min_similarity: float = Field(default=0.42, ge=0.2, le=0.95)
    apply: bool = False
    selected_ids: list[str] | None = Field(default=None, max_length=5000)
    mark_lyric: bool = True
    apply_zh: bool = True
    apply_speaker: bool = True


class SegmentTypeBatchRequest(BaseModel):
    revision: str
    ids: list[str] = Field(min_length=1, max_length=5000)
    segment_type: Literal["dialogue", "lyric"]


class CleanLyricPunctRequest(BaseModel):
    revision: str
    ids: list[str] | None = Field(default=None, max_length=5000)


def register_lyrics_timing_routes(
    app,
    *,
    output,
    lock,
    ffmpeg,
    glossary_store,
    preset_store,
    get_project,
    media_files,
    is_audio,
    load_editing,
    save_editing,
    ensure_revision,
    details,
    min_part_ms,
):
    router = APIRouter()

    @router.post("/api/projects/import-subtitles", status_code=201)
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

    @router.put("/api/projects/{project}/media")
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

    @router.post("/api/projects/{project}/shift-timing")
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
                cur_e = row.get("end_ms", src["end_ms"] if src else cur_s + min_part_ms)
                dur = max(min_part_ms, cur_e - cur_s)
                new_s = max(0, cur_s + body.offset_ms)
                row["start_ms"] = new_s
                row["end_ms"] = new_s + dur
                shifted += 1
            if shifted:
                subtitles.merged_cues(rows, edits, require_chinese=False)
                save_editing(path, edits)
            return {"shifted": shifted, "project": details(project)}

    @router.get("/api/projects/{project}/lyrics")
    def get_project_lyrics(project: str):
        with lock:
            path = get_project(project)
            lyrics_file = path / "reference-lyrics.txt"
            text = lyrics_file.read_text(encoding="utf-8") if lyrics_file.is_file() else ""
            return {"lyrics": text, "songs": live_scene.parse_reference_lyrics(text)}

    @router.post("/api/projects/{project}/lyrics/align")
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

    @router.post("/api/projects/{project}/segment-types")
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

    @router.post("/api/projects/{project}/clean-lyric-punctuation")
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

    app.include_router(router)
