"""Local manga prototype for closed, light-background speech bubbles."""

import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
from shutil import copy2
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

import local_translation
import semantic_review
import subtitles
from glossary import local_correction, parse_glossary, read_glossary


ROOT = Path(__file__).resolve().parent
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp"}
MIN_OCR_CONFIDENCE = 75
MIN_LAYOUT_INK_COVERAGE = 0.35
DEFAULT_FONT = Path("C:/Windows/Fonts/msyh.ttc")
TYPEFACES = {
    "noto-sans": ("Noto Sans SC Medium（思源黑体同源）", 500,
                  ("NotoSansSC-VF.ttf", "NotoSansSC[wght].ttf", "NotoSansSC-Medium.otf",
                   "NotoSansSC-Medium.ttf", "NotoSansCJKsc-Medium.otf", "SourceHanSansSC-Medium.otf",
                   "SourceHanSansSC-VF.otf")),
    "yahei": ("微软雅黑", None, ("msyh.ttc",)),
    "simhei": ("黑体", None, ("simhei.ttf",)),
    "noto-serif": ("Noto Serif SC（思源宋体同源）", 400,
                   ("NotoSerifSC-VF.ttf", "NotoSerifSC[wght].ttf", "NotoSerifCJKsc-Regular.otf",
                    "NotoSerifSC-Regular.ttf", "SourceHanSerifSC-Regular.otf")),
    "simsun": ("宋体", None, ("simsun.ttc",)),
    "fangsong": ("仿宋", None, ("simfang.ttf",)),
    "kaiti": ("楷体", None, ("simkai.ttf", "STKAITI.TTF")),
}
DEFAULT_STYLE = dict(font="yahei", font_size=None, fill="#16131a", outline="auto", outline_color="#fcfaf7")
REGION_STYLE_PRESETS = {
    "sfx_impact": {
        "label": "拟声词 · 黑字粗白边",
        "fill": "#111111",
        "outline": "always",
        "outline_color": "#ffffff",
        "stroke_divisor": 9,
        "min_stroke": 2,
        "max_stroke": 5,
    },
    "sfx_outline": {
        "label": "拟声词 · 白字粗黑边",
        "fill": "#ffffff",
        "outline": "always",
        "outline_color": "#111111",
        "stroke_divisor": 9,
        "min_stroke": 2,
        "max_stroke": 5,
    },
    "sfx_accent": {
        "label": "拟声词 · 醒目绛红",
        "fill": "#b32433",
        "outline": "always",
        "outline_color": "#ffffff",
        "stroke_divisor": 9,
        "min_stroke": 2,
        "max_stroke": 5,
    },
    "narration_invert": {
        "label": "旁白 · 暗底白字",
        "fill": "#fffaf2",
        "outline": "always",
        "outline_color": "#1c161d",
        "stroke_divisor": 12,
        "min_stroke": 2,
        "max_stroke": 4,
    },
}
CJK = r"\u3040-\u30ff\u3400-\u9fff"
LINE_CLOSERS = frozenset("、。，．！？!?：；）】》〉」』’”％…~～")
LINE_OPENERS = frozenset("（【《〈「『‘“([")
VERTICAL_PUNCT = str.maketrans({
    "（": "︵", "）": "︶", "(": "︵", ")": "︶",
    "「": "﹁", "」": "﹂", "『": "﹃", "』": "﹄",
    "“": "﹁", "”": "﹂", "‘": "﹃", "’": "﹄",
    "《": "︽", "》": "︾", "【": "︻", "】": "︼",
    "…": "︙", "—": "︱", "－": "︱", "-": "︱",
    "~": "︙", "～": "︙",
    "、": "︑", "，": "︐", ",": "︐", "。": "︒",
    "！": "︕", "!": "︕", "？": "︖", "?": "︖",
    "：": "︰", ":": "︰", "；": "︔", ";": "︔",
})
VERTICAL_CLOSERS = frozenset("︐︑︒︕︖︰︔︶﹂﹄︾︼︙")
VERTICAL_OPENERS = frozenset("︵﹁﹃︽︻")


@lru_cache(maxsize=96)
def load_font(font_path, size, weight=None):
    font = ImageFont.truetype(str(font_path), size)
    if weight is not None:
        try:
            axes = font.get_variation_axes()
        except OSError:  # A static font already has the weight in its own file.
            axes = []
        if any(axis["name"] == b"Weight" for axis in axes):
            font.set_variation_by_axes([
                min(axis["maximum"], max(axis["minimum"], weight)) if axis["name"] == b"Weight" else axis["default"]
                for axis in axes
            ])
    return font


def typeface_path(key):
    if key not in TYPEFACES:
        return None
    directories = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"]
    if local := os.environ.get("LOCALAPPDATA"):
        directories.append(Path(local) / "Microsoft/Windows/Fonts")
    for filename in TYPEFACES[key][2]:
        for directory in directories:
            candidate = directory / filename
            if candidate.is_file():
                return candidate
    return None


def recommended_style():
    key = next((key for key in ("noto-sans", "simhei", "yahei") if typeface_path(key)), "yahei")
    return {**DEFAULT_STYLE, "font": key}


def project_style(project):
    return {**DEFAULT_STYLE, **(project.get("style") or {})}


def style_font(style, override):
    if Path(override) != DEFAULT_FONT:
        return override, None
    key = style["font"]
    path = typeface_path(key)
    if path is None:
        key = recommended_style()["font"]
        path = typeface_path(key)
    return (path or DEFAULT_FONT), TYPEFACES[key][1]


def interior_box(mask, center=None):
    h, w = mask.shape
    if center is None:
        center = (w / 2, h / 2)
    rectangular = float(np.mean(mask != 0)) >= 0.90
    scale_w, scale_h = (0.84, 0.84) if rectangular else (0.74, 0.70)
    box_w, box_h = round(w * scale_w), round(h * scale_h)
    left = min(max(0, round(center[0] - box_w / 2)), w - box_w)
    top = min(max(0, round(center[1] - box_h / 2)), h - box_h)
    right, bottom = left + box_w, top + box_h
    while right - left >= 36 and bottom - top >= 32:
        if np.mean(mask[top:bottom, left:right] != 0) >= 0.997:
            return left, top, right, bottom
        left, top, right, bottom = left + 3, top + 3, right - 3, bottom - 3
    return None


def projection_gaps(ink, axis):
    projection = np.count_nonzero(ink, axis=axis)
    if not projection.size or not projection.max():
        return []
    low = projection <= max(2, projection.max() * 0.09)
    edges = np.flatnonzero(np.diff(np.r_[False, low, False]))
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2])
            if b - a >= 3 and a > len(low) * 0.05 and b < len(low) * 0.95]


def text_direction(ink):
    h, w = ink.shape
    if h > w * 1.35:
        return "vertical"
    columns, rows = projection_gaps(ink, 0), projection_gaps(ink, 1)
    across = sum(b - a for a, b in columns)
    down = sum(b - a for a, b in rows)
    col_gap = across / len(columns) if columns else 0.0
    row_gap = down / len(rows) if rows else 0.0
    # Wide multi-column vertical bubbles stack multiple glyphs vertically in narrow columns,
    # with inter-column gaps wider than any accidental full-width horizontal row gap.
    # Use upper-quantile component height (robust to thin/split kana strokes like Yu Gothic)
    # together with upper-quantile column width (robust to flat glyphs like "こ/ニ/ー").
    glyph_h = _glyph_height(ink)
    col_w = _column_width(ink, columns)
    if (len(columns) >= 3 and h >= glyph_h * 2.2 and h >= col_w * 2.2
            and across >= max(12, down * 1.5) and len(columns) > len(rows)
            and (not rows or col_gap >= row_gap * 1.2)):
        return "vertical"
    # Tall multi-column vertical grids (e.g. 4 cols x 6 rows) have horizontal row gaps
    # between aligned characters, but inter-column gaps are much wider than row gaps.
    if (h >= w * 1.12 and len(columns) >= 2 and h >= glyph_h * 2.2 and h >= col_w * 2.2
            and col_gap >= glyph_h * 0.28 and (not rows or col_gap >= row_gap * 1.5)):
        return "vertical"
    if w > h * 2.1:
        return "horizontal"
    ratio = 1.45 if h > w * 1.1 else 2.2
    return ("vertical" if len(columns) >= 2 and h >= glyph_h * 2.0 and h >= col_w * 2.0
            and across >= max(12, down * ratio) and (not rows or col_gap >= row_gap * 1.2)
            else "horizontal")


def split_bubbles(mask, ink):
    x, y, w, h = cv2.boundingRect(ink)
    gaps = projection_gaps(ink[y:y+h, x:x+w], 0)
    if len(gaps) < 2:
        return (slice(None),)
    first, last = max(gaps, key=lambda gap: gap[1] - gap[0])
    other = [b - a for a, b in gaps if (a, b) != (first, last)]
    if last - first < max(w * 0.13, 2.1 * np.median(other)) or min(first, w - last) < w * 0.18:
        return (slice(None),)
    left, right = x + first, x + last
    height = np.count_nonzero(mask, axis=0)
    split = left + int(np.argmin(height[left:right]))
    shoulder = min(height[:left].max(initial=0), height[right:].max(initial=0))
    if not shoulder or height[split] > shoulder * 0.74:
        return (slice(None),)
    return (slice(0, split), slice(split, mask.shape[1]))


def paired_difference(grey, reference):
    other = cv2.cvtColor(reference, cv2.COLOR_RGB2GRAY)
    if other.shape != grey.shape:
        raise ValueError("参照页与日文页的尺寸不同。请使用同一尺寸渲染。")
    views = [cv2.resize(image, (320, 320), interpolation=cv2.INTER_AREA) for image in (grey, other)]
    similarity = float(cv2.matchTemplate(*views, cv2.TM_CCOEFF_NORMED)[0, 0])
    if similarity < 0.79:
        raise ValueError("参照页画面与日文页差异过大。请核对配对或去除参照参数。")
    return cv2.absdiff(grey, other) > 38


def _median_glyph_height(ink):
    count, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    heights = [int(stats[i, cv2.CC_STAT_HEIGHT]) for i in range(1, count)
               if stats[i, cv2.CC_STAT_AREA] >= 12 and stats[i, cv2.CC_STAT_HEIGHT] >= 6]
    return float(np.median(heights)) if heights else 30.0


def _glyph_height(ink):
    count, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    heights = [int(stats[i, cv2.CC_STAT_HEIGHT]) for i in range(1, count)
               if stats[i, cv2.CC_STAT_AREA] >= 12 and stats[i, cv2.CC_STAT_HEIGHT] >= 6]
    return float(np.percentile(heights, 85)) if heights else 30.0


def _column_width(ink, columns):
    w = ink.shape[1]
    bounds = [0] + [edge for gap in columns for edge in gap] + [w]
    widths = [bounds[i + 1] - bounds[i] for i in range(0, len(bounds), 2) if bounds[i + 1] - bounds[i] >= 3]
    return float(np.percentile(widths, 80)) if widths else float(w)


def detect(image, reference=None):
    grey = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    height, width = grey.shape
    change = paired_difference(grey, reference) if reference is not None else None
    minimum_area = width * height * (0.002 if change is not None else 0.008)
    cutoff = (grey >= 228).astype(np.uint8)
    count, components, stats, _ = cv2.connectedComponentsWithStats(cutoff, connectivity=8)
    found = []
    for label in range(1, count):
        x, y, w, h, area = map(int, stats[label])
        if (min(w, h) < 48 or not minimum_area <= area <= width * height * 0.43
                or (change is None and min(x, y, width - x - w, height - y - h) < 3)
                or area / (w * h) < 0.38):
            continue
        bright = (components[y:y+h, x:x+w] == label).astype(np.uint8)
        contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        mask = cv2.drawContours(np.zeros_like(bright), contours, -1, 255, cv2.FILLED)
        # Keep 7x7 border margin for erasure safety, but 3x3 for OCR so edge characters are not clipped.
        inner_erase = cv2.erode(mask, np.ones((7, 7), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
        inner_ocr = cv2.erode(mask, np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
        patch = grey[y:y+h, x:x+w]
        ink = np.where((patch < 161) & (inner_ocr > 0), 255, 0).astype(np.uint8)
        # Keep actual glyphs. Tiny noise and large decorations do not enter OCR or the erase mask.
        blob_count, blob_ids, blobs, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
        sizes = blobs[:, cv2.CC_STAT_AREA]
        kept = (sizes >= 4) & (sizes < 0.10 * w * h)
        kept[0] = False
        if blob_count <= 1 or not np.any(kept):
            continue
        ink = np.where(kept[blob_ids], 255, 0).astype(np.uint8)
        pieces = split_bubbles(mask, ink) if change is not None else (slice(None),)
        for part in pieces:
            left, right, _ = part.indices(w)
            paper, ink_part = mask[:, part], ink[:, part]
            ix, iy, iw, ih = cv2.boundingRect(ink_part)
            density = np.count_nonzero(ink_part) / np.count_nonzero(paper)
            if not 0.003 <= density <= 0.30 or max(iw, ih) < 24:
                continue
            agreement = None
            if change is not None:
                diff = change[y:y+h, x+left:x+right]
                agreement = float(np.mean(diff[ink_part > 0]))
                if agreement < 0.35:
                    continue
            safe = interior_box(paper, (ix + iw / 2, iy + ih / 2) if len(pieces) > 1 else None)
            if not safe:
                continue
            text = ink_part[iy:iy+ih, ix:ix+iw]
            # Preserve anti-aliased grayscale strokes around kept glyphs on a pure white background.
            keep_gray = cv2.dilate(ink_part, np.ones((3, 3), np.uint8))
            gray_part = np.where(keep_gray > 0, patch[:, part], 255).astype(np.uint8)
            crop = cv2.copyMakeBorder(gray_part[iy:iy+ih, ix:ix+iw], 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
            if min(iw, ih) < 60 or _median_glyph_height(text) < 22 or (_median_glyph_height(text) < 26 and iw > ih * 1.3):
                crop = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            erasure = cv2.bitwise_and(cv2.dilate(ink_part, np.ones((5, 5), np.uint8)), inner_erase[:, part])
            text_box = [x + left + safe[0], y + safe[1], x + left + safe[2], y + safe[3]]
            data = dict(box=[x+left, y, x+right, y+h], text_box=text_box, direction=text_direction(text))
            if agreement is not None:
                data["reference_ink_change"] = round(agreement, 3)
            found.append((data, crop, erasure))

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


def order_from_review(entries, marks, canvas_size, mark_size):
    """Order matched regions using a reviewed list and leave all other boxes untouched."""
    if not isinstance(marks, list):
        raise ValueError("每页校对标注应是按照阅读顺序排列的列表。")
    width, height = canvas_size
    scale = (width / mark_size[0], height / mark_size[1]) * 2
    used, ordered, missing, seen = set(), [], [], set()
    for label, kind, rect in marks:
        if (not isinstance(label, str) or not label.strip() or label in seen
                or kind not in ("dialogue", "narration", "effect") or not isinstance(rect, list)
                or len(rect) != 4 or any(type(value) is not int for value in rect)
                or not 0 <= rect[0] < rect[2] <= mark_size[0] or not 0 <= rect[1] < rect[3] <= mark_size[1]):
            raise ValueError("校对标注的类型或坐标不正确。")
        seen.add(label)
        left, top, right, bottom = (round(value * factor) for value, factor in zip(rect, scale))
        marked_area = (right - left) * (bottom - top)
        matches = []
        for index, (data, _, _) in enumerate(entries):
            if index in used:
                continue
            x, y, end_x, end_y = data["box"]
            area = (end_x - x) * (end_y - y)
            overlap = max(0, min(right, end_x) - max(left, x)) * max(0, min(bottom, end_y) - max(top, y))
            if overlap >= marked_area * .6 and overlap >= area * .23:
                matches.append((overlap / (area + marked_area - overlap), index))
        if not matches:
            missing.append(label)
            continue
        _, best = max(matches)
        used.add(best)
        entries[best][0].update(layout_id=label, layout_kind=kind)
        ordered.append(entries[best])
    for index, entry in enumerate(entries):
        if index not in used:
            entry[0]["needs_review"] = "候选框未匹配已复核的文字区。"
            ordered.append(entry)
    return ordered, missing


def normalize_ocr(text):
    text = " ".join(text.split())
    text = re.sub(rf"(?<=[{CJK}])\s+(?=[{CJK}])", "", text)
    # Clean vertical OCR artifacts for dashes, ellipses, exclamation marks, and counter "一".
    text = re.sub(r"\|\s*\|", "——", text)
    text = re.sub(r"^\s*\|\s*", "——", text)
    text = re.sub(r"\s*\|\s*$", "——", text)
    text = re.sub(r"\s*——\s*", "——", text)
    text = re.sub(r"[:：・·]*…[:：・·…]*", "…", text)
    text = re.sub(r"[:：]\s*[・·]+|[・·]+\s*[:：]|::+", "…", text)
    text = re.sub(r"([…!?！？])\s*1\s*([!！])", r"\1!\2", text)
    text = re.sub(r"(?<!\|)\|\s*1?\s*([!！])", r"!\1", text)
    text = re.sub(r"…\s*1(?=[!！?？\s]|$)", "…!", text)
    # Only normalize an isolated "リ" glued directly after ! or ? (never alter real nicknames like "リリ").
    text = re.sub(r"(?<=[!?！？])リ(?=[!?！？\s]*$)", "!", text)
    # Only convert prolonged sound mark "ー" to "一" in counter "一ヶ月" when not part of a katakana word.
    text = re.sub(r"(?<![\u30a1-\u30fa])ー(?=[ヶかカ]月)", "一", text)
    text = re.sub(rf"(?<=[{CJK}])\s+(?=[{CJK}])", "", text)
    text = re.sub(r"\s+([、。，．！？…!?])", r"\1", text)
    return text.strip()


def _count_exclamation_glyphs(text_ink):
    """Count visual exclamation marks (tall narrow bar + small detached dot directly beneath)."""
    if text_ink is None or not np.any(text_ink):
        return 0
    binary = (text_ink > 0).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    bars = []
    dots = []
    for idx in range(1, count):
        x, y, w, h, area = (int(stats[idx, c]) for c in (
            cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT, cv2.CC_STAT_AREA))
        if area < 6:
            continue
        if h >= 12 and h >= w * 1.8:
            bars.append((x, y, w, h))
        elif w <= 24 and h <= 24 and max(w, h) <= min(w, h) * 2.0:
            dots.append((x, y, w, h))
    used_dots = set()
    matched = 0
    for bx, by, bw, bh in bars:
        b_cx = bx + bw / 2.0
        b_bot = by + bh
        for di, (dx, dy, dw, dh) in enumerate(dots):
            if di in used_dots:
                continue
            d_cx = dx + dw / 2.0
            gap = dy - b_bot
            if (0 < gap <= max(6, bh * 0.75)
                    and dh <= bh * 0.45
                    and dw <= max(bw * 1.6, 8)
                    and abs(d_cx - b_cx) <= max(bw, dw, 6)):
                used_dots.add(di)
                matched += 1
                break
    return matched


OCR_EXCLAMATION_SUFFIX = re.compile(r"リ(?:\s*リ){1,2}[!！\s]*$")


def visual_exclamation_tail(text, text_ink):
    """Find a bar-and-dot suffix in the last reading column and return an OCR check crop."""
    match = OCR_EXCLAMATION_SUFFIX.search(text)
    if match is None:
        return None
    stem = normalize_ocr(text[:match.start()])
    if stem:
        columns, _ = split_vertical_columns(text_ink.astype(np.uint8))
        if not columns:
            return None
        left, right = columns[-1]["x0"], columns[-1]["x1"]
    else:
        left, right = 0, text_ink.shape[1]
    column = text_ink[:, left:right]
    active = np.any(column != 0, axis=1)
    bands = np.flatnonzero(np.diff(np.r_[False, active, False]))
    if len(bands) < 4:
        return None
    top, bottom = bands[-4], bands[-1]
    count = _count_exclamation_glyphs(column[top:bottom])
    if count != match[0].count("リ"):
        return None
    return stem, count, (left, top, right, bottom)


def _same_ocr_stem(expected, recognized):
    def key(text):
        text = re.sub(r"\s+", "", normalize_ocr(text))
        return "".join(chr(ord(char) - 0x60) if "ァ" <= char <= "ヶ" else char for char in text)
    return key(expected) == key(recognized)


def split_vertical_columns(text_ink):
    """Segment binary vertical-bubble ink into right-to-left column descriptors."""
    proj = np.count_nonzero(text_ink, axis=0)
    active = proj > 0
    edges = np.flatnonzero(np.diff(np.r_[False, active, False]))
    spans = [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2])]
    if not spans:
        return [], 30.0
    glyph_h = _glyph_height(text_ink)
    merged = [spans[0]]
    for a, b in spans[1:]:
        pa, pb = merged[-1]
        if a - pb <= 2 and (b - pa) <= glyph_h * 1.30:
            merged[-1] = (pa, b)
        else:
            merged.append((a, b))
    cols = []
    for a, b in merged:
        sub = text_ink[:, a:b]
        ys = np.flatnonzero(np.any(sub > 0, axis=1))
        if not ys.size or b - a < 3:
            continue
        y0, y1 = int(ys[0]), int(ys[-1]) + 1
        col_ink = text_ink[y0:y1, a:b]
        cnt, _, stats, _ = cv2.connectedComponentsWithStats(col_ink, connectivity=8)
        ch = [int(stats[i, cv2.CC_STAT_HEIGHT]) for i in range(1, cnt) if stats[i, cv2.CC_STAT_AREA] >= 6]
        cols.append({
            "x0": a, "x1": b, "y0": y0, "y1": y1,
            "w": b - a, "h": y1 - y0,
            "p85_h": float(np.percentile(ch, 85)) if ch else 0.0,
            "max_h": max(ch, default=0),
            "n_comp": len(ch),
        })
    cols.sort(key=lambda col: -col["x0"])
    return cols, glyph_h


def detect_ruby_columns(cols):
    """Identify furigana (ruby) columns sitting immediately to the right of a wider main column."""
    if len(cols) < 2:
        return set()
    max_w = max(col["w"] for col in cols)
    main_widths = [col["w"] for col in cols if col["w"] >= max_w * 0.65]
    main_w = float(np.median(main_widths)) if main_widths else float(max_w)
    main_heights = [col["p85_h"] for col in cols if col["w"] >= max_w * 0.65 and col["p85_h"] > 0]
    main_h = float(np.median(main_heights)) if main_heights else 25.0
    ruby = set()
    for index, col in enumerate(cols):
        if index + 1 >= len(cols):
            continue
        left = cols[index + 1]
        gap = col["x0"] - left["x1"]
        overlap = min(col["y1"], left["y1"]) - max(col["y0"], left["y0"])
        if (col["w"] <= main_w * 0.58
                and 0.18 * main_h <= col["p85_h"] <= main_h * 0.65
                and col["max_h"] <= main_h * 0.72
                and left["w"] >= main_w * 0.68
                and gap <= main_w * 0.65
                and col["n_comp"] >= 2
                and overlap >= col["h"] * 0.45):
            ruby.add(index)
    return ruby


def trailing_dots_cut(col_ink, glyph_h):
    """Return the y-cut above >=3 trailing tiny ellipsis dots in a vertical column, or None."""
    cnt, _, stats, _ = cv2.connectedComponentsWithStats(col_ink, connectivity=8)
    dots = []
    non_dot_bottom = 0
    for i in range(1, cnt):
        bw = int(stats[i, cv2.CC_STAT_WIDTH])
        bh = int(stats[i, cv2.CC_STAT_HEIGHT])
        area = int(stats[i, cv2.CC_STAT_AREA])
        top = int(stats[i, cv2.CC_STAT_TOP])
        bot = top + bh
        if max(bw, bh) <= max(10, glyph_h * 0.34) and area <= glyph_h * glyph_h * 0.15:
            dots.append((top, bot))
        else:
            non_dot_bottom = max(non_dot_bottom, bot)
    trailing = [dot for dot in dots if dot[0] >= non_dot_bottom - 2]
    if len(trailing) >= 3 and non_dot_bottom >= glyph_h * 0.5:
        return non_dot_bottom + 2
    return None


def find_tate_chu_yoko_patches(col_gray, col_ink, glyph_h):
    """Find glyph rows in a vertical column made of 2 tall side-by-side narrow glyphs (e.g. 20, 30)."""
    proj = np.count_nonzero(col_ink, axis=1)
    active = proj > 0
    edges = np.flatnonzero(np.diff(np.r_[False, active, False]))
    patches = []
    for y0, y1 in zip(edges[::2], edges[1::2]):
        rh = int(y1 - y0)
        if not (glyph_h * 0.65 <= rh <= glyph_h * 1.35):
            continue
        row_ink = col_ink[y0:y1, :]
        xproj = np.count_nonzero(row_ink, axis=0) > 0
        xedges = np.flatnonzero(np.diff(np.r_[False, xproj, False]))
        xspans = [(int(a), int(b)) for a, b in zip(xedges[::2], xedges[1::2]) if b - a >= 4]
        if len(xspans) != 2:
            continue
        valid = True
        for a, b in xspans:
            ys = np.flatnonzero(np.any(row_ink[:, a:b] > 0, axis=1))
            if not ys.size:
                valid = False
                break
            sh = int(ys[-1] - ys[0] + 1)
            sw = b - a
            if sh < rh * 0.78 or sw > rh * 0.65 or sw < rh * 0.22:
                valid = False
                break
        if valid:
            x0, x1 = xspans[0][0], xspans[-1][1]
            patches.append((int(y0), int(y1), col_gray[y0:y1, x0:x1]))
    return patches


def _extract_bubble_ink(image_rgb, box, erasure):
    """Extract clean grayscale and tight binary text_ink for a detected bubble."""
    x, y, right, bottom = box
    grey_patch = cv2.cvtColor(image_rgb[y:bottom, x:right], cv2.COLOR_RGB2GRAY)
    ink = ((grey_patch < 161) & (cv2.dilate(erasure, np.ones((3, 3), np.uint8)) > 0)).astype(np.uint8) * 255
    if not np.any(ink):
        return None, None
    ix, iy, iw, ih = cv2.boundingRect(ink)
    text_ink = ink[iy:iy+ih, ix:ix+iw]
    keep_gray = cv2.dilate(ink, np.ones((3, 3), np.uint8))
    gray_clean = np.where(keep_gray > 0, grey_patch, 255).astype(np.uint8)[iy:iy+ih, ix:ix+iw]
    return gray_clean, text_ink


def _ocr_core(text):
    return re.sub(r"[\s。、，．！？!?…・:：\-—「」『』（）()]+", "", semantic_review.normalized(text))


def reconcile_ocr(item, *, clean_whole=None, col_results=None, tcy_results=None,
                  cross_vert=None, had_ruby=False, had_trailing_dots=False, last_col_trimmed=False):
    """Reconcile primary OCR with targeted secondary OCR passes and record provenance."""
    primary_ja = item.get("ja", "")
    primary_conf = int(item.get("confidence", 0))

    def adopt(new_ja, new_conf):
        if new_ja != primary_ja:
            item.setdefault("ja_primary_ocr", primary_ja)
            item.setdefault("ja_initial", primary_ja)
            item["ja_recheck"] = new_ja
        item["ja"] = new_ja
        item["confidence"] = int(new_conf)

    # 1. Cross-direction verification for suspicious horizontal bubbles
    if cross_vert is not None:
        v_ja = normalize_ocr(cross_vert.get("text", ""))
        v_conf = int(cross_vert.get("confidence", 0))
        if semantic_review.looks_cross_column_garble(primary_ja) and v_ja:
            item["direction"] = "vertical"
            adopt(v_ja, v_conf)
            if v_conf < MIN_OCR_CONFIDENCE and not item.get("needs_review"):
                item["needs_review"] = "横竖排二次 OCR 复核置信度偏低，请核对原图日文。"
            return item
        if v_ja and v_conf >= primary_conf + 12 and SequenceMatcher(None, _ocr_core(primary_ja), _ocr_core(v_ja)).ratio() < 0.45:
            item["ja_recheck"] = v_ja
            item["needs_review"] = "横竖排二次 OCR 存在分歧，请核对原图日文。"
            return item

    # 2. Ruby-stripped whole-crop pass
    if had_ruby and clean_whole is not None:
        cw_ja = normalize_ocr(clean_whole.get("text", ""))
        cw_conf = int(clean_whole.get("confidence", 0))
        if last_col_trimmed and cw_ja and not cw_ja.endswith("…"):
            cw_ja += "…"
        if cw_ja:
            adopt(cw_ja, cw_conf)
        elif cw_conf < MIN_OCR_CONFIDENCE:
            item["confidence"] = cw_conf

    # 3. Trailing-ellipsis dot-trimmed whole-crop pass (recovers dropped trailing columns)
    elif had_trailing_dots and clean_whole is not None:
        cw_ja = normalize_ocr(clean_whole.get("text", ""))
        cw_conf = int(clean_whole.get("confidence", 0))
        if last_col_trimmed and cw_ja and not cw_ja.endswith("…"):
            cw_ja += "…"
        p_core, c_core = _ocr_core(primary_ja), _ocr_core(cw_ja)
        if c_core and cw_conf >= MIN_OCR_CONFIDENCE:
            if (len(c_core) >= len(p_core) + 2
                    and (not p_core or SequenceMatcher(None, p_core, c_core).find_longest_match().size >= max(2, int(len(p_core) * 0.55)))):
                adopt(cw_ja, cw_conf)
            elif cw_conf >= primary_conf + 6 and SequenceMatcher(None, p_core, c_core).ratio() >= 0.70:
                adopt(cw_ja, cw_conf)

    # 4. Multi-column per-column verification
    if col_results:
        parts = []
        confs = []
        for raw_text, conf, trimmed in col_results:
            piece = normalize_ocr(raw_text)
            if trimmed and piece and not piece.endswith("…"):
                piece += "…"
            parts.append(piece)
            confs.append(int(conf))
        col_ja = "".join(parts)
        cur_ja = item.get("ja", "")
        cur_conf = int(item.get("confidence", 0))
        cur_core, col_core = _ocr_core(cur_ja), _ocr_core(col_ja)
        non_empty_confs = [c for p, c in zip(parts, confs) if _ocr_core(p)]
        if col_core and non_empty_confs:
            col_mean = sum(non_empty_confs) / len(non_empty_confs)
            min_col_conf = min(non_empty_confs)
            all_read = all(_ocr_core(p) for p in parts)
            longest = SequenceMatcher(None, cur_core, col_core).find_longest_match().size if cur_core else 0
            if (all_read and min_col_conf >= 82 and col_mean >= cur_conf + 8
                    and len(col_core) >= max(1, len(cur_core) - 1)):
                adopt(col_ja, round(col_mean))
            elif (len(col_core) >= len(cur_core) + 2 and min_col_conf >= MIN_OCR_CONFIDENCE
                    and (not cur_core or longest >= max(3, int(len(cur_core) * 0.60)))):
                adopt(col_ja, round(col_mean))
            elif cur_conf >= MIN_OCR_CONFIDENCE and len(col_results) >= 2 and col_mean >= 70:
                sim = SequenceMatcher(None, cur_core, col_core).ratio()
                if sim < 0.60 and not item.get("needs_review"):
                    item["ja_recheck"] = col_ja
                    item["needs_review"] = "二次 OCR 复核存在分歧，请核对原图日文。"

    # 5. Tate-chu-yoko horizontal 2-3 digit verification
    if tcy_results:
        cur_norm = semantic_review.normalized(item.get("ja", ""))
        missing_nums = []
        for raw_text, conf in tcy_results:
            token = semantic_review.normalized(normalize_ocr(raw_text))
            if re.fullmatch(r"[0-9]{2,3}", token) and int(conf) >= 80 and token not in cur_norm:
                if token not in missing_nums:
                    missing_nums.append(token)
        if missing_nums:
            item["ocr_missing_numbers"] = missing_nums
            item["needs_review"] = f"检测到竖排横写数字（{'、'.join(missing_nums)}）在 OCR 中缺失或错位，请核对原图。"

    return item


def _tokenize_horizontal(paragraph):
    tokens = []
    pending_open = ""
    for char in paragraph:
        if char in LINE_OPENERS:
            pending_open += char
        elif char in LINE_CLOSERS and tokens and not pending_open:
            tokens[-1] += char
        else:
            tokens.append(pending_open + char)
            pending_open = ""
    if pending_open:
        if tokens:
            tokens[-1] += pending_open
        else:
            tokens.append(pending_open)
    return tokens


def fit_text(text, width, height, font_path, *, max_size=None, weight=None):
    ceiling = min(max_size or 52, height - 8)
    if ceiling < 14 or width < 14:
        return None
    size_step = 1 if max_size is not None else 2
    paragraphs = text.splitlines()
    if len(paragraphs) == 1:
        for size in range(ceiling, max(14, round(ceiling * 0.72)) - 1, -size_step):
            font = load_font(font_path, size, weight)
            advance = round(size * 1.3)
            if font.getlength(text) <= width and advance <= height:
                return [text], font, advance
    for size in range(ceiling, 13, -size_step):
        font = load_font(font_path, size, weight)
        lines = []
        for paragraph in paragraphs:
            line = ""
            for token in _tokenize_horizontal(paragraph):
                if line and font.getlength(line + token) > width:
                    lines.append(line.rstrip())
                    line = ""
                line += token
            lines.append(line.rstrip())
        advance = round(size * 1.3)
        if len(lines) * advance <= height and max(map(font.getlength, lines), default=0) <= width:
            return lines, font, advance
    return None


def _vertical_units(paragraph):
    """Split a paragraph into upright vertical glyph units (pairing 2-digit numbers)."""
    mapped = re.sub(r"……+", "︙", paragraph).translate(VERTICAL_PUNCT)
    units = []
    index = 0
    while index < len(mapped):
        if mapped[index].isascii() and mapped[index].isdigit():
            end = index + 1
            while end < len(mapped) and mapped[end].isascii() and mapped[end].isdigit():
                end += 1
            num = mapped[index:end]
            if len(num) <= 2:
                units.append(num)
            else:
                units.extend(list(num))
            index = end
        else:
            units.append(mapped[index])
            index += 1
    return units


def fit_vertical_text(text, width, height, font_path, *, max_size=None, weight=None):
    """Lay out Chinese text in right-to-left vertical columns inside a tall narrow box."""
    ceiling = min(max_size or 46, width - 6, height - 8)
    if ceiling < 14 or width < 18 or height < 32:
        return None
    paragraphs = text.splitlines()
    size_step = 1 if max_size is not None else 2
    for size in range(ceiling, 13, -size_step):
        font = load_font(font_path, size, weight)
        step_y = round(size * 1.12)
        col_advance = round(size * 1.24)
        max_rows = height // step_y
        if max_rows < 2:
            continue
        columns = []
        for paragraph in paragraphs:
            units = _vertical_units(paragraph)
            if not units:
                columns.append([])
                continue
            col = []
            for unit in units:
                if len(col) >= max_rows:
                    if unit in VERTICAL_CLOSERS and col:
                        # Borrow trailing closers plus one content glyph so closers never start a column alone.
                        carry = []
                        while len(col) > 1 and col[-1] in VERTICAL_CLOSERS:
                            carry.append(col.pop())
                        if len(col) > 1:
                            carry.append(col.pop())
                        carry.reverse()
                        columns.append(col)
                        col = [*carry, unit]
                        continue
                    if col and col[-1] in VERTICAL_OPENERS and len(col) > 1:
                        opener = col.pop()
                        columns.append(col)
                        col = [opener, unit]
                        continue
                    columns.append(col)
                    col = []
                col.append(unit)
            if col:
                columns.append(col)
        if len(columns) * col_advance <= width and max((len(col) for col in columns), default=0) * step_y <= height:
            return columns, font, step_y, col_advance
    return None


def pdf_page_count(pdf_path):
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        return len(doc)
    finally:
        doc.close()


def extract_pdf_pages(pdf_path, out_dir, *, start_page=1, end_page=None, target_width=1761, page_sizes=None):
    import pypdfium2 as pdfium

    pdf_path = Path(pdf_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        total = len(doc)
        if total < 1:
            raise ValueError("PDF 不包含任何页面。")
        last = total if end_page is None else end_page
        if not (1 <= start_page <= last <= total):
            raise ValueError(f"页码范围无效：共 {total} 页，请求 {start_page}–{last}。")
        pad = 3 if total >= 100 else 2
        files = []
        sizes = {}
        for pno in range(start_page, last + 1):
            page = doc[pno - 1]
            try:
                w, h = page.get_size()
                if page_sizes and pno in page_sizes:
                    dest_w, dest_h = page_sizes[pno]
                    scale = max(dest_w / max(w, 1), dest_h / max(h, 1))
                else:
                    scale = target_width / max(w, 1)
                    dest_w = dest_h = None
                pil = page.render(scale=scale).to_pil().convert("RGB")
                if dest_w and dest_h and pil.size != (dest_w, dest_h):
                    pil = pil.resize((dest_w, dest_h), Image.Resampling.LANCZOS)
                if pil.width * pil.height > 25_000_000:
                    ratio = (25_000_000 / (pil.width * pil.height)) ** 0.5
                    pil = pil.resize((max(1, int(pil.width * ratio)), max(1, int(pil.height * ratio))),
                                     Image.Resampling.LANCZOS)
                name = f"{pno:0{pad}d}.png"
                pil.save(out_dir / name)
                files.append(name)
                sizes[pno] = pil.size
            finally:
                page.close()
        return dict(total_pages=total, start_page=start_page, end_page=last,
                    sha256=sha, files=files, sizes=sizes)
    finally:
        doc.close()


def apply_region_edit(
    region, *, ja=None, zh=None, enabled=None, direction=None,
    note=None, reviewed=None, style_preset=None, font_scale=None,
):
    if direction is not None:
        if direction not in ("vertical", "horizontal"):
            raise ValueError("排版方向仅支持 vertical 或 horizontal。")
        region["direction"] = direction
    if style_preset is not None:
        cleaned_preset = str(style_preset).strip()
        if not cleaned_preset:
            region.pop("style_preset", None)
        elif cleaned_preset not in REGION_STYLE_PRESETS:
            raise ValueError(f"不支持的单框样式预设：{cleaned_preset}")
        else:
            region["style_preset"] = cleaned_preset
    if font_scale is not None:
        scale = round(float(font_scale), 2)
        if not (0.6 <= scale <= 1.6):
            raise ValueError("单框字号倍率须在 0.6 至 1.6 之间。")
        if abs(scale - 1.0) < 0.005:
            region.pop("font_scale", None)
        else:
            region["font_scale"] = scale
    if ja is not None:
        if "ja_initial" not in region and ja != region.get("ja", ""):
            region["ja_initial"] = region.get("ja", "")
        region["ja"] = ja
    if zh is not None:
        if "zh_initial" not in region and region.get("zh") and zh != region.get("zh", ""):
            region["zh_initial"] = region.get("zh", "")
        region["zh"] = zh
    if enabled is not None:
        region["enabled"] = bool(enabled)
    if note is not None:
        region["note"] = note.strip()
    if region.get("needs_review") and "initial_needs_review" not in region:
        region["initial_needs_review"] = region["needs_review"]
    if reviewed is True:
        region["reviewed"] = True
        region["reviewed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        region["needs_review"] = ""
    elif reviewed is False:
        region["reviewed"] = False
        region.pop("reviewed_at", None)
        if region.get("note"):
            region["needs_review"] = region["note"]
        elif region.get("initial_needs_review"):
            region["needs_review"] = region["initial_needs_review"]
    return region


def ocr_and_translate_region(
    folder, project, page_index, region_id, *,
    cache, tessdata, node, gpu_layers="auto", glossary=(),
    direction=None, ocr=True, translate=True, ja_override=None,
    translate_provider="local", cloud_config=None,
):
    """Run targeted single-region OCR and/or translation without touching other bubbles."""
    import cloud_translation

    folder = Path(folder)
    pages = project.get("pages", [])
    if not (1 <= page_index <= len(pages)):
        raise ValueError("页码超出范围。")
    page = pages[page_index - 1]
    regions = page.get("regions", [])
    idx = next((i for i, item in enumerate(regions) if item.get("id") == region_id), None)
    if idx is None:
        raise ValueError("找不到指定的气泡区域。")
    region = regions[idx]
    dir_used = direction or region.get("direction") or "vertical"
    if dir_used not in ("vertical", "horizontal"):
        raise ValueError("文字方向仅支持 vertical 或 horizontal。")

    ja_text = region.get("ja", "")
    confidence = region.get("confidence", 0)
    ja_raw_ocr = region.get("ja_raw_ocr")
    ja_primary_ocr = region.get("ja_primary_ocr")
    ja_ocr = region.get("ja_ocr")

    if ocr:
        tessdata = Path(tessdata)
        for lang in ("jpn", "jpn_vert"):
            if not (tessdata / f"{lang}.traineddata").is_file():
                raise ValueError(f"缺少 {lang}.traineddata，无法运行单框 OCR。")
        orig_path = folder / f"{page_index:03}/original.png"
        if not orig_path.is_file():
            raise ValueError("找不到该页原图，无法运行单框 OCR。")
        box = region.get("box")
        if not isinstance(box, list) or len(box) != 4:
            raise ValueError("该气泡缺少有效的坐标框。")
        x0, y0, x1, y1 = [int(v) for v in box]
        with Image.open(orig_path) as raw:
            image_rgb = np.array(raw.convert("RGB"))
        crop_rgb = image_rgb[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
        if crop_rgb.size == 0:
            raise ValueError("文字框区域为空，无法识别。")
        gray = cv2.cvtColor(crop_rgb, cv2.COLOR_RGB2GRAY)
        if region.get("manual_mask") == "light":
            prep = 255 - gray
        else:
            mask_path = folder / f"{page_index:03}/mask-{region_id}.png"
            prep = gray
            if mask_path.is_file():
                with Image.open(mask_path) as m_img:
                    erasure = np.array(m_img.convert("L"))
                if erasure.shape == gray.shape:
                    clean_gray, text_ink = _extract_bubble_ink(image_rgb, box, erasure)
                    if clean_gray is not None and text_ink is not None and np.any(text_ink):
                        prep = clean_gray
        pad = cv2.copyMakeBorder(prep, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
        if min(pad.shape[:2]) < 120:
            pad = cv2.resize(pad, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)

        with TemporaryDirectory(prefix="manga-box-ocr-") as scratch:
            scratch_path = Path(scratch)
            crop_path = scratch_path / f"{region_id}.png"
            Image.fromarray(pad).save(crop_path)
            req_path = scratch_path / "ocr.json"
            single_line = dir_used == "horizontal" and pad.shape[1] >= 3 * pad.shape[0]
            subtitles.save(req_path, [dict(id=region_id, image=str(crop_path), direction=dir_used, singleLine=single_line)])
            command = [node, str(ROOT / "manga_ocr/worker.mjs"), str(req_path), str(tessdata.resolve())]
            raw_out = subprocess.check_output(command, encoding="utf-8", timeout=60)
            ocr_rows = json.loads(raw_out)
        if not ocr_rows:
            raise ValueError("单框 OCR 未返回结果。")
        first = ocr_rows[0]
        raw_text = " ".join(str(first.get("text") or "").split())
        cleaned = normalize_ocr(str(first.get("text") or ""))
        confidence = int(round(float(first.get("confidence") or 0)))
        ja_primary_ocr = cleaned
        ja_raw_ocr = raw_text if raw_text != cleaned else None
        ja_text = cleaned
        if glossary and ja_text:
            corrected, changes = local_correction(ja_text, glossary)
            if changes:
                ja_ocr = ja_text
                ja_text = corrected
    else:
        ja_text = (ja_override if ja_override is not None else region.get("ja", "")).strip()
        if not ja_text:
            raise ValueError("请先识别或填写日文原文，再执行翻译。")

    zh_text = region.get("zh", "")
    note = ""
    needs_review = ""
    if translate and ja_text:
        prev_ja = regions[idx - 1].get("ja", "") if idx > 0 else ""
        next_ja = regions[idx + 1].get("ja", "") if idx + 1 < len(regions) else ""
        if translate_provider == "cloud":
            if not cloud_config:
                raise ValueError("请先在顶栏「模型 API」中配置在线翻译接口与密钥。")
            ctx = []
            if prev_ja.strip():
                ctx.append(dict(id="prev", ja=prev_ja.strip()))
            if next_ja.strip():
                ctx.append(dict(id="next", ja=next_ja.strip()))
            req = dict(
                request_id=f"manga-box-{region_id}",
                cues=[dict(id=region_id, ja=ja_text)],
                context=ctx,
                glossary=list(glossary),
            )
            reply = cloud_translation.translate_batch(cloud_config, req, kind="manga")["cues"][0]
            zh_text = reply["zh"]
            note = reply.get("note", "").strip()
        else:
            binary, model = local_translation.installed_paths(Path(cache))
            if not (binary.is_file() and model.is_file()):
                raise ValueError("本地翻译模型或运行程序尚未安装。")
            with local_translation.server(binary, model, gpu_layers) as complete:
                reply = local_translation.translate(
                    complete,
                    dict(request_id=f"manga-box-{region_id}", cues=[dict(id=region_id, ja=ja_text)], context=[], glossary=list(glossary)),
                    enforce_terms=bool(glossary),
                    kind="manga",
                )["cues"][0]
            zh_text = reply["zh"]
            note = reply.get("note", "").strip()
        issues = semantic_review.manga_semantic_issues(ja_text, zh_text)
        if issues:
            reason = issues[0][1]
            needs_review = f"{note} {reason}".strip() if note else reason
        elif note:
            needs_review = note
    elif ocr and not ja_text:
        needs_review = "单框 OCR 未识别到清晰日文，请手动填写或调整文字框。"

    return {
        "ja": ja_text,
        "zh": zh_text,
        "confidence": confidence,
        "direction": dir_used,
        "note": note,
        "needs_review": needs_review,
        "ja_raw_ocr": ja_raw_ocr,
        "ja_primary_ocr": ja_primary_ocr,
        "ja_ocr": ja_ocr,
    }


def edit_layout(folder, project, page_index, action, *, boxes=(), region_id=None, ink="dark", position=None):
    """Apply a geometry edit to one page and return the masks to publish with it."""
    page = project["pages"][page_index - 1]
    regions = page["regions"]
    index = None if action == "add" else next(
        (i for i, item in enumerate(regions) if item["id"] == region_id), None)
    if action != "add" and index is None:
        raise ValueError("找不到指定的气泡区域。")
    if action == "move":
        if not isinstance(position, int) or not 1 <= position <= len(regions):
            raise ValueError("阅读顺序超出本页范围。")
        regions.insert(position - 1, regions.pop(index))
        return region_id, {}
    if action == "delete":
        regions.pop(index)
        next_selected = regions[min(index, len(regions) - 1)]["id"] if regions else ""
        # Defer disk mask removal to render_page() so a failed render leaves the project intact.
        return next_selected, {region_id: None}
    if action not in ("add", "redraw", "split") or len(boxes) != (2 if action == "split" else 1):
        raise ValueError("请选择需要保存的文字框。")
    if ink not in ("dark", "light"):
        raise ValueError("请选择深色字或浅色描边。")

    path = Path(folder) / f"{page_index:03}/original.png"
    with Image.open(path) as source:
        grey = np.array(source.convert("L"))
    height, width = grey.shape
    for x, y, right, bottom in boxes:
        if not (0 <= x <= right - 24 and right <= width and 0 <= y <= bottom - 24 and bottom <= height):
            raise ValueError("文字框须在图内，宽和高至少 24 像素。")

    def overlaps(first, second):
        return (min(first[2], second[2]) > max(first[0], second[0])
                and min(first[3], second[3]) > max(first[1], second[1]))

    parent = regions[index] if index is not None else None
    if action == "split" and (overlaps(*boxes) or not all(overlaps(box, parent["box"]) for box in boxes)):
        raise ValueError("拆分的两框应各与原框相交，两框之间不能重叠。")

    used = {item["id"] for item in regions}
    new_ids = iter(f"{page_index:03}-{i:03}" for i in range(1, 1000)
                   if f"{page_index:03}-{i:03}" not in used)
    edited, masks = [], {}
    for part, box in enumerate(boxes):
        key = region_id if parent is not None and part == 0 else next(new_ids, None)
        if key is None:
            raise ValueError("本页已达气泡数量上限。")
        x, y, right, bottom = box
        crop = grey[y:bottom, x:right]
        if ink == "light":
            # Close gaps in the highlight and fill outlined glyphs, including their dark centers.
            detail = cv2.morphologyEx(crop, cv2.MORPH_TOPHAT,
                                      cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
            strokes = ((crop >= 180) & (detail >= 22)).astype(np.uint8) * 255
            size = max(5, min(25, (width // 120) | 1))
            strokes = cv2.morphologyEx(strokes, cv2.MORPH_CLOSE,
                                       cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
            strokes = cv2.dilate(strokes, np.ones((5, 5), np.uint8))
            contours, _ = cv2.findContours(strokes, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            mask = cv2.drawContours(np.zeros_like(strokes), contours, -1, 255, cv2.FILLED)
        else:
            bg_median = float(np.median(crop))
            if bg_median < 210:
                # Complex/shaded background: isolate dark lettering via local black-hat contrast.
                ksize = max(11, min(27, (min(crop.shape) // 4) | 1))
                blackhat = cv2.morphologyEx(crop, cv2.MORPH_BLACKHAT,
                                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize)))
                strokes = ((blackhat >= 38) & (crop < bg_median - 20)).astype(np.uint8) * 255
            else:
                strokes = (crop < 185).astype(np.uint8) * 255
            _, labels, stats, _ = cv2.connectedComponentsWithStats(strokes, connectivity=8)
            left, top, w, h, area = stats.T
            # A drawing stroke that enters at the edge is usually outside the lettering.
            keep = ((left > 0) & (top > 0) & (left + w < crop.shape[1]) &
                    (top + h < crop.shape[0]) & (area >= 4))
            keep[0] = False
            strokes = keep[labels].astype(np.uint8) * 255
            mask = cv2.dilate(strokes, np.ones((5, 5), np.uint8))
        if not np.any(mask):
            raise ValueError("框内没有找到这种颜色的字迹，请缩紧文字框或切换字色。")
        masks[key] = mask

        hint = "请核对文字和清字范围，再确认启用嵌字。"
        if action == "redraw":
            item = dict(parent)
            item.pop("reviewed_at", None)
        else:
            item = dict(ja="", zh="", confidence=0, note="")
            if parent is not None:
                item.update(split_from=region_id, ja_initial=parent.get("ja_initial", parent.get("ja", "")))
                for field in ("ja_raw_ocr", "ja_ocr"):
                    if field in parent:
                        item[field] = parent[field]
        item.update(id=key, box=list(box), text_box=list(box), manual_mask=ink,
                    direction=parent["direction"] if parent else text_direction(mask),
                    enabled=False, reviewed=False, needs_review=hint)
        edited.append(item)
    if index is None:
        regions.extend(edited)
    else:
        regions[index:index+1] = edited
    return edited[0]["id"], masks


def _inpaint_region(patch, mask):
    """Clean lettering strictly within mask bounds (fast TELEA on flat bubbles, adaptive NS on complex art)."""
    binary_mask = (mask > 0).astype(np.uint8) * 255
    bg = patch[binary_mask == 0]
    bg_std = float(np.std(bg)) if bg.size else 0.0
    if bg_std <= 20.0:
        return cv2.inpaint(patch, binary_mask, 3, cv2.INPAINT_TELEA)
    dist = cv2.distanceTransform((binary_mask > 0).astype(np.uint8), cv2.DIST_L2, 3)
    max_half = float(dist.max()) if dist.size else 3.0
    radius = max(3, min(5, int(round(max_half * 0.5))))
    # Never dilate beyond original mask so pixels outside the mask remain 0-diff.
    return cv2.inpaint(patch, binary_mask, radius, cv2.INPAINT_NS)


def render(folder, font_path, *, page_index=None, page_indices=None, project=None, destination=None, mask_overrides=None):
    folder = Path(folder)
    if project is None:
        project = subtitles.read(folder / "pages.json")
    destination = Path(destination) if destination is not None else folder
    if project.get("schema") != 1:
        raise ValueError("漫画工程版本无效。")
    lettering = project_style(project)
    selected_font, weight = style_font(lettering, font_path)
    pages = project["pages"]
    if page_index is not None and page_indices is not None:
        raise ValueError("不能同时指定单页和多页渲染参数。")
    if page_index is not None:
        page_indices = [page_index]
    if page_indices is not None:
        unique_pages = sorted({int(idx) for idx in page_indices})
        if not unique_pages or any(not (1 <= idx <= len(pages)) for idx in unique_pages):
            raise ValueError("页码超出工程范围。")
        status_path = folder / "render-status.json"
        existing = subtitles.read(status_path).get("blocked", []) if status_path.is_file() else []
        prefixes = tuple(f"{idx:03}-" for idx in unique_pages)
        blocked = [item for item in existing if not str(item.get("id", "")).startswith(prefixes)]
        targets = [(idx, pages[idx - 1]) for idx in unique_pages]
    else:
        blocked = []
        targets = list(enumerate(pages, 1))
    for number, page in targets:
        location = folder / f"{number:03}"
        output_page = destination / location.name
        output_page.mkdir(parents=True, exist_ok=True)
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
            if region.get("manual_mask") and not region.get("reviewed"):
                blocked.append(dict(id=key, kind="manual_confirmation", reason="手动画框待人工确认，已保留原图。"))
                continue
            inner_w, inner_h = right_text - left_text - 8, bottom_text - top_text - 8
            use_vertical = region.get("direction") == "vertical" and inner_h >= inner_w * 1.35
            raw_scale = region.get("font_scale")
            font_scale = float(raw_scale) if isinstance(raw_scale, (int, float)) else 1.0
            font_scale = max(0.6, min(1.6, font_scale))
            base_font_size = lettering["font_size"]
            if base_font_size is not None:
                vert_max = (max(12, min(140, int(round(base_font_size * font_scale))))
                            if abs(font_scale - 1.0) >= 0.005 else base_font_size)
                horiz_max = vert_max
            elif abs(font_scale - 1.0) >= 0.005:
                vert_max = max(12, min(140, int(round(46 * font_scale))))
                horiz_max = max(12, min(140, int(round(52 * font_scale))))
            else:
                vert_max = None
                horiz_max = None
            fit = (fit_vertical_text(text, inner_w, inner_h, selected_font,
                                     max_size=vert_max, weight=weight) if use_vertical else None)
            layout_mode = "vertical"
            if fit is None:
                fit = fit_text(text, inner_w, inner_h, selected_font, max_size=horiz_max, weight=weight)
                layout_mode = "horizontal"
            if fit is None:
                blocked.append(dict(id=key, reason="译文超出可嵌字范围"))
                continue
            mask = (mask_overrides or {}).get(key)
            if mask is None:
                with Image.open(location / f"mask-{key}.png") as image:
                    mask = np.array(image.convert("L"))
            if mask.shape != (bottom - y, right - x):
                raise ValueError(f"气泡 {key} 的掩码尺寸与 box 不一致，请恢复原坐标或重新生成掩码。")
            ink_pixels = np.count_nonzero(mask)
            inside = mask[top_text-y:bottom_text-y, left_text-x:right_text-x]
            if ink_pixels and np.count_nonzero(inside) < ink_pixels * MIN_LAYOUT_INK_COVERAGE:
                blocked.append(dict(id=key, kind="layout_risk", reason="嵌字框偏离原字迹，已保留原图。请在原图重画文字框。"))
                continue
            canvas[y:bottom, x:right] = _inpaint_region(canvas[y:bottom, x:right], mask)
            preset_key = region.get("style_preset")
            preset = REGION_STYLE_PRESETS.get(preset_key) if preset_key else None
            if preset:
                reg_fill = preset["fill"]
                reg_outline = True
                reg_outline_color = preset["outline_color"]
                reg_stroke_spec = (preset["min_stroke"], preset["max_stroke"], preset["stroke_divisor"])
            else:
                reg_fill = lettering["fill"]
                reg_outline = lettering["outline"] == "always" or (
                    lettering["outline"] == "auto" and region.get("manual_mask") == "light")
                reg_outline_color = lettering["outline_color"]
                reg_stroke_spec = (1, 3, 15)
            overlay.append((layout_mode, region["text_box"], fit, reg_fill, reg_outline, reg_outline_color, reg_stroke_spec))
        result = Image.fromarray(canvas)
        result.save(output_page / "clean.png")
        draw = ImageDraw.Draw(result)
        for mode, (left, top, right, bottom), fit, reg_fill, outlined, reg_outline_color, stroke_spec in overlay:
            style = {"fill": reg_fill, "anchor": "mt"}
            if outlined:
                min_s, max_s, div_s = stroke_spec
                style.update(stroke_width=min(max_s, max(min_s, fit[1].size // div_s)), stroke_fill=reg_outline_color)
            if mode == "vertical":
                columns, font, step_y, col_advance = fit
                total_w = col_advance * len(columns)
                start_x = (left + right + total_w) / 2 - col_advance / 2
                max_rows = max((len(col) for col in columns), default=0)
                start_y = (top + bottom - step_y * max_rows) / 2
                for col_index, column in enumerate(columns):
                    col_x = start_x - col_index * col_advance
                    for row_index, unit in enumerate(column):
                        draw.text((col_x, start_y + row_index * step_y), unit, font=font, **style)
            else:
                lines, font, advance = fit
                center = (left + right) / 2
                line_y = (top + bottom - advance * len(lines)) / 2
                for line in lines:
                    draw.text((center, line_y), line, font=font, **style)
                    line_y += advance
        result.save(output_page / "translated.png")
    blocked.sort(key=lambda item: str(item.get("id", "")))
    subtitles.save(destination / "render-status.json", {"blocked": blocked})
    subtitles.save(destination / "review-queue.json", collect_review_items(project, blocked))
    return blocked


def render_pages(folder, font_path, page_indices, *, edited_project=None):
    """Atomically render only the specified 1-based page indices and publish metadata + pages.json."""
    folder = Path(folder)
    unique_pages = sorted({int(idx) for idx in page_indices})
    if not unique_pages:
        raise ValueError("未指定需要重渲染的页码。")
    with TemporaryDirectory(prefix=".render-", dir=folder) as temporary:
        staged = Path(temporary)
        blocked = render(folder, font_path, page_indices=unique_pages,
                         project=edited_project, destination=staged)
        files = [Path("render-status.json"), Path("review-queue.json")]
        for page_dir in sorted(path for path in staged.iterdir() if path.is_dir()):
            files.extend(page_dir.relative_to(staged) / name for name in ("clean.png", "translated.png"))
        if edited_project is not None:
            subtitles.save(staged / "pages.json", edited_project)
            files.append(Path("pages.json"))

        previous = staged / "previous"
        for name in files:
            target = folder / name
            if target.is_file():
                backup = previous / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                copy2(target, backup)

        published = []
        try:
            for name in files:
                (staged / name).replace(folder / name)
                published.append(name)
        except OSError:
            for name in reversed(published):
                backup = previous / name
                if backup.is_file():
                    backup.replace(folder / name)
                else:
                    (folder / name).unlink(missing_ok=True)
            raise
    return blocked


def render_page(folder, font_path, page_index, *, edited_project=None, new_masks=None):
    """Publish rendered images and review metadata, including any edit or atomic mask deletion."""
    folder = Path(folder)
    added_masks = {k: v for k, v in (new_masks or {}).items() if v is not None}
    deleted_masks = [Path(f"{page_index:03}") / f"mask-{key}.png"
                     for key, value in (new_masks or {}).items() if value is None]
    with TemporaryDirectory(prefix=".render-", dir=folder) as temporary:
        staged = Path(temporary)
        blocked = render(folder, font_path, page_index=page_index,
                         project=edited_project, destination=staged, mask_overrides=added_masks)
        files = [Path("render-status.json"), Path("review-queue.json")]
        for page_dir in sorted(path for path in staged.iterdir() if path.is_dir()):
            files.extend(page_dir.relative_to(staged) / name for name in ("clean.png", "translated.png"))
        for key, mask in added_masks.items():
            name = Path(f"{page_index:03}") / f"mask-{key}.png"
            Image.fromarray(mask).save(staged / name)
            files.append(name)
        if edited_project is not None:
            subtitles.save(staged / "pages.json", edited_project)
            files.append(Path("pages.json"))

        previous = staged / "previous"
        for name in [*deleted_masks, *files]:
            target = folder / name
            if target.is_file():
                backup = previous / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                copy2(target, backup)

        published = []
        try:
            for name in deleted_masks:
                (folder / name).unlink(missing_ok=True)
                published.append(name)
            for name in files:
                (staged / name).replace(folder / name)
                published.append(name)
        except OSError:
            for name in reversed(published):
                backup = previous / name
                if backup.is_file():
                    backup.replace(folder / name)
                else:
                    (folder / name).unlink(missing_ok=True)
            raise
    return blocked


def export_book_pdf(folder, variant="translated"):
    if variant not in ("translated", "clean", "original"):
        raise ValueError("不支持的导出图像类型。")
    folder = Path(folder)
    project = subtitles.read(folder / "pages.json")
    images = []
    for number, _page in enumerate(project["pages"], 1):
        path = folder / f"{number:03}" / f"{variant}.png"
        if not path.is_file():
            raise ValueError(f"缺少第 {number} 页图像：{path.name}")
        with Image.open(path) as img:
            images.append(img.convert("RGB"))
    if not images:
        raise ValueError("漫画工程没有可导出的页面。")
    buf = BytesIO()
    try:
        images[0].save(buf, format="PDF", save_all=True, append_images=images[1:], resolution=150.0)
    finally:
        for img in images:
            img.close()
    return buf.getvalue()


def export_book_zip(folder):
    folder = Path(folder)
    project = subtitles.read(folder / "pages.json")
    buf = BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED) as archive:
        for meta in ("pages.json", "render-status.json", "review-queue.json", "meta.json", "glossary.tsv"):
            path = folder / meta
            if path.is_file():
                archive.write(path, arcname=meta)
        for number, page in enumerate(project["pages"], 1):
            name = Path(page.get("file", f"{number:03}.png")).name
            page_dir = folder / f"{number:03}"
            required = ["original.png", "translated.png", "clean.png"]
            for region in page["regions"]:
                key = region["id"]
                if not re.fullmatch(rf"{number:03}-[0-9]{{3}}", key):
                    raise ValueError("气泡编号无效。")
                required.append(f"mask-{key}.png")
            for filename in required:
                path = page_dir / filename
                if not path.is_file():
                    raise ValueError(f"缺少第 {number} 页的工程文件：{filename}")
                archive.write(path, arcname=f"{page_dir.name}/{filename}")
            reference = page_dir / "reference.png"
            if reference.is_file():
                archive.write(reference, arcname=f"{page_dir.name}/{reference.name}")
            for variant in ("translated", "clean"):
                archive.write(page_dir / f"{variant}.png", arcname=f"{variant}/{name}")
    return buf.getvalue()


def apply_mask_strokes(mask, strokes):
    """Apply brush ('erase' -> 255) and eraser ('keep' -> 0) strokes onto a 2D uint8 mask."""
    if mask is None or getattr(mask, "ndim", 0) != 2:
        raise ValueError("清字掩码格式无效。")
    updated = np.array(mask, dtype=np.uint8, copy=True)
    h, w = updated.shape
    for stroke in strokes:
        mode = stroke.get("mode") if isinstance(stroke, dict) else getattr(stroke, "mode", None)
        if mode not in ("erase", "keep"):
            raise ValueError(f"不支持的掩码画笔模式：{mode}")
        value = 255 if mode == "erase" else 0
        raw_radius = stroke.get("radius") if isinstance(stroke, dict) else getattr(stroke, "radius", 8)
        radius = max(1, min(120, int(round(float(raw_radius)))))
        raw_points = stroke.get("points") if isinstance(stroke, dict) else getattr(stroke, "points", ())
        pts = [
            (max(0, min(w - 1, int(round(float(p[0]))))), max(0, min(h - 1, int(round(float(p[1]))))))
            for p in raw_points
        ]
        if not pts:
            continue
        cv2.circle(updated, pts[0], radius, value, -1, lineType=cv2.LINE_AA)
        for p1, p2 in zip(pts, pts[1:]):
            cv2.line(updated, p1, p2, value, thickness=max(2, radius * 2), lineType=cv2.LINE_AA)
            cv2.circle(updated, p2, radius, value, -1, lineType=cv2.LINE_AA)
    return updated


def export_compare_zip(folder):
    """Export side-by-side (left original, right translated) comparison PNGs in a ZIP archive."""
    folder = Path(folder)
    project = subtitles.read(folder / "pages.json")
    pages = project.get("pages", [])
    if not pages:
        raise ValueError("漫画工程没有可导出的页面。")
    gap = 16
    buf = BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED) as archive:
        for number, _page in enumerate(pages, 1):
            page_dir = folder / f"{number:03}"
            orig_path = page_dir / "original.png"
            trans_path = page_dir / "translated.png"
            if not orig_path.is_file() or not trans_path.is_file():
                raise ValueError(f"缺少第 {number} 页原图或汉化图。")
            with Image.open(orig_path) as left_im, Image.open(trans_path) as right_im:
                left = left_im.convert("RGB")
                right = right_im.convert("RGB")
                h = max(left.height, right.height)
                if left.height != h:
                    left = left.resize((max(1, round(left.width * h / left.height)), h), Image.Resampling.LANCZOS)
                if right.height != h:
                    right = right.resize((max(1, round(right.width * h / right.height)), h), Image.Resampling.LANCZOS)
                combined = Image.new("RGB", (left.width + gap + right.width, h), (232, 226, 216))
                combined.paste(left, (0, 0))
                combined.paste(right, (left.width + gap, 0))
                out = BytesIO()
                combined.save(out, format="PNG", optimize=True)
                archive.writestr(f"compare/{number:03}-compare.png", out.getvalue())
    return buf.getvalue()


def export_long_strip(folder, *, max_width=1080, max_strip_height=20000):
    """Export translated pages stitched vertically into a webtoon PNG (or sliced PNGs in a ZIP)."""
    folder = Path(folder)
    project = subtitles.read(folder / "pages.json")
    pages = project.get("pages", [])
    if not pages:
        raise ValueError("漫画工程没有可导出的页面。")
    loaded = []
    for number, _page in enumerate(pages, 1):
        path = folder / f"{number:03}" / "translated.png"
        if not path.is_file():
            raise ValueError(f"缺少第 {number} 页汉化图。")
        with Image.open(path) as img:
            loaded.append(img.convert("RGB"))
    target_w = min(max_width, max(im.width for im in loaded))
    scaled = []
    for im in loaded:
        if im.width != target_w:
            new_h = max(1, round(im.height * target_w / im.width))
            scaled.append(im.resize((target_w, new_h), Image.Resampling.LANCZOS))
            im.close()
        else:
            scaled.append(im)

    chunks = []
    current = []
    current_h = 0
    for im in scaled:
        if current and current_h + im.height > max_strip_height:
            chunks.append(current)
            current = [im]
            current_h = im.height
        else:
            current.append(im)
            current_h += im.height
    if current:
        chunks.append(current)

    def _stitch(group):
        total_h = sum(im.height for im in group)
        canvas = Image.new("RGB", (target_w, total_h), (255, 255, 255))
        y = 0
        for im in group:
            canvas.paste(im, (0, y))
            y += im.height
        out = BytesIO()
        canvas.save(out, format="PNG", optimize=True)
        canvas.close()
        return out.getvalue()

    try:
        if len(chunks) == 1:
            return "image/png", _stitch(chunks[0]), ".png"
        buf = BytesIO()
        with ZipFile(buf, "w", compression=ZIP_DEFLATED) as archive:
            for idx, group in enumerate(chunks, 1):
                archive.writestr(f"strip-{idx:02}.png", _stitch(group))
        return "application/zip", buf.getvalue(), ".zip"
    finally:
        for im in scaled:
            im.close()


def collect_review_items(project, blocked=()):
    blocked_map = {item["id"]: item for item in blocked}
    items = []
    total_regions = enabled_count = embedded_count = reviewed_count = 0
    unreviewed_enabled = glossary_corrected = missing_total = 0
    for page_index, page in enumerate(project["pages"], 1):
        page_file = page.get("file", f"{page_index:03}.png")
        for missing_id in page.get("missing_layout_ids", ()):
            missing_total += 1
            items.append(dict(
                page_index=page_index, page_file=page_file, id="", layout_id=missing_id,
                kind="missing_layout", enabled=False, reviewed=False, confidence=0, ja="", zh="",
                reason="已复核标注框未匹配到自动检测候选。",
            ))
        for region in page["regions"]:
            total_regions += 1
            enabled = bool(region.get("enabled"))
            reviewed = bool(region.get("reviewed"))
            warning = blocked_map.get(region["id"])
            if enabled:
                enabled_count += 1
                if not reviewed:
                    unreviewed_enabled += 1
                if warning is None and region.get("zh", "").strip():
                    embedded_count += 1
            if reviewed:
                reviewed_count += 1
            if region.get("ja_ocr"):
                glossary_corrected += 1
            key = region["id"]
            note = (region.get("note") or "").strip()
            needs_review = (region.get("needs_review") or "").strip()
            if reviewed and not warning:
                continue
            if not (warning or note or needs_review or not enabled):
                continue
            if warning:
                kind = warning.get("kind", "overflow")
                reason = warning.get("reason", "译文超出可嵌字范围")
            elif "未匹配已复核" in needs_review:
                kind, reason = "unmatched_candidate", needs_review
            elif "词表不一致" in note or "词表不一致" in needs_review:
                kind, reason = "glossary_conflict", note or needs_review
            elif "二次 OCR" in needs_review or "横写数字" in needs_review:
                kind, reason = "ocr_divergence", needs_review
            elif "疑似" in needs_review or "明显扩写" in needs_review:
                kind, reason = "semantic_mismatch", needs_review
            elif note:
                kind, reason = "translation_note", note
            elif region.get("manual_mask") and not reviewed:
                kind, reason = "manual_confirmation", needs_review
            elif needs_review:
                kind, reason = "low_confidence", needs_review
            else:
                kind, reason = "disabled", "区域未启用嵌字。"
            items.append(dict(
                page_index=page_index, page_file=page_file, id=key,
                layout_id=region.get("layout_id", ""), kind=kind, enabled=enabled,
                reviewed=reviewed, confidence=region.get("confidence", 0), ja=region.get("ja", ""),
                zh=region.get("zh", ""), reason=reason,
            ))
    return {
        "schema": 1,
        "summary": {
            "pages": len(project["pages"]),
            "regions": total_regions,
            "enabled": enabled_count,
            "disabled": total_regions - enabled_count,
            "embedded_count": embedded_count,
            "reviewed_count": reviewed_count,
            "unreviewed_count": total_regions - reviewed_count,
            "unreviewed_enabled_count": unreviewed_enabled,
            "review_count": len(items),
            "blocked_count": len(blocked),
            "overflow_count": sum(item.get("kind", "overflow") == "overflow" for item in blocked),
            "layout_risk_count": sum(item.get("kind") == "layout_risk" for item in blocked),
            "missing_layout_count": missing_total,
            "glossary_corrected_count": glossary_corrected,
        },
        "items": items,
    }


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
    if Path(getattr(args, "font", DEFAULT_FONT)) == DEFAULT_FONT:
        project["style"] = recommended_style()
    layout = subtitles.read(args.review_layout) if args.review_layout else None
    if layout is not None and (not isinstance(layout, dict) or not isinstance(layout.get("pages"), dict) or
                               any(type(layout.get(axis)) is not int or layout[axis] <= 0 for axis in ("width", "height"))):
        raise ValueError("校对标注需要页表和正数参考尺寸。")
    items = {}
    with TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        jobs = []
        bubble_meta = {}
        for number, source in enumerate(sources, 1):
            location = args.out / f"{number:03}"
            location.mkdir(parents=True)
            with Image.open(source) as raw:
                if raw.width * raw.height > 25_000_000:
                    raise ValueError(f"图片像素超过 2500 万：{source.name}")
                image = ImageOps.exif_transpose(raw).convert("RGB")
            image.save(location / "original.png")
            image_rgb = np.array(image)
            regions = []
            reference = None
            if args.reference:
                with Image.open(args.reference / source.name) as other:
                    ref_img = ImageOps.exif_transpose(other).convert("RGB")
                    ref_img.save(location / "reference.png")
                    reference = np.array(ref_img)
            entries = detect(image_rgb, reference)
            missing = []
            if layout is not None:
                if source.name not in layout["pages"]:
                    raise ValueError(f"校对标注缺少页面 {source.name}。")
                entries, missing = order_from_review(entries, layout["pages"][source.name], image.size,
                                                     (layout["width"], layout["height"]))
            for index, (data, crop, erasure) in enumerate(entries, 1):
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
                gray_clean, text_ink = _extract_bubble_ink(image_rgb, data["box"], erasure)
                bubble_meta[key] = (gray_clean, text_ink, crop_path)
            page = dict(file=source.name, size=list(image.size), regions=regions)
            if layout is not None:
                page["missing_layout_ids"] = missing
            project["pages"].append(page)
        request = scratch / "ocr.json"
        subtitles.save(request, jobs)
        on_progress = getattr(args, "on_progress", None)
        if jobs:
            if on_progress:
                on_progress(2, f"正在识别 {len(jobs)} 处日文气泡")
            command = [args.node, str(ROOT / "manga_ocr/worker.mjs"), str(request), str(args.tessdata.resolve())]
            for result in json.loads(subprocess.check_output(command, encoding="utf-8", timeout=300)):
                item = items[result["id"]]
                raw_text = " ".join(result["text"].split())
                cleaned = normalize_ocr(result["text"])
                item.update(ja=cleaned, confidence=result["confidence"])
                if raw_text != cleaned:
                    item["ja_raw_ocr"] = raw_text

            # Pass 2: targeted secondary OCR for ruby stripping, trailing-dot recovery,
            # multi-column checks, tate-chu-yoko digits, and cross-direction garble.
            recheck_jobs = []
            recheck_plan = {}
            for key, item in items.items():
                if not item["ja"] or "未匹配已复核" in (item.get("needs_review") or ""):
                    continue
                gray_clean, text_ink, crop_path = bubble_meta[key]
                if gray_clean is None or text_ink is None:
                    continue
                plan = {
                    "clean_whole_id": None, "col_ids": [], "tcy_ids": [], "cross_vert_id": None,
                    "had_ruby": False, "had_trailing_dots": False, "last_col_trimmed": False,
                }
                if item["direction"] == "horizontal":
                    h_ink, w_ink = text_ink.shape
                    cols_gap = projection_gaps(text_ink, 0)
                    if (args.direction == "auto"
                            and (semantic_review.looks_cross_column_garble(item["ja"])
                                 or (h_ink >= w_ink * 0.72 and len(cols_gap) >= 2 and item["confidence"] < 88))):
                        cid = f"{key}__vcheck"
                        recheck_jobs.append(dict(id=cid, image=str(crop_path), direction="vertical", singleLine=False))
                        plan["cross_vert_id"] = cid
                else:
                    cols, gh = split_vertical_columns(text_ink)
                    ruby = detect_ruby_columns(cols)
                    main_indices = [i for i in range(len(cols)) if i not in ruby]
                    cleaned_whole = gray_clean.copy()
                    for ri in ruby:
                        rc = cols[ri]
                        cleaned_whole[rc["y0"]:rc["y1"], rc["x0"]:rc["x1"]] = 255
                    trimmed_cuts = {}
                    tcy_candidates = []
                    for ci in main_indices:
                        col = cols[ci]
                        ck = text_ink[col["y0"]:col["y1"], col["x0"]:col["x1"]]
                        cg = gray_clean[col["y0"]:col["y1"], col["x0"]:col["x1"]]
                        cut = trailing_dots_cut(ck, gh)
                        if cut is not None:
                            cleaned_whole[col["y0"] + cut:col["y1"], col["x0"]:col["x1"]] = 255
                            trimmed_cuts[ci] = cut
                        for pi, (_py0, _py1, pgray) in enumerate(find_tate_chu_yoko_patches(cg, ck, gh)):
                            tcy_candidates.append((ci, pi, pgray))
                    plan["had_ruby"] = bool(ruby)
                    plan["had_trailing_dots"] = bool(trimmed_cuts)
                    plan["last_col_trimmed"] = bool(main_indices and main_indices[-1] in trimmed_cuts)
                    if ruby or trimmed_cuts:
                        cw_path = scratch / f"{key}__cw.png"
                        pad = cv2.copyMakeBorder(cleaned_whole, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
                        if gh < 24:
                            pad = cv2.resize(pad, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                        Image.fromarray(pad).save(cw_path)
                        cid = f"{key}__cw"
                        recheck_jobs.append(dict(id=cid, image=str(cw_path), direction="vertical", singleLine=False))
                        plan["clean_whole_id"] = cid
                    if len(main_indices) >= 2 and (item["confidence"] < 88 or ruby or trimmed_cuts):
                        for ci in main_indices:
                            col = cols[ci]
                            cg = gray_clean[col["y0"]:col["y1"], col["x0"]:col["x1"]]
                            cut = trimmed_cuts.get(ci)
                            if cut is not None:
                                cg = cg[:cut, :]
                            col_path = scratch / f"{key}__c{ci}.png"
                            pad = cv2.copyMakeBorder(cg, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=255)
                            if gh < 26:
                                pad = cv2.resize(pad, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                            Image.fromarray(pad).save(col_path)
                            cid = f"{key}__c{ci}"
                            recheck_jobs.append(dict(id=cid, image=str(col_path), direction="vertical", singleLine=False))
                            plan["col_ids"].append((cid, cut is not None))
                    for ci, pi, pgray in tcy_candidates:
                        tp = scratch / f"{key}__tcy_{ci}_{pi}.png"
                        pad = cv2.copyMakeBorder(pgray, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
                        pad = cv2.resize(pad, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                        Image.fromarray(pad).save(tp)
                        cid = f"{key}__tcy_{ci}_{pi}"
                        recheck_jobs.append(dict(id=cid, image=str(tp), direction="horizontal", singleLine=True))
                        plan["tcy_ids"].append(cid)
                if plan["clean_whole_id"] or plan["col_ids"] or plan["tcy_ids"] or plan["cross_vert_id"]:
                    recheck_plan[key] = plan

            if recheck_jobs:
                recheck_req = scratch / "ocr-recheck.json"
                subtitles.save(recheck_req, recheck_jobs)
                recheck_cmd = [args.node, str(ROOT / "manga_ocr/worker.mjs"), str(recheck_req), str(args.tessdata.resolve())]
                recheck_map = {
                    res["id"]: res
                    for res in json.loads(subprocess.check_output(recheck_cmd, encoding="utf-8", timeout=300))
                }
                for key, plan in recheck_plan.items():
                    reconcile_ocr(
                        items[key],
                        clean_whole=recheck_map.get(plan["clean_whole_id"]) if plan["clean_whole_id"] else None,
                        col_results=[
                            (recheck_map[cid]["text"], recheck_map[cid]["confidence"], trimmed)
                            for cid, trimmed in plan["col_ids"] if cid in recheck_map
                        ] or None,
                        tcy_results=[
                            (recheck_map[cid]["text"], recheck_map[cid]["confidence"])
                            for cid in plan["tcy_ids"] if cid in recheck_map
                        ] or None,
                        cross_vert=recheck_map.get(plan["cross_vert_id"]) if plan["cross_vert_id"] else None,
                        had_ruby=plan["had_ruby"],
                        had_trailing_dots=plan["had_trailing_dots"],
                        last_col_trimmed=plan["last_col_trimmed"],
                    )
            exclamation_jobs = []
            exclamation_checks = {}
            for key, item in items.items():
                if item["direction"] != "vertical" or not OCR_EXCLAMATION_SUFFIX.search(item["ja"]):
                    continue
                with Image.open(bubble_meta[key][2]) as source_crop:
                    crop = np.array(source_crop.convert("L"))
                tail = visual_exclamation_tail(item["ja"], crop < 161)
                if tail is None:
                    continue
                stem, count, (left, top, right, bottom) = tail
                crop[top:bottom, left:right] = 255
                if not stem and not np.any(crop < 161):
                    item.setdefault("ja_raw_ocr", item["ja"])
                    item["ja"] = "!" * count
                else:
                    check = scratch / f"{key}-exclamation-check.png"
                    Image.fromarray(crop).save(check)
                    exclamation_jobs.append(dict(id=key, image=str(check), direction="vertical"))
                    exclamation_checks[key] = stem, count
            if exclamation_jobs:
                subtitles.save(request, exclamation_jobs)
                for result in json.loads(subprocess.check_output(command, encoding="utf-8", timeout=300)):
                    item = items[result["id"]]
                    stem, count = exclamation_checks[result["id"]]
                    if _same_ocr_stem(stem, result["text"]):
                        item.setdefault("ja_raw_ocr", item["ja"])
                        item["ja"] = stem + "!" * count
                    elif not item.get("needs_review"):
                        item["needs_review"] = "句末感叹号字形与日文识别不一致，请核对原图。"
    glossary = parse_glossary(read_glossary(args.glossary)) if args.glossary else []
    if glossary:
        for item in items.values():
            if not item["ja"]:
                continue
            corrected, changes = local_correction(item["ja"], glossary)
            if changes:
                item["ja_ocr"] = item["ja"]
                item["ja"] = corrected
    cues = [dict(id=item["id"], ja=item["ja"]) for item in items.values()
            if item["ja"] and "未匹配已复核" not in (item.get("needs_review") or "")]
    if on_progress:
        on_progress(3, f"正在翻译 {len(cues)} 条对白")
    binary, model = local_translation.installed_paths(args.cache)
    with (local_translation.server(binary, model, args.gpu_layers) if cues else nullcontext()) as complete:
        if cues:
            ocr_reviews = {key: (item.get("needs_review") or "").strip() for key, item in items.items()}
            translations = local_translation.translate(
                complete, dict(request_id="manga", cues=cues, context=[], glossary=glossary),
                enforce_terms=bool(glossary), kind="manga",
            )
            for translated in translations["cues"]:
                item = items[translated["id"]]
                note = translated["note"].strip()
                existing_review = ocr_reviews.get(item["id"], "")
                ok = (item["confidence"] >= MIN_OCR_CONFIDENCE and "待复核" not in translated["zh"]
                      and not note and not existing_review)
                item.update(zh=translated["zh"], note=note, enabled=ok)
                if not ok and not existing_review:
                    item["needs_review"] = note or "OCR 置信度偏低，待复核。"

            # Contextual semantic verification for translated regions with semantic/note warnings
            for page in project["pages"]:
                page_regions = page["regions"]
                for idx, item in enumerate(page_regions):
                    if not item.get("ja") or not item.get("zh") or "待复核" in item["zh"]:
                        continue
                    issues = semantic_review.manga_semantic_issues(item["ja"], item["zh"])
                    if not issues and not item.get("note"):
                        continue
                    prev_item = page_regions[idx - 1] if idx > 0 else None
                    next_item = page_regions[idx + 1] if idx + 1 < len(page_regions) else None
                    prev_ja = prev_item["ja"] if prev_item and prev_item.get("ja") else ""
                    next_ja = next_item["ja"] if next_item and next_item.get("ja") else ""
                    first_zh = item["zh"]
                    retry = local_translation.translate_manga_with_context(
                        complete, dict(id=item["id"], ja=item["ja"]),
                        prev_ja=prev_ja, next_ja=next_ja,
                        glossary=glossary, enforce_terms=bool(glossary),
                    )
                    retry_issues = semantic_review.manga_semantic_issues(item["ja"], retry["zh"])
                    borrowed = False
                    for nb in (prev_item, next_item):
                        if (nb and nb.get("zh") and nb.get("ja")
                                and SequenceMatcher(None, _ocr_core(item["ja"]), _ocr_core(nb["ja"])).ratio() < 0.45
                                and semantic_review.borrows_from_neighbor(retry["zh"], nb["zh"])):
                            borrowed = True
                            break
                    ocr_review = ocr_reviews.get(item["id"], "")
                    if (retry["zh"] and "待复核" not in retry["zh"]
                            and not retry["note"].strip() and not retry_issues and not borrowed):
                        if retry["zh"] != first_zh:
                            item.setdefault("zh_initial", first_zh)
                        item["zh"] = retry["zh"]
                        item["note"] = ""
                        # Clear stale translation-stage warning while keeping any valid OCR review or low-conf flag.
                        if ocr_review:
                            item["needs_review"] = ocr_review
                            item["enabled"] = False
                        elif item["confidence"] >= MIN_OCR_CONFIDENCE:
                            item["needs_review"] = ""
                            item["enabled"] = True
                        else:
                            item["needs_review"] = "OCR 置信度偏低，待复核。"
                            item["enabled"] = False
                    else:
                        final_issues = issues or retry_issues
                        if final_issues:
                            item["enabled"] = False
                            reason = final_issues[0][1]
                            if not item.get("needs_review"):
                                item["needs_review"] = reason
                            elif reason not in item["needs_review"]:
                                item["needs_review"] = f"{item['needs_review']} {reason}"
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
    create.add_argument("--reference", type=Path, help="同名且等尺寸的已译参照图目录，用画面差异辅助定位")
    create.add_argument("--review-layout", type=Path, help="已复核的文字区与阅读顺序 JSON")
    export = commands.add_parser("render", help="按 pages.json 重新嵌字")
    for command in (create, export):
        command.add_argument("--out", required=True, type=Path)
        command.add_argument("--font", type=Path, default=DEFAULT_FONT)
    args = parser.parse_args()
    try:
        load_font(args.font, 20)
        if args.mode == "build":
            build(args)
        blocked = render(args.out, args.font)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(json.dumps(dict(project=str(args.out), overflow=blocked), ensure_ascii=False))


if __name__ == "__main__":
    main()
