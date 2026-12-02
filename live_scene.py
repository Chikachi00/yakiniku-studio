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
        ("配信", "直播", ()),
        ("アーカイブ", "录播", ()),
        ("切り抜き", "切片", ()),
        ("スパチャ", "SC", ("スーパーチャット",)),
        ("視聴者", "观众", ()),
        ("リスナー", "听众", ()),
        ("企画", "企划", ()),
        ("告知", "告知", ()),
        ("スクショ", "截图", ()),
        ("トレンド", "热搜", ()),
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
        ("ラスサビ", "最终副歌", ()),
        ("トロッコ", "花车", ()),
        ("センター", "C位", ()),
        ("レス", "饭撒", ("ファンサ",)),
        ("コール＆レスポンス", "互动Call", ("コールアンドレスポンス",)),
        ("タオル", "应援毛巾", ()),
        ("ユニット", "小队", ()),
        ("メドレー", "串烧", ()),
        ("生バンド", "现场乐队", ()),
        ("円盤", "碟片", ()),
    ),
}


def normalize_scene(scene: str | None) -> str:
    value = str(scene or "livestream").strip().lower()
    return value if value in SCENES else "livestream"


def builtin_terms(scene: str | None) -> list[dict]:
    key = normalize_scene(scene)
    rows = BUILTIN_SCENE_GLOSSARIES.get(key, ())
    return [{"ja": ja, "zh": zh, "aliases": list(aliases)} for ja, zh, aliases in rows]


def builtin_glossaries_payload() -> list[dict]:
    """Return read-only metadata for built-in scene glossaries shown in the UI."""
    meta = {
        "livestream": ("生放送 / 综艺内置词库", "生放送、节目访谈与杂谈场景自动叠加的基础词表"),
        "live": ("Live 演出内置词库", "演唱会、打Call、舞台 MC 与歌曲场景自动叠加的基础词表"),
    }
    result = []
    for scene in SCENES:
        name, desc = meta[scene]
        terms = builtin_terms(scene)
        result.append({
            "id": f"builtin-{scene}",
            "scene": scene,
            "name": name,
            "description": desc,
            "terms": terms,
            "count": len(terms),
        })
    return result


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
_LRC_META_RE = re.compile(r"^\[([a-zA-Z]+):(.*)\]$")
_LRC_TIME_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_LRC_IGNORED_TAGS = {"ar", "al", "by", "offset", "length", "re", "ve", "au", "lr"}
_SECTION_WORDS = {
    "1番", "2番", "3番", "aメロ", "bメロ", "cメロ", "dメロ",
    "サビ", "落ちサビ", "ラスサビ", "間奏", "前奏", "後奏",
    "intro", "outro", "verse", "chorus", "bridge", "hook", "solo", "guitar solo",
}
_BRACKET_SPEAKER_RE = re.compile(
    r"^(?:\[([^\[\]]{1,20})\]|【([^【】]{1,20})】|（([^（）]{1,20})）|\(([^()]{1,20})\))\s*(.+)$"
)
_COLON_SPEAKER_RE = re.compile(r"^([^\s。、！？!?：:]{1,16})[：:]\s*(.+)$")


def extract_leading_speaker(line: str) -> tuple[str, str]:
    """Extract leading singer/speaker tag like '[花帆] ...', '（梢）...', or '全员：...'."""
    raw = (line or "").strip()
    if not raw:
        return "", ""
    m = _BRACKET_SPEAKER_RE.match(raw)
    if m:
        tag = (m.group(1) or m.group(2) or m.group(3) or m.group(4) or "").strip()
        rest = m.group(5).strip()
        if tag and rest and tag.lower() not in _SECTION_WORDS and not re.fullmatch(r"[\d:.\-/\s]+", tag):
            return tag, rest
    m2 = _COLON_SPEAKER_RE.match(raw)
    if m2:
        tag = m2.group(1).strip()
        rest = m2.group(2).strip()
        if tag and rest and tag.lower() not in _SECTION_WORDS and tag.lower() not in ("http", "https"):
            return tag, rest
    return "", raw


def _has_kana(text: str) -> bool:
    return bool(_KANA_RE.search(text or ""))


def _looks_zh_translation(text: str) -> bool:
    return bool(_HAN_RE.search(text or "")) and not _has_kana(text or "")


def _split_inline_bilingual(line: str) -> tuple[str, str]:
    """Split 'ja\\tzh', 'ja || zh', or 'ja // zh' when the right side looks like Chinese."""
    for sep in ("\t", " || ", " // "):
        if sep in line:
            left, right = line.split(sep, 1)
            left = left.strip()
            right = right.strip()
            if left and right and _looks_zh_translation(right):
                return left, clean_lyric_punctuation(right)
    return line.strip(), ""


def _parse_lrc_timestamp(m: re.Match) -> int:
    minutes = int(m.group(1))
    seconds = int(m.group(2))
    frac = m.group(3) or ""
    if len(frac) == 1:
        ms = int(frac) * 100
    elif len(frac) == 2:
        ms = int(frac) * 10
    elif len(frac) == 3:
        ms = int(frac)
    else:
        ms = 0
    return (minutes * 60 + seconds) * 1000 + ms


def _finalize_song_entries(raw_entries: list[dict]) -> list[dict]:
    if not raw_entries:
        return []
    entries = list(raw_entries)
    if all(e["time_ms"] is not None for e in entries):
        entries.sort(key=lambda e: e["time_ms"])
        # Merge consecutive entries with identical LRC timestamp when 2nd line is Chinese translation.
        merged: list[dict] = []
        for entry in entries:
            if (
                merged
                and merged[-1]["time_ms"] == entry["time_ms"]
                and not merged[-1]["zh"]
                and not entry["zh"]
                and _looks_zh_translation(entry["ja"])
            ):
                merged[-1]["zh"] = clean_lyric_punctuation(entry["ja"])
            else:
                merged.append(entry)
        entries = merged
    return entries


def parse_reference_lyrics(raw_text: str) -> list[dict]:
    """Parse single-song, multi-song ('=== Title ==='), bilingual, or .lrc lyrics into structured blocks."""
    if not raw_text or not raw_text.strip():
        return []
    songs: list[dict] = []
    current_title = "曲目 1"
    current_entries: list[dict] = []
    seen_header = False

    def _flush(title: str, raw_entries: list[dict]):
        finalized = _finalize_song_entries(raw_entries)
        if not finalized:
            return
        songs.append({
            "title": title,
            "lines": [e["ja"] for e in finalized],
            "entries": finalized,
            "has_bilingual": any(bool(e["zh"]) for e in finalized),
            "has_timestamps": any(e["time_ms"] is not None for e in finalized),
            "has_speakers": any(bool(e.get("speaker")) for e in finalized),
        })

    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        header = _SONG_HEADER_RE.match(line)
        if header:
            title = (header.group(1) or header.group(2) or header.group(3) or "").strip()
            if current_entries:
                _flush(current_title, current_entries)
                current_entries = []
            current_title = title or f"曲目 {len(songs) + 1}"
            seen_header = True
            continue

        # Check LRC timestamps first (before _SECTION_TAG_RE, because [00:12.34] starts with '[').
        ts_matches = list(_LRC_TIME_RE.finditer(line))
        if ts_matches and ts_matches[0].start() == 0:
            # Strip all leading consecutive timestamps
            pos = 0
            timestamps: list[int] = []
            for m in ts_matches:
                if m.start() != pos:
                    break
                timestamps.append(_parse_lrc_timestamp(m))
                pos = m.end()
            content = line[pos:].strip()
            if not content or _SECTION_TAG_RE.match(content):
                continue
            ja_part, zh_part = _split_inline_bilingual(content)
            spk, clean_ja = extract_leading_speaker(ja_part)
            if zh_part:
                _, zh_part = extract_leading_speaker(zh_part)
                zh_part = clean_lyric_punctuation(zh_part)
            for ts in timestamps:
                current_entries.append({"ja": clean_ja, "zh": zh_part, "speaker": spk, "time_ms": ts})
            continue

        # Check LRC metadata tags like [ti:Song Title], [ar:...], [al:...]
        meta = _LRC_META_RE.match(line)
        if meta:
            tag = meta.group(1).lower()
            val = meta.group(2).strip()
            if tag == "ti" and val:
                if current_entries:
                    _flush(current_title, current_entries)
                    current_entries = []
                current_title = val
                seen_header = True
                continue
            if tag in _LRC_IGNORED_TAGS:
                continue

        if _SECTION_TAG_RE.match(line):
            continue

        ja_part, zh_part = _split_inline_bilingual(line)
        if not zh_part and current_entries:
            prev = current_entries[-1]
            zh_spk, zh_clean = extract_leading_speaker(ja_part)
            zh_candidate = zh_clean if zh_spk else ja_part
            if prev["time_ms"] is None and not prev["zh"] and _has_kana(prev["ja"]) and _looks_zh_translation(zh_candidate):
                prev["zh"] = clean_lyric_punctuation(zh_candidate)
                if not prev.get("speaker") and zh_spk:
                    prev["speaker"] = zh_spk
                continue
        spk, clean_ja = extract_leading_speaker(ja_part)
        if zh_part:
            _, zh_part = extract_leading_speaker(zh_part)
            zh_part = clean_lyric_punctuation(zh_part)
        current_entries.append({"ja": clean_ja, "zh": zh_part, "speaker": spk, "time_ms": None})

    if current_entries:
        if not seen_header and not songs:
            current_title = "参考歌词"
        _flush(current_title, current_entries)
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
    """Align ASR cues against single-song, multi-song, bilingual, or .lrc official lyrics.

    Preserves cue timestamps, carries paired Chinese translations (matched_zh) when present,
    uses LRC timestamps as soft proximity boosts, and leaves low-similarity MC dialogue untouched.
    """
    songs = parse_reference_lyrics(raw_text)
    if not songs or not cues:
        return []

    def _time_bonus(cue_ms: int, entry_ms: int | None) -> float:
        if entry_ms is None:
            return 0.0
        diff = abs(cue_ms - entry_ms)
        if diff <= 15_000:
            return 0.08
        if diff <= 35_000:
            return 0.04
        return 0.0

    candidates_by_cue: dict[str, dict] = {}
    for song in songs:
        entries = song.get("entries") or [{"ja": ln, "zh": "", "time_ms": None} for ln in song["lines"]]
        title = song["title"]
        if not entries:
            continue
        cursor = 0
        line_count = len(entries)
        for cue in cues:
            asr_ja = str(cue.get("ja") or "").strip()
            if not asr_ja:
                continue
            cue_start_ms = int(cue.get("start_ms", cue.get("start", 0)))
            best_score = 0.0
            best_rank = 0.0
            best_ja = ""
            best_zh = ""
            best_speaker = ""
            best_idx = cursor

            def _scan(indices):
                nonlocal best_score, best_rank, best_ja, best_zh, best_speaker, best_idx
                for idx in indices:
                    entry = entries[idx]
                    line = entry["ja"]
                    base = _lyric_similarity(asr_ja, line)
                    bonus = (0.04 if cursor <= idx <= cursor + 6 else 0.0) + _time_bonus(cue_start_ms, entry["time_ms"])
                    rank = base + bonus
                    if rank > best_rank:
                        best_rank = rank
                        best_score = min(1.0, rank)
                        best_ja = line
                        best_zh = entry["zh"]
                        best_speaker = str(entry.get("speaker") or "")
                        best_idx = idx
                    if idx + 1 < line_count:
                        nxt = entries[idx + 1]
                        joined_ja = f"{line} {nxt['ja']}"
                        jbase = _lyric_similarity(asr_ja, joined_ja)
                        jbonus = (0.03 if cursor <= idx <= cursor + 6 else 0.0) + _time_bonus(cue_start_ms, entry["time_ms"])
                        jrank = jbase + jbonus
                        if jrank > best_rank:
                            best_rank = jrank
                            best_score = min(1.0, jrank)
                            best_ja = joined_ja
                            best_zh = " ".join(filter(None, [entry["zh"], nxt["zh"]]))
                            sp1 = str(entry.get("speaker") or "").strip()
                            sp2 = str(nxt.get("speaker") or "").strip()
                            if sp1 and sp2 and sp1 != sp2:
                                best_speaker = f"{sp1}・{sp2}"
                            else:
                                best_speaker = sp1 or sp2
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
                matched_zh = clean_lyric_punctuation(best_zh) if best_zh else ""
                candidates_by_cue[cue_id] = {
                    "id": cue_id,
                    "start": cue_start_ms,
                    "end": int(cue.get("end_ms", cue.get("end", 0))),
                    "song": title,
                    "original_ja": asr_ja,
                    "matched_ja": best_ja,
                    "matched_zh": matched_zh,
                    "matched_speaker": best_speaker,
                    "similarity": round(best_score, 2),
                    "changed": _norm_exact(asr_ja) != _norm_exact(best_ja) or asr_ja.strip() != best_ja.strip(),
                    "current_segment_type": str(cue.get("segment_type") or "dialogue"),
                }

    ordered = [candidates_by_cue[str(c["id"])] for c in cues if str(c["id"]) in candidates_by_cue]
    return ordered


def song_title_cards(
    matches: list[dict],
    *,
    project_start_ms: int,
    project_duration_ms: int,
    display_ms: int = 8000,
) -> list[dict]:
    """Compute relative Now-Playing title card intervals for named songs from alignment matches."""
    if not matches or project_duration_ms <= 0:
        return []
    grouped: dict[str, list[int]] = {}
    for m in matches:
        title = str(m.get("song") or "").strip()
        if not title or title == "参考歌词":
            continue
        grouped.setdefault(title, []).append(int(m.get("start", 0)))
    cards = []
    for title, starts in sorted(grouped.items(), key=lambda kv: min(kv[1])):
        first_rel = max(0, min(starts) - int(project_start_ms))
        end_rel = min(int(project_duration_ms), first_rel + int(display_ms))
        if end_rel - first_rel >= 500:
            cards.append({
                "title": title,
                "start_ms": first_rel,
                "end_ms": end_rel,
                "cue_count": len(starts),
            })
    return cards
