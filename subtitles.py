"""Build editable Japanese, Chinese and bilingual subtitles on the original timeline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.request
import wave

import gemini_audio
import live_scene
import vocal_separation
from gemini_api import configured_key
from glossary import local_correction, matching_terms, normalized, parse_glossary, read_glossary, recognition_prompt


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w",
                                     encoding="utf-8", newline="\n") as fp:
        fp.write(content)
    os.replace(fp.name, path)


def save(path, data):
    write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def stamp(ms):
    seconds, millis = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def srt(rows, lines):
    return "\n".join(f"{n}\n{stamp(r['start_ms'])} --> {stamp(r['end_ms'])}\n{lines(r)}\n"
                     for n, r in enumerate(rows, 1))


def validate(rows):
    if not rows:
        raise ValueError("No speech cues found")
    seen = set()
    prev = -1
    for r in rows:
        if (r["id"] in seen or not r["ja"].strip() or
                not 0 <= r["start_ms"] < r["end_ms"] or r["start_ms"] < prev):
            raise ValueError(f"Invalid source cue: {r}")
        seen.add(r["id"])
        prev = r["start_ms"]


SAMPLE_RATE = 16000
LONG_AUDIO_SECONDS = 1800
TRANSCRIPTION_BLOCK_SECONDS = 300


def extract_audio(video, ffmpeg, track, start, duration, wav):
    command = [ffmpeg, "-nostdin", "-loglevel", "error", "-ss", str(start),
               "-i", str(video), "-map", f"0:a:{track}"]
    if duration is not None:
        command += ["-t", str(duration)]
    subprocess.run(command + ["-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(wav)],
                   check=True)


def read_audio(video, ffmpeg, track, start, duration):
    import numpy as np

    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "speech.wav"
        extract_audio(video, ffmpeg, track, start, duration, wav)
        with wave.open(str(wav), "rb") as pcm:
            return np.frombuffer(pcm.readframes(pcm.getnframes()), dtype="<i2").astype("float32") / 32768


def gemini_audio_review(a):
    if (not math.isfinite(a.start) or a.start < 0 or not math.isfinite(a.duration)
            or not 0 < a.duration <= gemini_audio.MAX_CLIP_SECONDS or a.track < 0):
        raise ValueError(f"Choose a valid audio track and a clip of at most {gemini_audio.MAX_CLIP_SECONDS} seconds.")
    key = configured_key()

    clip_start_ms = round(a.start * 1000)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "speech.wav"
        extract_audio(a.media, a.ffmpeg, a.track, clip_start_ms / 1000, a.duration, wav)
        with wave.open(str(wav), "rb") as pcm:
            duration_ms = round(pcm.getnframes() * 1000 / pcm.getframerate())
        if duration_ms <= 0:
            raise ValueError("The selected range has no audio samples.")
        segments = gemini_audio.review_clip(wav.read_bytes(), duration_ms, a.model, key)

    cues = gemini_audio.on_media_timeline(segments, clip_start_ms, duration_ms)
    result = dict(schema=1, model=a.model, media=a.media.name, audio_track=a.track,
                  start_ms=clip_start_ms, duration_ms=duration_ms, cues=cues)
    destination = a.out / f"gemini-audio-{a.track}-{clip_start_ms}-{duration_ms}.json"
    save(destination, result)
    print(destination)


SEAM_PUNCT = re.compile(r"[\s、「」『』]+")
SEAM_WORD_TOLERANCE_MS = 300


def _seam_norm(text):
    text = re.sub(r"^\s*[-―—]\s*", "", normalized(text))
    return SEAM_PUNCT.sub("", text).rstrip("。.!！")


def _seam_words(row):
    return [word for word in row.get("words", []) if _seam_norm(word["text"])]


def _seam_word_text(words):
    return _seam_norm("".join(word["text"] for word in words))


def _same_seam_span(start, end, other_start, other_end):
    return (abs(start - other_start) <= SEAM_WORD_TOLERANCE_MS
            and abs(end - other_end) <= SEAM_WORD_TOLERANCE_MS
            and 2 * (min(end, other_end) - max(start, other_start)) >= max(end - start, other_end - other_start))


def _matching_seam_words(words, text, start, end):
    for first, word in enumerate(words):
        if abs(word["start_ms"] - start) > SEAM_WORD_TOLERANCE_MS:
            continue
        for last in range(first, len(words)):
            if words[last]["end_ms"] > end + SEAM_WORD_TOLERANCE_MS:
                break
            if (_same_seam_span(start, end, word["start_ms"], words[last]["end_ms"])
                    and _seam_word_text(words[first:last+1]) == text):
                return True
    return False


def _merge_seam_overlap(previous, row):
    """Drop only identical speech covering the same time, or trim its confirmed prefix."""
    prior, text = _seam_norm(previous["ja"]), _seam_norm(row["ja"])
    if prior and prior == text and _same_seam_span(
            previous["start_ms"], previous["end_ms"], row["start_ms"], row["end_ms"]):
        return None
    previous_words, words = _seam_words(previous), _seam_words(row)
    if (not words or not previous_words or _seam_word_text(words) != text
            or _seam_word_text(previous_words) != prior):
        return row
    if len(text) >= 3 and _matching_seam_words(previous_words, text, words[0]["start_ms"], words[-1]["end_ms"]):
        return None
    cut = previous["end_ms"]
    for count in range(len(words) - 1, 0, -1):
        prefix = _seam_word_text(words[:count])
        start, end = words[0]["start_ms"], words[count - 1]["end_ms"]
        if (len(prefix) >= 2 and prior.endswith(prefix) and start < cut
                and abs(end - cut) <= SEAM_WORD_TOLERANCE_MS
                and _matching_seam_words(previous_words, prefix, start, end)):
            # Keep every unmatched word, including any that start before the preceding cue ends.
            rest = row["words"][row["words"].index(words[count]):]
            return dict(row, start_ms=rest[0]["start_ms"], ja="".join(word["text"] for word in rest).strip(), words=rest)
    return row


def dedupe_chunk_cues(rows):
    """Reconcile adjacent ASR chunks and discard transient chunk provenance on export."""
    ordered = sorted(rows, key=lambda row: (row["start_ms"], row["end_ms"]))
    kept = []
    active = []
    for raw in ordered:
        row = dict(raw)
        active = [prev for prev in active if prev["end_ms"] > row["start_ms"]]
        chunk = row.get("_chunk")
        if chunk is not None:
            for prev in reversed(active):
                if prev.get("_chunk") in (chunk - 1, chunk + 1) and prev["end_ms"] > row["start_ms"]:
                    row = _merge_seam_overlap(prev, row)
                    if row is None:
                        break
        if row is not None:
            kept.append(row)
            active.append(row)
    kept.sort(key=lambda row: (row["start_ms"], row["end_ms"]))
    for index, row in enumerate(kept, 1):
        row.pop("_chunk", None)
        row["id"] = f"u{index:04}"
    return kept


def _chunk_checkpoint_manifest(a, offset, prompt):
    manifest = dict(
        schema=1,
        media=a.video.name,
        media_size=a.video.stat().st_size,
        audio_track=a.track,
        start_ms=offset,
        duration=a.duration,
        model=Path(a.model).name,
        prompt=prompt,
        word_timestamps=bool(a.word_timestamps),
        block_seconds=TRANSCRIPTION_BLOCK_SECONDS,
    )
    vsep_model = getattr(a, "vocal_sep_model", None)
    if vsep_model is not None:
        manifest["vocal_sep"] = Path(vsep_model).name
    return manifest


def transcribe(a):
    from faster_whisper import WhisperModel
    # The output directory identifies a specific ASR run. Protect the source and edits.
    a.out.mkdir(parents=True, exist_ok=True)
    if any(a.out.iterdir()):
        raise ValueError("Choose an empty output directory for a new transcription")
    if not math.isfinite(a.start) or a.start < 0 or (a.duration is not None and
            (not math.isfinite(a.duration) or a.duration <= 0)):
        raise ValueError("Invalid time range")
    offset = round(a.start * 1000)
    terms = parse_glossary(read_glossary(a.glossary)) if getattr(a, "glossary", None) else []
    prompt = " ".join(filter(None, [a.prompt, recognition_prompt(terms)]))
    long_audio = a.duration is not None and a.duration > LONG_AUDIO_SECONDS
    starts = list(range(0, math.ceil(a.duration), TRANSCRIPTION_BLOCK_SECONDS)) if long_audio else [0]
    checkpoint_dir = getattr(a, "checkpoint_dir", None)
    if checkpoint_dir is not None:
        checkpoint_dir = Path(checkpoint_dir)
        checkpoint_dir.mkdir(parents=True, exist_ok=True)
        manifest = _chunk_checkpoint_manifest(a, offset, prompt)
        manifest_path = checkpoint_dir / "manifest.json"
        if manifest_path.is_file():
            existing_manifest = read(manifest_path)
            if existing_manifest != manifest:
                raise ValueError("Transcription checkpoint directory does not match this request")
        else:
            save(manifest_path, manifest)

    vsep_model = getattr(a, "vocal_sep_model", None)
    if vsep_model is not None:
        vsep_model = Path(vsep_model)
        if not vsep_model.is_file():
            raise ValueError(f"Vocal separation model not found: {vsep_model}")

    model = None
    vsep_session = None
    rows = []
    duration_ms = 0
    for chunk_index, first in enumerate(starts):
        chunk_file = checkpoint_dir / f"chunk-{chunk_index:04d}-{first}.json" if checkpoint_dir is not None else None
        if chunk_file is not None and chunk_file.is_file():
            cached = read(chunk_file)
            if cached.get("first") == first and isinstance(cached.get("cues"), list):
                duration_ms = max(duration_ms, int(cached.get("duration_ms", 0)))
                rows.extend(dict(row, _chunk=chunk_index) if long_audio else row for row in cached["cues"])
                continue
        last = min(first + TRANSCRIPTION_BLOCK_SECONDS, a.duration) if long_audio else a.duration
        left = max(0, first - 3) if long_audio else 0
        right = min(a.duration, last + 3) if long_audio else last
        if vsep_model is not None:
            if vsep_session is None:
                vsep_session = vocal_separation.create_session(vsep_model, threads=a.threads)
            samples = vocal_separation.separate_samples_16k(
                a.ffmpeg, a.video, a.track, a.start + left, None if right is None else right - left,
                vsep_model, session=vsep_session, threads=a.threads,
            )
        else:
            samples = read_audio(a.video, a.ffmpeg, a.track, a.start + left, None if right is None else right - left)
        if not samples.size:
            if chunk_file is not None:
                save(chunk_file, dict(first=first, last=last, duration_ms=0, cues=[]))
            continue
        if model is None:
            model = WhisperModel(a.model, device=a.device,
                                 compute_type="int8" if a.device == "cpu" else "int8_float16",
                                 cpu_threads=a.threads)
        block_offset = offset + round(left * 1000)
        scene = live_scene.normalize_scene(getattr(a, "scene", "livestream"))
        transcribe_kwargs = dict(
            language="ja", task="transcribe", beam_size=5,
            vad_filter=True, word_timestamps=a.word_timestamps,
            condition_on_previous_text=False, initial_prompt=prompt,
        )
        if scene == "live":
            # Silero VAD collapses continuous Live backing tracks into giant segments; disable VAD and
            # rely on Whisper's native segmentation + live_scene.is_live_hallucination() filtering.
            transcribe_kwargs["vad_filter"] = False
        segments, info = model.transcribe(samples, **transcribe_kwargs)
        chunk_duration_ms = round((left + info.duration) * 1000)
        duration_ms = max(duration_ms, chunk_duration_ms)
        chunk_rows = []
        for seg in segments:
            text_clean = seg.text.strip()
            if not text_clean or (long_audio and not first <= left + (seg.start + seg.end) / 2 < last):
                continue
            if scene == "live" and live_scene.is_live_hallucination(
                text_clean,
                avg_logprob=getattr(seg, "avg_logprob", 0.0),
                no_speech_prob=getattr(seg, "no_speech_prob", 0.0),
            ):
                continue
            chunk_rows.append(dict(id=f"u{len(rows)+len(chunk_rows)+1:04}", start_ms=block_offset+round(seg.start*1000),
                                   end_ms=block_offset+round(seg.end*1000), ja=text_clean,
                                   avg_logprob=seg.avg_logprob, no_speech_prob=seg.no_speech_prob,
                                   words=[dict(text=w.word, start_ms=block_offset+round(w.start*1000),
                                               end_ms=block_offset+round(w.end*1000)) for w in seg.words or []]))
        if chunk_file is not None:
            save(chunk_file, dict(first=first, last=last, duration_ms=chunk_duration_ms, cues=chunk_rows))
        rows.extend(dict(row, _chunk=chunk_index) if long_audio else row for row in chunk_rows)
    if long_audio:
        rows = dedupe_chunk_cues(rows)
    validate(rows)
    source = dict(schema=1, media=a.video.name, media_size=a.video.stat().st_size,
                  audio_track=a.track, start_ms=offset, duration_ms=duration_ms,
                  model=Path(a.model).name, language="ja", prompt=prompt, cues=rows)
    if live_scene.normalize_scene(getattr(a, "scene", "livestream")) == "live":
        source["scene"] = "live"
    if vsep_model is not None:
        source["vocal_separated"] = True
    if getattr(a, "media_id", None):
        source["media_id"] = a.media_id
    save(a.out / "source.ja.json", source)
    write(a.out / "source.ja.srt", srt(rows, lambda r: r["ja"]))
    save(a.out / "translation.json", dict(source_hash=fingerprint(source), cues=[
        dict(id=r["id"], ja_edit="", zh="", note="") for r in rows]))


def load_project(folder):
    source = read(folder / "source.ja.json")
    rows = source["cues"]
    validate(rows)
    edits = read(folder / "translation.json")
    ids = [r["id"] for r in edits["cues"]]
    if edits["source_hash"] != fingerprint(source) or ids != [r["id"] for r in rows]:
        raise ValueError("Translation does not match the source / cue IDs")
    return rows, edits


def translate(a):
    rows, edits = load_project(a.out)
    token = os.environ["DASHSCOPE_API_KEY"]
    terms = a.glossary.read_text(encoding="utf-8-sig") if a.glossary else ""
    for i in range(0, len(rows), 10):
        block = edits["cues"][i:i+10]
        targets = [r["id"] for r in block if not r["zh"].strip()]
        if not targets:
            continue
        context = [dict(id=rows[j]["id"], ja=edits["cues"][j]["ja_edit"] or rows[j]["ja"])
                   for j in range(max(0, i-2), min(i+12, len(rows)))]
        body = dict(model="qwen-plus", enable_thinking=False, response_format={"type":"json_object"},
                    messages=[dict(role="system", content="把 targets 对应的日语对白翻成自然简中。有疑义保留在 note，避免补剧情。返回 JSON 对象，cues 为含 id、zh、note 的数组。"),
                              dict(role="user", content=json.dumps(dict(targets=targets, context=context,
                                   glossary=terms), ensure_ascii=False))])
        req = urllib.request.Request("https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
                    data=json.dumps(body).encode(), headers={"Authorization": "Bearer "+token,
                    "Content-Type":"application/json"})
        with urllib.request.urlopen(req, timeout=90) as response:
            content = json.load(response)["choices"][0]["message"]["content"]
        result = json.loads(content)["cues"]
        by_id = {r["id"]: r for r in result}
        if len(result) != len(targets) or set(by_id) != set(targets):
            raise ValueError("Model returned missing or duplicate cue IDs. Rerun to resume.")
        for key in targets:
            if not isinstance(by_id[key]["zh"], str) or not by_id[key]["zh"].strip():
                raise ValueError(f"Missing translation for {key}")
        for r in block:
            if r["id"] in by_id:
                answer = by_id[r["id"]]
                r.update(zh=answer["zh"].strip(), note=answer.get("note", ""))
        save(a.out / "translation.json", edits)


def merged_cues(rows, edits, *, require_chinese=True):
    deleted = set(edits.get("deleted", []))
    merged = []
    for r, edit in zip(rows, edits["cues"]):
        if r["id"] in deleted:
            continue
        cue = dict(r, ja=edit["ja_edit"].strip() or r["ja"], zh=edit["zh"].strip(),
                   start_ms=edit.get("start_ms", r["start_ms"]), end_ms=edit.get("end_ms", r["end_ms"]))
        if edit.get("speaker"):
            cue["speaker"] = edit["speaker"]
        if edit.get("segment_type") == "lyric":
            cue["segment_type"] = "lyric"
        merged.append(cue)
    for item in edits.get("insertions", []):
        if item["id"] not in deleted:
            merged.append(dict(item))
    merged.sort(key=lambda r: r["start_ms"])
    validate(merged)
    if require_chinese:
        for row in merged:
            if not row["zh"].strip():
                raise ValueError(f"Missing Chinese text: {row['id']}")
    return merged


def find_gaps(rows, minimum_ms, *, start_ms=None, end_ms=None):
    covered_end = start_ms if start_ms is not None else rows[0]["start_ms"]
    previous = None
    gaps = []
    for cue in rows:
        if cue["start_ms"] - covered_end >= minimum_ms:
            gaps.append(dict(start_ms=covered_end, end_ms=cue["start_ms"], after=previous, before=cue["id"]))
        if cue["end_ms"] > covered_end:
            covered_end, previous = cue["end_ms"], cue["id"]
    if end_ms is not None and end_ms - covered_end >= minimum_ms:
        gaps.append(dict(start_ms=covered_end, end_ms=end_ms, after=previous, before=None))
    return gaps


SHORT_GAP_MS = 400
LONG_CUE_MS = 6000


def short_review_windows(cues, start_ms, end_ms, minimum_gap_ms):
    windows = [dict(gap, kind="short-gap")
               for gap in find_gaps(cues, SHORT_GAP_MS, start_ms=start_ms, end_ms=end_ms)
               if gap["end_ms"] - gap["start_ms"] < minimum_gap_ms]
    for cue in cues:
        first, last = cue["start_ms"], cue["end_ms"]
        if last - first < LONG_CUE_MS:
            continue
        words = sorted((word for word in cue.get("words", [])
                        if first <= word["start_ms"] < word["end_ms"] <= last),
                       key=lambda word: word["start_ms"])
        if len(words) < 2:
            continue
        # Word-level holes inside the current cue may contain a short turn from another speaker.
        end = words[0]["end_ms"]
        for word in words[1:]:
            if SHORT_GAP_MS <= word["start_ms"] - end < minimum_gap_ms:
                windows.append(dict(start_ms=end, end_ms=word["start_ms"], kind="in-cue", cue_id=cue["id"]))
            end = max(end, word["end_ms"])
    return sorted(windows, key=lambda window: window["start_ms"])


def speech_in_window(spans, left, right, *, margin=70):
    # Ignore residual audio at both boundaries when judging isolated short cues.
    center_left, center_right = left + margin, right - margin
    return sum(max(0, min(stop, center_right) - max(start, center_left)) for start, stop in spans)


def plausible_short_text(text, duration_ms):
    japanese_chars = sum("\u3040" <= char <= "\u30ff" or "\u3400" <= char <= "\u9fff" for char in text)
    return 0 < japanese_chars * 1000 <= duration_ms * 15


def recheck_gaps(a):
    if not math.isfinite(a.min_gap) or a.min_gap < 0.1:
        raise ValueError("--min-gap must be at least 0.1 seconds")
    rows, edits = load_project(a.out)
    source = read(a.out / "source.ja.json")
    if a.video.name != source["media"] or a.video.stat().st_size != source["media_size"]:
        raise ValueError("Video name or size does not match source.ja.json")
    start_ms = source["start_ms"]
    end_ms = start_ms + source["duration_ms"]
    merged = merged_cues(rows, edits, require_chinese=False)
    minimum_gap_ms = round(a.min_gap * 1000)
    gaps = find_gaps(merged, minimum_gap_ms, start_ms=start_ms, end_ms=end_ms)
    check_short = getattr(a, "short_gaps", False)
    overlap_model = getattr(a, "overlap_model", None)
    confirm_model = getattr(a, "confirm_model", None)
    glossary = parse_glossary(read_glossary(a.glossary)) if getattr(a, "glossary", None) else []
    by_id = {cue["id"]: cue for cue in merged} if glossary else {}
    short_windows = short_review_windows(merged, start_ms, end_ms, minimum_gap_ms) if check_short else []
    if short_windows or overlap_model or (gaps and confirm_model):
        excerpt = read_audio(a.video, a.ffmpeg, source["audio_track"], start_ms / 1000, (end_ms - start_ms) / 1000)
    spans = []
    if short_windows or (gaps and confirm_model):
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        options = VadOptions(threshold=0.5, min_speech_duration_ms=120, min_silence_duration_ms=140, speech_pad_ms=0)
        vad = get_speech_timestamps(excerpt, options) if excerpt.size else []
        spans = [(start_ms + round(part["start"] * 1000 / SAMPLE_RATE),
                  start_ms + round(part["end"] * 1000 / SAMPLE_RATE)) for part in vad]
        for window in short_windows:
            window["speech_ms"] = speech_in_window(spans, window["start_ms"], window["end_ms"])
            window["candidate_ids"] = []
    short_with_speech = [window for window in short_windows if window["speech_ms"] >= 150]
    if gaps or short_with_speech:
        from faster_whisper import WhisperModel

        model = WhisperModel(a.model, device=a.device,
                             compute_type="int8" if a.device == "cpu" else "int8_float16",
                             cpu_threads=a.threads)
    independent = None
    if gaps and confirm_model:
        independent = WhisperModel(confirm_model, device="cpu", compute_type="int8", cpu_threads=a.threads)
        from subtitle_repair import confirm_candidate
    if overlap_model:
        from overlap_review import detect_activity
        overlaps, alternate_speech = detect_activity(excerpt, overlap_model, start_ms, a.threads)
    else:
        overlaps, alternate_speech = [], []
    candidates = []
    confirmed = []
    for gap in gaps:
        first, last = gap["start_ms"], gap["end_ms"]
        start_index = len(candidates)
        neighbors = [by_id[cue_id] for cue_id in (gap["after"], gap["before"]) if cue_id in by_id]
        prompt = recognition_prompt(matching_terms(glossary, neighbors)) if neighbors else ""
        # Short windows keep the second pass focused. Context on both sides reduces cuts.
        for left in range(first, last, 6000):
            right = min(last, left + 6000)
            decode_start = max(first, left - 500)
            decode_end = min(last, right + 500)
            if (end_ms - start_ms > LONG_AUDIO_SECONDS * 1000 and (short_windows or overlap_model)
                    and not speech_in_window(spans, decode_start, decode_end, margin=0)
                    and not speech_in_window(alternate_speech, decode_start, decode_end, margin=0)):
                continue
            if independent is not None:
                sample_start, sample_end = ((point - start_ms) * SAMPLE_RATE // 1000
                                            for point in (decode_start, decode_end))
                audio = excerpt[sample_start:sample_end]
            else:
                audio = read_audio(a.video, a.ffmpeg, source["audio_track"],
                                   decode_start / 1000, (decode_end - decode_start) / 1000)
            if not audio.size:
                continue
            segments, _ = model.transcribe(audio, language="ja", task="transcribe", beam_size=5,
                                           vad_filter=False, word_timestamps=False,
                                           condition_on_previous_text=False, initial_prompt=prompt or None)
            audio_end = decode_start + round(audio.size * 1000 / SAMPLE_RATE)
            tile_candidates = []
            for segment in segments:
                start = decode_start + round(segment.start * 1000)
                end = min(audio_end, decode_start + round(segment.end * 1000))
                midpoint = (start + end) / 2
                text = segment.text.strip()
                if not text or not left <= midpoint < right or end <= start:
                    continue
                candidate = dict(id=f"gap{len(candidates)+1:04}", ja=text,
                                 start_ms=max(left, start), end_ms=min(right, end),
                                 avg_logprob=segment.avg_logprob, no_speech_prob=segment.no_speech_prob)
                candidates.append(candidate)
                tile_candidates.append(candidate)
            if independent is not None and tile_candidates:
                verify_start = max(start_ms, min(decode_start, left - 850))
                verify_end = min(end_ms, max(decode_end, right + 850))
                verify_audio = excerpt[(verify_start - start_ms) * SAMPLE_RATE // 1000:
                                       (verify_end - start_ms) * SAMPLE_RATE // 1000]
                second, _ = independent.transcribe(verify_audio, language="ja", task="transcribe",
                                                   beam_size=5, vad_filter=False, word_timestamps=True,
                                                   condition_on_previous_text=False)
                alternatives = [dict(ja=segment.text.strip(), avg_logprob=segment.avg_logprob,
                                     no_speech_prob=segment.no_speech_prob,
                                     start_ms=verify_start + round(segment.start * 1000),
                                     end_ms=min(verify_end, verify_start + round(segment.end * 1000)))
                                for segment in second]
                for candidate in tile_candidates:
                    proof = confirm_candidate(candidate, alternatives, gap, (spans, alternate_speech), merged + confirmed)
                    if proof:
                        candidate["confirmation"] = proof
                        confirmed.append(dict(candidate, **proof))
        gap["candidate_ids"] = [cue["id"] for cue in candidates[start_index:]]
    for window in short_with_speech:
        first, last = window["start_ms"], window["end_ms"]
        sample_start, sample_end = (round((point - start_ms) * SAMPLE_RATE / 1000) for point in (first, last))
        audio = excerpt[sample_start:sample_end]
        segments, _ = model.transcribe(audio, language="ja", task="transcribe", beam_size=5,
                                       vad_filter=False, word_timestamps=False, condition_on_previous_text=False)
        for segment in segments:
            text = segment.text.strip()
            start = first + round(segment.start * 1000)
            end = min(last, first + round(segment.end * 1000))
            if (end - start < 120 or segment.avg_logprob < -1.0 or segment.no_speech_prob > 0.6
                    or not plausible_short_text(text, end - start)
                    or speech_in_window(spans, start, end, margin=0) < 80):
                continue
            cue_id = f"short-{first}-{last}-{len(window['candidate_ids']) + 1}"
            window["candidate_ids"].append(cue_id)
            candidates.append(dict(id=cue_id, ja=text, start_ms=start, end_ms=end, kind=window["kind"],
                                   cue_id=window.get("cue_id"), avg_logprob=segment.avg_logprob,
                                   no_speech_prob=segment.no_speech_prob))
    overlap_count = 0
    for region in overlaps:
        first, last = region["start_ms"], region["end_ms"]
        if any(cue["start_ms"] < last and first < cue["end_ms"] for cue in merged):
            candidates.append(dict(id=f"overlap-{first}-{last}", ja="", kind="overlap", **region))
            overlap_count += 1
    candidates.sort(key=lambda cue: cue["start_ms"])
    review_dir = a.out / "gap-review"
    report = dict(source_hash=edits["source_hash"], edit_hash=fingerprint(edits), model=Path(a.model).name,
                  minimum_gap_ms=minimum_gap_ms, gaps=gaps, cues=candidates)
    if check_short:
        report["short_windows"] = short_windows
    if overlap_model:
        report["overlap_model"] = overlap_model.name
    if confirm_model:
        report["confirmation_model"] = Path(confirm_model).name
    save(review_dir / "candidates.json", report)
    text_candidates = [cue for cue in candidates if cue["ja"]]
    write(review_dir / "candidates.ja.srt", srt(text_candidates, lambda cue: cue["ja"]))
    print(f"{len(gaps)} gaps checked; {len(text_candidates)} candidate Japanese cues")
    if check_short:
        print(f"{len(short_windows)} short windows; {len(short_with_speech)} with speech evidence")
    if overlap_model:
        print(f"{overlap_count} speech-overlap regions flagged for review")
    if confirm_model:
        print(f"{len(confirmed)} gaps confirmed by two recognizers and speech activity")


NEON_MODEL = "gemini-4-neon-medium"
NEON_INSTRUCTIONS = (
    "你是独立日中字幕译者。把 cues 中的日语译成自然简体中文字幕。"
    "前后两侧的 context 只供理解。发现疑义时，指出要复核的词或句界。"
    "你只看到文字。保留人名、语气、前后衔接和原意，避免凭空补剧情或确定听不清的词。"
    "每条 zh 用一行。不要读取文件或调用工具。"
    "能根据上下文提出具体修正时，在 suggestion 中给出完整的修正日文 ja 和对应简中 zh，各用一行。"
    "在 note 中解释修正依据。听不清或依据不足时只写 note，suggestion 填 null。"
    "仅返回 JSON 对象，cues 为含 id、zh、note（无疑义填空字符串）、suggestion 的数组。"
)
NEON_GLOSSARY_INSTRUCTIONS = (
    "glossary 提供已确认术语及常见误识写法。只有原句读音和上下文支持该术语时，才使用约定的简中写法。"
    "遇到以 # 开头的话题标签，逐字保留词表中该标签的完整写法。独立出现的简称按自己的词条处理。"
    "若原日文需要修正，术语之外的措辞照原句保留，并在 note 说明依据。不要凭词表补出对白。"
)


def neon_suggestion(value):
    if not isinstance(value, dict):
        return None
    fields = {key: value.get(key) for key in ("ja", "zh")}
    if all(isinstance(text, str) and 0 < len(text.strip()) <= 4000 and len(text.strip().splitlines()) == 1
           for text in fields.values()):
        return {key: text.strip() for key, text in fields.items()}
    return None


def neon_results(items, ids):
    if not isinstance(items, list) or len(items) != len(ids):
        raise ValueError("Neon returned the wrong cue count")
    by_id = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Neon returned an invalid cue")
        cue_id, zh, note = item.get("id"), item.get("zh"), item.get("note")
        if (not isinstance(cue_id, str) or cue_id not in ids or cue_id in by_id or
                not isinstance(zh, str) or not zh.strip() or len(zh.strip().splitlines()) != 1 or
                not isinstance(note, str)):
            raise ValueError(f"Invalid or duplicate Neon cue: {cue_id}")
        by_id[cue_id] = dict(id=cue_id, zh=zh.strip(), note=note.strip(),
                             suggestion=neon_suggestion(item.get("suggestion")) if note.strip() else None)
    return [by_id[cue_id] for cue_id in ids]


def review_row(cue, previous, reply, note, terms):
    suggestion = reply["suggestion"]
    review_note = reply["note"]
    ja, changes = local_correction(cue["ja"], terms) if terms else (cue["ja"], [])
    if changes:
        # Keep the model's draft translation and limit the Japanese edit to matched terms.
        suggestion = dict(ja=ja, zh=reply["zh"])
        replacements = "、".join(f"「{before}」→「{after}」" for before, after in dict.fromkeys(changes))
        review_note = f"词表建议 {replacements}。" + review_note
    return dict(cue, previous=previous, neon=reply["zh"], neon_note=review_note,
                suggestion=suggestion, source_note=note)


def neon_batch(executable, model, payload, cache):
    instructions = NEON_INSTRUCTIONS + (NEON_GLOSSARY_INSTRUCTIONS if payload.get("glossary") else "")
    request = dict(model=model, instructions=instructions, payload=payload)
    signature = fingerprint(request)
    path = cache / f"{signature}.json"
    ids = [row["id"] for row in payload["cues"]]
    if path.is_file():
        saved = read(path)
        return neon_results(saved["cues"], ids)
    prompt = instructions + "\n" + json.dumps(payload, ensure_ascii=False)
    # Keep each CLI session outside the subtitle and video directories.
    # A CLI child on Windows can still hold a handle after the reply is delivered.
    with tempfile.TemporaryDirectory(prefix="yakiniku-neon-", ignore_cleanup_errors=True) as scratch:
        try:
            invocation = subprocess.run(
                [executable, "--model", model, "--mode", "plan", "--sandbox",
                 "--disable-slash-commands", "--output-format", "json",
                 "--print-timeout", "120s", "-p", prompt],
                cwd=scratch, stdin=subprocess.DEVNULL, capture_output=True,
                encoding="utf-8", errors="replace", timeout=135,
            )
        except subprocess.TimeoutExpired:
            raise ValueError("Antigravity Neon timed out. Completed batches can be reused on retry.") from None
    if invocation.returncode:
        raise ValueError(f"Antigravity exited with code {invocation.returncode}: {invocation.stderr.strip()}")
    envelope = json.loads(invocation.stdout)
    if envelope.get("status") != "SUCCESS":
        raise ValueError(f"Antigravity status: {envelope.get('status')}")
    response = envelope["response"].strip()
    if response.startswith("```") and response.endswith("```"):
        response = response.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    cues = neon_results(json.loads(response)["cues"], ids)
    save(path, dict(cues=cues, model=model, conversation_id=envelope.get("conversation_id"),
                    duration_seconds=envelope.get("duration_seconds")))
    return cues


def neon_review(a):
    rows, edits = load_project(a.out)
    merged = merged_cues(rows, edits, require_chinese=False)
    target = [{key: row[key] for key in ("id", "start_ms", "end_ms", "ja")} for row in merged]
    glossary = parse_glossary(read_glossary(a.glossary)) if getattr(a, "glossary", None) else []
    executable = a.agy
    if not executable:
        installed = Path(os.environ.get("LOCALAPPDATA", "")) / "agy/bin/agy.exe"
        executable = str(installed) if installed.is_file() else "agy"
    executable = shutil.which(executable)
    if executable is None:
        raise ValueError("Antigravity CLI was not found. Pass --agy or install agy.")
    cache = a.out / "neon-review" / "batches"

    def process(start):
        end = start + a.batch_size
        payload = dict(cues=target[start:end], context_before=target[max(0, start-2):start],
                       context_after=target[end:end+2])
        relevant = matching_terms(glossary, target[max(0, start-2):end+2]) if glossary else []
        if relevant:
            payload["glossary"] = relevant
        try:
            result = neon_batch(executable, a.model, payload, cache)
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            raise ValueError(f"Neon batch starting at {target[start]['id']} failed: {error}") from error
        print(f"Neon {start + 1}–{min(end, len(target))}/{len(target)}", flush=True)
        return result

    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        blind = [cue for batch in pool.map(process, range(0, len(target), a.batch_size)) for cue in batch]
    original_notes = {r["id"]: r.get("note", "") for r in edits["cues"] + edits.get("insertions", [])}
    comparison = dict(
        model=a.model, source_hash=edits["source_hash"], edit_hash=fingerprint(edits),
        gaps_for_review=find_gaps(target, 3000),
        cues=[review_row(cue, row["zh"], reply, original_notes[row["id"]], glossary)
              for cue, row, reply in zip(target, merged, blind)],
    )
    review_dir = a.out / "neon-review"
    save(review_dir / "comparison.json", comparison)
    save(review_dir / "decisions.template.json", dict(comparison_hash=fingerprint(comparison), cues={}))


def neon_export(a):
    _, edits = load_project(a.out)
    comparison = read(a.out / "neon-review" / "comparison.json")
    decisions = read(a.decisions)
    if comparison["edit_hash"] != fingerprint(edits) or decisions["comparison_hash"] != fingerprint(comparison):
        raise ValueError("Source edits or Neon comparison changed. Review the current comparison first.")
    by_id = {r["id"]: r for r in comparison["cues"]}
    changes = decisions["cues"]
    if set(changes) - by_id.keys():
        raise ValueError("Review decisions contain unknown cue IDs")
    for row in edits["cues"] + edits.get("insertions", []):
        cue_id = row["id"]
        change = changes.get(cue_id, {})
        zh = change.get("zh", row["zh"].strip() or by_id[cue_id]["neon"])
        if not isinstance(zh, str) or not zh.strip() or len(zh.strip().splitlines()) != 1:
            raise ValueError(f"Invalid reviewed Chinese text: {cue_id}")
        row["zh"] = zh.strip()
        if "ja" in change:
            ja = change["ja"]
            if not isinstance(ja, str) or not ja.strip() or len(ja.strip().splitlines()) != 1:
                raise ValueError(f"Invalid reviewed Japanese text: {cue_id}")
            row["ja_edit" if "ja_edit" in row else "ja"] = ja.strip()
    edits["neon_review"] = dict(model=comparison["model"], comparison_hash=fingerprint(comparison),
                                decisions=changes)
    destination = a.out / "neon-reviewed"
    source = read(a.out / "source.ja.json")
    merged_cues(source["cues"], edits)
    save(destination / "source.ja.json", source)
    write(destination / "source.ja.srt", srt(source["cues"], lambda row: row["ja"]))
    save(destination / "translation.json", edits)
    export(argparse.Namespace(out=destination))


def export(a):
    rows, edits = load_project(a.out)
    merged = merged_cues(rows, edits)
    for name, render in [("ja", lambda r:r["ja"]), ("zh-Hans", lambda r:r["zh"]),
                         ("ja-zh", lambda r:r["ja"]+"\n"+r["zh"])]:
        write(a.out / f"{name}.srt", srt(merged, render))
    style_file = a.out / "caption-layout.json"
    layout = getattr(a, "layout", None)
    if layout is not None or style_file.is_file():
        from caption_layout import render_ass
        write(a.out / "ja-zh.ass", render_ass(merged, read(a.out / "source.ja.json"),
                                             layout if layout is not None else read(style_file)))
        return
    # Hardcoded subtitles occupy the bottom of these videos. Put the overlay at the top.
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Top,Microsoft YaHei,32,&H00FFFFFF,&H00FFFFFF,&H00222222,&H80000000,0,0,0,0,100,100,0,0,1,2,1,8,32,32,135,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    def ass_time(ms):
        return stamp(ms).replace(",", ".")[:-1]
    def plain(t):
        return t.replace("\\", "＼").replace("{", "｛").replace("}", "｝").replace("\n", r"\N")
    lines = [f"Dialogue: 0,{ass_time(r['start_ms'])},{ass_time(r['end_ms'])},Top,,0,0,0,,"
             + plain(r["ja"]) + r"\N" + plain(r["zh"]) for r in merged]
    write(a.out / "ja-zh.ass", header+"\n".join(lines)+"\n")


def main():
    import batch_translation

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    st = sub.add_parser("transcribe")
    st.add_argument("video", type=Path)
    st.add_argument("--media-id", help=argparse.SUPPRESS)
    st.add_argument("--model", default="small")
    st.add_argument("--ffmpeg", default=os.environ.get("FFMPEG", "ffmpeg"))
    st.add_argument("--track", type=int, default=0)
    st.add_argument("--start", type=float, default=0)
    st.add_argument("--duration", type=float)
    st.add_argument("--prompt", default="")
    st.add_argument("--glossary", type=Path, help="Per-video Japanese/Chinese terminology TSV")
    st.add_argument("--scene", choices=list(live_scene.SCENES), default="livestream",
                    help="Video scene profile (livestream or live)")
    st.add_argument("--vocal-sep-model", type=Path,
                    help="Optional UVR MDX-Net ONNX model for Live vocal separation before ASR")
    st.add_argument("--checkpoint-dir", type=Path, help="Directory for per-chunk transcription checkpoints (resumable)")
    st.add_argument("--no-word-timestamps", dest="word_timestamps", action="store_false",
                    help="Keep cue timestamps without running word alignment")
    st.add_argument("--device", choices=["cpu","cuda"], default="cpu")
    st.add_argument("--threads", type=int, default=6)
    gap = sub.add_parser("recheck-gaps", help="Run a local second ASR pass on uncued intervals")
    gap.add_argument("video", type=Path)
    gap.add_argument("--model", required=True, help="Second ASR model ID or local model directory")
    gap.add_argument("--ffmpeg", default=os.environ.get("FFMPEG", "ffmpeg"))
    gap.add_argument("--min-gap", type=float, default=3.0, help="Minimum uncued interval in seconds")
    gap.add_argument("--short-gaps", action="store_true", help="Check short and in-cue gaps with speech evidence")
    gap.add_argument("--overlap-model", type=Path, help="Local pyannote segmentation 3.0 ONNX model for overlap review")
    gap.add_argument("--confirm-model", help="Independent recognizer for word-aligned confirmation of gap candidates")
    gap.add_argument("--glossary", type=Path, help="Per-video Japanese/Chinese terminology TSV")
    gap.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    gap.add_argument("--threads", type=int, default=6)
    tr = sub.add_parser("translate")
    tr.add_argument("--glossary", type=Path)
    neon = sub.add_parser("neon-review", help="Send Japanese cues and timestamps to Antigravity for blind translation")
    neon.add_argument("--agy", help="Path to the Antigravity CLI")
    neon.add_argument("--model", default=NEON_MODEL)
    neon.add_argument("--batch-size", type=int, default=20, choices=range(1, 31), metavar="1–30")
    neon.add_argument("--jobs", type=int, default=1, choices=range(1, 5), metavar="1–4")
    neon.add_argument("--glossary", type=Path, help="Per-video Japanese/Chinese terminology TSV")
    audio = sub.add_parser("gemini-audio-review", help="Send one short audio clip to the Gemini API for review")
    audio.add_argument("media", type=Path)
    audio.add_argument("--start", type=float, default=0, help="Clip start on the original media timeline in seconds")
    audio.add_argument("--duration", required=True, type=float, help="Clip duration in seconds, at most 60")
    audio.add_argument("--track", type=int, default=0, help="Zero-based audio stream index")
    audio.add_argument("--model", default=gemini_audio.DEFAULT_MODEL)
    audio.add_argument("--ffmpeg", default=os.environ.get("FFMPEG", "ffmpeg"))
    batch = sub.add_parser("batch-translate", help="Prepare or resume local translation batches and export a separate draft")
    batch.add_argument("--run", required=True, type=Path, help="Separate directory for requests, checkpoints and exports")
    batch.add_argument("--start", type=float, help="Start on the original media timeline in seconds")
    batch.add_argument("--duration", type=float, help="Length of the selected range in seconds")
    batch.add_argument("--batch-size", type=int, default=20, choices=range(1, 41), metavar="1–40")
    provider = batch.add_mutually_exclusive_group()
    provider.add_argument("--responses", type=Path, help="Folder with returned JSON files named like the requests")
    provider.add_argument("--gemini", nargs="?", const=batch_translation.DEFAULT_MODEL, metavar="MODEL",
                          help="Translate via the Gemini API (default model: %(const)s)")
    provider.add_argument("--local-model", type=Path, help="Translate locally with a Hy-MT GGUF model")
    provider.add_argument("--cloud-config", type=Path, help="JSON config for OpenAI-compatible or Gemini API translation")
    batch.add_argument("--llama-server", type=Path, help="Local llama.cpp server executable for --local-model")
    batch.add_argument("--gpu-layers", default="auto", help="Model layers to offload or 0 for CPU only")
    batch.add_argument("--repair", action="store_true", help="Apply confirmed gaps and glossary aliases to the draft")
    batch.add_argument("--glossary", type=Path, help="Per-video Japanese/Chinese terminology TSV")
    batch.add_argument("--scene", choices=list(live_scene.SCENES), default=None,
                       help="Video scene profile override (livestream or live)")
    reviewed = sub.add_parser("neon-export", help="Export a separate version using reviewed decisions")
    reviewed.add_argument("--decisions", required=True, type=Path)
    ex = sub.add_parser("export")
    for cmd in (st, gap, tr, neon, audio, batch, reviewed, ex):
        cmd.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "batch-translate":
        try:
            batch_translation.run(args)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        return
    if args.command == "gemini-audio-review":
        try:
            gemini_audio_review(args)
        except (ValueError, RuntimeError, OSError, EOFError, wave.Error, subprocess.CalledProcessError) as exc:
            parser.error(str(exc))
        return
    {"transcribe": transcribe, "recheck-gaps": recheck_gaps, "translate": translate, "neon-review": neon_review,
     "neon-export": neon_export, "export": export}[args.command](args)


if __name__ == "__main__":
    main()
