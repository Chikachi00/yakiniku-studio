"""Collect independent dialogue evidence and locate places worth listening to."""

import argparse
from difflib import SequenceMatcher
from pathlib import Path
import re

from subtitle_repair import overlap_ms, speech_key
import subtitles


REPLY = re.compile(r"^(はい|うん|ええ|なるほど|そう(?:そう|です|だ|ね))")
KANJI = re.compile(r"[一-龯]")


def comparison_key(text, *, trim_reply=False):
    key = speech_key(text).replace("着け", "つけ")
    if trim_reply and REPLY.match(key):
        while reply := REPLY.match(key):
            key = key[reply.end():]
        if key.startswith("もう"):
            key = key[2:]
    return key


def hits(rows, evidence):
    alternatives = evidence["segments"]
    result = []
    for cue in rows:
        start, end = cue["start_ms"], cue["end_ms"]
        parts = [segment for segment in alternatives if segment["end_ms"] > segment["start_ms"]
                 and overlap_ms(cue, segment) >= 0.78 * (segment["end_ms"] - segment["start_ms"])]
        if not parts:
            continue
        source = comparison_key(cue["ja"])
        spellings = [comparison_key(part["ja"], trim_reply=part["start_ms"] >= start + 450) for part in parts]
        alternate = "".join(spellings)
        if min(len(source), len(alternate)) >= 7:
            match = SequenceMatcher(None, source, alternate, autojunk=False)
            for op, a, b, c, d in match.get_opcodes() if match.ratio() >= 0.64 else ():
                if (op != "replace" or min(a, c) < 2 or min(len(source) - b, len(alternate) - d) < 2
                        or not 2 <= b - a <= 7 or not 2 <= d - c <= 7
                        or not KANJI.search(source[a:b]) or not KANJI.search(alternate[c:d])):
                    continue
                index = 0
                for part, spelling in zip(parts, spellings):
                    if index + len(spelling) > c:
                        break
                    index += len(spelling)
                result.append(dict(id=f"disagreement-{cue['id']}", cue_id=cue["id"], kind="disagreement",
                                   start=max(start, part["start_ms"]), end=min(end, part["end_ms"]),
                                   ja=source[a:b], reference=alternate[c:d]))
                break
        for part in parts:
            at = part["start_ms"]
            if start + 450 <= at <= end - 450 and REPLY.match(speech_key(part["ja"])):
                result.append(dict(id=f"turn-{cue['id']}-{at}", cue_id=cue["id"], kind="turn",
                                   start=at, end=min(end, at + 750), ja=part["ja"]))
                break
    return result


def collect(args):
    from faster_whisper import WhisperModel

    audio = subtitles.read_audio(args.media, args.ffmpeg, args.track, args.start / 1000, args.duration / 1000)
    if not audio.size:
        raise ValueError("The selected range has no audio samples.")
    model = WhisperModel(str(args.model), device=args.device, compute_type="int8_float16" if args.device == "cuda" else "int8",
                         cpu_threads=6)
    alternatives = []
    rate = subtitles.SAMPLE_RATE
    for first in range(0, audio.size, 10 * rate):
        stop = min(audio.size, first + 10 * rate)
        left, right = max(0, first - rate), min(audio.size, stop + rate)
        segments, _ = model.transcribe(audio[left:right], language="ja", task="transcribe", beam_size=5,
                                       vad_filter=False, condition_on_previous_text=False)
        for segment in segments:
            start = left + round(segment.start * rate)
            end = min(right, left + round(segment.end * rate))
            if (not first * 2 <= start + end < stop * 2 or end <= start or not segment.text.strip()
                    or segment.avg_logprob < -0.9 or segment.no_speech_prob > 0.55):
                continue
            alternatives.append(dict(ja=segment.text.strip(), start_ms=args.start + round(start * 1000 / rate),
                                     end_ms=args.start + round(end * 1000 / rate)))
    overlaps = []
    if args.overlap:
        from overlap_review import detect_overlaps

        overlaps = detect_overlaps(audio, args.overlap, args.start, 4)
    subtitles.save(args.out, dict(model=args.model.name, segments=alternatives, overlaps=overlaps))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("media", type=Path)
    parser.add_argument("--track", type=int, required=True)
    parser.add_argument("--start", type=int, required=True)
    parser.add_argument("--duration", type=int, required=True)
    parser.add_argument("--ffmpeg", required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--device", choices=["cpu", "cuda"], required=True)
    parser.add_argument("--overlap", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    collect(parser.parse_args())
