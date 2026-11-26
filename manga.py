"""Local manga prototype for closed, light-background speech bubbles."""

import argparse
from contextlib import nullcontext
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

import local_translation
import subtitles
from glossary import parse_glossary, read_glossary


ROOT = Path(__file__).resolve().parent
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp"}
MIN_OCR_CONFIDENCE = 75
DEFAULT_FONT = Path("C:/Windows/Fonts/msyh.ttc")
CJK = r"\u3040-\u30ff\u3400-\u9fff"
LINE_CLOSERS = frozenset("、。，．！？：；）】》〉」』’”％…")


def interior_box(mask):
    h, w = mask.shape
    left, top = round(w * 0.15), round(h * 0.18)
    right, bottom = w - left, h - top
    while right - left >= 36 and bottom - top >= 32:
        if np.mean(mask[top:bottom, left:right] != 0) >= 0.997:
            return left, top, right, bottom
        left, top, right, bottom = left + 3, top + 3, right - 3, bottom - 3
    return None


def detect(image):
    grey = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    height, width = grey.shape
    cutoff = (grey >= 228).astype(np.uint8)
    count, components, stats, _ = cv2.connectedComponentsWithStats(cutoff, connectivity=8)
    found = []
    for label in range(1, count):
        x, y, w, h, area = map(int, stats[label])
        if (min(w, h) < 48 or not width * height * 0.008 <= area <= width * height * 0.43
                or min(x, y, width - x - w, height - y - h) < 3 or area / (w * h) < 0.38):
            continue
        bright = (components[y:y+h, x:x+w] == label).astype(np.uint8)
        contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        mask = cv2.drawContours(np.zeros_like(bright), contours, -1, 255, cv2.FILLED)
        safe = interior_box(mask)
        if not safe:
            continue
        inner = cv2.erode(mask, np.ones((7, 7), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
        ink = np.where((grey[y:y+h, x:x+w] < 161) & (inner > 0), 255, 0).astype(np.uint8)
        # Keep actual glyphs. Tiny noise and large decorations do not enter OCR or the erase mask.
        blob_count, blob_ids, blobs, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
        sizes = blobs[:, cv2.CC_STAT_AREA]
        kept = (sizes >= 4) & (sizes < 0.10 * w * h)
        kept[0] = False
        if blob_count <= 1 or not np.any(kept):
            continue
        ink = np.where(kept[blob_ids], 255, 0).astype(np.uint8)
        ix, iy, iw, ih = cv2.boundingRect(ink)
        if not 0.003 <= np.count_nonzero(ink) / np.count_nonzero(mask) <= 0.30 or max(iw, ih) < 24:
            continue
        crop = cv2.copyMakeBorder(255 - ink[iy:iy+ih, ix:ix+iw], 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
        if min(iw, ih) < 60:
            crop = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        erasure = cv2.bitwise_and(cv2.dilate(ink, np.ones((5, 5), np.uint8)), inner)
        direction = "vertical" if ih > iw * 1.35 else "horizontal"
        text_box = [x + safe[0], y + safe[1], x + safe[2], y + safe[3]]
        found.append((dict(box=[x, y, x+w, y+h], text_box=text_box, direction=direction), crop, erasure))

    rows = []
    for entry in sorted(found, key=lambda item: item[0]["box"][1]):
        _, top, _, bottom = entry[0]["box"]
        if rows:
            _, row_top, _, row_bottom = rows[-1][0][0]["box"]
            overlap = min(bottom, row_bottom) - max(top, row_top)
            if overlap >= min(bottom - top, row_bottom - row_top) * 0.40:
                rows[-1].append(entry)
                continue
        rows.append([entry])
    return [entry for row in rows for entry in sorted(row, key=lambda item: -item[0]["box"][0])]


def normalize_ocr(text):
    return re.sub(rf"(?<=[{CJK}])\s+(?=[{CJK}])", "", " ".join(text.split())).strip()


def fit_text(text, width, height, font_path):
    ceiling = min(52, height - 8)
    paragraphs = text.splitlines()
    if len(paragraphs) == 1:
        for size in range(ceiling, max(14, round(ceiling * 0.72)) - 1, -2):
            font = ImageFont.truetype(str(font_path), size)
            advance = round(size * 1.3)
            if font.getlength(text) <= width and advance <= height:
                return [text], font, advance
    for size in range(ceiling, 13, -2):
        font = ImageFont.truetype(str(font_path), size)
        lines = []
        for paragraph in paragraphs:
            tokens = []
            for char in paragraph:
                if char in LINE_CLOSERS and tokens:
                    tokens[-1] += char
                else:
                    tokens.append(char)
            line = ""
            for token in tokens:
                if line and font.getlength(line + token) > width:
                    lines.append(line.rstrip())
                    line = ""
                line += token
            lines.append(line.rstrip())
        advance = round(size * 1.3)
        if len(lines) * advance <= height and max(map(font.getlength, lines), default=0) <= width:
            return lines, font, advance
    return None


def render(folder, font_path):
    project = subtitles.read(folder / "pages.json")
    if project.get("schema") != 1:
        raise ValueError("漫画工程版本无效。")
    blocked = []
    for number, page in enumerate(project["pages"], 1):
        location = folder / f"{number:03}"
        with Image.open(location / "original.png") as original:
            canvas = np.array(original.convert("RGB"))
        h, w = canvas.shape[:2]
        overlay = []
        for region in page["regions"]:
            key = region["id"]
            text = region["zh"].strip()
            if not region["enabled"] or not text:
                continue
            if not re.fullmatch(rf"{number:03}-[0-9]{{3}}", key):
                raise ValueError("气泡编号无效。")
            x, y, right, bottom = region["box"]
            left_text, top_text, right_text, bottom_text = region["text_box"]
            if not (0 <= x <= left_text < right_text <= right <= w and 0 <= y <= top_text < bottom_text <= bottom <= h):
                raise ValueError("气泡或嵌字框超出页面。")
            fit = fit_text(text, right_text - left_text - 8, bottom_text - top_text - 8, font_path)
            if fit is None:
                blocked.append(dict(id=key, reason="译文超出可嵌字范围"))
                continue
            with Image.open(location / f"mask-{key}.png") as image:
                mask = np.array(image.convert("L"))
            canvas[y:bottom, x:right] = cv2.inpaint(canvas[y:bottom, x:right], mask, 3, cv2.INPAINT_TELEA)
            overlay.append((region["text_box"], fit))
        result = Image.fromarray(canvas)
        result.save(location / "clean.png")
        draw = ImageDraw.Draw(result)
        for (left, top, right, bottom), (lines, font, advance) in overlay:
            center = (left + right) / 2
            line_y = (top + bottom - advance * len(lines)) / 2
            for line in lines:
                draw.text((center, line_y), line, font=font, fill="#16131a", anchor="mt")
                line_y += advance
        result.save(location / "translated.png")
    subtitles.save(folder / "render-status.json", {"blocked": blocked})
    return blocked


def build(args):
    def page_order(path):
        return [int(part) if index % 2 else part.casefold()
                for index, part in enumerate(re.split(r"([0-9]+)", path.name))]

    sources = [args.input] if args.input.is_file() else sorted((file for file in args.input.iterdir()
                    if file.is_file() and file.suffix.lower() in IMAGE_TYPES), key=page_order)
    if not sources or any(file.suffix.lower() not in IMAGE_TYPES for file in sources):
        raise ValueError("请选择 PNG、JPG、JPEG、WebP 图片或包含这些图片的目录。")
    if args.out.exists() and any(args.out.iterdir()):
        raise ValueError("请选择空目录，已有漫画工程可以重新嵌字。")
    for lang in ("jpn", "jpn_vert"):
        if not (args.tessdata / f"{lang}.traineddata").is_file():
            raise ValueError(f"缺少 {lang}.traineddata。")
    project = {"schema": 1, "pages": []}
    items = {}
    with TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        jobs = []
        for number, source in enumerate(sources, 1):
            location = args.out / f"{number:03}"
            location.mkdir(parents=True)
            with Image.open(source) as raw:
                if raw.width * raw.height > 25_000_000:
                    raise ValueError(f"图片像素超过 2500 万：{source.name}")
                image = ImageOps.exif_transpose(raw).convert("RGB")
            image.save(location / "original.png")
            regions = []
            for index, (data, crop, erasure) in enumerate(detect(np.array(image)), 1):
                key = f"{number:03}-{index:03}"
                crop_path = scratch / f"{key}.png"
                Image.fromarray(crop).save(crop_path)
                Image.fromarray(erasure).save(location / f"mask-{key}.png")
                entry = dict(data, id=key, ja="", zh="", enabled=False, confidence=0)
                items[key] = entry
                regions.append(entry)
                if args.direction != "auto":
                    entry["direction"] = args.direction
                jobs.append(dict(id=key, image=str(crop_path), direction=entry["direction"], singleLine=crop.shape[1] >= 3 * crop.shape[0]))
            project["pages"].append(dict(file=source.name, size=list(image.size), regions=regions))
        request = scratch / "ocr.json"
        subtitles.save(request, jobs)
        if jobs:
            command = [args.node, str(ROOT / "manga_ocr/worker.mjs"), str(request), str(args.tessdata.resolve())]
            for result in json.loads(subprocess.check_output(command, encoding="utf-8", timeout=300)):
                item = items[result["id"]]
                item.update(ja=normalize_ocr(result["text"]), confidence=result["confidence"])
    cues = [dict(id=item["id"], ja=item["ja"]) for item in items.values() if item["ja"]]
    glossary = parse_glossary(read_glossary(args.glossary)) if args.glossary else []
    binary, model = local_translation.installed_paths(args.cache)
    with (local_translation.server(binary, model, args.gpu_layers) if cues else nullcontext()) as complete:
        if cues:
            translations = local_translation.translate(complete, dict(request_id="manga", cues=cues, context=[], glossary=glossary))
            for translated in translations["cues"]:
                item = items[translated["id"]]
                item.update(zh=translated["zh"], note=translated["note"], enabled=item["confidence"] >= MIN_OCR_CONFIDENCE
                            and "待复核" not in translated["zh"])
    subtitles.save(args.out / "pages.json", project)
    return project


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    create = commands.add_parser("build", help="识别、翻译和嵌字，创建可编辑漫画工程")
    create.add_argument("input", type=Path)
    create.add_argument("--cache", type=Path, default=ROOT / "data/cache")
    create.add_argument("--tessdata", type=Path, default=ROOT / "data/cache/manga/tessdata")
    create.add_argument("--node", default="node")
    create.add_argument("--gpu-layers", default="auto")
    create.add_argument("--glossary", type=Path)
    create.add_argument("--direction", choices=("auto", "vertical", "horizontal"), default="auto")
    export = commands.add_parser("render", help="按 pages.json 重新嵌字")
    for command in (create, export):
        command.add_argument("--out", required=True, type=Path)
        command.add_argument("--font", type=Path, default=DEFAULT_FONT)
    args = parser.parse_args()
    try:
        ImageFont.truetype(str(args.font), 20)
        if args.mode == "build":
            build(args)
        blocked = render(args.out, args.font)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(json.dumps(dict(project=str(args.out), overflow=blocked), ensure_ascii=False))


if __name__ == "__main__":
    main()
