"""HTTP routes for shared glossaries, project glossary binding, and caption presets."""
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

import live_scene
import subtitles


class GlossaryEntry(BaseModel):
    ja: str = Field(min_length=1, max_length=120)
    zh: str = Field(min_length=1, max_length=120)
    aliases: list[str] = Field(default_factory=list, max_length=12)


class SharedGlossaryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    terms: list[GlossaryEntry] | None = Field(default=None, max_length=80)
    tsv: str | None = Field(default=None, max_length=24000)


class SharedGlossaryUpdate(BaseModel):
    revision: str = Field(min_length=1, max_length=128)
    name: str | None = Field(default=None, min_length=1, max_length=80)
    terms: list[GlossaryEntry] | None = Field(default=None, max_length=80)
    tsv: str | None = Field(default=None, max_length=24000)


class ProjectGlossariesRequest(BaseModel):
    glossary_ids: list[str] = Field(default_factory=list, max_length=12)


class CaptionPresetPayload(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    layout: dict


def register_glossary_presets_routes(
    app,
    *,
    lock,
    glossary_store,
    preset_store,
    get_project,
    load_editing,
    term_hints,
):
    router = APIRouter()

    @router.get("/api/glossaries")
    def list_shared_glossaries():
        with lock:
            return {
                **glossary_store.list_payload(),
                "builtin_glossaries": live_scene.builtin_glossaries_payload(),
            }

    @router.put("/api/projects/{project}/glossaries")
    def update_project_glossaries(project: str, body: ProjectGlossariesRequest):
        with lock:
            path = get_project(project)
            selected_gids = list(dict.fromkeys(g for g in body.glossary_ids if g))
            for gid in selected_gids:
                if glossary_store.get(gid) is None:
                    raise HTTPException(404, "找不到所选的通用术语库。")
            marker = path / ".project-glossary.json"
            if selected_gids:
                subtitles.save(marker, {
                    "glossary_id": selected_gids[0],
                    "glossary_ids": selected_gids,
                })
            else:
                marker.unlink(missing_ok=True)
            rows, edits = load_editing(path)
            merged = subtitles.merged_cues(rows, edits, require_chinese=False)
            return {
                "glossary_ids": selected_gids,
                "term_hints": term_hints(path, merged),
            }

    @router.post("/api/glossaries", status_code=201)
    def create_shared_glossary(body: SharedGlossaryCreate):
        with lock:
            try:
                terms = [entry.model_dump() for entry in body.terms] if body.terms is not None else None
                return glossary_store.create(body.name, terms=terms, tsv=body.tsv)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error

    @router.put("/api/glossaries/{glossary_id}")
    def update_shared_glossary(glossary_id: str, body: SharedGlossaryUpdate):
        with lock:
            try:
                terms = [entry.model_dump() for entry in body.terms] if body.terms is not None else None
                return glossary_store.update(
                    glossary_id,
                    revision=body.revision,
                    name=body.name,
                    terms=terms,
                    tsv=body.tsv,
                )
            except KeyError as error:
                raise HTTPException(404, "找不到该术语库。") from error
            except PermissionError as error:
                raise HTTPException(409, str(error)) from error
            except ValueError as error:
                raise HTTPException(422, str(error)) from error

    @router.delete("/api/glossaries/{glossary_id}", status_code=204)
    def delete_shared_glossary(glossary_id: str):
        with lock:
            try:
                glossary_store.delete(glossary_id)
            except KeyError as error:
                raise HTTPException(404, "找不到该术语库。") from error
            return Response(status_code=204)

    @router.get("/api/caption-presets")
    def list_caption_presets():
        with lock:
            return {"presets": preset_store.list_presets()}

    @router.post("/api/caption-presets", status_code=201)
    def create_caption_preset(body: CaptionPresetPayload):
        with lock:
            try:
                return preset_store.create(body.name, body.layout)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error

    @router.put("/api/caption-presets/{preset_id}")
    def update_caption_preset(preset_id: str, body: CaptionPresetPayload):
        with lock:
            try:
                return preset_store.update(preset_id, name=body.name, layout=body.layout)
            except KeyError as error:
                raise HTTPException(404, "找不到该样式预设。") from error
            except ValueError as error:
                raise HTTPException(422, str(error)) from error

    @router.delete("/api/caption-presets/{preset_id}", status_code=204)
    def delete_caption_preset(preset_id: str):
        with lock:
            try:
                preset_store.delete(preset_id)
            except KeyError as error:
                raise HTTPException(404, "找不到该样式预设。") from error
            return Response(status_code=204)

    app.include_router(router)
