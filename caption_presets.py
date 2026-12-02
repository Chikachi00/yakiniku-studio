"""Cross-project caption style and member oshi-color preset library."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import caption_layout
import subtitles


MAX_PRESETS = 40


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sanitize_preset_layout(layout: dict) -> dict:
    """Keep reusable subtitle style layers (ja/zh), lyric_style, and speaker_colors."""
    if not isinstance(layout, dict):
        raise ValueError("预设样式格式无效。")
    raw_layers = layout.get("layers")
    if not isinstance(raw_layers, list):
        raise ValueError("预设样式缺少字幕层定义。")
    reusable_layers = [
        deepcopy(layer)
        for layer in raw_layers
        if isinstance(layer, dict) and layer.get("kind") in ("ja", "zh")
    ]
    if not reusable_layers:
        raise ValueError("企划预设至少需要保留一条日文或简中字幕层。")
    cleaned: dict = {
        "version": 1,
        "aspect": layout.get("aspect", 16 / 9),
        "layers": reusable_layers,
    }
    if layout.get("lyric_style") is not None:
        cleaned["lyric_style"] = deepcopy(layout["lyric_style"])
    if layout.get("speaker_colors") is not None:
        cleaned["speaker_colors"] = deepcopy(layout["speaker_colors"])
    return caption_layout.validate(cleaned, 3_600_000)


def apply_preset_to_layout(
    current_layout: dict | None,
    preset_layout: dict,
    *,
    audio_only: bool = False,
) -> dict:
    """Apply a preset's ja/zh layers, lyric_style, and speaker_colors while preserving timed note/card layers."""
    base = current_layout if isinstance(current_layout, dict) else (
        caption_layout.default_audio_layout() if audio_only else caption_layout.default_video_layout()
    )
    timed_layers = [
        deepcopy(layer)
        for layer in base.get("layers", [])
        if isinstance(layer, dict) and layer.get("kind") in ("note", "card")
    ]
    preset_tracks = [
        deepcopy(layer)
        for layer in preset_layout.get("layers", [])
        if isinstance(layer, dict) and layer.get("kind") in ("ja", "zh")
    ]
    merged_layers = (preset_tracks + timed_layers)[: caption_layout.MAX_LAYERS]
    result: dict = {
        "version": 1,
        "aspect": base.get("aspect", preset_layout.get("aspect", 16 / 9)),
        "layers": merged_layers,
    }
    if preset_layout.get("lyric_style") is not None:
        result["lyric_style"] = deepcopy(preset_layout["lyric_style"])
    if preset_layout.get("speaker_colors") is not None:
        result["speaker_colors"] = deepcopy(preset_layout["speaker_colors"])
    return result


class CaptionPresetStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _read_all(self) -> list[dict]:
        if not self.path.is_file():
            return []
        try:
            data = subtitles.read(self.path)
        except (OSError, ValueError):
            return []
        items = data.get("presets") if isinstance(data, dict) else None
        return [item for item in items if isinstance(item, dict) and item.get("id")] if isinstance(items, list) else []

    def _save_all(self, presets: list[dict]) -> None:
        subtitles.save(self.path, {"presets": presets})

    def list_presets(self) -> list[dict]:
        items = self._read_all()
        items.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
        return items

    def get(self, preset_id: str) -> dict | None:
        for item in self._read_all():
            if item["id"] == preset_id:
                return item
        return None

    def create(self, name: str, layout: dict) -> dict:
        clean_name = " ".join((name or "").split()).strip()
        if not 1 <= len(clean_name) <= 80:
            raise ValueError("预设名称需为 1–80 个字符。")
        items = self._read_all()
        if len(items) >= MAX_PRESETS:
            raise ValueError(f"最多保存 {MAX_PRESETS} 个样式预设，请先删除不再使用的预设。")
        if any(item["name"].casefold() == clean_name.casefold() for item in items):
            raise ValueError(f"已存在同名预设「{clean_name}」，请换一个名称。")
        cleaned = sanitize_preset_layout(layout)
        entry = {
            "id": uuid4().hex[:12],
            "name": clean_name,
            "layout": cleaned,
            "speaker_count": len(cleaned.get("speaker_colors") or {}),
            "updated_at": _now_iso(),
        }
        items.append(entry)
        self._save_all(items)
        return entry

    def update(self, preset_id: str, *, name: str | None = None, layout: dict | None = None) -> dict:
        items = self._read_all()
        target = next((item for item in items if item["id"] == preset_id), None)
        if target is None:
            raise KeyError(preset_id)
        if name is not None:
            clean_name = " ".join(name.split()).strip()
            if not 1 <= len(clean_name) <= 80:
                raise ValueError("预设名称需为 1–80 个字符。")
            if any(item["id"] != preset_id and item["name"].casefold() == clean_name.casefold() for item in items):
                raise ValueError(f"已存在同名预设「{clean_name}」，请换一个名称。")
            target["name"] = clean_name
        if layout is not None:
            cleaned = sanitize_preset_layout(layout)
            target["layout"] = cleaned
            target["speaker_count"] = len(cleaned.get("speaker_colors") or {})
        target["updated_at"] = _now_iso()
        self._save_all(items)
        return target

    def delete(self, preset_id: str) -> None:
        items = self._read_all()
        remaining = [item for item in items if item["id"] != preset_id]
        if len(remaining) == len(items):
            raise KeyError(preset_id)
        self._save_all(remaining)
