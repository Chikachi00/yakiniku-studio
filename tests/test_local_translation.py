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
            # Subtitle mode must not apply manga-specific rewrites or alter purchase sentences.
            ("こちらお求めの有料チケットです。", "这是您刚才购买的付费门票。", "这是您刚才购买的付费门票。"),
            ("お求めの毛布です。", "这是您购买的毛毯。", "这是您购买的毛毯。"),
        )
        self.assertEqual(local_translation.PROMPT_VERSION, 4)
        for ja, inferred, expected in examples:
            with self.subTest(ja=ja, inferred=inferred):
                cue = dict(id="a", ja=ja, start_ms=0, end_ms=1000)
                result = local_translation.translate(lambda _: (inferred, False),
                    dict(request_id="request", cues=[cue], context=[], glossary=[]))["cues"][0]
                self.assertEqual(result["zh"], expected)
                self.assertEqual(result["note"], "")

    def test_manga_kind_uses_manga_instruction_and_scoped_rules(self):
        prompts = []
        cue = dict(id="a", ja="こちらお求めの毛布です。", start_ms=0, end_ms=1000)
        local_translation.translate(lambda prompt: (prompts.append(prompt) or "这是您要的毛毯。", False),
                                    dict(request_id="manga", cues=[cue], context=[], glossary=[]), kind="manga")
        self.assertIn("漫画台词", prompts[0])
        self.assertNotIn("字幕", prompts[0])
        examples = (
            ("こちらお求めの毛布です。", "这是您想要购买的毯子。", "这是您要的毯子。"),
            ("こちらちらお求めの毛布です。", "这是您想要购买的毛毯。", "这是您要的毛毯。"),
            ("返品なさる場合は、お求めの品とレシートをお持ちください。", "如需退货，请带上您购买的商品和小票。", "如需退货，请带上您购买的商品和小票。"),
            ("返品なさる場合は、お求めの毛布とレシートをお持ちください。", "如需退货，请带上您购买的毛毯和小票。", "如需退货，请带上您购买的毛毯和小票。"),
            ("お求めの品をお持ちください。", "请带上您购买的商品。", "请带上您购买的商品。"),
            ("お求めの品をご購入ありがとうございます。", "感谢您购买的商品。", "感谢您购买的商品。"),
            ("こちらお求めの有料チケットです。", "这是您刚才购买的付费门票。", "这是您刚才购买的付费门票。"),
            ("下半身を露出してた", "上半身裸露着", "下半身裸露着"),
            ("ご注文したお水です。", "这是您点的饮料。", "这是您点的水。"),
            ("後部ギャレー", "后部盖子", "后部备餐间"),
            ("着陸後、通報しますからね…", "着陆后，我们会通知大家的……", "着陆后，我们会举报的……"),
            ("とんでもないムッツリだな", "真是个十足的笨蛋。", "真是个十足的闷骚。"),
        )
        for ja, inferred, expected in examples:
            with self.subTest(ja=ja, inferred=inferred):
                item = dict(id="a", ja=ja, start_ms=0, end_ms=1000)
                result = local_translation.translate(
                    lambda _: (inferred, False),
                    dict(request_id="manga", cues=[item], context=[], glossary=[]),
                    kind="manga",
                )["cues"][0]
                self.assertEqual(result["zh"], expected)
                self.assertEqual(result["note"], "")


if __name__ == "__main__":
    unittest.main()
