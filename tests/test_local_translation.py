from contextlib import contextmanager, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import batch_translation
import local_translation
import subtitles


class LocalTranslationTests(unittest.TestCase):
    def test_local_inference_keeps_completed_batches_after_failure(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            cue_ids = ("first", "second")
            lines = ("最初の一言です。", "これはメニューです。")
            source = dict(start_ms=0, duration_ms=2000, cues=[
                dict(id=key, ja=line, start_ms=(index - 1) * 1000, end_ms=index * 1000)
                for index, (key, line) in enumerate(zip(cue_ids, lines), 1)])
            edits = dict(source_hash=subtitles.fingerprint(source), cues=[
                dict(id=key, ja_edit="", zh="", note="") for key in cue_ids])
            subtitles.save(root / "source.ja.json", source)
            subtitles.save(root / "translation.json", edits)
            model = root / "test.gguf"
            model.write_bytes(b"GGUF-test")
            args = SimpleNamespace(out=root, run=root / "run", responses=None, start=None, duration=None,
                                   glossary=None, batch_size=1, local_model=model, llama_server=root / "server",
                                   gpu_layers="0")
            calls = []
            failed = True

            @contextmanager
            def engine(*_args):
                def complete(prompt):
                    line = prompt.splitlines()[-1]
                    calls.append(line)
                    if failed and line == lines[1]:
                        raise RuntimeError("injected local inference failure")
                    return "离线译文。", False
                yield complete

            with patch.object(local_translation, "server", side_effect=engine) as launch, redirect_stdout(StringIO()):
                with self.assertRaisesRegex(ValueError, "Batch 0002"):
                    batch_translation.run(args)
                checkpoint = args.run / "accepted/0001.json"
                saved = checkpoint.read_bytes(), checkpoint.stat().st_mtime_ns
                failed = False
                batch_translation.run(args)
                batch_translation.run(args)
            self.assertEqual(calls, [lines[0], lines[1], lines[1]])
            self.assertEqual(launch.call_count, 2)
            self.assertEqual((checkpoint.read_bytes(), checkpoint.stat().st_mtime_ns), saved)
            self.assertEqual(subtitles.read(root / "translation.json"), edits)
            self.assertEqual(subtitles.read(args.run / "run.json")["provider"]["sha256"],
                             sha256(model.read_bytes()).hexdigest())
            self.assertTrue((args.run / "translated/ja-zh.ass").is_file())

    def test_unchanged_japanese_is_marked_for_review(self):
        cue = dict(id="a", ja="こんにちは", start_ms=0, end_ms=1000)
        request = dict(request_id="request", cues=[cue], context=[], glossary=[])
        result = local_translation.translate(lambda prompt: (cue["ja"], False), request)["cues"][0]
        self.assertEqual(result["zh"], "〔译文待复核〕")
        self.assertTrue(result["note"])

    def test_repaired_draft_uses_a_glossary_value_for_an_exact_cue(self):
        cue = dict(id="a", ja="ポテトだ！", start_ms=0, end_ms=1000)
        request = dict(request_id="request", cues=[cue], context=[],
                       glossary=[dict(ja="ポテトだ", zh="有薯条！", aliases=[])])
        result = local_translation.translate(lambda _: self.fail("exact match needs no generation"), request,
                                             enforce_terms=True)["cues"][0]
        self.assertEqual(result, {"id": "a", "zh": "有薯条！", "note": ""})

    def test_local_prompt_excludes_adjacent_context_lines(self):
        prompts = []
        request = dict(
            request_id="request",
            cues=[dict(id="b", ja="さ、さすがに手を出すのはやばいっしょ…", start_ms=1000, end_ms=2000)],
            context=[
                dict(id="a", ja="ながちゃん!", start_ms=0, end_ms=900),
                dict(id="c", ja="まあ、おじさんには僕の新しい発想は理解できませんよね…", start_ms=2100, end_ms=4000),
            ],
            glossary=[],
        )
        local_translation.translate(lambda prompt: (prompts.append(prompt) or "别轻易动手。", False), request)
        self.assertEqual(len(prompts), 1)
        self.assertIn("さ、さすがに手を出すのはやばいっしょ…", prompts[0])
        self.assertNotIn("新しい発想", prompts[0])
        self.assertNotIn("ながちゃん", prompts[0])

    def test_common_food_and_colloquial_negation_stay_grounded_in_the_current_cue(self):
        examples = (
            ("他人のプリンを食べる。", "吃别人做的果酱。", "吃别人做的布丁。"),
            ("みんなメシ行こうよ。", "大家一起去吃面包吧。", "大家一起去吃饭吧。"),
            ("今からだと間に合うわけねだろ!", "现在出发，应该来得及吧！", "现在出发，怎么可能来得及！"),
            ("今からだと間に合うわけねだろ!", "现在出发肯定来不及。", "现在出发肯定来不及。"),
            ("プリンターが壊れた。", "打印机坏了。", "打印机坏了。"),
        )
        for ja, inferred, expected in examples:
            with self.subTest(ja=ja, inferred=inferred):
                cue = dict(id="a", ja=ja, start_ms=0, end_ms=1000)
                result = local_translation.translate(lambda _: (inferred, False),
                    dict(request_id="request", cues=[cue], context=[], glossary=[]))["cues"][0]
                self.assertEqual(result["zh"], expected)


if __name__ == "__main__":
    unittest.main()
