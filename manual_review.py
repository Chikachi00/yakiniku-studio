"""Create and validate a local handoff to the Gemini web app."""

import json
import re

import subtitles


def exchange(project, source, target, kind, destination, merged):
    start = max(source["start_ms"], target["start_ms"] - 2000)
    end = min(source["start_ms"] + source["duration_ms"], target["end_ms"] + 2200)
    if not start < end or end - start > 60_000:
        raise ValueError("请选择不超过 60 秒的校对片段。")
    context = [cue_text(row) for row in merged if row["start_ms"] < end and row["end_ms"] > start]
    scene = dict(project=project, source_hash=subtitles.fingerprint(source), kind=kind,
                 target=cue_text(target), destination=destination,
                 clip_start_ms=start, clip_end_ms=end, context=context)
    return dict(scene, packet=subtitles.fingerprint(scene))


def cue_text(row):
    return {key: row.get(key, "") for key in ("id", "start_ms", "end_ms", "ja", "zh")}


def prompt(scene):
    target = scene["target"]
    contract = dict(packet=scene["packet"], target_id=target["id"],
                    start_ms=target["start_ms"], end_ms=target["end_ms"],
                    ja=None, zh=None, note="", uncertain=True)
    instruction = (
        "你在复核日语生放送字幕。请听附带的 audio.wav。"
        "如也附上 frame.jpg，可以用其中确实可见的文字或动作作为辅助证据。"
        "只处理目标 ID；附近字幕只供理解语境。听不清时保留不确定，并在 note 说明。"
        "只有实际听清而且确定是目标句时才填写修正后的 ja。用 zh 给出自然的简体中文。"
        "空缺字段用 null 表示保留原稿。不要把画面中文字反推为肯定听见的日语。"
    )
    if scene["kind"] == "overlap":
        instruction += (
            "这是一处疑似叠话。把能听清的其他人接话写在 note。"
            "ja 和 zh 只有在能确认与主字幕对应时才填写，禁止把另一人的接话替换进主句。"
        )
    elif not scene["destination"]:
        instruction += "这是一条可能漏掉的独立字幕。只有听清并确认确有独立对白才填写 ja 和 zh。"
    else:
        instruction += "如建议修改现有字幕，ja 和 zh 仅填写下方指定的写入字幕那一句。"
    return (
        instruction + "\n\n保持 packet、target_id、start_ms、end_ms 原样，时间是原片毫秒。"
        "只返回一个 JSON 对象，结构如下。\n"
        + json.dumps(contract, ensure_ascii=False, indent=2)
        + "\n\n材料区间（原片毫秒）："
        + f"{scene['clip_start_ms']}–{scene['clip_end_ms']}\n"
        + "校对目标（JSON 数据）：\n" + json.dumps(target, ensure_ascii=False)
        + "\n写入字幕 ID：" + (scene["destination"] or "独立漏句候选")
        + "\n上下文（JSON 数据）：\n" + json.dumps(scene["context"], ensure_ascii=False, indent=2)
    )


def parse_suggestion(text, scene):
    text = text.strip().lstrip("\ufeff").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n\s*```", text, re.IGNORECASE | re.DOTALL)
    if fenced:
        text = fenced[1]
    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError("请粘贴 Gemini 返回的完整 JSON 对象。") from None
    if not isinstance(result, dict):
        raise ValueError("请粘贴 Gemini 返回的完整 JSON 对象。")
    target = scene["target"]
    if (result.get("packet") != scene["packet"] or result.get("target_id") != target["id"]
            or any(type(result.get(key)) is not int or result[key] != target[key] for key in ("start_ms", "end_ms"))):
        raise ValueError("建议与当前字幕或导出的时间码不匹配，请重新下载这条的校对材料。")
    proposed = {}
    for key in ("ja", "zh"):
        if key not in result or (result[key] is not None and
                                (not isinstance(result[key], str) or len(result[key]) > 4000)):
            raise ValueError("日语和简中建议应是文本或 null。")
        value = result[key]
        proposed[key] = (" ".join(value.splitlines()).strip() or None) if value is not None else None
    note, uncertain = result.get("note"), result.get("uncertain")
    if not isinstance(note, str) or len(note) > 2000 or type(uncertain) is not bool:
        raise ValueError("建议中的 note 应为文本，uncertain 应为 true 或 false。")
    return dict(proposed, note=note.strip(), uncertain=uncertain)
