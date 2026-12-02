"""Project subtitle presentation and ASS export."""

from collections import defaultdict
from heapq import heappop, heappush
import re


MAX_LAYERS = 8
STYLES = ("Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour,"
          " Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline,"
          " Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")
ALIGN = {"left": 4, "center": 5, "right": 6}


def default_audio_layout():
    """Default 16:9 bottom-zone subtitle layers shared by audio preview and share videos."""
    return {
        "version": 1,
        "aspect": 16 / 9,
        "layers": [
            {
                "id": "zh", "kind": "zh", "name": "简中字幕", "font": "Microsoft YaHei",
                "size": 38, "fill": "#ffffff", "stroke": "#222222", "outline": 2, "shadow": 1,
                "align": "center", "x": 0.5, "y": 0.73, "bold": True, "enabled": True,
                "text": "", "startMs": 0, "endMs": 0,
            },
            {
                "id": "ja", "kind": "ja", "name": "日语字幕", "font": "Microsoft YaHei",
                "size": 30, "fill": "#f3dce6", "stroke": "#222222", "outline": 2, "shadow": 1,
                "align": "center", "x": 0.5, "y": 0.84, "bold": False, "enabled": True,
                "text": "", "startMs": 0, "endMs": 0,
            },
        ],
    }


def default_video_layout():
    """Default 16:9 subtitle layers shared by video preview and hardsub burn-in."""
    return {
        "version": 1,
        "aspect": 16 / 9,
        "layers": [
            {
                "id": "ja", "kind": "ja", "name": "日语字幕", "font": "Microsoft YaHei",
                "size": 34, "fill": "#ffffff", "stroke": "#222222", "outline": 2, "shadow": 1,
                "align": "center", "x": 0.5, "y": 0.13, "bold": False, "enabled": True,
                "text": "", "startMs": 0, "endMs": 0,
            },
            {
                "id": "zh", "kind": "zh", "name": "简中字幕", "font": "Microsoft YaHei",
                "size": 38, "fill": "#ffffff", "stroke": "#222222", "outline": 2, "shadow": 1,
                "align": "center", "x": 0.5, "y": 0.19, "bold": True, "enabled": True,
                "text": "", "startMs": 0, "endMs": 0,
            },
        ],
    }


def default_live_video_layout():
    """Default 16:9 Live performance preset with distinct lyric styling (♪ prefix + accent stroke)."""
    return {
        "version": 1,
        "aspect": 16 / 9,
        "layers": [
            {
                "id": "zh", "kind": "zh", "name": "简中字幕", "font": "Microsoft YaHei",
                "size": 36, "fill": "#ffffff", "stroke": "#222222", "outline": 2, "shadow": 1,
                "align": "center", "x": 0.5, "y": 0.84, "bold": True, "enabled": True,
                "text": "", "startMs": 0, "endMs": 0,
            },
            {
                "id": "ja", "kind": "ja", "name": "日语字幕", "font": "Microsoft YaHei",
                "size": 28, "fill": "#f4e6ef", "stroke": "#222222", "outline": 2, "shadow": 1,
                "align": "center", "x": 0.5, "y": 0.91, "bold": False, "enabled": True,
                "text": "", "startMs": 0, "endMs": 0,
            },
        ],
        "lyric_style": {
            "enabled": True,
            "prefix": "♪ ",
            "fill": "#fff8fc",
            "stroke": "#7a2e58",
        },
    }


def validate(data, duration):
    allowed_keys = {"version", "aspect", "layers", "lyric_style"}
    required_keys = {"version", "aspect", "layers"}
    if (not isinstance(data, dict) or not required_keys.issubset(data) or not set(data).issubset(allowed_keys)
            or type(data["version"]) is not int or data["version"] != 1):
        raise ValueError("字幕样式文件版本无效。")
    if "lyric_style" in data and data["lyric_style"] is not None:
        ls = data["lyric_style"]
        if not isinstance(ls, dict) or set(ls) != {"enabled", "prefix", "fill", "stroke"}:
            raise ValueError("歌词样式配置格式无效。")
        if type(ls.get("enabled")) is not bool:
            raise ValueError("歌词样式开关无效。")
        prefix = ls.get("prefix")
        if not isinstance(prefix, str) or len(prefix) > 8 or re.search(r"[\r\n{}\\]", prefix):
            raise ValueError("歌词前缀最多 8 个字符且不能换行。")
        for field in ("fill", "stroke"):
            if not isinstance(ls.get(field), str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", ls[field]):
                raise ValueError("歌词样式颜色无效。")
    aspect = data.get("aspect")
    if type(aspect) not in (float, int) or not 0.25 <= aspect <= 5:
        raise ValueError("画面比例无效。")
    layers = data.get("layers")
    if not isinstance(layers, list) or len(layers) > MAX_LAYERS:
        raise ValueError("最多可以添加 8 层字幕。")
    ids = set()
    for layer in layers:
        if not isinstance(layer, dict) or set(layer) != {
                "id", "kind", "name", "font", "text", "align", "bold", "fill", "stroke",
                "x", "y", "size", "outline", "shadow", "startMs", "endMs", "enabled"}:
            raise ValueError("字幕层格式无效。")
        key, kind = layer.get("id"), layer.get("kind")
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", key) or key in ids:
            raise ValueError("字幕层编号无效。")
        ids.add(key)
        name, font, text = (layer.get(field) for field in ("name", "font", "text"))
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 36 or len(name.splitlines()) != 1:
            raise ValueError("请输入 1–36 字的字幕层名称。")
        if not isinstance(font, str) or not 1 <= len(font.strip()) <= 80 or re.search(r"[,\\{}\x00-\x1f\u2028\u2029]", font):
            raise ValueError("请输入有效的本机字体名称。")
        if not isinstance(text, str) or len(text) > 400 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u2028\u2029]", text):
            raise ValueError("自定义字幕支持最多 400 字。")
        if kind not in ("ja", "zh", "note", "card") or layer.get("align") not in ("left", "center", "right"):
            raise ValueError("字幕内容或对齐方式无效。")
        if type(layer.get("bold")) is not bool or type(layer.get("enabled")) is not bool:
            raise ValueError("字幕字重或显示状态无效。")
        for field in ("fill", "stroke"):
            if not isinstance(layer.get(field), str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", layer[field]):
                raise ValueError("字幕颜色无效。")
        limits = {"x": (0, 1), "y": (0, 1), "size": (12, 96), "outline": (0, 8), "shadow": (0, 8)}
        for field, (low, high) in limits.items():
            value = layer.get(field)
            if type(value) not in (int, float) or not low <= value <= high:
                raise ValueError("字幕位置、字号或描边超出范围。")
        start, end = layer.get("startMs"), layer.get("endMs")
        if type(start) is not int or type(end) is not int:
            raise ValueError("字幕时间无效。")
        if kind in ("note", "card") and not (0 <= start <= end - 20 and end <= duration):
            raise ValueError(f"「{name}」的时段需在工程范围内，且结束晚于开始。")
    return data


def dialogue_intervals(cues, field):
    """Use the latest active line on each track throughout overlapping speech."""
    events = defaultdict(list)
    for index, cue in enumerate(cues):
        if cue[field].strip():
            events[cue["start_ms"]].append(index)
            events[cue["end_ms"]]
    pending = []
    times = sorted(events)
    previous = None
    for time, next_time in zip(times, times[1:]):
        for index in events[time]:
            heappush(pending, -index)
        while pending and cues[-pending[0]]["end_ms"] <= time:
            heappop(pending)
        text = cues[-pending[0]][field] if pending else ""
        if previous and previous[2] == text and previous[1] == time:
            previous = (previous[0], next_time, text)
        else:
            if previous and previous[2]:
                yield previous
            previous = (time, next_time, text)
    if previous and previous[2]:
        yield previous


def ass_time(ms):
    seconds, fraction = divmod(ms // 10, 100)
    minutes, second = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f"{hours}:{minute:02}:{second:02}.{fraction:02}"


def literal(text):
    return (text.replace("\\", "＼").replace("{", "｛").replace("}", "｝")
            .replace("\r\n", "\n").replace("\r", "\n").replace("\n", r"\N"))


def color(hex_color, alpha="00"):
    return f"&H{alpha}{hex_color[5:7]}{hex_color[3:5]}{hex_color[1:3]}"


def dialogue_intervals_typed(cues, field):
    """Yield (start_ms, end_ms, text, segment_type) using the latest active line on overlaps."""
    events = defaultdict(list)
    for index, cue in enumerate(cues):
        if cue[field].strip():
            events[cue["start_ms"]].append(index)
            events[cue["end_ms"]]
    pending = []
    times = sorted(events)
    previous = None
    for time, next_time in zip(times, times[1:]):
        for index in events[time]:
            heappush(pending, -index)
        while pending and cues[-pending[0]]["end_ms"] <= time:
            heappop(pending)
        if pending:
            top = cues[-pending[0]]
            text = top[field]
            seg_type = "lyric" if top.get("segment_type") == "lyric" else "dialogue"
        else:
            text, seg_type = "", "dialogue"
        if previous and previous[2] == text and previous[3] == seg_type and previous[1] == time:
            previous = (previous[0], next_time, text, seg_type)
        else:
            if previous and previous[2]:
                yield previous
            previous = (time, next_time, text, seg_type)
    if previous and previous[2]:
        yield previous


def render_ass(cues, source, layout):
    duration = source["duration_ms"]
    origin = source["start_ms"]
    validated = validate(layout, duration)
    layers = validated["layers"]
    lyric_style = validated.get("lyric_style") or {}
    lyric_enabled = bool(lyric_style.get("enabled"))
    lyric_prefix = str(lyric_style.get("prefix") or "") if lyric_enabled else ""
    width, height = round(720 * layout["aspect"]), 720
    header = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\n"
              f"ScaledBorderAndShadow: yes\nWrapStyle: 0\n\n[V4+ Styles]\nFormat: {STYLES}\n")
    styles = ["Style: CardMatte,Arial,16,&H00000000,&H00000000,&H00000000,&H00000000,"
              "0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1"]
    cards = set()
    events = []
    for index, layer in enumerate(layers):
        if not layer["enabled"]:
            continue
        kind = layer["kind"]
        alignment = ALIGN[layer["align"]]
        fill, stroke = color(layer["fill"]), color(layer["stroke"])
        style = f"Track{index + 1}"
        style_row = (f"Style: {style},{layer['font'].strip()},{layer['size']},{fill},{fill},{stroke},"
                     f"&H90000000,{-int(layer['bold'])},0,0,0,100,100,0,0,1,"
                     f"{layer['outline']},{layer['shadow']},{alignment},16,16,0,1")
        styles.append(style_row)
        lyric_style_name = style
        if kind in ("ja", "zh") and lyric_enabled:
            lfill, lstroke = color(lyric_style["fill"]), color(lyric_style["stroke"])
            lyric_style_name = f"Track{index + 1}Lyric"
            styles.append(
                f"Style: {lyric_style_name},{layer['font'].strip()},{layer['size']},{lfill},{lfill},{lstroke},"
                f"&H90000000,{-int(layer['bold'])},0,0,0,100,100,0,0,1,"
                f"{layer['outline']},{layer['shadow']},{alignment},16,16,0,1"
            )
        tag = rf"{{\an{alignment}\pos({round(layer['x']*width)},{round(layer['y']*height)})}}"
        if kind in ("ja", "zh"):
            for start, end, text, seg_type in dialogue_intervals_typed(cues, kind):
                if not text or end // 10 <= start // 10:
                    continue
                is_lyric = lyric_enabled and seg_type == "lyric"
                out_text = (lyric_prefix + text) if (is_lyric and lyric_prefix and not text.startswith(lyric_prefix.strip())) else text
                events.append((start, end, index, lyric_style_name if is_lyric else style, tag + literal(out_text)))
        else:
            start, end, text = origin + layer["startMs"], origin + layer["endMs"], layer["text"].strip()
            if text and end // 10 > start // 10:
                events.append((start, end, (30 if kind == "card" else 0) + index, style, tag + literal(text)))
                if kind == "card":
                    cards.add((start, end))
    for start, end in cards:
        matte = rf"{{\an7\pos(0,0)\p1}}m 0 0 l {width} 0 {width} {height} 0 {height}"
        events.append((start, end, 20, "CardMatte", matte))
    event_header = "\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    lines = [f"Dialogue: {layer},{ass_time(start)},{ass_time(end)},{style},,0,0,0,,{text}"
             for start, end, layer, style, text in sorted(events)]
    return header + "\n".join(styles) + event_header + "\n".join(lines) + "\n"
