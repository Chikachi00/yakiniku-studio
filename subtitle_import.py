"""Parse external .srt and .ass/.ssa subtitle files for direct workbench import (stdlib-only)."""

from __future__ import annotations

import re

import live_scene


_SRT_TIME_RE = re.compile(
    r"^\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)
_ASS_TIME_RE = re.compile(r"^\s*(\d{1,2}):(\d{2}):(\d{2})[.:](\d{1,3})\s*$")
_TAG_RE = re.compile(r"\{[^}]*\}|<[^>]+>")
_LYRIC_PREFIX_RE = re.compile(r"^[♪♫🎵🎶]\s*")


def _to_ms(h: str, m: str, s: str, frac: str, *, ass: bool = False) -> int:
    if ass:
        ms = int(frac) * 10 if len(frac) == 2 else (int(frac) * 100 if len(frac) == 1 else int(frac))
    else:
        ms = int(frac.ljust(3, "0")[:3])
    return ((int(h) * 3600) + (int(m) * 60) + int(s)) * 1000 + ms


def _clean_text(raw: str) -> str:
    text = raw.replace(r"\N", "\n").replace(r"\n", "\n").replace(r"\h", " ")
    text = _TAG_RE.sub("", text)
    lines = [" ".join(line.split()).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _split_bilingual_lines(lines: list[str]) -> tuple[str, str, bool]:
    """Split raw subtitle lines into (ja, zh, is_lyric)."""
    is_lyric = False
    cleaned_lines: list[str] = []
    for line in lines:
        if _LYRIC_PREFIX_RE.match(line):
            is_lyric = True
            line = _LYRIC_PREFIX_RE.sub("", line).strip()
        if line:
            cleaned_lines.append(line)
    if not cleaned_lines:
        return "", "", is_lyric
    if len(cleaned_lines) == 1:
        single = cleaned_lines[0]
        if live_scene._looks_zh_translation(single):
            return single, single, is_lyric
        return single, "", is_lyric

    ja_lines: list[str] = []
    zh_lines: list[str] = []
    for line in cleaned_lines:
        if live_scene._looks_zh_translation(line):
            zh_lines.append(line)
        else:
            ja_lines.append(line)
    if ja_lines and zh_lines:
        return " ".join(ja_lines), " ".join(zh_lines), is_lyric
    if zh_lines and not ja_lines:
        joined = " ".join(zh_lines)
        return joined, joined, is_lyric
    return " ".join(cleaned_lines), "", is_lyric


def parse_srt(text: str) -> list[dict]:
    """Parse standard .srt subtitle text into raw cue dicts."""
    body = (text or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n+", body.strip())
    cues: list[dict] = []
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if len(lines) < 2:
            continue
        ts_idx = 0
        match = _SRT_TIME_RE.match(lines[0])
        if not match and len(lines) >= 2:
            ts_idx = 1
            match = _SRT_TIME_RE.match(lines[1])
        if not match:
            continue
        start_ms = _to_ms(match.group(1), match.group(2), match.group(3), match.group(4))
        end_ms = _to_ms(match.group(5), match.group(6), match.group(7), match.group(8))
        content_lines = [_clean_text(ln) for ln in lines[ts_idx + 1 :]]
        content_lines = [sub for ln in content_lines for sub in ln.splitlines() if sub.strip()]
        ja, zh, is_lyric = _split_bilingual_lines(content_lines)
        if not ja:
            continue
        cues.append({
            "start_ms": start_ms,
            "end_ms": end_ms,
            "ja": ja,
            "zh": zh,
            "speaker": "",
            "segment_type": "lyric" if is_lyric else "dialogue",
        })
    return cues


def parse_ass(text: str) -> list[dict]:
    """Parse .ass / .ssa subtitle text, merging simultaneous dual-track ja/zh lines."""
    body = (text or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    in_events = False
    fields: list[str] = ["Layer", "Start", "End", "Style", "Name", "MarginL", "MarginR", "MarginV", "Effect", "Text"]
    raw_events: list[dict] = []

    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            in_events = stripped.lower() == "[events]"
            continue
        if not in_events:
            continue
        if stripped.lower().startswith("format:"):
            fields = [f.strip().lower() for f in stripped.split(":", 1)[1].split(",")]
            continue
        if not stripped.lower().startswith("dialogue:"):
            continue
        payload = stripped.split(":", 1)[1].lstrip()
        parts = payload.split(",", len(fields) - 1)
        if len(parts) < len(fields):
            continue
        row = dict(zip(fields, parts))
        raw_text = row.get("text", "")
        style = row.get("style", "").strip()
        if r"\p1" in raw_text or style.lower() == "cardmatte":
            continue
        m_start = _ASS_TIME_RE.match(row.get("start", ""))
        m_end = _ASS_TIME_RE.match(row.get("end", ""))
        if not m_start or not m_end:
            continue
        start_ms = _to_ms(*m_start.groups(), ass=True)
        end_ms = _to_ms(*m_end.groups(), ass=True)
        cleaned = _clean_text(raw_text)
        if not cleaned:
            continue
        speaker = row.get("name", "").strip()
        is_lyric_style = "lyric" in style.lower()
        raw_events.append({
            "start_ms": start_ms,
            "end_ms": end_ms,
            "lines": [ln for ln in cleaned.splitlines() if ln.strip()],
            "speaker": speaker,
            "is_lyric_style": is_lyric_style,
        })

    # Merge simultaneous (start_ms, end_ms) dual-track events (e.g. Track1 ja + Track2 zh)
    grouped: dict[tuple[int, int], list[dict]] = {}
    order: list[tuple[int, int]] = []
    for ev in raw_events:
        key = (ev["start_ms"], ev["end_ms"])
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(ev)

    cues: list[dict] = []
    for key in order:
        evs = grouped[key]
        all_lines = [ln for ev in evs for ln in ev["lines"]]
        ja, zh, has_note_prefix = _split_bilingual_lines(all_lines)
        if not ja:
            continue
        speaker = next((ev["speaker"] for ev in evs if ev["speaker"]), "")
        is_lyric = has_note_prefix or any(ev["is_lyric_style"] for ev in evs)
        cues.append({
            "start_ms": key[0],
            "end_ms": key[1],
            "ja": ja,
            "zh": zh,
            "speaker": speaker,
            "segment_type": "lyric" if is_lyric else "dialogue",
        })
    return cues


def parse_subtitles(text: str, filename: str = "") -> list[dict]:
    """Auto-detect .ass/.ssa vs .srt and return validated monotonic cues."""
    lower_name = (filename or "").lower()
    is_ass = lower_name.endswith((".ass", ".ssa")) or ("[events]" in (text or "").lower() and "dialogue:" in (text or "").lower())
    raw = parse_ass(text) if is_ass else parse_srt(text)
    cleaned: list[dict] = []
    for row in raw:
        start_ms = max(0, int(row["start_ms"]))
        end_ms = int(row["end_ms"])
        if end_ms <= start_ms:
            continue
        if end_ms - start_ms < 100:
            end_ms = start_ms + 100
        cleaned.append({
            "start_ms": start_ms,
            "end_ms": end_ms,
            "ja": row["ja"].strip(),
            "zh": row["zh"].strip(),
            "speaker": (row.get("speaker") or "").strip()[:60],
            "segment_type": "lyric" if row.get("segment_type") == "lyric" else "dialogue",
        })
    cleaned.sort(key=lambda item: (item["start_ms"], item["end_ms"]))
    if not cleaned:
        raise ValueError("未能从字幕文件中解析出有效时间轴字幕，请确认文件为 UTF-8 编码的标准 SRT 或 ASS。")
    for idx, item in enumerate(cleaned, 1):
        item["id"] = f"u{idx:04}"
    return cleaned
