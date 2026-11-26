"""Local manga prototype for closed, light-background speech bubbles."""

import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
from io import BytesIO
import json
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
import subtitles
from glossary import local_correction, parse_glossary, read_glossary


ROOT = Path(__file__).resolve().parent
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp"}
MIN_OCR_CONFIDENCE = 75
MIN_LAYOUT_INK_COVERAGE = 0.35
DEFAULT_FONT = Path("C:/Windows/Fonts/msyh.ttc")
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


@lru_cache(maxsize=64)
def load_font(font_path, size):
    return ImageFont.truetype(str(font_path), size)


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
    # Only convert prolonged sound mark "ー" to "一" in counter "一ヶ月" when not part of a katakana word.
    text = re.sub(r"(?<![\u30a1-\u30fa])ー(?=[ヶかカ]月)", "一", text)
    text = re.sub(rf"(?<=[{CJK}])\s+(?=[{CJK}])", "", text)
    text = re.sub(r"\s+([、。，．！？…!?])", r"\1", text)
    return text.strip()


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


def fit_text(text, width, height, font_path):
    ceiling = min(52, height - 8)
    if ceiling < 14 or width < 14:
        return None
    paragraphs = text.splitlines()
    if len(paragraphs) == 1:
        for size in range(ceiling, max(14, round(ceiling * 0.72)) - 1, -2):
            font = load_font(font_path, size)
            advance = round(size * 1.3)
            if font.getlength(text) <= width and advance <= height:
                return [text], font, advance
    for size in range(ceiling, 13, -2):
        font = load_font(font_path, size)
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


def fit_vertical_text(text, width, height, font_path):
    """Lay out Chinese text in right-to-left vertical columns inside a tall narrow box."""
    ceiling = min(46, width - 6, height - 8)
    if ceiling < 14 or width < 18 or height < 32:
        return None
    paragraphs = text.splitlines()
    for size in range(ceiling, 13, -2):
        font = load_font(font_path, size)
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


def apply_region_edit(region, *, ja=None, zh=None, enabled=None, direction=None, note=None, reviewed=None):
    if direction is not None:
        if direction not in ("vertical", "horizontal"):
            raise ValueError("排版方向仅支持 vertical 或 horizontal。")
        region["direction"] = direction
    if ja is not None:
        if "ja_initial" not in region and ja != region.get("ja", ""):
            region["ja_initial"] = region.get("ja", "")
        region["ja"] = ja
    if zh is not None:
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


def render(folder, font_path, *, page_index=None, project=None, destination=None, mask_overrides=None):
    folder = Path(folder)
    if project is None:
        project = subtitles.read(folder / "pages.json")
    destination = Path(destination) if destination is not None else folder
    if project.get("schema") != 1:
        raise ValueError("漫画工程版本无效。")
    pages = project["pages"]
    if page_index is not None:
        if not (isinstance(page_index, int) and 1 <= page_index <= len(pages)):
            raise ValueError("页码超出工程范围。")
        status_path = folder / "render-status.json"
        existing = subtitles.read(status_path).get("blocked", []) if status_path.is_file() else []
        prefix = f"{page_index:03}-"
        blocked = [item for item in existing if not str(item.get("id", "")).startswith(prefix)]
        targets = [(page_index, pages[page_index - 1])]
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
            fit = fit_vertical_text(text, inner_w, inner_h, font_path) if use_vertical else None
            layout_mode = "vertical"
            if fit is None:
                fit = fit_text(text, inner_w, inner_h, font_path)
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
            canvas[y:bottom, x:right] = cv2.inpaint(canvas[y:bottom, x:right], mask, 3, cv2.INPAINT_TELEA)
            overlay.append((layout_mode, region["text_box"], fit, region.get("manual_mask") == "light"))
        result = Image.fromarray(canvas)
        result.save(output_page / "clean.png")
        draw = ImageDraw.Draw(result)
        for mode, (left, top, right, bottom), fit, outlined in overlay:
            style = {"fill": "#16131a", "anchor": "mt"}
            if outlined:
                style.update(stroke_width=min(3, max(1, fit[1].size // 15)), stroke_fill="#fcfaf7")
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


def render_page(folder, font_path, page_index, *, edited_project=None, new_masks=None):
    """Publish a rendered page and its review metadata, including any edit."""
    folder = Path(folder)
    with TemporaryDirectory(prefix=".render-", dir=folder) as temporary:
        staged = Path(temporary)
        blocked = render(folder, font_path, page_index=page_index,
                         project=edited_project, destination=staged, mask_overrides=new_masks)
        page_dir = Path(f"{page_index:03}")
        files = [page_dir / "clean.png", page_dir / "translated.png",
                 Path("render-status.json"), Path("review-queue.json")]
        for key, mask in (new_masks or {}).items():
            name = page_dir / f"mask-{key}.png"
            Image.fromarray(mask).save(staged / name)
            files.append(name)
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
                    (folder / name).unlink()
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
    layout = subtitles.read(args.review_layout) if args.review_layout else None
    if layout is not None and (not isinstance(layout, dict) or not isinstance(layout.get("pages"), dict) or
                               any(type(layout.get(axis)) is not int or layout[axis] <= 0 for axis in ("width", "height"))):
        raise ValueError("校对标注需要页表和正数参考尺寸。")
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
            reference = None
            if args.reference:
                with Image.open(args.reference / source.name) as other:
                    ref_img = ImageOps.exif_transpose(other).convert("RGB")
                    ref_img.save(location / "reference.png")
                    reference = np.array(ref_img)
            entries = detect(np.array(image), reference)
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
    glossary = parse_glossary(read_glossary(args.glossary)) if args.glossary else []
    if glossary:
        for item in items.values():
            if not item["ja"]:
                continue
            corrected, changes = local_correction(item["ja"], glossary)
            if changes:
                item["ja_ocr"] = item["ja"]
                item["ja"] = corrected
    cues = [dict(id=item["id"], ja=item["ja"]) for item in items.values() if item["ja"] and not item.get("needs_review")]
    if on_progress:
        on_progress(3, f"正在翻译 {len(cues)} 条对白")
    binary, model = local_translation.installed_paths(args.cache)
    with (local_translation.server(binary, model, args.gpu_layers) if cues else nullcontext()) as complete:
        if cues:
            translations = local_translation.translate(
                complete, dict(request_id="manga", cues=cues, context=[], glossary=glossary),
                enforce_terms=bool(glossary), kind="manga",
            )
            for translated in translations["cues"]:
                item = items[translated["id"]]
                note = translated["note"].strip()
                ok = item["confidence"] >= MIN_OCR_CONFIDENCE and "待复核" not in translated["zh"] and not note
                item.update(zh=translated["zh"], note=note, enabled=ok)
                if not ok and not item.get("needs_review"):
                    item["needs_review"] = note or "OCR 置信度偏低，待复核。"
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
