from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import subtitles
from subtitles import dedupe_chunk_cues, plausible_short_text, short_review_windows, speech_in_window, validate


class ShortReviewTests(unittest.TestCase):
    def test_short_and_internal_windows_keep_distinct_origins(self):
        cues = [
            dict(id="a", start_ms=0, end_ms=6500, words=[
                dict(start_ms=0, end_ms=1900),
                dict(start_ms=1500, end_ms=2300),
                dict(start_ms=2800, end_ms=6500),
            ]),
            dict(id="b", start_ms=7200, end_ms=8000),
            dict(id="c", start_ms=12000, end_ms=13000),
        ]
        windows = short_review_windows(cues, 0, 13400, 3000)
        self.assertEqual([(w["start_ms"], w["end_ms"], w["kind"]) for w in windows],
                         [(2300, 2800, "in-cue"), (6500, 7200, "short-gap"), (13000, 13400, "short-gap")])
        self.assertEqual(windows[0]["cue_id"], "a")
        self.assertEqual((windows[1]["after"], windows[1]["before"]), ("a", "b"))

    def test_speech_on_adjacent_boundaries_does_not_open_an_empty_window(self):
        self.assertEqual(speech_in_window([(900, 1060), (1440, 1600)], 1000, 1500), 0)
        self.assertEqual(speech_in_window([(900, 1100), (1120, 1400)], 1000, 1500), 310)

    def test_half_second_hallucinated_phrase_is_rejected_but_acknowledgment_fits(self):
        self.assertFalse(plausible_short_text("ありがとうございました", 460))
        self.assertTrue(plausible_short_text("うん。", 460))

    def test_dedupe_chunk_cues_trims_seam_overlap_and_renumbers_monotonically(self):
        # Reproduce the 5:00 chunk seam overlap from 43.5m real audio
        raw = [
            dict(id="u0101", _chunk=0, start_ms=296270, end_ms=297710, ja="これやばいよ!", words=[
                dict(text="これ", start_ms=296430, end_ms=296810),
                dict(text="やばいよ!", start_ms=296810, end_ms=297710),
            ]),
            dict(id="u0102", _chunk=0, start_ms=297910, end_ms=299770, ja="わもだんおやつ!", words=[
                dict(text="わもだんおやつ!", start_ms=298090, end_ms=299770),
            ]),
            dict(id="u0103", _chunk=1, start_ms=297000, end_ms=303660, ja="やばいよ わもだんおやつ 今川焼き 食べたい", words=[
                dict(text="やばいよ", start_ms=297000, end_ms=297700),
                dict(text="わもだんおやつ", start_ms=297900, end_ms=299750),
                dict(text="今川焼き", start_ms=300100, end_ms=301800),
                dict(text="食べたい", start_ms=301900, end_ms=303660),
            ]),
        ]
        cleaned = dedupe_chunk_cues(raw)
        self.assertEqual([c["id"] for c in cleaned], ["u0001", "u0002"])
        self.assertLessEqual(cleaned[0]["end_ms"], cleaned[1]["start_ms"])
        self.assertEqual(cleaned[1]["start_ms"], 297900)
        self.assertEqual(cleaned[1]["end_ms"], 303660)
        self.assertNotIn("やばいよ", cleaned[1]["ja"])
        self.assertIn("今川焼き", cleaned[1]["ja"])

    def test_dedupe_chunk_cues_preserves_distinct_overlapping_short_reply(self):
        raw = [
            dict(id="u0001", _chunk=0, start_ms=1000, end_ms=4000, ja="今川焼きが食べたい", words=[]),
            dict(id="u0002", _chunk=1, start_ms=2500, end_ms=3500, ja="私も", words=[]),
        ]
        cleaned = dedupe_chunk_cues(raw)
        self.assertEqual([c["ja"] for c in cleaned], ["今川焼きが食べたい", "私も"])
        self.assertEqual([c["id"] for c in cleaned], ["u0001", "u0002"])
        validate(cleaned)

    def test_dedupe_chunk_cues_preserves_mood_change_and_longer_continuation(self):
        # 1. Distinct mood/particle ("よ" vs "の") must NOT be dropped as fuzzy duplicate
        mood_pair = [
            dict(id="u1", _chunk=0, start_ms=1000, end_ms=3200, ja="もう帰っていいよ", words=[]),
            dict(id="u2", _chunk=1, start_ms=1200, end_ms=3300, ja="もう帰っていいの", words=[]),
        ]
        kept_mood = dedupe_chunk_cues(mood_pair)
        self.assertEqual([c["ja"] for c in kept_mood], ["もう帰っていいよ", "もう帰っていいの"])
        validate(kept_mood)

        # 2. Longer continuation carrying new text ("明日の朝に") must NEVER be dropped
        ext_pair = [
            dict(id="u1", _chunk=0, start_ms=1000, end_ms=3000, ja="行きましょう", words=[]),
            dict(id="u2", _chunk=1, start_ms=1100, end_ms=4200, ja="行きましょう、明日の朝に", words=[]),
        ]
        kept_ext = dedupe_chunk_cues(ext_pair)
        self.assertEqual(len(kept_ext), 2)
        self.assertIn("明日の朝に", kept_ext[1]["ja"])
        validate(kept_ext)

    def test_seam_keeps_changed_numbers_questions_and_same_chunk_replies(self):
        for earlier, later, chunk in (
            ("今日は六時に来てください", "今日は七時に来てください", 1),
            ("もう帰っていいです", "帰っていいです？", 1),
            ("もう行こう", "もう行こう", 0),
            ("スパへ行こう", "スーパーへ行こう", 1),
        ):
            with self.subTest(later=later, chunk=chunk):
                rows = [
                    dict(_chunk=0, start_ms=299100, end_ms=300800, ja=earlier),
                    dict(_chunk=chunk, start_ms=299250, end_ms=300650, ja=later),
                ]
                kept = dedupe_chunk_cues(rows)
                self.assertEqual([row["ja"] for row in kept], [earlier, later])
                self.assertTrue(all("_chunk" not in row for row in kept))

    def test_chunked_transcribe_persists_completed_chunks_and_resumes_after_interrupt(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "long.wav"
            media.write_bytes(b"RIFF" + b"\x00" * 64)
            ckpt = root / "chunks"
            calls = []

            class FakeWhisper:
                def __init__(self, *_a, **_kw):
                    pass

                def transcribe(self, samples, **_kw):
                    idx = len(calls)
                    calls.append(idx)
                    if idx == 1 and not (ckpt / "allow_chunk1").is_file():
                        raise RuntimeError("Simulated crash at chunk 2")
                    seg = SimpleNamespace(
                        start=10.0,
                        end=12.0,
                        text=f"発話{idx}",
                        avg_logprob=-0.2,
                        no_speech_prob=0.05,
                        words=[],
                    )
                    return [seg], SimpleNamespace(duration=300.0)

            args = SimpleNamespace(
                video=media,
                out=root / "out1",
                model="small",
                ffmpeg="ffmpeg",
                track=0,
                start=0.0,
                duration=2000.0,  # > 1800s => long_audio with 7 x 300s chunks
                prompt="",
                glossary=None,
                checkpoint_dir=ckpt,
                word_timestamps=True,
                device="cpu",
                threads=2,
            )

            with patch.dict("sys.modules", {"faster_whisper": SimpleNamespace(WhisperModel=FakeWhisper)}), \
                 patch.object(subtitles, "read_audio", return_value=np.ones(16000, dtype=np.float32)):
                with self.assertRaises(RuntimeError):
                    subtitles.transcribe(args)

                # Chunk 0 checkpoint must already be persisted on disk
                saved_chunks = sorted(ckpt.glob("chunk-*.json"))
                self.assertEqual(len(saved_chunks), 1)
                self.assertEqual(saved_chunks[0].name, "chunk-0000-0.json")
                mtime_before = saved_chunks[0].stat().st_mtime_ns

                # Resume into a fresh output dir with the same checkpoint_dir
                (ckpt / "allow_chunk1").write_text("ok", encoding="utf-8")
                args.out = root / "out2"
                calls.clear()
                subtitles.transcribe(args)

                # Chunk 0 was reused (NOT re-transcribed); only the remaining 6 chunks ran
                self.assertEqual(len(calls), 6)
                self.assertEqual(saved_chunks[0].stat().st_mtime_ns, mtime_before)
                source = subtitles.read(args.out / "source.ja.json")
                self.assertEqual(len(source["cues"]), 7)
                self.assertEqual(source["cues"][0]["ja"], "発話0")
