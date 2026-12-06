"""Burn styled bilingual subtitles onto source video using Pillow RGBA overlays + FFmpeg overlay."""

from pathlib import Path
import re
import subprocess
from typing import Literal

from PIL import Image, ImageDraw
from pydantic import BaseModel, Field

from caption_layout import (
    default_video_layout,
    dialogue_intervals,
    dialogue_intervals_styled,
    dialogue_intervals_typed,
    resolve_cue_colors,
    validate as validate_layout,
)
import share_video
import subtitles


FPS = 25
FRAME_MS = 1000 // FPS
MAX_CLIP_MS = 180_000
MAX_FULL_MS = 7_200_000

_VIDEO_STREAM_DIM = re.compile(r"Stream #[^\n]*?:\s*Video:[^\n]*?,\s*(\d{2,5})x(\d{2,5})(?:\s|\[|,|$)")


class Settings(BaseModel):
    scope: Literal["clip", "full"] = "clip"
    start_ms: int = Field(ge=0, strict=True)
    end_ms: int = Field(ge=0, strict=True)
    captions: Literal["layout", "bilingual", "zh", "ja"] = "layout"
    crf: int = Field(default=20, ge=16, le=28, strict=True)


def effective_range(settings, source):
    start = source["start_ms"]
    end = start + source["duration_ms"]
    if settings.scope == "full":
        return start, end
    return settings.start_ms, settings.end_ms


def check_settings(settings, source):
    start = source["start_ms"]
    end = start + source["duration_ms"]
    if settings.scope == "full":
        duration = source["duration_ms"]
        if not (1000 <= duration <= MAX_FULL_MS):
            raise ValueError("全片压制支持 1 秒至 2 小时的视频工程。")
    else:
        duration = settings.end_ms - settings.start_ms
        if not (start <= settings.start_ms < settings.end_ms <= end and 1000 <= duration <= MAX_CLIP_MS):
            raise ValueError("片段范围需位于工程区间内，长度为 1–180 秒。")


def parse_video_dimensions(stderr_text: str):
    for match in _VIDEO_STREAM_DIM.finditer(stderr_text):
        width, height = int(match.group(1)), int(match.group(2))
        if width >= 16 and height >= 16:
            return width - (width % 2), height - (height % 2)
    raise ValueError("无法读取原视频分辨率，请检查视频文件。")


def video_dimensions(ffmpeg, media):
    result = subprocess.run(
        [ffmpeg, "-nostdin", "-hide_banner", "-protocol_whitelist", "file", "-i", str(media)],
        capture_output=True, timeout=10,
    )
    stderr_text = result.stderr.decode("utf-8", errors="replace")
    return parse_video_dimensions(stderr_text)


def resolve_layers(layout, source, settings):
    validated = validate_layout(layout, source["duration_ms"]) if layout is not None else default_video_layout()
    layers = validated["layers"]
    if settings.captions == "layout":
        return [layer for layer in layers if layer["enabled"]]
    wanted = {"bilingual": ("ja", "zh"), "zh": ("zh",), "ja": ("ja",)}[settings.captions]
    defaults = {layer["kind"]: layer for layer in default_video_layout()["layers"]}
    selected = []
    seen = set()
    for layer in layers:
        kind = layer["kind"]
        if kind in ("note", "card"):
            if layer["enabled"]:
                selected.append(layer)
        elif kind in wanted:
            selected.append(layer)
            seen.add(kind)
    for kind in wanted:
        if kind not in seen:
            selected.append(defaults[kind])
    return selected


def _snap(ms, duration):
    return min(duration, max(0, round(ms / FRAME_MS) * FRAME_MS))


def build_overlay_timeline(rows, source, settings, layout=None):
    range_start, range_end = effective_range(settings, source)
    duration = range_end - range_start
    validated = validate_layout(layout, source["duration_ms"]) if layout is not None else default_video_layout()
    lyric_style = validated.get("lyric_style") or {}
    lyric_enabled = bool(lyric_style.get("enabled"))
    lyric_prefix = str(lyric_style.get("prefix") or "") if lyric_enabled else ""
    speaker_colors = validated.get("speaker_colors") or {}
    active_layers = resolve_layers(validated, source, settings)
    layer_spans = []
    origin = source["start_ms"]
    for layer in active_layers:
        kind = layer["kind"]
        spans = []
        if kind in ("ja", "zh"):
            clipped = []
            for row in rows:
                first = max(row["start_ms"], range_start)
                last = min(row["end_ms"], range_end)
                text = row[kind].strip()
                if first >= last or not text:
                    continue
                clipped.append(dict(
                    start_ms=first - range_start, end_ms=last - range_start, text=text,
                    segment_type=row.get("segment_type", "dialogue"),
                    speaker=(row.get("speaker") or "").strip(),
                ))
            for start, end, text, seg_type, speaker in dialogue_intervals_styled(clipped, "text"):
                s, e = _snap(start, duration), _snap(end, duration)
                if s < e:
                    is_lyric = lyric_enabled and seg_type == "lyric"
                    out_text = (lyric_prefix + text) if (is_lyric and lyric_prefix and not text.startswith(lyric_prefix.strip())) else text
                    cfill, cstroke = resolve_cue_colors(
                        layer, seg_type=seg_type, speaker=speaker,
                        lyric_style=lyric_style, speaker_colors=speaker_colors,
                    )
                    fill_ov = cfill if cfill != layer["fill"] else None
                    stroke_ov = cstroke if cstroke != layer["stroke"] else None
                    spans.append((s, e, out_text, fill_ov, stroke_ov))
        else:
            text = layer["text"].strip()
            if text:
                first = max(origin + layer["startMs"], range_start)
                last = min(origin + layer["endMs"], range_end)
                if first < last:
                    s, e = _snap(first - range_start, duration), _snap(last - range_start, duration)
                    if s < e:
                        spans.append((s, e, text, None, None))
        layer_spans.append(spans)

    boundaries = {0, duration}
    for spans in layer_spans:
        for s, e, _, _, _ in spans:
            boundaries.add(s)
            boundaries.add(e)
    times = sorted(boundaries)

    pointers = [0] * len(active_layers)
    timeline = []
    for start, end in zip(times, times[1:]):
        if start >= end:
            continue
        visible = []
        has_card = False
        for idx, spans in enumerate(layer_spans):
            ptr = pointers[idx]
            while ptr < len(spans) and spans[ptr][1] <= start:
                ptr += 1
            pointers[idx] = ptr
            if ptr < len(spans) and spans[ptr][0] <= start < spans[ptr][1]:
                visible.append((idx, spans[ptr][2], spans[ptr][3], spans[ptr][4]))
                if active_layers[idx]["kind"] == "card":
                    has_card = True
        if has_card:
            visible = [item for item in visible if active_layers[item[0]]["kind"] == "card"]
        state = (has_card, tuple(visible))
        if timeline and timeline[-1][2] == state and timeline[-1][1] == start:
            timeline[-1] = (timeline[-1][0], end, state)
        else:
            timeline.append((start, end, state))
    return timeline, active_layers


def _measure_layer_block(canvas_size, layer, text):
    width, height = canvas_size
    scale = height / 720.0
    size = max(12, min(96, round(layer["size"] * scale)))
    face = share_video.font(size, layer["bold"], layer["font"])
    outline = max(0, round(layer["outline"] * scale))
    shadow = max(0, round(layer["shadow"] * scale))
    margin = max(12, round(16 * scale))
    max_width = max(32, width - margin * 2)
    lines = share_video.wrap(text, face, max_width)
    if not lines:
        return None
    line_advance = round(size * 1.24)
    widths = [round(face.getlength(line)) for line in lines]
    block_w = min(max_width, max(widths, default=0))
    block_h = line_advance * len(lines)

    align = layer["align"]
    horiz = share_video.ALIGN_OFFSET[align]
    left = round(layer["x"] * width - horiz * block_w)
    top = round(layer["y"] * height - block_h / 2)
    left = max(margin, min(width - margin - block_w, left))
    top = max(margin, min(height - margin - block_h, top))
    return dict(
        layer=layer,
        face=face,
        outline=outline,
        shadow=shadow,
        margin=margin,
        lines=lines,
        widths=widths,
        line_advance=line_advance,
        left=left,
        top=top,
        block_w=block_w,
        block_h=block_h,
        align=align,
    )


def _resolve_bilingual_overlap(blocks, height):
    """Push JA/ZH caption blocks apart vertically when wrapping causes overlap (matches CaptionOverlay.tsx)."""
    ja = next((b for b in blocks if b["layer"].get("kind") == "ja"), None)
    zh = next((b for b in blocks if b["layer"].get("kind") == "zh"), None)
    if not ja or not zh:
        return
    upper, lower = (ja, zh) if ja["top"] <= zh["top"] else (zh, ja)
    horizontal_overlap = (
        upper["left"] < lower["left"] + lower["block_w"]
        and lower["left"] < upper["left"] + upper["block_w"]
    )
    if not horizontal_overlap:
        return
    gap = max(3, round(height * 0.008))
    overlap = upper["top"] + upper["block_h"] + gap - lower["top"]
    if overlap <= 0:
        return
    raise_px = min(overlap, max(0, upper["top"] - upper["margin"]))
    drop_px = min(overlap - raise_px, max(0, height - lower["margin"] - lower["top"] - lower["block_h"]))
    upper["top"] -= raise_px
    lower["top"] += drop_px


def _draw_measured_block(canvas, block, *, fill_override=None, stroke_override=None):
    width, height = canvas.size
    layer = block["layer"]
    face = block["face"]
    outline = block["outline"]
    shadow = block["shadow"]
    lines = block["lines"]
    widths = block["widths"]
    line_advance = block["line_advance"]
    left = block["left"]
    top = block["top"]
    block_w = block["block_w"]
    align = block["align"]

    def x_for(line_w):
        if align == "center":
            return left + (block_w - line_w) // 2
        if align == "right":
            return left + (block_w - line_w)
        return left

    if shadow > 0:
        shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow_layer)
        for i, (line, line_w) in enumerate(zip(lines, widths)):
            if not line:
                continue
            shadow_draw.text(
                (x_for(line_w) + shadow, top + i * line_advance + shadow), line,
                fill=(0, 0, 0, 153), font=face, anchor="lt",
                stroke_width=outline, stroke_fill=(0, 0, 0, 153),
            )
        canvas = Image.alpha_composite(canvas, shadow_layer)

    draw = ImageDraw.Draw(canvas)
    fill_color = fill_override or layer["fill"]
    stroke_color = stroke_override or layer["stroke"]
    for i, (line, line_w) in enumerate(zip(lines, widths)):
        if not line:
            continue
        draw.text(
            (x_for(line_w), top + i * line_advance), line,
            fill=fill_color, font=face, anchor="lt",
            stroke_width=outline, stroke_fill=stroke_color,
        )
    return canvas


def _draw_layer_rgba(canvas, layer, text, *, fill_override=None, stroke_override=None):
    block = _measure_layer_block(canvas.size, layer, text)
    if not block:
        return canvas
    return _draw_measured_block(canvas, block, fill_override=fill_override, stroke_override=stroke_override)


def compose_overlay(size, state, active_layers, *, lyric_style=None):
    has_card, items = state
    canvas = Image.new("RGBA", size, (0, 0, 0, 255) if has_card else (0, 0, 0, 0))
    ls = lyric_style if isinstance(lyric_style, dict) and lyric_style.get("enabled") else None
    measured = []
    for item in items:
        idx, text = item[0], item[1]
        if len(item) >= 4:
            fill_ov, stroke_ov = item[2], item[3]
        else:
            is_lyric = bool(item[2]) if len(item) > 2 else False
            fill_ov = ls["fill"] if (is_lyric and ls) else None
            stroke_ov = ls["stroke"] if (is_lyric and ls) else None
        block = _measure_layer_block(size, active_layers[idx], text)
        if block:
            measured.append((block, fill_ov, stroke_ov))
    _resolve_bilingual_overlap([entry[0] for entry in measured], size[1])
    for block, fill_ov, stroke_ov in measured:
        canvas = _draw_measured_block(
            canvas,
            block,
            fill_override=fill_ov,
            stroke_override=stroke_ov,
        )
    return canvas


def render(ffmpeg, media, track, source, settings, layout, rows, directory, *, on_progress=None):
    directory = Path(directory)
    width, height = video_dimensions(ffmpeg, media)
    range_start, range_end = effective_range(settings, source)
    duration = range_end - range_start
    timeline, active_layers = build_overlay_timeline(rows, source, settings, layout)
    if not timeline:
        timeline = [(0, duration, (False, ()))]

    paths = {}
    entries = ["ffconcat version 1.0"]
    max_slice_ms = 2000
    lyric_style = (layout or {}).get("lyric_style") if isinstance(layout, dict) else None
    for start, end, state in timeline:
        if state not in paths:
            name = f"ov-{len(paths):05}.png"
            overlay_img = compose_overlay((width, height), state, active_layers, lyric_style=lyric_style)
            overlay_img.save(directory / name, "PNG", optimize=False, compress_level=1)
            paths[state] = name
        remaining = end - start
        while remaining > 0:
            step = min(remaining, max_slice_ms)
            entries.extend((f"file '{paths[state]}'", f"duration {step / 1000:.3f}"))
            remaining -= step
    entries.append(f"file '{paths[timeline[-1][2]]}'")
    subtitles.write(directory / "overlay.ffconcat", "\n".join(entries) + "\n")

    output = directory / "video.mp4"
    duration_sec = duration / 1000
    command = [
        ffmpeg, "-nostdin", "-loglevel", "error",
        "-ss", f"{range_start / 1000:.3f}", "-t", f"{duration_sec:.3f}",
        "-protocol_whitelist", "file", "-i", str(media),
        "-f", "concat", "-safe", "1", "-i", str(directory / "overlay.ffconcat"),
        "-filter_complex",
        f"[0:v:0]scale={width}:{height}:flags=lanczos[base];"
        f"[1:v:0]fps={FPS}[ov];"
        f"[base][ov]overlay=0:0:eof_action=pass[v]",
        "-map", "[v]", "-map", f"0:a:{track}?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(settings.crf),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ac", "2",
        "-t", f"{duration_sec:.3f}",
        "-movflags", "+faststart",
        str(output),
    ]
    timeout = max(600, int(duration_sec * 4) + 180)
    share_video.run_ffmpeg_with_progress(command, duration, timeout=timeout, on_progress=on_progress)
    if not output.is_file() or not output.stat().st_size:
        raise ValueError("视频硬压未生成有效文件。")
    return output, (width, height)


def mux_softsub(ffmpeg, media, track, source, settings, layout, rows, directory, *, container="mkv"):
    """Stream-copy (-c copy) mux subtitles into MKV (styled ASS) or MP4 (mov_text SRT) in seconds."""
    if container not in ("mkv", "mp4"):
        raise ValueError("软字幕封装仅支持 mkv 或 mp4。")
    directory = Path(directory)
    range_start, range_end = effective_range(settings, source)
    duration = range_end - range_start
    duration_sec = duration / 1000

    # Shift cues relative to range_start so clipped outputs align cleanly from 00:00:00.
    shifted_rows = []
    for row in rows:
        first = max(row["start_ms"], range_start)
        last = min(row["end_ms"], range_end)
        if first >= last:
            continue
        shifted = dict(row, start_ms=first - range_start, end_ms=last - range_start)
        shifted_rows.append(shifted)

    if container == "mkv":
        from caption_layout import render_ass
        shifted_source = dict(source, start_ms=0, duration_ms=duration)
        sub_path = directory / "ja-zh.ass"
        subtitles.write(sub_path, render_ass(shifted_rows, shifted_source, layout))
        output = directory / "softsub.mkv"
        sub_codec = "ass"
        extra = []
    else:
        def fmt_row(row):
            if settings.captions == "zh":
                return row.get("zh", "").strip()
            if settings.captions == "ja":
                return row.get("ja", "").strip()
            parts = [p for p in (row.get("zh", "").strip(), row.get("ja", "").strip()) if p]
            return "\n".join(parts)

        srt_rows = [dict(row, text=fmt_row(row)) for row in shifted_rows if fmt_row(row)]
        sub_path = directory / "ja-zh.srt"
        subtitles.write(sub_path, subtitles.srt(srt_rows, lambda r: r["text"]) if srt_rows else "")
        output = directory / "softsub.mp4"
        sub_codec = "mov_text"
        extra = ["-movflags", "+faststart"]

    input_seek = ["-ss", f"{range_start / 1000:.3f}", "-t", f"{duration_sec:.3f}"] if settings.scope == "clip" else []
    command = [
        ffmpeg, "-nostdin", "-loglevel", "error",
        *input_seek,
        "-protocol_whitelist", "file", "-i", str(media),
        "-i", str(sub_path),
        "-map", "0:v:0", "-map", f"0:a:{track}?", "-map", "1:0",
        "-c:v", "copy", "-c:a", "copy", "-c:s", sub_codec,
        "-metadata:s:s:0", "language=zho",
        "-disposition:s:0", "default",
        *extra,
        str(output),
    ]
    subprocess.run(command, capture_output=True, check=True, timeout=180)
    if not output.is_file() or not output.stat().st_size:
        raise ValueError("软字幕封装未生成有效文件。")
    return output
