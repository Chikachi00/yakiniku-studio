"""Suggest and apply editorial splits while retaining the original ASR cue."""
from difflib import SequenceMatcher
import re

import subtitles


MIN_PART_MS = 100


def split_pair(text, index):
    return text[:index].strip(), text[index:].strip()


def split_hints(cue, words, other_starts=()):
    start, end = cue["start_ms"], cue["end_ms"]
    words = [word for word in words
             if word["start_ms"] >= start - 30 and word["end_ms"] <= end + 30 and word["text"].strip()]
    if len(words) < 2:
        return []
    raw = "".join(word["text"] for word in words)
    correspondence = SequenceMatcher(None, raw, cue["ja"], autojunk=False).get_matching_blocks()
    chinese_breaks = [match.end() for match in re.finditer(r"[。，！？；、…]+", cue["zh"])
                      if cue["zh"][:match.end()].strip() and cue["zh"][match.end():].strip()]
    rank = []
    offset = 0
    for left, right in zip(words, words[1:]):
        offset += len(left["text"])
        gap = right["start_ms"] - left["end_ms"]
        at = (left["end_ms"] + right["start_ms"]) // 2
        sentence_end = left["text"].rstrip().endswith(("。", "！", "？", ".", "!", "?"))
        corroborated = any(abs(t - at) <= 500 for t in other_starts)
        if not start + 450 <= at <= end - 450 or gap < 0:
            continue
        if gap < 160 and not (sentence_end or corroborated):
            continue
        reasons = []
        if gap >= 160:
            reasons.append(f"停顿 {gap / 1000:.2f} 秒")
        if sentence_end:
            reasons.append("日文句末")
        if corroborated:
            reasons.append("第二套转写也在附近分句")
        mapped = next((block.b + offset - block.a for block in correspondence
                       if block.size and block.a <= offset <= block.a + block.size), None)
        ja_left, ja_right = split_pair(cue["ja"], mapped) if mapped is not None else (cue["ja"], "")
        zh_offset = len(cue["zh"]) * (at - start) / (end - start)
        zh_left, zh_right = (split_pair(cue["zh"], min(chinese_breaks, key=lambda i: abs(i - zh_offset)))
                             if chinese_breaks else (cue["zh"], ""))
        score = min(gap, 900) + (450 if sentence_end else 0) + (850 if corroborated else 0)
        rank.append((score, dict(at_ms=at, reason="、".join(reasons),
                                 left=dict(ja=ja_left, zh=zh_left), right=dict(ja=ja_right, zh=zh_right))))
    selected = []
    for _, hint in sorted(rank, key=lambda item: (-item[0], item[1]["at_ms"])):
        if all(abs(hint["at_ms"] - existing["at_ms"]) >= 350 for existing in selected):
            selected.append(hint)
        if len(selected) == 3:
            break
    return selected


def apply_split(rows, edits, cue_id, at, left, right, new_id):
    merged = subtitles.merged_cues(rows, edits, require_chinese=False)
    cue = next((item for item in merged if item["id"] == cue_id), None)
    if cue is None:
        raise ValueError("找不到要拆分的字幕。")
    if not cue["start_ms"] + MIN_PART_MS <= at <= cue["end_ms"] - MIN_PART_MS:
        raise ValueError("拆分点须在这一条字幕内，且两段各至少 0.1 秒。")
    if any(not part["ja"].strip() for part in (left, right)):
        raise ValueError("请填写两段日文。")
    current = next(item for item in edits["cues"] + edits.get("insertions", []) if item["id"] == cue_id)
    original = current.get("split_from", cue_id)
    current["ja_edit" if "ja_edit" in current else "ja"] = left["ja"]
    current["zh"] = left["zh"]
    current["end_ms"] = at
    second = dict(
        id=new_id, start_ms=at, end_ms=cue["end_ms"], ja=right["ja"], zh=right["zh"],
        note="", split_from=original,
    )
    if cue.get("speaker"):
        second["speaker"] = cue["speaker"]
    edits.setdefault("insertions", []).append(second)
    edits["web_resolved"] = [item for item in edits.get("web_resolved", []) if item != cue_id]
    subtitles.merged_cues(rows, edits, require_chinese=False)
