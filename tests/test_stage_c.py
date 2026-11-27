import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from glossary_store import GlossaryStore, manga_term_hints
import studio_web
import subtitles
from web_jobs import JobStore, append_log, job_diagnostics, tail_lines


async def _asgi_request(app, method: str, path: str, body: dict | None = None) -> tuple[int, dict | str]:
    raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
    headers = [(b"host", b"127.0.0.1")]
    if body is not None:
        headers.append((b"content-type", b"application/json"))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8765),
    }
    sent = False
    status_code = 500
    chunks: list[bytes] = []

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": raw_body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    text = b"".join(chunks).decode("utf-8", errors="replace")
    try:
        return status_code, json.loads(text) if text else {}
    except json.JSONDecodeError:
        return status_code, text


def _call(app, method: str, path: str, body: dict | None = None):
    return asyncio.run(_asgi_request(app, method, path, body))


class StageCTests(unittest.TestCase):
    def test_glossary_store_crud_conflict_and_manga_term_hints(self):
        with TemporaryDirectory() as tmp:
            store = GlossaryStore(Path(tmp))
            created = store.create(
                "Aqours 通用词表",
                terms=[{"ja": "Aqours", "zh": "Aqours", "aliases": ["アクア"]}],
            )
            self.assertEqual(created["count"], 1)
            self.assertIn("Aqours\tAqours\tアクア", created["tsv"])

            with self.assertRaises(ValueError):
                store.create("aqours 通用词表", terms=[])

            with self.assertRaises(PermissionError):
                store.update(created["id"], revision="wrong-rev", name="改名", terms=created["terms"])

            updated = store.update(
                created["id"],
                revision=created["revision"],
                name="Aqours 全系列",
                terms=[
                    {"ja": "Aqours", "zh": "Aqours", "aliases": ["アクア"]},
                    {"ja": "憑依", "zh": "附身", "aliases": ["紗依"]},
                ],
            )
            self.assertEqual(updated["count"], 2)
            self.assertEqual(updated["name"], "Aqours 全系列")

            manga_project = {
                "pages": [
                    {
                        "file": "001.png",
                        "regions": [
                            {"id": "r1", "ja": "これはアクアの紗依だ"},
                            {"id": "r2", "ja": "関係ない台詞"},
                        ],
                    }
                ]
            }
            hints = manga_term_hints(manga_project, updated["terms"])
            self.assertIn("1:r1", hints)
            self.assertNotIn("1:r2", hints)
            self.assertEqual(hints["1:r1"]["suggested"], "これはAqoursの憑依だ")

            store.delete(created["id"])
            self.assertEqual(store.list_payload()["glossaries"], [])

    def test_job_logs_tail_and_interrupted_diagnostics(self):
        with TemporaryDirectory() as tmp:
            output = Path(tmp)
            store = JobStore(output)
            job = {
                "id": "abc123",
                "project": "web-abc123",
                "media_name": "radio.m4a",
                "input": {"name": "radio.m4a", "size": 10, "mtime_ns": 1},
                "request": {"media": "m1", "start": 0, "duration": 60},
                "state": "running",
                "label": "正在本地分批翻译",
                "step": 3,
                "completed": 2,
                "total": 4,
                "available": True,
                "error": "",
                "logs": [],
            }
            job["logs"] = append_log(job, "开始翻译", step=3)
            store.save(job, error_tail=tail_lines("line1\n\nline2\nline3\n", limit=2))

            reopened = JobStore(output)
            diag = job_diagnostics(reopened.jobs["abc123"], kind="subtitle")
            self.assertEqual(diag["state"], "interrupted")
            self.assertEqual(diag["error_tail"], ["line2", "line3"])
            self.assertEqual(len(diag["logs"]), 2)
            self.assertEqual(diag["logs"][-1]["level"], "warn")

    def test_shared_glossary_manga_linkage_confirm_clean_and_unified_jobs_api(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manga_dir = root / "data/output/manga/book-1"
            manga_dir.mkdir(parents=True)
            pages = {
                "schema": 1,
                "style": {"font": "yahei", "font_size": None, "fill": "#16131a", "outline": "auto", "outline_color": "#fcfaf7"},
                "pages": [
                    {
                        "file": "001.png",
                        "size": [800, 1200],
                        "regions": [
                            {"id": "clean_ok", "box": [10, 10, 100, 100], "text_box": [15, 15, 95, 95], "direction": "vertical",
                             "ja": "紗依した", "zh": "附身了", "enabled": True, "confidence": 95, "reviewed": False},
                            {"id": "needs_flag", "box": [120, 10, 220, 100], "text_box": [125, 15, 215, 95], "direction": "vertical",
                             "ja": "20歳", "zh": "30岁", "enabled": True, "confidence": 92, "needs_review": "数字不一致", "reviewed": False},
                            {"id": "blocked_box", "box": [240, 10, 340, 100], "text_box": [245, 15, 335, 95], "direction": "vertical",
                             "ja": "テスト", "zh": "测试", "enabled": True, "confidence": 90, "reviewed": False},
                            {"id": "disabled_box", "box": [360, 10, 460, 100], "text_box": [365, 15, 455, 95], "direction": "vertical",
                             "ja": "効果音", "zh": "音效", "enabled": False, "confidence": 85, "reviewed": False},
                            {"id": "empty_zh", "box": [480, 10, 580, 100], "text_box": [485, 15, 575, 95], "direction": "vertical",
                             "ja": "空", "zh": "   ", "enabled": True, "confidence": 90, "reviewed": False},
                        ],
                    }
                ],
            }
            subtitles.save(manga_dir / "pages.json", pages)
            subtitles.save(manga_dir / "render-status.json", {
                "blocked": [{"page": "001.png", "page_index": 1, "id": "blocked_box", "reason": "文字溢出"}],
            })

            # Seed one subtitle job and one manga job for unified /api/jobs verification
            sub_store = JobStore(root / "data/output/subtitles")
            sub_store.save({
                "id": "sub1", "project": "web-sub1", "media_name": "ep01.m4a",
                "input": {"name": "ep01.m4a", "size": 1, "mtime_ns": 1},
                "request": {"media": "m1", "start": 0, "duration": 60},
                "state": "error", "label": "正在本地分批翻译", "step": 3, "completed": 2, "total": 4,
                "available": True, "error": "llama-server exited", "error_tail": ["err line A", "err line B"],
                "logs": [{"at": "2026-11-27T00:00:00+00:00", "step": 3, "level": "error", "message": "失败"}],
            })
            subtitles.save(root / "data/output/manga/.manga-jobs.json", {
                "mjob1": {
                    "id": "mjob1", "project": "book-1", "name": "第一话",
                    "state": "done", "label": "漫画初稿已就绪", "step": 4, "completed": 4, "total": 4,
                    "available": True, "error": "", "error_tail": [],
                    "logs": [{"at": "2026-11-27T00:01:00+00:00", "step": 4, "level": "info", "message": "完成"}],
                    "updated_ns": 9999999999,
                }
            })

            app = studio_web.create_app(root)

            # 1. Create shared glossary via HTTP API
            code, created = _call(app, "POST", "/api/glossaries", {
                "name": "共享词表",
                "terms": [{"ja": "憑依", "zh": "附身", "aliases": ["紗依"]}],
            })
            self.assertEqual(code, 201)
            gid = created["id"]

            # 2. Attach shared glossary + custom term to manga project and verify term_hints
            code, g_resp = _call(app, "PUT", "/api/manga/projects/book-1/glossary", {
                "glossary_id": gid,
                "glossary_text": "テスト\t测试术语",
            })
            self.assertEqual(code, 200)
            self.assertIn("1:clean_ok", g_resp["term_hints"])
            self.assertEqual(g_resp["term_hints"]["1:clean_ok"]["suggested"], "憑依した")
            self.assertIn("1:blocked_box", g_resp["term_hints"])

            # 3. Safe batch confirm-clean on page 1: ONLY clean_ok should flip to reviewed=True
            code, proj = _call(app, "GET", "/api/manga/projects/book-1")
            self.assertEqual(code, 200)
            code, confirmed = _call(app, "POST", "/api/manga/projects/book-1/pages/1/confirm-clean", {
                "revision": proj["revision"],
            })
            self.assertEqual(code, 200)
            self.assertEqual(confirmed["confirmed_count"], 1)
            by_id = {r["id"]: r for r in confirmed["regions"]}
            self.assertTrue(by_id["clean_ok"]["reviewed"])
            self.assertFalse(by_id["needs_flag"]["reviewed"])
            self.assertFalse(by_id["blocked_box"]["reviewed"])
            self.assertFalse(by_id["disabled_box"]["reviewed"])
            self.assertFalse(by_id["empty_zh"]["reviewed"])

            # 4. Unified /api/jobs & /api/jobs/{id}/logs cover both subtitle and manga jobs
            code, jobs_resp = _call(app, "GET", "/api/jobs")
            self.assertEqual(code, 200)
            kinds = {item["id"]: item["kind"] for item in jobs_resp["jobs"]}
            self.assertEqual(kinds, {"sub1": "subtitle", "mjob1": "manga"})

            code, log_resp = _call(app, "GET", "/api/jobs/sub1/logs")
            self.assertEqual(code, 200)
            self.assertEqual(log_resp["error_tail"], ["err line A", "err line B"])

            # 5. Read-only /api/diagnostics endpoint works
            code, diag_resp = _call(app, "GET", "/api/diagnostics")
            self.assertEqual(code, 200)
            self.assertIn("ready", diag_resp)
            self.assertIn("checks", diag_resp)

    def test_manga_delete_box_ocr_exclamation_and_complex_background_inpaint(self):
        import numpy as np
        from PIL import Image
        import manga

        # 1. Text-only normalize_ocr preserves real nickname "リリ" and katakana words
        self.assertEqual(manga.normalize_ocr("リリ"), "リリ")
        self.assertEqual(manga.normalize_ocr("待ってリリ"), "待ってリリ")
        self.assertEqual(manga.normalize_ocr("えっ!?リ"), "えっ!?!")
        self.assertEqual(manga.normalize_ocr("リリーさん"), "リリーさん")
        self.assertEqual(manga.normalize_ocr("ゴリラ"), "ゴリラ")
        self.assertEqual(manga.normalize_ocr("ミリリットル"), "ミリリットル")

        # 1b. Visual exclamation-dot check converts "リリ" -> "!!" ONLY when detached bottom dots exist
        katakana_ink = np.zeros((80, 60), dtype=np.uint8)
        katakana_ink[10:35, 10:15] = 255
        katakana_ink[10:55, 22:27] = 255  # vertical strokes without detached dots
        self.assertIsNone(manga.visual_exclamation_tail("リリ", katakana_ink))

        excl_ink = np.zeros((80, 60), dtype=np.uint8)
        excl_ink[10:42, 12:18] = 255; excl_ink[48:55, 12:18] = 255  # first "!"
        excl_ink[10:42, 32:38] = 255; excl_ink[48:55, 32:38] = 255  # second "!"
        self.assertEqual(manga.visual_exclamation_tail("リリ", excl_ink), ("", 2, (0, 10, 60, 55)))
        mixed = np.zeros((120, 60), dtype=np.uint8)
        mixed[:60] = excl_ink[:60]
        mixed[70:110, 14:36] = 255
        self.assertIsNone(manga.visual_exclamation_tail("急げ!!リリ", mixed > 0))
        self.assertTrue(manga._same_ocr_stem("分カってます", "分 かってます"))
        self.assertFalse(manga._same_ocr_stem("急げ!!", "急げ!!リリ"))

        # 2. Complex background inpaint removes dark stroke with ZERO out-of-mask pixel modifications
        rng = np.random.default_rng(42)
        image_patch = rng.integers(110, 175, size=(80, 80, 3), dtype=np.uint8)
        image_patch[35:45, 20:60] = 15  # dark text stroke on textured grey background
        mask = np.zeros((80, 80), dtype=np.uint8)
        mask[34:46, 19:61] = 255
        cleaned = manga._inpaint_region(image_patch, mask)
        self.assertGreater(float(cleaned[35:45, 20:60].mean()), 110.0)
        self.assertTrue(np.array_equal(cleaned[mask == 0], image_patch[mask == 0]))

        # 3. Delete mis-drawn box via layout API restores clean artwork and removes mask file
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            book = root / "data/output/manga/book-del"
            pdir = book / "001"
            pdir.mkdir(parents=True)
            img = np.full((200, 200, 3), 240, dtype=np.uint8)
            img[50:70, 50:70] = 30
            Image.fromarray(img).save(pdir / "original.png")
            mask_img = np.full((60, 60), 255, dtype=np.uint8)
            Image.fromarray(mask_img).save(pdir / "mask-001-001.png")
            pages = {
                "schema": 1,
                "style": dict(manga.DEFAULT_STYLE),
                "pages": [{
                    "file": "001.png",
                    "size": [200, 200],
                    "regions": [{
                        "id": "001-001", "box": [30, 30, 90, 90], "text_box": [35, 35, 85, 85],
                        "direction": "horizontal", "ja": "誤検出", "zh": "误检",
                        "enabled": True, "confidence": 80, "reviewed": False,
                    }],
                }],
            }
            subtitles.save(book / "pages.json", pages)
            manga.render(book, manga.DEFAULT_FONT)
            app = studio_web.create_app(root)
            code, proj = _call(app, "GET", "/api/manga/projects/book-del")
            self.assertEqual(code, 200)
            endpoint = "/api/manga/projects/book-del/pages/1/layout"
            body = {
                "revision": proj["revision"],
                "action": "delete",
                "region_id": "001-001",
            }
            if sys.platform == "win32":
                mask = pdir / "mask-001-001.png"
                with mask.open("rb"):
                    self.assertEqual(_call(app, "PUT", endpoint, body)[0], 500)
                self.assertEqual(subtitles.read(book / "pages.json"), pages)
                self.assertTrue(mask.is_file())
            replace = Path.replace

            def fail_metadata_publish(source, target):
                if target == book / "pages.json":
                    raise PermissionError("forced publication failure")
                return replace(source, target)

            with patch.object(Path, "replace", fail_metadata_publish):
                self.assertEqual(_call(app, "PUT", endpoint, body)[0], 500)
            self.assertEqual(subtitles.read(book / "pages.json"), pages)
            self.assertTrue((pdir / "mask-001-001.png").is_file())
            self.assertTrue(manga.export_book_zip(book).startswith(b"PK"))
            code, deleted = _call(app, "PUT", endpoint, body)
            self.assertEqual(code, 200)
            self.assertEqual(deleted["regions"], [])
            self.assertEqual(deleted["selected_id"], "")
            self.assertFalse((pdir / "mask-001-001.png").exists())
            restored = np.array(Image.open(pdir / "translated.png").convert("RGB"))
            self.assertLess(float(restored[50:70, 50:70].mean()), 50.0)

        # 4. Atomic delete rollback: if render_page fails on another region, deleted region's mask stays intact & ZIP works
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            book = root / "data/output/manga/book-rollback"
            pdir = book / "001"
            pdir.mkdir(parents=True)
            img = np.full((240, 240, 3), 240, dtype=np.uint8)
            Image.fromarray(img).save(pdir / "original.png")
            Image.fromarray(img).save(pdir / "clean.png")
            Image.fromarray(img).save(pdir / "translated.png")
            Image.fromarray(np.full((60, 60), 255, dtype=np.uint8)).save(pdir / "mask-001-001.png")
            # Deliberately mismatched mask size for 001-002 to force render_page() ValueError
            Image.fromarray(np.full((10, 10), 255, dtype=np.uint8)).save(pdir / "mask-001-002.png")
            pages = {
                "schema": 1,
                "style": dict(manga.DEFAULT_STYLE),
                "pages": [{
                    "file": "001.png",
                    "size": [240, 240],
                    "regions": [
                        {"id": "001-001", "box": [20, 20, 80, 80], "text_box": [25, 25, 75, 75],
                         "direction": "horizontal", "ja": "甲", "zh": "甲",
                         "enabled": True, "confidence": 90, "reviewed": False},
                        {"id": "001-002", "box": [120, 20, 180, 80], "text_box": [125, 25, 175, 75],
                         "direction": "horizontal", "ja": "乙", "zh": "乙",
                         "enabled": True, "confidence": 90, "reviewed": False},
                    ],
                }],
            }
            subtitles.save(book / "pages.json", pages)
            app = studio_web.create_app(root)
            code, proj = _call(app, "GET", "/api/manga/projects/book-rollback")
            self.assertEqual(code, 200)
            code, err = _call(app, "PUT", "/api/manga/projects/book-rollback/pages/1/layout", {
                "revision": proj["revision"],
                "action": "delete",
                "region_id": "001-001",
            })
            self.assertEqual(code, 422)
            # pages.json still has 001-001 AND mask-001-001.png was NOT deleted
            after_pages = subtitles.read(book / "pages.json")
            self.assertEqual([r["id"] for r in after_pages["pages"][0]["regions"]], ["001-001", "001-002"])
            self.assertTrue((pdir / "mask-001-001.png").is_file())
            # ZIP export still succeeds without crashing
            zip_bytes = manga.export_book_zip(book)
            self.assertGreater(len(zip_bytes), 100)


if __name__ == "__main__":
    unittest.main()
