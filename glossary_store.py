"""Cross-project shared glossary library for subtitle and manga workbenches."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from glossary import glossary_tsv, local_correction, matching_terms, parse_glossary, series_terms
import subtitles


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def manga_term_hints(project: dict, terms: list[dict]) -> dict[str, dict]:
    """Compute per-region matched glossary terms and safe Japanese OCR fixes for a manga project."""
    if not terms:
        return {}
    hints: dict[str, dict] = {}
    for page_index, page in enumerate(project.get("pages", []), 1):
        for region in page.get("regions", []):
            ja = str(region.get("ja") or "")
            if not ja.strip():
                continue
            matched = matching_terms(terms, [{"ja": ja}])
            if not matched:
                continue
            corrected, changes = local_correction(ja, matched)
            key = f"{page_index}:{region.get('id', '')}"
            hints[key] = {
                "page_index": page_index,
                "region_id": region.get("id", ""),
                "source": ja,
                "suggested": corrected if changes else "",
                "terms": [{"ja": term["ja"], "zh": term["zh"]} for term in matched],
            }
    return hints


class GlossaryStore:
    """Disk-backed reusable glossary library shared by subtitle and manga projects."""

    def __init__(self, base_dir: Path):
        self.path = Path(base_dir).resolve() / ".glossary-library.json"

    def _read_raw(self) -> dict:
        if not self.path.is_file():
            return {"glossaries": {}}
        data = subtitles.read(self.path)
        if not isinstance(data, dict) or not isinstance(data.get("glossaries"), dict):
            return {"glossaries": {}}
        return data

    def _write_raw(self, data: dict) -> None:
        subtitles.save(self.path, data)

    def _serialize(self, entry: dict) -> dict:
        terms = entry.get("terms", [])
        return {
            "id": entry["id"],
            "name": entry["name"],
            "terms": terms,
            "tsv": glossary_tsv(terms) if terms else "",
            "count": len(terms),
            "updated_at": entry.get("updated_at", ""),
            "revision": subtitles.fingerprint(entry),
        }

    def list_payload(self) -> dict:
        raw = self._read_raw()
        items = [self._serialize(entry) for entry in raw["glossaries"].values()]
        items.sort(key=lambda item: (item["name"].casefold(), item["id"]))
        return {
            "revision": subtitles.fingerprint(raw),
            "glossaries": items,
        }

    def get(self, glossary_id: str) -> dict | None:
        raw = self._read_raw()
        entry = raw["glossaries"].get(glossary_id)
        return self._serialize(entry) if entry is not None else None

    def get_terms(self, glossary_id: str) -> list[dict]:
        entry = self.get(glossary_id)
        if entry is None:
            raise KeyError(glossary_id)
        return list(entry["terms"])

    def create(self, name: str, *, terms: list[dict] | None = None, tsv: str | None = None) -> dict:
        clean_name = " ".join(name.split())
        if not clean_name:
            raise ValueError("请输入术语库名称。")
        raw = self._read_raw()
        if any(item["name"].casefold() == clean_name.casefold() for item in raw["glossaries"].values()):
            raise ValueError("已存在同名术语库，请换一个名称。")
        parsed = self._validate_terms(terms=terms, tsv=tsv)
        glossary_id = uuid4().hex[:12]
        entry = {
            "id": glossary_id,
            "name": clean_name,
            "terms": parsed,
            "updated_at": _now_iso(),
        }
        raw["glossaries"][glossary_id] = entry
        self._write_raw(raw)
        return self._serialize(entry)

    def update(
        self,
        glossary_id: str,
        *,
        revision: str,
        name: str | None = None,
        terms: list[dict] | None = None,
        tsv: str | None = None,
    ) -> dict:
        raw = self._read_raw()
        existing = raw["glossaries"].get(glossary_id)
        if existing is None:
            raise KeyError(glossary_id)
        if subtitles.fingerprint(existing) != revision:
            raise PermissionError("术语库已在别处更新，请重新加载后再保存。")
        clean_name = " ".join((name if name is not None else existing["name"]).split())
        if not clean_name:
            raise ValueError("请输入术语库名称。")
        if any(
            key != glossary_id and item["name"].casefold() == clean_name.casefold()
            for key, item in raw["glossaries"].items()
        ):
            raise ValueError("已存在同名术语库，请换一个名称。")
        parsed = self._validate_terms(terms=terms, tsv=tsv) if (terms is not None or tsv is not None) else existing["terms"]
        updated = {
            "id": glossary_id,
            "name": clean_name,
            "terms": parsed,
            "updated_at": _now_iso(),
        }
        raw["glossaries"][glossary_id] = updated
        self._write_raw(raw)
        return self._serialize(updated)

    def delete(self, glossary_id: str) -> None:
        raw = self._read_raw()
        if glossary_id not in raw["glossaries"]:
            raise KeyError(glossary_id)
        del raw["glossaries"][glossary_id]
        self._write_raw(raw)

    @staticmethod
    def _validate_terms(*, terms: list[dict] | None, tsv: str | None) -> list[dict]:
        if tsv is not None:
            text = tsv.strip()
            if not text:
                return []
            return series_terms(parse_glossary(text))
        if not terms:
            return []
        return series_terms(terms)
