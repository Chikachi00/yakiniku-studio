"""Review a short Japanese audio clip with the Gemini Developer API."""

import base64

from gemini_api import request_json


DEFAULT_MODEL = "gemini-4-neon"
MAX_CLIP_SECONDS = 60
SEGMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "start_ms": {"type": "integer"},
        "end_ms": {"type": "integer"},
        "ja": {"type": "string"},
        "zh": {"type": "string"},
        "confidence": {"type": "string", "enum": ["clear", "uncertain"]},
        "overlap": {"type": "boolean"},
    },
    "required": ["start_ms", "end_ms", "ja", "zh", "confidence", "overlap"],
}
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {"segments": {"type": "array", "items": SEGMENT_SCHEMA}},
    "required": ["segments"],
}


def review_clip(wav, duration_ms, model, key):
    prompt = (
        f"只根据附带的 {duration_ms} 毫秒日语原声，列出实际听到的可辨认语句，并译成简体中文。"
        "start_ms 和 end_ms 是相对于附带音频开头的近似毫秒数，按起始时间排序。"
        "不要把音乐或音效转成对白。可辨认的短接话也要独立列出。"
        "听得不完整时，只写能辨认的部分并将 confidence 设为 uncertain。"
        "语句与另一人同时说话时将 overlap 设为 true。没有可辨认对白时返回空数组。"
    )
    inputs = [
        {"type": "text", "text": prompt},
        {"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(wav).decode("ascii")},
    ]
    segments = request_json(model, inputs, REVIEW_SCHEMA, key).get("segments")
    if not isinstance(segments, list):
        raise RuntimeError("Gemini response is missing the audio segments list.")
    return segments


def on_media_timeline(segments, clip_start_ms, duration_ms):
    cues = []
    for segment in segments:
        if not isinstance(segment, dict):
            raise RuntimeError("Gemini returned an invalid audio segment.")
        start, end = segment.get("start_ms"), segment.get("end_ms")
        ja, zh = segment.get("ja"), segment.get("zh")
        confidence, overlap = segment.get("confidence"), segment.get("overlap")
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= duration_ms
                or not isinstance(ja, str) or not ja.strip() or not isinstance(zh, str)
                or confidence not in ("clear", "uncertain") or type(overlap) is not bool):
            raise RuntimeError("Gemini returned an invalid audio segment or a timestamp outside the clip.")
        cues.append(dict(start_ms=clip_start_ms + start, end_ms=clip_start_ms + end,
                         ja=ja.strip(), zh=zh.strip(), confidence=confidence, overlap=overlap))
    return sorted(cues, key=lambda cue: cue["start_ms"])
