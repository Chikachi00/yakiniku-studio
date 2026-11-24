"""Confirm gap candidates and apply explicit glossary aliases to an editable draft."""

from copy import deepcopy

from glossary import local_correction, normalized


def speech_key(text):
    spelling = "".join(chr(ord(char) - 0x60) if "\u30a1" <= char <= "\u30f6" else char
                       for char in normalized(text) if char.isalnum() and char != "ー")
    return spelling.replace("ている", "てる").replace("凄い", "すごい")


def common_text(first, second):
    if not first or not second:
        return False
    short, long = sorted((first, second), key=len)
    if short == long:
        return True
    return len(short) >= 4 and len(long) - len(short) <= 4 and short in long


def overlap_ms(first, second):
    return max(0, min(first["end_ms"], second["end_ms"]) - max(first["start_ms"], second["start_ms"]))


def near_duplicate(candidate, cues):
    for cue in cues:
        distance = max(cue["start_ms"] - candidate["end_ms"], candidate["start_ms"] - cue["end_ms"], 0)
        if distance <= 500 and common_text(speech_key(candidate["ja"]), speech_key(cue["ja"])):
            return True
    return False


def confirm_candidate(candidate, alternatives, gap, speech_tracks, existing):
    """Require agreement on the words and nearby timing, with separate speech evidence."""
    key = speech_key(candidate["ja"])
    if (len(key) < 3 or candidate["avg_logprob"] < -0.78 or candidate["no_speech_prob"] > 0.45):
        return None
    ranked = sorted(alternatives, key=lambda cue: overlap_ms(candidate, cue), reverse=True)
    for alternate in ranked:
        alternate_key = speech_key(alternate["ja"])
        overlap = overlap_ms(candidate, alternate)
        boundary_distance = max(candidate["start_ms"] - alternate["end_ms"],
                                alternate["start_ms"] - candidate["end_ms"], 0)
        # A decoder tile can clip its final cue to a few frames. In that case,
        # require exact words and an immediately adjacent independent alignment.
        clipped = (candidate["end_ms"] - candidate["start_ms"] < 300 and len(key) >= 4
                   and key == alternate_key and boundary_distance <= 300)
        if ((overlap < 230 and not clipped) or alternate["avg_logprob"] < -0.85
                or alternate["no_speech_prob"] > 0.50 or not common_text(key, alternate_key)):
            continue
        if alternate["start_ms"] < gap["start_ms"] - 160 or alternate["end_ms"] > gap["end_ms"] + 160:
            continue
        # Independent word alignment supplies the timing. Clip only to the empty gap.
        start = max(gap["start_ms"], alternate["start_ms"])
        end = min(gap["end_ms"], alternate["end_ms"])
        duration = end - start
        if not max(330, len(key) * 55) <= duration <= min(6000, len(key) * 480 + 500):
            continue
        evidence = max((sum(max(0, min(end, right) - max(start, left)) for left, right in track)
                        for track in speech_tracks), default=0)
        if evidence < max(230, duration * 0.25):
            continue
        proposed = dict(candidate, start_ms=start, end_ms=end)
        if any(overlap_ms(proposed, cue) for cue in existing) or near_duplicate(proposed, existing):
            continue
        return dict(start_ms=start, end_ms=end, speech_ms=evidence, independent_ja=alternate["ja"])
    return None


def repaired_edits(rows, edits, merged, report, terms):
    if report["source_hash"] != edits["source_hash"]:
        raise ValueError("复识候选和当前日语底稿不匹配。")
    result = deepcopy(edits)
    source_by_id = {row["id"]: row for row in rows}
    for edit in result["cues"]:
        if edit["zh"] or edit["ja_edit"]:
            continue
        corrected, changes = local_correction(source_by_id[edit["id"]]["ja"], terms)
        if changes:
            edit["ja_edit"] = corrected
            pairs = "、".join(f"「{before}」改为「{after}」" for before, after in changes)
            edit["note"] = "\n".join(filter(None, [edit.get("note"), "按本片词表修订，" + pairs + "。"]))
    occupied = list(merged)
    used = {cue["id"] for cue in occupied}
    for candidate in report["cues"]:
        proof = candidate.get("confirmation")
        if not proof or candidate["id"] in used:
            continue
        if candidate.get("kind", "gap") != "gap":
            continue
        start, end = proof["start_ms"], proof["end_ms"]
        if not 0 <= start < end:
            raise ValueError("复识候选的确认时间无效。")
        recovered, _ = local_correction(candidate["ja"], terms)
        cue = dict(id=candidate["id"], ja=recovered, zh="", start_ms=start, end_ms=end,
                   note="自动补入的漏句，经两次识别和语音活动核对，可回听确认。")
        if any(overlap_ms(cue, current) for current in occupied) or near_duplicate(cue, occupied):
            continue
        result.setdefault("insertions", []).append(cue)
        occupied.append(cue)
        used.add(cue["id"])
    return result


def merge_repairs(rows, current, repaired, merged):
    """Carry automatic changes into the editor without replacing existing human edits."""
    source_by_id = {row["id"]: row for row in rows}
    repairs = {row["id"]: row for row in repaired["cues"]}
    for edit in current["cues"]:
        cue_id = edit["id"]
        repair = repairs[cue_id]
        original = source_by_id[cue_id]
        if (not edit["zh"] and not edit["ja_edit"] and repair["ja_edit"]
                and all(edit.get(k, original[k]) == original[k] for k in ("start_ms", "end_ms"))):
            edit["ja_edit"] = repair["ja_edit"]
            edit["note"] = "\n".join(dict.fromkeys(filter(None, [edit.get("note"), repair.get("note")])))
    occupied = list(merged)
    used = {cue["id"] for cue in occupied}
    for cue in repaired.get("insertions", []):
        if (cue["id"] not in used and not any(overlap_ms(cue, item) for item in occupied)
                and not near_duplicate(cue, occupied)):
            current.setdefault("insertions", []).append(dict(cue))
            occupied.append(cue)
            used.add(cue["id"])
