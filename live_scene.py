"""Video scene profiles (livestream vs. live performance), built-in domain glossaries,
Live hallucination filtering, lyric punctuation cleaning, and multi-song reference lyrics alignment.
"""

from __future__ import annotations

from difflib import SequenceMatcher
import re


SCENES = ("livestream", "live")
SEGMENT_TYPES = ("dialogue", "lyric")

BUILTIN_SCENE_GLOSSARIES: dict[str, tuple[tuple[str, str, tuple[str, ...]], ...]] = {
    "livestream": (
        ("コメント", "弹幕", ()),
        ("スタッフ", "工作人员", ()),
        ("お便り", "来信", ()),
        ("フリートーク", "自由闲聊", ()),
        ("生放送", "生放送", ()),
        ("アンケート", "投票", ()),
    ),
    "live": (
        ("アンコール", "安可", ("アンコ",)),
        ("コール", "Call", ()),
        ("ペンライト", "应援棒", ("ペンラ",)),
        ("ブレード", "应援棒", ()),
        ("セトリ", "歌单", ("セットリスト",)),
        ("落ちサビ", "降调副歌", ()),
        ("サビ", "副歌", ()),
        ("銀テープ", "彩带", ("銀テ",)),
        ("アリーナ", "内场", ()),
        ("スタンド", "看台", ()),
        ("千秋楽", "千秋乐", ()),
        ("声出し", "出声应援", ()),
        ("ライブ", "Live", ()),
        ("MC", "MC", ()),
    ),
}


def normalize_scene(scene: str | None) -> str:
    value = str(scene or "livestream").strip().lower()
    return value if value in SCENES else "livestream"


def builtin_terms(scene: str | None) -> list[dict]:
    key = normalize_scene(scene)
    rows = BUILTIN_SCENE_GLOSSARIES.get(key, ())
    return [{"ja": ja, "zh": zh, "aliases": list(aliases)} for ja, zh, aliases in rows]


_STRONG_HALLUCINATIONS = (
    re.compile(r"ご視聴ありがとう(?:ございました|ございます)?"),
    re.compile(r"チャンネル登録"),
    re.compile(r"高評価"),
    re.compile(r"字幕.*(?:作成|提供|制作)"),
    re.compile(r"次の動画"),
    re.compile(r"ご覧いただきありがとう"),
    re.compile(r"最後までご視聴"),
)

_WEAK_HALLUCINATIONS = (
    re.compile(r"^(?:お疲れ様でした|ありがとうございました|おやすみなさい)[。！!？?]*$"),
    re.compile(r"^(?:MBC|NHK|TBS|提供)[。！!？?\s]*$", re.IGNORECASE),
)


def is_live_hallucination(text: str, *, avg_logprob: float = 0.0, no_speech_prob: float = 0.0) -> bool:
    cleaned = re.sub(r"\s+", "", (text or "").strip())
    if not cleaned:
        return True
    if any(pat.search(cleaned) for pat in _STRONG_HALLUCINATIONS):
        return True
    if no_speech_prob >= 0.65 and any(pat.search(cleaned) for pat in _WEAK_HALLUCINATIONS):
        return True
    if no_speech_prob >= 0.85 and avg_logprob <= -1.0 and len(cleaned) <= 10:
        return True
    return False


def clean_lyric_punctuation(text: str) -> str:
    """Strip trailing Chinese/Japanese periods and commas on lyric lines while keeping !/?/…/♪."""
    if not text:
        return ""
    lines = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line = re.sub(r"[。，、,]+$", "", line).strip()
        lines.append(line)
    return "\n".join(lines)


_SONG_HEADER_RE = re.compile(
    r"^\s*(?:={2,}\s*(.+?)\s*={2,}|-{3,}\s*(.+?)\s*-{3,}|#{1,3}\s+(.+?))\s*$"
)
_SECTION_TAG_RE = re.compile(r"^\s*(?:\[[^\]]+\]|\([^)]+\)|【[^】]+】|（[^）]+）)\s*$")
_NON_CONTENT_RE = re.compile(r"[\s。、，．.!！?？・･…—―\-~～「」『』（）()\[\]【】♪♫★☆\"'‘’“”]+")


def parse_reference_lyrics(raw_text: str) -> list[dict]:
    """Parse single-song or multi-song ('=== Title ===') reference lyrics into structured blocks."""
    if not raw_text or not raw_text.strip():
        return []
    songs: list[dict] = []
    current_title = "曲目 1"
    current_lines: list[str] = []
    seen_header = False

    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        header = _SONG_HEADER_RE.match(line)
        if header:
            title = (header.group(1) or header.group(2) or header.group(3) or "").strip()
            if current_lines:
                songs.append({"title": current_title, "lines": current_lines})
                current_lines = []
            current_title = title or f"曲目 {len(songs) + 1}"
            seen_header = True
            continue
        if _SECTION_TAG_RE.match(line):
            continue
        current_lines.append(line)

    if current_lines:
        if not seen_header and not songs:
            current_title = "参考歌词"
        songs.append({"title": current_title, "lines": current_lines})
    return songs


def extract_lyric_prompt_terms(raw_text: str, *, max_chars: int = 180) -> str:
    """Build a compact Whisper initial_prompt excerpt from reference lyrics."""
    songs = parse_reference_lyrics(raw_text)
    if not songs:
        return ""
    parts: list[str] = []
    seen: set[str] = set()
    total = 0
    for song in songs:
        for line in song["lines"]:
            cleaned = " ".join(line.split())
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            if total + len(cleaned) + 1 > max_chars:
                return " ".join(parts)
            parts.append(cleaned)
            total += len(cleaned) + 1
    return " ".join(parts)


def _norm_exact(text: str) -> str:
    return _NON_CONTENT_RE.sub("", (text or "").strip()).casefold()


def _to_hiragana(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        else:
            out.append(ch)
    return "".join(out)


def _lyric_similarity(asr_ja: str, lyric_ja: str) -> float:
    a_exact = _norm_exact(asr_ja)
    b_exact = _norm_exact(lyric_ja)
    if not a_exact or not b_exact:
        return 0.0
    if a_exact == b_exact:
        return 1.0
    ratio_exact = SequenceMatcher(None, a_exact, b_exact, autojunk=False).ratio()
    a_kana = _to_hiragana(a_exact)
    b_kana = _to_hiragana(b_exact)
    ratio_kana = SequenceMatcher(None, a_kana, b_kana, autojunk=False).ratio()
    # Slight length-ratio guard so a 2-char interjection doesn't falsely match a 20-char line.
    len_ratio = min(len(a_kana), len(b_kana)) / max(len(a_kana), len(b_kana))
    raw = max(ratio_exact, ratio_kana * 0.96)
    if len_ratio < 0.35:
        raw *= 0.72
    return raw


def align_cues_with_lyrics(cues: list[dict], raw_text: str, *, min_similarity: float = 0.42) -> list[dict]:
    """Align ASR cues against single-song or multi-song official Japanese lyrics.

    Preserves cue timestamps and leaves low-similarity MC dialogue cues untouched.
    """
    songs = parse_reference_lyrics(raw_text)
    if not songs or not cues:
        return []

    # Build candidate pool per song (single lines + adjacent 2-line pairs for long ASR cues).
    candidates_by_cue: dict[str, dict] = {}
    for song in songs:
        lines = song["lines"]
        title = song["title"]
        if not lines:
            continue
        cursor = 0
        line_count = len(lines)
        for cue in cues:
            asr_ja = str(cue.get("ja") or "").strip()
            if not asr_ja:
                continue
            # Prefer a forward window around the monotonic cursor, with full-song fallback for choruses.
            best_score = 0.0
            best_text = ""
            best_idx = cursor

            def _scan(indices):
                nonlocal best_score, best_text, best_idx
                for idx in indices:
                    line = lines[idx]
                    score = _lyric_similarity(asr_ja, line)
                    if cursor <= idx <= cursor + 6:
                        score = min(1.0, score + 0.04)
                    if score > best_score:
                        best_score = score
                        best_text = line
                        best_idx = idx
                    if idx + 1 < line_count:
                        joined = f"{line} {lines[idx + 1]}"
                        jscore = _lyric_similarity(asr_ja, joined)
                        if cursor <= idx <= cursor + 6:
                            jscore = min(1.0, jscore + 0.03)
                        if jscore > best_score:
                            best_score = jscore
                            best_text = joined
                            best_idx = idx + 1

            win_end = min(line_count, cursor + 12)
            _scan(range(cursor, win_end))
            if best_score < max(min_similarity + 0.12, 0.58):
                _scan(range(0, line_count))

            if best_score < min_similarity:
                continue
            cursor = min(line_count - 1, best_idx + 1)
            cue_id = str(cue["id"])
            prev = candidates_by_cue.get(cue_id)
            if prev is None or best_score > prev["similarity"]:
                candidates_by_cue[cue_id] = {
                    "id": cue_id,
                    "start": int(cue.get("start_ms", cue.get("start", 0))),
                    "end": int(cue.get("end_ms", cue.get("end", 0))),
                    "song": title,
                    "original_ja": asr_ja,
                    "matched_ja": best_text,
                    "similarity": round(best_score, 2),
                    "changed": _norm_exact(asr_ja) != _norm_exact(best_text) or asr_ja.strip() != best_text.strip(),
                    "current_segment_type": str(cue.get("segment_type") or "dialogue"),
                }

    ordered = [candidates_by_cue[str(c["id"])] for c in cues if str(c["id"]) in candidates_by_cue]
    return ordered
