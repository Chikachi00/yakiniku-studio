from contextlib import contextmanager, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import batch_translation
import local_translation
import studio_web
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

    def test_manga_round3_rules_and_contextual_retry_stay_scoped(self):
        # Sleepy vs sleeping, and humanity vs trust apply only in manga mode
        sleepy_cue = dict(id="m1", ja="眠そうだな斉藤…")
        manga_res = local_translation.translate(
            lambda _prompt: ("看起来像是在睡觉呢，齐藤……", False),
            dict(request_id="m", cues=[sleepy_cue], context=[], glossary=[]),
            kind="manga",
        )["cues"][0]
        self.assertIn("困", manga_res["zh"])
        self.assertEqual(manga_res["note"], "")

        sub_res = local_translation.translate(
            lambda _prompt: ("看起来像是在睡觉呢", False),
            dict(request_id="s", cues=[sleepy_cue], context=[], glossary=[]),
            kind="subtitle",
        )["cues"][0]
        self.assertEqual(sub_res["zh"], "看起来像是在睡觉呢")
        self.assertEqual(local_translation.PROMPT_VERSION, 4)

        heart_cue = dict(id="m2", ja="オレはこのままでは人の心を失くしてしまう")
        heart_res = local_translation.translate(
            lambda _prompt: ("这样下去我会失去人们的信任。", False),
            dict(request_id="m", cues=[heart_cue], context=[], glossary=[]),
            kind="manga",
        )["cues"][0]
        self.assertIn("人性", heart_res["zh"])
        self.assertNotIn("信任", heart_res["zh"])

        prompts = []
        ctx_res = local_translation.translate_manga_with_context(
            lambda p: (prompts.append(p) or "因为刚才一直在值夜班。", False),
            dict(id="m3", ja="うんさっきまで当直だったから"),
            prev_ja="眠そうだな斉藤…", next_ja="お疲れさま",
        )
        self.assertEqual(ctx_res["zh"], "因为刚才一直在值夜班。")
        self.assertIn("前一句：眠そうだな斉藤…", prompts[0])
        self.assertIn("后一句：お疲れさま", prompts[0])

        # Past-until-now shift tense and medical "血算" (CBC) apply only in manga mode
        shift_cue = dict(id="m4", ja="うんさっきまで当直だったから")
        shift_manga = local_translation.translate(
            lambda _prompt: ("因为直到现在还在值夜班呢", False),
            dict(request_id="m", cues=[shift_cue], context=[], glossary=[]),
            kind="manga",
        )["cues"][0]
        self.assertIn("刚才", shift_manga["zh"])
        self.assertNotIn("直到现在还在", shift_manga["zh"])
        self.assertEqual(shift_manga["note"], "")

        cbc_cue = dict(id="m5", ja="血算生化と血型を大至急")
        cbc_manga = local_translation.translate(
            lambda _prompt: ("请尽快计算生化指标和血型。", False),
            dict(request_id="m", cues=[cbc_cue], context=[], glossary=[]),
            kind="manga",
        )["cues"][0]
        self.assertIn("血常规", cbc_manga["zh"])
        self.assertNotIn("计算", cbc_manga["zh"])
        self.assertEqual(cbc_manga["note"], "")

        cbc_sub = local_translation.translate(
            lambda _prompt: ("请尽快计算生化指标和血型。", False),
            dict(request_id="s", cues=[cbc_cue], context=[], glossary=[]),
            kind="subtitle",
        )["cues"][0]
        self.assertEqual(cbc_sub["zh"], "请尽快计算生化指标和血型。")
        self.assertEqual(local_translation.PROMPT_VERSION, 4)

    def test_spoken_countdown_and_kekkou_rules_guard_common_mistranslations(self):
        cues = [
            dict(id="c1", ja="せーの"),
            dict(id="c2", ja="結構あるよねいろいろね"),
        ]
        res = local_translation.translate(
            lambda prompt: ("结束" if "せーの" in prompt else "结构很不错呢，各种各样的都有。", False),
            dict(request_id="sub", cues=cues, context=[], glossary=[]),
            kind="subtitle",
        )["cues"]
        self.assertIn("预备", res[0]["zh"])
        self.assertNotIn("结束", res[0]["zh"])
        self.assertIn("相当", res[1]["zh"])
        self.assertNotIn("结构", res[1]["zh"])

    def test_kekkou_guard_retries_and_flags_hybrid_mistranslation_with_jiegou(self):
        # Case 1: first pass outputs "相当有结构嘛", retry fixes it to clean "相当多嘛"
        attempts = iter([("相当有结构嘛，各种各样呢", False), ("相当多嘛，各种各样呢", False)])
        fixed = local_translation.translate(
            lambda _prompt: next(attempts),
            dict(request_id="sub1", cues=[dict(id="c1", ja="結構あるよねいろいろね")], context=[], glossary=[]),
            kind="subtitle",
        )["cues"][0]
        self.assertEqual(fixed["zh"], "相当多嘛，各种各样呢")
        self.assertEqual(fixed["note"], "")

        # Case 2: even if retry still emits "相当有结构嘛", it MUST be flagged for review
        flagged = local_translation.translate(
            lambda _prompt: ("相当有结构嘛，各种各样呢", False),
            dict(request_id="sub2", cues=[dict(id="c1", ja="結構あるよねいろいろね")], context=[], glossary=[]),
            kind="subtitle",
        )["cues"][0]
        self.assertIn("結構", flagged["note"])
        self.assertIn("待复核", flagged["note"])

    def test_kekkou_guard_catches_gouzao_confusion_and_preserves_real_structure(self):
        # 1. Retry resolves "构造" -> clean output
        attempts = iter([("相当不错的构造", False), ("相当厉害", False)])
        fixed = local_translation.translate(
            lambda _prompt: next(attempts),
            dict(request_id="g1", cues=[dict(id="c1", ja="結構すごい")], context=[], glossary=[]),
            kind="subtitle",
        )["cues"][0]
        self.assertEqual(fixed["zh"], "相当厉害")
        self.assertEqual(fixed["note"], "")

        # 2. Retry still emits "构造" -> flagged for review
        flagged = local_translation.translate(
            lambda _prompt: ("相当不错的构造", False),
            dict(request_id="g2", cues=[dict(id="c1", ja="結構すごい")], context=[], glossary=[]),
            kind="subtitle",
        )["cues"][0]
        self.assertIn("結構", flagged["note"])
        self.assertIn("待复核", flagged["note"])

        # 3. Missing accepted word ("构造很厉害") -> confusion sub replaces "构造" with "相当"
        replaced = local_translation.translate(
            lambda _prompt: ("构造很厉害", False),
            dict(request_id="g3", cues=[dict(id="c1", ja="結構すごい")], context=[], glossary=[]),
            kind="subtitle",
        )["cues"][0]
        self.assertEqual(replaced["zh"], "相当很厉害")

        # 4. Real 構造 in source text -> untouched and unflagged
        real_struct = local_translation.translate(
            lambda _prompt: ("相当复杂的构造", False),
            dict(request_id="g4", cues=[dict(id="c1", ja="結構複雑な構造だ")], context=[], glossary=[]),
            kind="subtitle",
        )["cues"][0]
        self.assertEqual(real_struct["zh"], "相当复杂的构造")
        self.assertEqual(real_struct["note"], "")


class RetranslateApiTests(unittest.TestCase):
    def _setup_workspace(self, root: Path, *, with_runtime=True):
        if with_runtime:
            llama_name = "llama-server.exe" if hasattr(studio_web.subprocess, "CREATE_NO_WINDOW") else "llama-server"
            llama_bin = root / "data/cache/local-translation/llama" / llama_name
            llama_bin.parent.mkdir(parents=True, exist_ok=True)
            llama_bin.write_bytes(b"stub")
            gguf = root / "data/cache/models" / local_translation.MODEL_FILE
            gguf.parent.mkdir(parents=True, exist_ok=True)
            gguf.write_bytes(b"GGUF-stub")

        video = root / "data/input/videos/demo.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"video-bytes")
        video.with_suffix(".glossary.tsv").write_text("函館\t函馆\t箱館\n", encoding="utf-8")

        out = root / "data/output/subtitles/demo"
        source = dict(
            schema=1, media="demo.mp4", media_size=video.stat().st_size, audio_track=0,
            start_ms=0, duration_ms=10000, model="small", language="ja", prompt="",
            cues=[
                dict(id="u0001", start_ms=1000, end_ms=3000, ja="函館に行く。"),
                dict(id="u0002", start_ms=3500, end_ms=5500, ja="変わらない日常。"),
                dict(id="u0003", start_ms=6000, end_ms=8000, ja="ノイズ"),
            ],
        )
        subtitles.save(out / "source.ja.json", source)
        subtitles.save(out / "translation.json", dict(
            source_hash=subtitles.fingerprint(source),
            cues=[
                dict(id="u0001", ja_edit="", zh="去箱馆。", note="旧备注"),
                dict(id="u0002", ja_edit="", zh="一成不变的日常。", note=""),
                dict(id="u0003", ja_edit="", zh="", note=""),
            ],
            deleted=["u0003"],
            web_resolved=["u0001", "u0002"],
        ))
        return out

    def test_retranslate_missing_model_returns_422(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._setup_workspace(root, with_runtime=False)
            client = TestClient(studio_web.create_app(root), base_url="http://127.0.0.1")
            proj = client.get("/api/projects/demo").json()
            res = client.post("/api/projects/demo/retranslate", json={"revision": proj["revision"], "ids": ["u0001"]})
            self.assertEqual(res.status_code, 422)

    def test_retranslate_updates_only_selected_cues_with_glossary_and_keeps_source_immutable(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_dir = self._setup_workspace(root, with_runtime=True)
            source_before = (proj_dir / "source.ja.json").read_bytes()
            client = TestClient(studio_web.create_app(root), base_url="http://127.0.0.1")
            proj = client.get("/api/projects/demo").json()
            rev = proj["revision"]

            seen_prompts = []

            @contextmanager
            def fake_server(*_args):
                def complete(prompt):
                    seen_prompts.append(prompt)
                    return "去函馆。", False
                yield complete

            with patch.object(local_translation, "server", side_effect=fake_server):
                # Stale revision -> 409
                stale = client.post("/api/projects/demo/retranslate", json={"revision": "bad-rev", "ids": ["u0001"]})
                self.assertEqual(stale.status_code, 409)

                # Deleted cue -> 422
                deleted_res = client.post("/api/projects/demo/retranslate", json={"revision": rev, "ids": ["u0003"]})
                self.assertEqual(deleted_res.status_code, 422)

                # Valid retranslate for u0001 only
                ok = client.post("/api/projects/demo/retranslate", json={"revision": rev, "ids": ["u0001", "u0001"]})
                self.assertEqual(ok.status_code, 200, ok.text)
                body = ok.json()
                self.assertEqual(len(body["updated"]), 1)
                self.assertEqual(body["updated"][0]["id"], "u0001")
                self.assertEqual(body["updated"][0]["zh"], "去函馆。")

                cues = {c["id"]: c for c in body["project"]["cues"]}
                self.assertEqual(cues["u0001"]["zh"], "去函馆。")
                self.assertEqual(cues["u0001"]["note"], "")
                self.assertFalse(cues["u0001"]["resolved"])
                self.assertEqual(cues["u0002"]["zh"], "一成不变的日常。")
                self.assertTrue(cues["u0002"]["resolved"])

            self.assertEqual(len(seen_prompts), 1)
            self.assertIn("函館 翻译成 函馆", seen_prompts[0])
            self.assertEqual((proj_dir / "source.ja.json").read_bytes(), source_before)


if __name__ == "__main__":
    unittest.main()
