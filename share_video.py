"""Compose local audio excerpts or full episodes into a shareable video."""

from functools import lru_cache
import hashlib
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time
from typing import Literal

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pydantic import BaseModel, Field

from caption_layout import (
    default_audio_layout,
    dialogue_intervals,
    dialogue_intervals_styled,
    resolve_cue_colors,
    validate as validate_layout,
)
import subtitles


SIZES = {
    "16:9": (1280, 720),
    "9:16": (1080, 1920),
}
SIZE = SIZES["16:9"]
FPS = 25
FRAME_MS = 1000 // FPS
MAX_CLIP_MS = 180_000
MAX_FULL_MS = 7_200_000
MAX_COVER_BYTES = 12 * 1024 * 1024
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u2028\u2029]")
ALIGN_OFFSET = {"left": 0.0, "center": 0.5, "right": 1.0}
FONT_ALIASES = {
    "微软雅黑": "microsoft yahei",
    "黑体": "simhei",
    "宋体": "simsun",
    "新宋体": "nsimsun",
    "等线": "dengxian",
    "楷体": "kaiti",
    "仿宋": "fangsong",
    "游ゴシック": "yu gothic",
    "游明朝": "yu mincho",
    "メイリオ": "meiryo",
    "noto sans cjk sc": "noto sans sc",
    "noto sans cjk jp": "noto sans jp",
    "noto serif cjk sc": "noto serif sc",
    "noto serif cjk jp": "noto serif jp",
}


class Settings(BaseModel):
    aspect: Literal["16:9", "9:16"] = "16:9"
    scope: Literal["clip", "full"] = "clip"
    start_ms: int = Field(ge=0, strict=True)
    end_ms: int = Field(ge=0, strict=True)
    title: str = Field(max_length=100)
    credit: str = Field(default="", max_length=120)
    credit_ms: int = Field(default=5000, ge=1000, le=30000, strict=True)
    cover: str | None = Field(default=None, pattern="^[0-9a-f]{24}$")
    captions: Literal["layout", "bilingual", "zh", "ja", "none"] = "layout"
    speakers: bool = True
    dynamic_wave: bool = False
    progress_bar: bool = False


def canvas_size(settings):
    return SIZES.get(getattr(settings, "aspect", "16:9"), SIZE)


def waveform_rect(settings, has_layers):
    """Return (left, top, width, height) of the waveform band for static or dynamic rendering."""
    aspect = getattr(settings, "aspect", "16:9")
    if aspect == "9:16":
        width = SIZES["9:16"][0]
        left, right = 72, width - 72
        offset = 0 if has_layers else 260
        if settings.cover:
            wave_y = 1125 + offset
            amp = 54
        else:
            wave_y = 960 + offset
            amp = 68
        w = (right - left) - ((right - left) % 2)
        h = (amp * 2) - ((amp * 2) % 2)
        return left, wave_y - h // 2, w, h
    offset = 0 if has_layers else 132
    left = 432 if settings.cover else 64
    right = 1216
    wave_y = 350 + offset
    amp = 38
    w = (right - left) - ((right - left) % 2)
    h = (amp * 2) - ((amp * 2) % 2)
    return left, wave_y - h // 2, w, h


def run_ffmpeg_with_progress(command, total_duration_ms, *, timeout=600, on_progress=None):
    """Run an FFmpeg command while streaming -progress pipe:1 to report pct & ETA."""
    if not command:
        raise ValueError("FFmpeg 命令为空。")
    if on_progress is None:
        subprocess.run(command, capture_output=True, check=True, timeout=timeout)
        return
    cmd = [command[0], "-progress", "pipe:1", "-nostats", *command[1:]]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    started = time.monotonic()
    last_emit = 0.0
    last_pct = -1
    total_ms = max(1, int(total_duration_ms))
    stderr_lines = []
    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key in ("out_time_us", "out_time_ms"):
                try:
                    out_ms = int(value) / 1000.0
                except ValueError:
                    continue
                pct = min(99, max(0, int(round(out_ms / total_ms * 100))))
                now = time.monotonic()
                if now - started > timeout:
                    proc.kill()
                    raise subprocess.TimeoutExpired(cmd, timeout)
                if on_progress and (pct >= last_pct + 2 or now - last_emit >= 0.45):
                    elapsed = now - started
                    eta = int(round(elapsed * (100 - pct) / pct)) if pct >= 2 and elapsed >= 0.4 else None
                    on_progress(pct, eta)
                    last_emit = now
                    last_pct = pct
            elif key == "progress" and value == "end" and on_progress:
                on_progress(100, 0)
        remaining_timeout = max(5, timeout - (time.monotonic() - started))
        _, err_text = proc.communicate(timeout=remaining_timeout)
        if err_text:
            stderr_lines.append(err_text)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise
    if proc.returncode != 0:
        raise subprocess.CalledProcessError(proc.returncode, cmd, stderr="".join(stderr_lines))


class Preview(BaseModel):
    settings: Settings
    at_ms: int = Field(ge=0, strict=True)
    layout: dict | None = None


def effective_range(settings, source):
    start = source["start_ms"]
    end = start + source["duration_ms"]
    if settings.scope == "full":
        return start, end
    return settings.start_ms, settings.end_ms


def check_settings(settings, source, directory):
    start = source["start_ms"]
    end = start + source["duration_ms"]
    if settings.scope == "full":
        duration = source["duration_ms"]
        if not (1000 <= duration <= MAX_FULL_MS):
            raise ValueError("整集导出支持 1 秒至 2 小时的音频工程。")
    else:
        duration = settings.end_ms - settings.start_ms
        if not (start <= settings.start_ms < settings.end_ms <= end and 1000 <= duration <= MAX_CLIP_MS):
            raise ValueError("选段需位于工程范围内，长度为 1–180 秒。")
    if CONTROL_CHARS.search(settings.credit):
        raise ValueError("片头署名包含无效字符。")
    if settings.cover and not (directory / "covers" / f"{settings.cover}.jpg").is_file():
        raise ValueError("找不到封面，请重新选择图片。")


def save_cover(directory, content):
    try:
        with Image.open(BytesIO(content), formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 30_000_000:
                raise ValueError("封面像素过大，请选择 3000 万像素以内的图片。")
            image = ImageOps.exif_transpose(image).convert("RGBA")
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            flattened = Image.new("RGB", image.size, "#302332")
            flattened.paste(image, mask=image.getchannel("A"))
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError("无法读取封面，请使用有效的 JPG、PNG 或 WebP 文件。") from error
    directory.mkdir(parents=True, exist_ok=True)
    encoded = jpeg(flattened)
    key = hashlib.sha256(encoded).hexdigest()[:24]
    target = directory / f"{key}.jpg"
    # Identical bytes always use the same path.
    if not target.exists():
        with TemporaryDirectory(dir=directory) as temp:
            draft = Path(temp) / target.name
            draft.write_bytes(encoded)
            draft.replace(target)
    return key


def resolve_layers(layout, source, settings):
    """Return the active CaptionLayout layers to render for preview and MP4."""
    if settings.captions == "none":
        return []
    validated = validate_layout(layout, source["duration_ms"]) if layout is not None else default_audio_layout()
    layers = validated["layers"]
    if settings.captions == "layout":
        return [layer for layer in layers if layer["enabled"]]
    wanted = {"bilingual": ("zh", "ja"), "zh": ("zh",), "ja": ("ja",)}[settings.captions]
    defaults = {layer["kind"]: layer for layer in default_audio_layout()["layers"]}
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


def caption_rows(rows, source, settings, layout=None):
    """Build zero-based SRT dialogue rows matching the active dialogue tracks."""
    active = resolve_layers(layout, source, settings)
    kinds = []
    for layer in active:
        if layer["kind"] in ("zh", "ja") and layer["kind"] not in kinds:
            kinds.append(layer["kind"])
    if not kinds:
        return []
    # Prefer Chinese above Japanese when both tracks are present in SRT.
    fields = ("zh", "ja") if set(kinds) == {"zh", "ja"} else tuple(kinds)
    range_start, range_end = effective_range(settings, source)
    visible = []
    for row in rows:
        first = max(row["start_ms"], range_start)
        last = min(row["end_ms"], range_end)
        lines = [row[field].strip() for field in fields if row[field].strip()]
        if first >= last or not lines:
            continue
        if settings.speakers and row.get("speaker"):
            lines[0] = f"{row['speaker']}　{lines[0]}"
        visible.append(dict(start_ms=first - range_start, end_ms=last - range_start,
                            text="\n".join(lines)))
    return [{"start_ms": start, "end_ms": end, "text": text}
            for start, end, text in dialogue_intervals(visible, "text")]


@lru_cache(maxsize=1)
def _windows_font_index():
    """Map normalized Windows font names (and bold variants) to font file paths."""
    index = {}
    if os.name != "nt":
        return index
    try:
        import winreg
    except ImportError:
        return index
    fonts_dir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    key_path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, key_path) as key:
                count = winreg.QueryInfoKey(key)[1]
                for i in range(count):
                    name, raw_file, _ = winreg.EnumValue(key, i)
                    if not isinstance(raw_file, str):
                        continue
                    candidate = Path(raw_file)
                    if not candidate.is_absolute():
                        candidate = fonts_dir / candidate
                    if not candidate.is_file():
                        continue
                    cleaned = re.sub(r"\s*\([^)]*\)\s*;?$", "", name).strip()
                    for part in cleaned.split("&"):
                        part = part.strip().casefold()
                        if not part:
                            continue
                        is_italic = "italic" in part or "oblique" in part
                        if is_italic:
                            continue
                        is_bold = bool(re.search(r"\b(bold|semibold|demibold)\b", part))
                        base = re.sub(r"\b(regular|normal|bold|semibold|demibold|medium|light|semilight)\b",
                                      "", part).strip()
                        base = re.sub(r"\s+", " ", base)
                        if base:
                            index.setdefault((base, is_bold), candidate)
                            if not is_bold:
                                index.setdefault((base, False), candidate)
        except OSError:
            continue
    return index


def _fallback_font_paths(bold=False):
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    return [
        os.environ.get("YAKINIKU_SHARE_FONT"),
        windows / ("msyhbd.ttc" if bold else "msyh.ttc"),
        windows / ("meiryob.ttc" if bold else "meiryo.ttc"),
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]


@lru_cache(maxsize=64)
def font(size, bold=False, family="Microsoft YaHei"):
    size = max(12, min(96, round(size)))
    key = re.sub(r"\s+", " ", (family or "").strip()).casefold()
    key = FONT_ALIASES.get(key, key)
    if key:
        reg = _windows_font_index()
        for lookup in ((key, bool(bold)), (key, False)):
            path = reg.get(lookup)
            if path and path.is_file():
                try:
                    return ImageFont.truetype(str(path), size)
                except OSError:
                    continue
    for path in _fallback_font_paths(bold):
        if path and Path(path).is_file():
            return ImageFont.truetype(str(path), size)
    raise ValueError("缺少可绘制中日文字的字体，请安装微软雅黑或 Noto Sans CJK。")


def wrap(text, face, width):
    result = []
    for paragraph in text.splitlines():
        if not paragraph:
            result.append("")
            continue
        line = ""
        for char in paragraph:
            if line and face.getlength(line + char) > width:
                if char in "，。！？；：、）》】〕」』〉…,.!?;:)]":
                    line += char
                elif len(line) > 1 and line[-1] in "（《【〔「『〈([":
                    result.append(line[:-1].rstrip())
                    line = line[-1] + char
                else:
                    result.append(line.rstrip())
                    line = char.lstrip()
            else:
                line += char
        if line:
            result.append(line)
    return result


def jpeg(image):
    output = BytesIO()
    image.save(output, "JPEG", quality=91, subsampling=0)
    return output.getvalue()


def _draw_waveform(draw, peaks, left, right, wave_y, *, max_bars, max_amp, bar_width, baseline_only=False):
    draw.line((left, wave_y, right, wave_y), fill="#784c67", width=1 if bar_width <= 3 else 2)
    if baseline_only or not peaks:
        return
    bars = min(max_bars, len(peaks))
    for i in range(bars):
        first, last = i * len(peaks) // bars, (i + 1) * len(peaks) // bars
        amplitude = max(1, round((max(peaks[first:last]) / 1000) ** 0.5 * max_amp))
        x = round(left + (i + 0.5) * (right - left) / bars)
        draw.line((x, wave_y - amplitude, x, wave_y + amplitude), fill="#eab1c8", width=bar_width)


def _base_image_vertical(settings, directory, title, series, peaks, has_layers, *, for_render=False):
    width, height = SIZES["9:16"]
    canvas = Image.new("RGB", (width, height), "#2d202e")
    draw = ImageDraw.Draw(canvas)
    left, right = 72, width - 72
    content_w = right - left
    offset = 0 if has_layers else 260
    heading = settings.title.strip() or title.strip() or ("广播剧整集" if settings.scope == "full" else "广播剧选段")
    baseline_only = bool(for_render and getattr(settings, "dynamic_wave", False))

    if settings.cover:
        cover_size = 540
        cover_x = (width - cover_size) // 2
        cover_y = 148 + offset
        draw.rectangle(
            (cover_x - 3, cover_y - 3, cover_x + cover_size + 2, cover_y + cover_size + 2),
            outline="#4a324d", width=2,
        )
        with Image.open(directory / "covers" / f"{settings.cover}.jpg") as cover:
            art = ImageOps.fit(cover.convert("RGB"), (cover_size, cover_size), Image.Resampling.LANCZOS)
            canvas.paste(art, (cover_x, cover_y))
        cursor_y = cover_y + cover_size + 44
        if series:
            series_face = font(30)
            series_lines = wrap(series, series_face, content_w)[:2]
            for i, line in enumerate(series_lines):
                draw.text((width // 2, cursor_y + i * 38), line, fill="#eab1c8", font=series_face, anchor="mt")
            cursor_y += len(series_lines) * 38 + 20
        for fit in (54, 46, 38, 32):
            face = font(fit, True)
            lines = wrap(heading, face, content_w)
            if len(lines) * (fit + 10) <= 210:
                break
        for i, line in enumerate(lines[:4]):
            draw.text((width // 2, cursor_y + i * (fit + 10)), line, fill="#fff6ed", font=face, anchor="mt")
        wave_y = 1125 + offset
        _draw_waveform(draw, peaks, left, right, wave_y, max_bars=96, max_amp=54, bar_width=4, baseline_only=baseline_only)
    else:
        cursor_y = 320 + offset
        if series:
            series_face = font(34)
            series_lines = wrap(series, series_face, content_w)[:2]
            for i, line in enumerate(series_lines):
                draw.text((width // 2, cursor_y + i * 44), line, fill="#eab1c8", font=series_face, anchor="mt")
            cursor_y += len(series_lines) * 44 + 34
        for fit in (64, 54, 46, 38):
            face = font(fit, True)
            lines = wrap(heading, face, content_w)
            if len(lines) * (fit + 12) <= 320:
                break
        for i, line in enumerate(lines[:5]):
            draw.text((width // 2, cursor_y + i * (fit + 12)), line, fill="#fff6ed", font=face, anchor="mt")
        wave_y = 960 + offset
        _draw_waveform(draw, peaks, left, right, wave_y, max_bars=96, max_amp=68, bar_width=4, baseline_only=baseline_only)

    if has_layers:
        draw.rectangle((0, 1240, width, height), fill="#211723")
        draw.line((0, 1240, width, 1240), fill="#4a324d", width=2)
    return canvas


def base_image(settings, directory, title, series, peaks, has_layers=None, *, for_render=False):
    if has_layers is None:
        has_layers = settings.captions != "none"
    if getattr(settings, "aspect", "16:9") == "9:16":
        return _base_image_vertical(settings, directory, title, series, peaks, has_layers, for_render=for_render)
    canvas = Image.new("RGB", SIZE, "#2d202e")
    draw = ImageDraw.Draw(canvas)
    left = 64
    offset = 0 if has_layers else 132
    if settings.cover:
        with Image.open(directory / "covers" / f"{settings.cover}.jpg") as cover:
            art = ImageOps.fit(cover.convert("RGB"), (318, 318), Image.Resampling.LANCZOS)
            canvas.paste(art, (64, 58 + offset))
        left = 432
    right = 1216
    wave_y = 350 + offset
    baseline_only = bool(for_render and getattr(settings, "dynamic_wave", False))
    _draw_waveform(draw, peaks, left, right, wave_y, max_bars=112, max_amp=38, bar_width=3, baseline_only=baseline_only)
    if series:
        for i, line in enumerate(wrap(series, font(27), right - left)[:2]):
            draw.text((left, 67 + offset + i * 32), line, fill="#eab1c8", font=font(27), anchor="lt")
    heading = settings.title.strip() or title.strip() or ("广播剧整集" if settings.scope == "full" else "广播剧选段")
    for fit in (52, 44, 36, 30):
        face = font(fit, True)
        lines = wrap(heading, face, right - left)
        if len(lines) * (fit + 7) <= 163:
            break
    for i, line in enumerate(lines[:4]):
        draw.text((left, 142 + offset + i * (fit + 7)), line, fill="#fff6ed", font=face, anchor="lt")
    if has_layers:
        draw.rectangle((0, 430, 1280, 720), fill="#211723")
        draw.line((0, 430, 1280, 430), fill="#4a324d", width=1)
    return canvas


def _snap(ms, duration):
    return min(duration, max(0, round(ms / FRAME_MS) * FRAME_MS))


def build_timeline(rows, source, settings, layout=None):
    """Build an exact multi-layer frame state timeline shared by preview and MP4."""
    range_start, range_end = effective_range(settings, source)
    duration = range_end - range_start
    validated = validate_layout(layout, source["duration_ms"]) if layout is not None else default_audio_layout()
    lyric_style = validated.get("lyric_style") or {}
    speaker_colors = validated.get("speaker_colors") or {}
    active_layers = resolve_layers(validated, source, settings)
    speaker_layer_id = next((layer["id"] for layer in active_layers if layer["kind"] == "zh"), None)
    if speaker_layer_id is None:
        speaker_layer_id = next((layer["id"] for layer in active_layers if layer["kind"] == "ja"), None)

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
                if settings.speakers and layer["id"] == speaker_layer_id and row.get("speaker"):
                    text = f"{row['speaker']}　{text}"
                clipped.append(dict(
                    start_ms=first - range_start, end_ms=last - range_start, text=text,
                    segment_type=row.get("segment_type", "dialogue"),
                    speaker=(row.get("speaker") or "").strip(),
                ))
            for start, end, text, seg_type, speaker in dialogue_intervals_styled(clipped, "text"):
                s, e = _snap(start, duration), _snap(end, duration)
                if s < e:
                    cfill, cstroke = resolve_cue_colors(
                        layer, seg_type=seg_type, speaker=speaker,
                        lyric_style=lyric_style, speaker_colors=speaker_colors,
                    )
                    fill_ov = cfill if cfill != layer["fill"] else None
                    stroke_ov = cstroke if cstroke != layer["stroke"] else None
                    spans.append((s, e, text, fill_ov, stroke_ov))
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

    credit_text = settings.credit.strip()
    credit_end = _snap(min(settings.credit_ms, duration), duration) if credit_text else 0

    boundaries = {0, duration}
    for spans in layer_spans:
        for s, e, _, _, _ in spans:
            boundaries.add(s)
            boundaries.add(e)
    if credit_end > 0:
        boundaries.add(credit_end)
    times = sorted(boundaries)

    # Sweep intervals to emit exact consecutive (start_ms, end_ms, state) tuples.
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
                _, _, text, fill_ov, stroke_ov = spans[ptr]
                if fill_ov is None and stroke_ov is None:
                    visible.append((idx, text))
                else:
                    visible.append((idx, text, fill_ov, stroke_ov))
                if active_layers[idx]["kind"] == "card":
                    has_card = True
        if has_card:
            visible = [item for item in visible if active_layers[item[0]]["kind"] == "card"]
        credit_now = credit_text if start < credit_end else ""
        state = (credit_now, has_card, tuple(visible))
        if timeline and timeline[-1][2] == state and timeline[-1][1] == start:
            timeline[-1] = (timeline[-1][0], end, state)
        else:
            timeline.append((start, end, state))
    return timeline, active_layers


def state_at(timeline, at_ms):
    for start, end, state in timeline:
        if start <= at_ms < end:
            return state
    return ("", False, ())


def _draw_styled_layer(canvas, layer, text, *, fill_override=None, stroke_override=None):
    width, height = canvas.size
    vertical = height > width
    scale = 1.25 if vertical else 1.0
    size = max(12, min(96, round(layer["size"] * scale)))
    face = font(size, layer["bold"], layer["font"])
    outline = max(0, round(layer["outline"] * scale))
    shadow = max(0, round(layer["shadow"] * scale))
    margin = 48 if vertical else 16
    max_width = width - margin * 2
    lines = wrap(text, face, max_width)
    if not lines:
        return canvas
    line_advance = round(size * 1.24)
    widths = [round(face.getlength(line)) for line in lines]
    block_w = min(max_width, max(widths, default=0))
    block_h = line_advance * len(lines)

    align = layer["align"]
    horiz = ALIGN_OFFSET[align]
    left = round(layer["x"] * width - horiz * block_w)
    top = round(layer["y"] * height - block_h / 2)
    left = max(margin, min(width - margin - block_w, left))
    top = max(margin, min(height - margin - block_h, top))

    def x_for(line_w):
        if align == "center":
            return left + (block_w - line_w) // 2
        if align == "right":
            return left + (block_w - line_w)
        return left

    if shadow > 0:
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(overlay)
        for i, (line, line_w) in enumerate(zip(lines, widths)):
            if not line:
                continue
            shadow_draw.text((x_for(line_w) + shadow, top + i * line_advance + shadow), line,
                             fill=(0, 0, 0, 153), font=face, anchor="lt",
                             stroke_width=outline, stroke_fill=(0, 0, 0, 153))
        canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")

    draw = ImageDraw.Draw(canvas)
    fill_color = fill_override or layer["fill"]
    stroke_color = stroke_override or layer["stroke"]
    for i, (line, line_w) in enumerate(zip(lines, widths)):
        if not line:
            continue
        draw.text((x_for(line_w), top + i * line_advance), line, fill=fill_color, font=face,
                  anchor="lt", stroke_width=outline, stroke_fill=stroke_color)
    return canvas


def _draw_credit(canvas, credit_text, active_layers):
    if not credit_text:
        return canvas
    width, height = canvas.size
    vertical = height > width
    family = next((layer["font"] for layer in active_layers if layer.get("font")), "Microsoft YaHei")
    face = font(26 if vertical else 21, False, family)
    pad_x = 72 if vertical else 64
    top_y = 48 if vertical else 16
    line_step = 32 if vertical else 24
    lines = wrap(credit_text, face, width - pad_x * 2)[:2]
    if not lines:
        return canvas
    draw = ImageDraw.Draw(canvas)
    for i, line in enumerate(lines):
        draw.text((width - pad_x, top_y + i * line_step), line, fill="#f3dce6", font=face, anchor="rt",
                  stroke_width=2, stroke_fill="#1c121e")
    return canvas


def compose_frame(base, state, active_layers, *, progress_ratio=None):
    credit_text, has_card, items = state
    if not credit_text and not has_card and not items and progress_ratio is None:
        return base
    canvas = Image.new("RGB", base.size, "#000000") if has_card else base.copy()
    for item in items:
        idx, text = item[0], item[1]
        fill_ov = item[2] if len(item) > 2 else None
        stroke_ov = item[3] if len(item) > 3 else None
        canvas = _draw_styled_layer(canvas, active_layers[idx], text, fill_override=fill_ov, stroke_override=stroke_ov)
    if credit_text:
        canvas = _draw_credit(canvas, credit_text, active_layers)
    if progress_ratio is not None:
        w, h = canvas.size
        bar_h = 8 if h > w else 6
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((0, h - bar_h, w, h), fill="#4a324d")
        fill_w = max(0, min(w, round(w * max(0.0, min(1.0, float(progress_ratio))))))
        if fill_w > 0:
            draw.rectangle((0, h - bar_h, fill_w, h), fill="#eab1c8")
    return canvas


def render(ffmpeg, media, track, source, settings, timeline, active_layers, base, directory, *, on_progress=None):
    range_start, range_end = effective_range(settings, source)
    duration = range_end - range_start
    if not timeline:
        timeline = [(0, duration, ("", False, ()))]
    paths = {}
    entries = ["ffconcat version 1.0"]
    max_slice_ms = 2000
    for start, end, state in timeline:
        if state not in paths:
            name = f"frame-{len(paths):05}.jpg"
            (directory / name).write_bytes(jpeg(compose_frame(base, state, active_layers)))
            paths[state] = name
        # Slice long static spans (e.g. ending music tails) so FFmpeg concat emits frames all the way to duration.
        remaining = end - start
        while remaining > 0:
            step = min(remaining, max_slice_ms)
            entries.extend((f"file '{paths[state]}'", f"duration {step / 1000:.3f}"))
            remaining -= step
    entries.append(f"file '{paths[timeline[-1][2]]}'")
    subtitles.write(directory / "frames.ffconcat", "\n".join(entries) + "\n")
    output = directory / "video.mp4"
    subt = duration / 1000
    dynamic_wave = bool(getattr(settings, "dynamic_wave", False))
    progress_bar = bool(getattr(settings, "progress_bar", False))
    width, height = base.size

    if dynamic_wave or progress_bar:
        parts = [f"[0:v:0]fps={FPS}[v0]"]
        cur = "v0"
        if dynamic_wave:
            wx, wy, ww, wh = waveform_rect(settings, bool(active_layers))
            parts.append(
                f"[1:a:{track}]asplit=2[aout][awave];"
                f"[awave]showwaves=s={ww}x{wh}:mode=cline:rate={FPS}:colors=0xeab1c8:scale=sqrt,"
                f"format=rgba,colorkey=0x000000:0.12:0.1[wave]"
            )
            parts.append(f"[{cur}][wave]overlay={wx}:{wy}:shortest=1[v1]")
            cur = "v1"
        else:
            parts.append(f"[1:a:{track}]acopy[aout]")
        if progress_bar:
            bar_h = 8 if height > width else 6
            parts.append(f"color=c=0x4a324d:s={width}x{bar_h}:r={FPS}[pbg]")
            parts.append(f"color=c=0xeab1c8:s={width}x{bar_h}:r={FPS}[pfg]")
            parts.append(f"[{cur}][pbg]overlay=0:{height - bar_h}:shortest=1[vpb]")
            parts.append(
                f"[vpb][pfg]overlay=x='-w+(w*min(1,t/{max(0.1, subt):.3f}))':y={height - bar_h}:shortest=1[vout]"
            )
            cur = "vout"
        parts.append("[aout]apad[apadded]")
        command = [
            ffmpeg, "-nostdin", "-loglevel", "error", "-f", "concat", "-safe", "1",
            "-i", str(directory / "frames.ffconcat"), "-ss", f"{range_start / 1000:.3f}",
            "-protocol_whitelist", "file", "-i", str(media),
            "-filter_complex", ";".join(parts),
            "-map", f"[{cur}]", "-map", "[apadded]",
            "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ac", "2",
            "-t", f"{subt:.3f}", "-movflags", "+faststart", str(output),
        ]
    else:
        command = [
            ffmpeg, "-nostdin", "-loglevel", "error", "-f", "concat", "-safe", "1",
            "-i", str(directory / "frames.ffconcat"), "-ss", f"{range_start / 1000:.3f}",
            "-protocol_whitelist", "file", "-i", str(media), "-map", "0:v:0", "-map", f"1:a:{track}",
            "-vf", f"fps={FPS}", "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
            "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ac", "2",
            "-af", "apad", "-t", f"{subt:.3f}", "-movflags", "+faststart", str(output),
        ]
    timeout = max(480, int(subt * 3) + 120)
    run_ffmpeg_with_progress(command, duration, timeout=timeout, on_progress=on_progress)
    if not output.stat().st_size:
        raise ValueError("视频编码未生成有效文件。")
    return output
