"""Compose local audio excerpts into a shareable video."""

from functools import lru_cache
import hashlib
from io import BytesIO
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from typing import Literal

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pydantic import BaseModel, Field

from caption_layout import dialogue_intervals
import subtitles


SIZE = (1280, 720)
FPS = 25
FRAME_MS = 1000 // FPS
MAX_CLIP_MS = 180_000
MAX_COVER_BYTES = 12 * 1024 * 1024


class Settings(BaseModel):
    start_ms: int = Field(ge=0, strict=True)
    end_ms: int = Field(ge=0, strict=True)
    title: str = Field(max_length=100)
    cover: str | None = Field(default=None, pattern="^[0-9a-f]{24}$")
    captions: Literal["zh", "bilingual", "ja", "none"] = "bilingual"
    speakers: bool = True


class Preview(BaseModel):
    settings: Settings
    at_ms: int = Field(ge=0, strict=True)


def check_settings(settings, source, directory):
    start = source["start_ms"]
    end = start + source["duration_ms"]
    duration = settings.end_ms - settings.start_ms
    if not (start <= settings.start_ms < settings.end_ms <= end and 1000 <= duration <= MAX_CLIP_MS):
        raise ValueError("选段需位于工程范围内，长度为 1–180 秒。")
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


def caption_rows(rows, settings):
    if settings.captions == "none":
        return []
    fields = {"bilingual": ("zh", "ja"), "zh": ("zh",), "ja": ("ja",)}[settings.captions]
    visible = []
    for row in rows:
        first = max(row["start_ms"], settings.start_ms)
        last = min(row["end_ms"], settings.end_ms)
        lines = [row[field].strip() for field in fields if row[field].strip()]
        if first >= last or not lines:
            continue
        if settings.speakers and row.get("speaker"):
            lines[0] = f"{row['speaker']}　{lines[0]}"
        visible.append(dict(start_ms=first - settings.start_ms, end_ms=last - settings.start_ms,
                            text="\n".join(lines)))
    return [{"start_ms": start, "end_ms": end, "text": text}
            for start, end, text in dialogue_intervals(visible, "text")]


@lru_cache(maxsize=24)
def font(size, bold=False):
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    paths = [
        os.environ.get("YAKINIKU_SHARE_FONT"),
        windows / ("msyhbd.ttc" if bold else "msyh.ttc"),
        windows / "meiryo.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for path in paths:
        if path and Path(path).is_file():
            return ImageFont.truetype(str(path), size)
    raise ValueError("缺少可绘制中日文字的字体，请安装微软雅黑或 Noto Sans CJK。")


def wrap(text, face, width):
    result = []
    for paragraph in text.splitlines():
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


def base_image(settings, directory, title, series, peaks):
    canvas = Image.new("RGB", SIZE, "#2d202e")
    draw = ImageDraw.Draw(canvas)
    left = 64
    offset = 132 if settings.captions == "none" else 0
    if settings.cover:
        with Image.open(directory / "covers" / f"{settings.cover}.jpg") as cover:
            art = ImageOps.fit(cover.convert("RGB"), (318, 318), Image.Resampling.LANCZOS)
            canvas.paste(art, (64, 58 + offset))
        left = 432
    right = 1216
    wave_y = 350 + offset
    draw.line((left, wave_y, right, wave_y), fill="#784c67", width=1)
    bars = min(112, len(peaks))
    for i in range(bars):
        first, last = i * len(peaks) // bars, (i + 1) * len(peaks) // bars
        amplitude = max(1, round((max(peaks[first:last]) / 1000) ** 0.5 * 38))
        x = round(left + (i + 0.5) * (right - left) / bars)
        draw.line((x, wave_y - amplitude, x, wave_y + amplitude), fill="#eab1c8", width=3)
    if series:
        for i, line in enumerate(wrap(series, font(27), right - left)[:2]):
            draw.text((left, 67 + offset + i * 32), line, fill="#eab1c8", font=font(27), anchor="lt")
    heading = settings.title.strip() or title.strip() or "广播剧选段"
    for fit in (52, 44, 36, 30):
        face = font(fit, True)
        lines = wrap(heading, face, right - left)
        if len(lines) * (fit + 7) <= 163:
            break
    for i, line in enumerate(lines[:4]):
        draw.text((left, 142 + offset + i * (fit + 7)), line, fill="#fff6ed", font=face, anchor="lt")
    if settings.captions != "none":
        draw.rectangle((0, 430, 1280, 720), fill="#f4ebe3")
    return canvas


def frame(base, text):
    if not text:
        return base
    canvas = base.copy()
    draw = ImageDraw.Draw(canvas)
    for size in (43, 37, 32, 27, 22):
        face = font(size, True)
        lines = wrap(text, face, 1148)
        advance = size + 10
        if len(lines) * advance <= 226:
            break
    capacity = 226 // advance
    if len(lines) > capacity:
        lines = lines[:capacity]
        lines[-1] = lines[-1][:-1] + "…"
    y = 575 - (len(lines) * advance) / 2
    for line in lines:
        draw.text((640, round(y)), line, fill="#342335", font=face, anchor="mt")
        y += advance
    return canvas


def render(ffmpeg, media, track, settings, rows, base, directory):
    duration = settings.end_ms - settings.start_ms
    changes = {0: ""}
    for row in rows:
        start, end = (round(row[key] / FRAME_MS) * FRAME_MS for key in ("start_ms", "end_ms"))
        if start < end:
            changes[start] = row["text"]
            changes[end] = ""
    events = [(at, text) for at, text in sorted(changes.items()) if at < duration]
    paths = {}
    entries = ["ffconcat version 1.0"]
    for i, (start, text) in enumerate(events):
        if text not in paths:
            name = f"frame-{len(paths):05}.jpg"
            (directory / name).write_bytes(jpeg(frame(base, text)))
            paths[text] = name
        end = events[i + 1][0] if i + 1 < len(events) else duration
        entries.extend((f"file '{paths[text]}'", f"duration {(end - start) / 1000:.3f}"))
    entries.append(f"file '{paths[events[-1][1]]}'")
    subtitles.write(directory / "frames.ffconcat", "\n".join(entries) + "\n")
    output = directory / "video.mp4"
    subt = duration / 1000
    command = [ffmpeg, "-nostdin", "-loglevel", "error", "-f", "concat", "-safe", "1",
               "-i", str(directory / "frames.ffconcat"), "-ss", f"{settings.start_ms / 1000:.3f}",
               "-protocol_whitelist", "file", "-i", str(media), "-map", "0:v:0", "-map", f"1:a:{track}",
               "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ac", "2",
               "-af", "apad", "-t", f"{subt:.3f}", "-movflags", "+faststart", str(output)]
    subprocess.run(command, capture_output=True, check=True, timeout=480)
    if not output.stat().st_size:
        raise ValueError("视频编码未生成有效文件。")
    return output
