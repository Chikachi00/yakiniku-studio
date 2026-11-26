from importlib.util import find_spec
import unittest


available = all(find_spec(package) for package in ("cv2", "numpy", "PIL"))
if available:
    import cv2
    import numpy as np
    import manga


@unittest.skipUnless(available, "manga dependencies are optional")
class MangaLayoutTests(unittest.TestCase):
    def test_short_multicolumn_text_keeps_vertical_order(self):
        ink = np.zeros((128, 99), dtype=np.uint8)
        for x, end in ((0, 29), (38, 65), (79, 99)):
            for start, stop in ((0, 57), (60, 86), (91, 113), (120, 128)):
                ink[start:stop, x:end] = 255
        self.assertEqual(manga.text_direction(ink), "vertical")
        self.assertEqual(manga.text_direction(ink.T), "horizontal")

    def test_touching_bubbles_split_at_neck_and_ink_gap(self):
        mask = np.zeros((170, 260), dtype=np.uint8)
        cv2.circle(mask, (67, 85), 61, 255, -1)
        cv2.circle(mask, (193, 85), 61, 255, -1)
        mask[77:93, 119:141] = 255
        ink = np.zeros_like(mask)
        for left, right in ((35, 51), (64, 82), (177, 195), (208, 225)):
            ink[50:120, left:right] = 255
        parts = manga.split_bubbles(mask, ink)
        self.assertEqual(len(parts), 2)
        self.assertTrue(113 <= parts[0].stop <= 147)
        self.assertEqual(parts[0].stop, parts[1].start)

    def test_review_file_controls_order_and_protects_unmarked_boxes(self):
        left = (dict(box=[35, 25, 70, 65]), None, None)
        right = (dict(box=[90, 20, 125, 62]), None, None)
        extra = (dict(box=[85, 80, 125, 116]), None, None)
        marks = [["right", "dialogue", [92, 22, 122, 60]], ["left", "narration", [37, 27, 68, 63]],
                 ["missing", "dialogue", [1, 85, 31, 113]]]
        ordered, missing = manga.order_from_review([left, extra, right], marks, (140, 120), (140, 120))
        self.assertEqual([row[0].get("layout_id") for row in ordered], ["right", "left", None])
        self.assertEqual(missing, ["missing"])
        self.assertIn("needs_review", ordered[-1][0])

    def test_wide_multicolumn_vertical_bubble_stays_vertical(self):
        # Six vertical columns inside a wide 300x140 box (like page 7 top-left).
        ink = np.zeros((140, 300), dtype=np.uint8)
        for col in range(6):
            x = 12 + col * 48
            for row in range(4):
                y = 8 + row * 31
                ink[y:y+22, x:x+28] = 255
        self.assertEqual(manga.text_direction(ink), "vertical")

    def test_single_line_horizontal_text_stays_horizontal(self):
        from pathlib import Path
        from PIL import Image, ImageDraw, ImageFont

        # Single-line horizontal Japanese sentence (e.g. "今日は晴れです"): wide with inter-glyph gaps,
        # but only ~1 glyph tall so it must NOT be routed to vertical OCR.
        ink = np.zeros((32, 240), dtype=np.uint8)
        for index in range(7):
            x = 6 + index * 34
            ink[3:29, x:x+24] = 255
        self.assertEqual(manga.text_direction(ink), "horizontal")

        # Thin multi-stroke kana where most connected components are small horizontal bars/dots
        # (like Yu Gothic "ご利用ありがとうございました"): median component height is tiny, yet still horizontal.
        split = np.zeros((42, 480), dtype=np.uint8)
        for index in range(12):
            x = 6 + index * 40
            if index in (1, 5, 10):
                split[3:39, x:x+30] = 255
            else:
                split[4:12, x:x+28] = 255
                split[26:35, x:x+28] = 255
                split[4:10, x+22:x+29] = 255
        self.assertEqual(manga.text_direction(split), "horizontal")

        # Purely flat-stroke horizontal text (e.g. "ここここここ") has small component height everywhere,
        # but column widths match the line height so it must still stay horizontal.
        flat = np.zeros((34, 340), dtype=np.uint8)
        for index in range(8):
            x = 6 + index * 42
            flat[4:10, x:x+30] = 255
            flat[24:30, x:x+30] = 255
        self.assertEqual(manga.text_direction(flat), "horizontal")

        yu_gothic = Path(r"C:\Windows\Fonts\YuGothM.ttc")
        if yu_gothic.is_file():
            for size in (32, 44, 60):
                font = ImageFont.truetype(str(yu_gothic), size)
                for text in ("ご利用ありがとうございました", "今日は晴れです\n猫がいます"):
                    canvas = Image.new("L", (1400, 240), 255)
                    ImageDraw.Draw(canvas).multiline_text((20, 20), text, fill=0, font=font, spacing=max(4, size // 4))
                    mask = (np.asarray(canvas) < 210).astype(np.uint8) * 255
                    x, y, w, h = cv2.boundingRect(mask)
                    self.assertEqual(manga.text_direction(mask[y:y+h, x:x+w]), "horizontal", f"YuGothM@{size}:{text}")

    def test_normalize_ocr_cleans_vertical_punctuation_artifacts(self):
        self.assertEqual(manga.normalize_ocr("やば …! 見つかった …1!"), "やば…! 見つかった…!!")
        self.assertEqual(manga.normalize_ocr("| | 俺はこの少年に :…・決めた ||"), "——俺はこの少年に…決めた——")
        self.assertEqual(manga.normalize_ocr("ぐうっ |! 吐きそう… 1"), "ぐうっ!! 吐きそう…!")
        self.assertEqual(manga.normalize_ocr("注ぎ込んでやる——| 1!"), "注ぎ込んでやる——!!")
        self.assertEqual(manga.normalize_ocr("ーヶ月も可愛がってもらえなかった"), "一ヶ月も可愛がってもらえなかった")
        # Katakana prolonged sound mark "ー" before counter kanji must NOT be corrupted into "一".
        self.assertEqual(manga.normalize_ocr("エラー回数"), "エラー回数")
        self.assertEqual(manga.normalize_ocr("ユーザー数"), "ユーザー数")
        self.assertEqual(manga.normalize_ocr("カー用品"), "カー用品")

    def test_collect_review_items_centralizes_all_doubt_categories(self):
        project = {
            "schema": 1,
            "pages": [{
                "file": "02.png",
                "size": [200, 200],
                "missing_layout_ids": ["02-x"],
                "regions": [
                    {"id": "001-001", "layout_id": "02-a", "enabled": True, "confidence": 92,
                     "ja": "こんにちは", "zh": "你好", "note": ""},
                    {"id": "001-002", "layout_id": "02-b", "enabled": False, "confidence": 60,
                     "ja": "あ", "zh": "啊", "note": "", "needs_review": "OCR 置信度偏低，待复核。"},
                    {"id": "001-003", "layout_id": "02-c", "enabled": False, "confidence": 90,
                     "ja": "リンゴ", "zh": "梨", "note": "译文与词表不一致。", "needs_review": "译文与词表不一致。"},
                    {"id": "001-004", "enabled": False, "confidence": 75,
                     "ja": "ぶちゅ", "zh": "", "needs_review": "候选框未匹配已复核的文字区。"},
                    {"id": "001-005", "layout_id": "02-d", "enabled": True, "confidence": 90,
                     "ja": "長い", "zh": "很长很长", "note": "", "ja_ocr": "長ぃ"},
                ],
            }],
        }
        queue = manga.collect_review_items(project, blocked=[{"id": "001-005", "reason": "译文超出可嵌字范围"}])
        self.assertEqual(queue["summary"]["regions"], 5)
        self.assertEqual(queue["summary"]["enabled"], 2)
        self.assertEqual(queue["summary"]["missing_layout_count"], 1)
        self.assertEqual(queue["summary"]["blocked_count"], 1)
        self.assertEqual(queue["summary"]["glossary_corrected_count"], 1)
        self.assertEqual([item["kind"] for item in queue["items"]],
                         ["missing_layout", "low_confidence", "glossary_conflict", "unmatched_candidate", "overflow"])

    def test_glossary_conflict_disables_typesetting_and_preserves_original_pixels(self):
        from contextlib import contextmanager
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch
        from PIL import Image
        import local_translation

        if not manga.DEFAULT_FONT.is_file():
            self.skipTest("default Windows font unavailable")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "src"
            out_dir = root / "out"
            tess_dir = root / "tess"
            src_dir.mkdir()
            tess_dir.mkdir()
            for lang in ("jpn", "jpn_vert"):
                (tess_dir / f"{lang}.traineddata").write_bytes(b"")
            # Draw a simple white bubble on dark background with a horizontal line of ink inside.
            canvas = np.full((240, 320, 3), 40, dtype=np.uint8)
            cv2.ellipse(canvas, (160, 120), (120, 70), 0, 0, 360, (255, 255, 255), -1)
            for idx in range(5):
                x = 76 + idx * 34
                canvas[108:132, x:x+24] = (10, 10, 10)
            Image.fromarray(canvas).save(src_dir / "01.png")
            glossary = root / "glossary.tsv"
            glossary.write_text("リンゴ\t苹果\n", encoding="utf-8")

            def fake_ocr(command, **_kwargs):
                jobs = json.loads(Path(command[2]).read_text(encoding="utf-8"))
                return json.dumps([dict(id=job["id"], text="| リンゴを食べる |", confidence=95) for job in jobs])

            @contextmanager
            def fake_server(*_args):
                yield lambda _prompt: ("吃梨", False)

            args = SimpleNamespace(
                input=src_dir, out=out_dir, cache=root / "cache", tessdata=root / "tess",
                node="node", gpu_layers="0", glossary=glossary, direction="auto",
                reference=None, review_layout=None, font=manga.DEFAULT_FONT,
            )
            with patch.object(manga.subprocess, "check_output", side_effect=fake_ocr), \
                 patch.object(local_translation, "server", side_effect=fake_server):
                project = manga.build(args)
            region = project["pages"][0]["regions"][0]
            self.assertEqual(region["ja"], "——リンゴを食べる——")
            self.assertEqual(region["ja_raw_ocr"], "| リンゴを食べる |")
            self.assertEqual(region["zh"], "吃梨")
            self.assertIn("词表不一致", region["note"])
            self.assertFalse(region["enabled"])
            self.assertIn("词表不一致", region["needs_review"])
            manga.render(out_dir, manga.DEFAULT_FONT)
            original = np.asarray(Image.open(out_dir / "001/original.png").convert("RGB"))
            translated = np.asarray(Image.open(out_dir / "001/translated.png").convert("RGB"))
            self.assertTrue(np.array_equal(original, translated))

    def test_typesetting_keeps_opening_quotes_attached_and_supports_vertical_boxes(self):
        if not manga.DEFAULT_FONT.is_file():
            self.skipTest("default Windows font unavailable")
        lines, _, _ = manga.fit_text("请允许我为您提供“特别服务”。", 170, 260, manga.DEFAULT_FONT)
        self.assertTrue(all(not line.endswith("“") for line in lines), lines)
        vertical = manga.fit_vertical_text("今年25岁，结婚才1年……「特别服务」！", 120, 320, manga.DEFAULT_FONT)
        self.assertIsNotNone(vertical)
        columns, _, _, _ = vertical
        flat = "".join("".join(col) for col in columns)
        self.assertIn("25", flat)
        self.assertIn("︙", flat)
        self.assertIn("﹁", flat)
        self.assertIn("﹂", flat)

    def test_render_rejects_mismatched_mask_dimensions(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from PIL import Image
        import subtitles

        if not manga.DEFAULT_FONT.is_file():
            self.skipTest("default Windows font unavailable")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            page_dir = root / "001"
            page_dir.mkdir()
            Image.new("RGB", (200, 200), "#ffffff").save(page_dir / "original.png")
            Image.new("L", (40, 40), 0).save(page_dir / "mask-001-001.png")
            subtitles.save(root / "pages.json", {
                "schema": 1,
                "pages": [{
                    "file": "01.png", "size": [200, 200],
                    "regions": [{
                        "id": "001-001", "box": [10, 10, 90, 90], "text_box": [15, 15, 85, 85],
                        "direction": "horizontal", "ja": "テスト", "zh": "测试", "enabled": True, "confidence": 90,
                    }],
                }],
            })
            with self.assertRaisesRegex(ValueError, "掩码尺寸"):
                manga.render(root, manga.DEFAULT_FONT)
