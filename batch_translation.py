"""Prepare and import resumable Japanese-to-Chinese translation batches."""

from contextlib import ExitStack, contextmanager
import json
import math
import os
from pathlib import Path
from random import uniform
from tempfile import TemporaryDirectory
from time import sleep
from types import SimpleNamespace

import cloud_translation
import gemini_api
import local_translation
import subtitle_repair
import subtitles
from glossary import matching_terms, parse_glossary, read_glossary


CUE_FIELDS = ("id", "start_ms", "end_ms", "ja")
DEFAULT_MODEL = "gemini-4-hydrogen"
PROMPT_VERSION = 1
TRANSLATION_SCHEMA = {
    "type": "object",
    "properties": {"cues": {"type": "array", "items": {
        "type": "object",
        "properties": {key: {"type": "string"} for key in ("id", "zh", "note")},
        "required": ["id", "zh", "note"],
    }}},
    "required": ["cues"],
}


@contextmanager
def lock_run(directory):
    # The OS releases the lock on exit, including a terminated run.
    with (directory / ".lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("This batch run is already open in another process.") from exc
        yield


def select_cues(source, cues, start, duration):
    if ((start is not None and (not math.isfinite(start) or start < 0)) or
            (duration is not None and (not math.isfinite(duration) or duration <= 0))):
        raise ValueError("Choose a finite start and positive duration.")
    source_start = source["start_ms"]
    source_end = source_start + source["duration_ms"]
    if start is not None and start >= source_end / 1000:
        raise ValueError("The selected range lies outside this subtitle project.")
    start = source_start if start is None else round(start * 1000)
    end = source_end if duration is None else start + round(min(duration, (source_end - start) / 1000) * 1000)
    start = max(start, source_start)
    if start >= end:
        raise ValueError("The selected range lies outside this subtitle project.")
    selected = [cue for cue in cues if cue["start_ms"] < end and cue["end_ms"] > start]
    if not selected:
        raise ValueError("The selected range has no subtitles.")
    # Preserve the complete times of lines that cross the selection boundary.
    return selected, min(start, selected[0]["start_ms"]), max(end, max(cue["end_ms"] for cue in selected))


def request_batches(cues, glossary, batch_size):
    pending = [index for index, cue in enumerate(cues) if not cue["zh"].strip()]
    scope = [
        {
            **{key: row[key] for key in CUE_FIELDS},
            **({"segment_type": "lyric"} if row.get("segment_type") == "lyric" else {}),
        }
        for row in cues
    ]
    for start in range(0, len(pending), batch_size):
        indexes = pending[start:start+batch_size]
        targets = set(indexes)
        nearby = {near for index in indexes for near in range(max(0, index-2), min(len(scope), index+3))}
        payload = {
            "cues": [scope[index] for index in indexes],
            "context": [scope[index] for index in sorted(nearby - targets)],
            "glossary": matching_terms(glossary, [scope[index] for index in sorted(nearby)]),
        }
        yield dict(payload, request_id=subtitles.fingerprint(payload))


def validate_reply(reply, request):
    if not isinstance(reply, dict) or reply.get("request_id") != request["request_id"]:
        raise ValueError("The response does not match this batch's request_id.")
    rows = reply.get("cues")
    ids = [row["id"] for row in request["cues"]]
    if not isinstance(rows, list) or len(rows) != len(ids):
        raise ValueError("The response is missing cues or has extra cues.")
    expected = set(ids)
    by_id = {}
    for item in rows:
        if not isinstance(item, dict) or set(item) - {"id", "zh", "note"}:
            raise ValueError("A response cue may contain only id, zh and note. Timing comes from the source.")
        cue_id, zh, note = item.get("id"), item.get("zh"), item.get("note", "")
        if not isinstance(cue_id, str) or cue_id not in expected or cue_id in by_id:
            raise ValueError("Unknown or duplicate cue ID.")
        if not isinstance(zh, str) or not 0 < len(zh.strip()) <= 4000 or len(zh.strip().splitlines()) != 1:
            raise ValueError(f"Invalid or empty Chinese translation for {cue_id}.")
        if not isinstance(note, str) or len(note) > 4000:
            raise ValueError(f"Invalid translation note for {cue_id}.")
        by_id[cue_id] = dict(id=cue_id, zh=zh.strip(), note=note.strip())
    return [by_id[cue_id] for cue_id in ids]


def translate_with_gemini(model, request, key):
    context = {field: request[field] for field in ("cues", "context", "glossary")}
    prompt = (
        "把 cues 中每条日语生放送字幕译成自然简体中文。保留每条 ID，不得合并或拆分。"
        "context 只供理解上下文，glossary 是本节目的词表。只返回 cues，"
        "每项包含 id、zh、note，不输出时间码。听写或术语有疑点时保守翻译，并在 note 说明。"
        "没有需要说明的疑点时 note 留空。\n\n" + json.dumps(context, ensure_ascii=False)
    )
    inputs = [{"type": "text", "text": prompt}]
    for attempt in range(3):
        try:
            reply = gemini_api.request_json(model, inputs, TRANSLATION_SCHEMA, key)
            return dict(reply, request_id=request["request_id"])
        except gemini_api.GeminiRequestError as error:
            if error.status not in (502, 503, 504):
                raise
            if error.retry_after is not None and error.retry_after > 10:
                raise ValueError(f"{error} Retry after at least {error.retry_after} seconds.") from error
            if attempt == 2:
                raise
            delay = max(2 ** attempt, error.retry_after or 0) + uniform(0, 0.25)
            print(f"Gemini HTTP {error.status}. Retrying this batch in {delay:.1f} s.", flush=True)
            sleep(delay)


def export_translation(directory, source, selected, existing, translated, start, end):
    destination = directory / "translated"
    if destination.exists():
        if not all((destination / name).is_file() for name in
                   ("source.ja.json", "translation.json", "ja-zh.srt", "ja-zh.ass")):
            raise ValueError("The translated output directory is incomplete. Choose another run directory.")
        return destination
    notes = {cue["id"]: cue.get("note", "") for cue in existing["cues"] + existing.get("insertions", [])}
    rows = [{key: value for key, value in cue.items() if key not in ("zh", "note")} for cue in selected]
    excerpt = dict(source, cues=rows, start_ms=start, duration_ms=end-start)
    edits = []
    for cue in selected:
        cue_id = cue["id"]
        reply = translated.get(cue_id, {})
        note = "\n".join(dict.fromkeys(filter(None, (notes[cue_id], reply.get("note")))))
        edits.append(dict(
            id=cue_id, ja_edit="", zh=cue["zh"] or reply.get("zh", ""), note=note,
            **({"segment_type": "lyric"} if cue.get("segment_type") == "lyric" else {}),
        ))
    resolved = {cue["id"] for cue in selected}.intersection(existing.get("web_resolved", []))
    with TemporaryDirectory(prefix="export-", dir=directory) as scratch:
        draft = Path(scratch) / "translated"
        subtitles.save(draft / "source.ja.json", excerpt)
        subtitles.write(draft / "source.ja.srt", subtitles.srt(rows, lambda row: row["ja"]))
        subtitles.save(draft / "translation.json", dict(source_hash=subtitles.fingerprint(excerpt),
                                                       cues=edits, web_resolved=sorted(resolved)))
        subtitles.export(SimpleNamespace(out=draft))
        draft.rename(destination)
    return destination


def run(args):
    folder = args.out.resolve()
    directory = args.run.resolve()
    if directory == folder or directory in folder.parents:
        raise ValueError("Choose a run directory separate from the source project.")
    if args.responses is not None and not args.responses.is_dir():
        raise ValueError("The responses folder does not exist.")
    source = subtitles.read(folder / "source.ja.json")
    rows, edits = subtitles.load_project(folder)
    if subtitles.fingerprint(source) != edits["source_hash"]:
        raise ValueError("The source changed while preparing the batch. Reopen the current project.")
    glossary = parse_glossary(read_glossary(args.glossary)) if args.glossary else []
    repair = getattr(args, "repair", False)
    if repair:
        report = subtitles.read(folder / "gap-review/candidates.json")
        edits = subtitle_repair.repaired_edits(rows, edits, subtitles.merged_cues(rows, edits, require_chinese=False),
                                              report, glossary)
    selected, start, end = select_cues(source, subtitles.merged_cues(rows, edits, require_chinese=False),
                                       args.start, args.duration)
    scene = getattr(args, "scene", None) or source.get("scene", "livestream")
    requests = list(request_batches(selected, glossary, args.batch_size))
    manifest = dict(schema=1, source_hash=edits["source_hash"], edit_hash=subtitles.fingerprint(edits),
                    start_ms=start, end_ms=end, batch_size=args.batch_size, cue_count=len(selected),
                    batches=[request["request_id"] for request in requests])
    if repair:
        manifest["repair"] = True
    gemini_model = getattr(args, "gemini", None)
    if gemini_model is not None and not gemini_model.strip():
        raise ValueError("Choose a valid Gemini model name.")
    if gemini_model:
        manifest["provider"] = dict(name="gemini", model=gemini_model, prompt_version=PROMPT_VERSION)
    local_model = getattr(args, "local_model", None)
    if local_model is not None:
        if args.llama_server is None:
            raise ValueError("--local-model requires --llama-server.")
        manifest["provider"] = dict(name="hy-mt", sha256=local_translation.model_identity(local_model),
                                    gpu_layers=args.gpu_layers, prompt_version=local_translation.PROMPT_VERSION)
        if repair:
            manifest["provider"]["glossary_retry"] = 1
    cloud_config_path = getattr(args, "cloud_config", None)
    cloud_cfg = None
    if cloud_config_path is not None:
        cloud_cfg = cloud_translation.validate_config(subtitles.read(cloud_config_path))
        manifest["provider"] = dict(
            name=f"cloud:{cloud_cfg['provider']}",
            base_url=cloud_cfg["base_url"],
            model=cloud_cfg["model"],
            prompt_version=cloud_translation.PROMPT_VERSION,
        )

    directory.mkdir(parents=True, exist_ok=True)
    with lock_run(directory), ExitStack() as processes:
        plan = directory / "run.json"
        if plan.is_file():
            if subtitles.read(plan) != manifest:
                raise ValueError("Source, edits or batch options (including the provider) changed. Choose a new run directory.")
        elif any(path.name != ".lock" for path in directory.iterdir()):
            raise ValueError("Choose a new or empty run directory.")
        else:
            subtitles.save(plan, manifest)
        if repair and not (directory / "repaired-edits.json").is_file():
            subtitles.save(directory / "repaired-edits.json", edits)
        batches = [(f"{number:04}.json", request) for number, request in enumerate(requests, 1)]
        for name, request in batches:
            request_path = directory / "requests" / name
            if not request_path.is_file() or subtitles.read(request_path) != request:
                subtitles.save(request_path, request)
        translated, completed = {}, 0
        key = None
        local_complete = None
        for name, request in batches:
            checkpoint = directory / "accepted" / name
            response = args.responses / name if args.responses is not None else None
            try:
                if checkpoint.is_file():
                    accepted = validate_reply(subtitles.read(checkpoint), request)
                else:
                    if gemini_model:
                        key = key or gemini_api.configured_key()
                        reply = translate_with_gemini(gemini_model, request, key)
                    elif local_model is not None:
                        if local_complete is None:
                            local_complete = processes.enter_context(local_translation.server(
                                args.llama_server, local_model, args.gpu_layers))
                        reply = local_translation.translate(local_complete, request, enforce_terms=repair, scene=scene)
                    elif cloud_cfg is not None:
                        reply = cloud_translation.translate_batch(cloud_cfg, request, kind="subtitle", scene=scene)
                    elif response is not None and response.is_file():
                        reply = subtitles.read(response)
                    else:
                        continue
                    accepted = validate_reply(reply, request)
                    subtitles.save(checkpoint, dict(request_id=request["request_id"], cues=accepted))
            except (ValueError, RuntimeError, OSError) as error:
                raise ValueError(f"Batch {name} could not be accepted: {error} "
                                 "Run the same command to resume saved batches.") from error
            translated.update((cue["id"], cue) for cue in accepted)
            completed += 1
        print(f"Translation batches: {completed}/{len(requests)} complete ({len(selected)} subtitles).", flush=True)
        if completed == len(requests):
            print(export_translation(directory, source, selected, edits, translated, start, end))
