from importlib.util import find_spec
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw

import subtitles

available = all(find_spec(package) for package in ("cv2", "numpy", "PIL", "fastapi", "uvicorn", "pypdfium2"))
if available:
    import manga
    import studio_web
    import uvicorn


def _make_sample_project(root: Path):
    page1 = root / "001"
    page2 = root / "002"
    page1.mkdir(parents=True)
    page2.mkdir(parents=True)
    for folder, color in ((page1, "#ffffff"), (page2, "#fafafa")):
        Image.new("RGB", (320, 420), color).save(folder / "original.png")
        Image.new("RGB", (320, 420), color).save(folder / "reference.png")
    Image.new("L", (140, 120), 0).save(page1 / "mask-001-001.png")
    Image.new("L", (140, 120), 0).save(page2 / "mask-002-001.png")
    Image.new("L", (140, 120), 0).save(page2 / "mask-002-002.png")
    project = {
        "schema": 1,
        "pages": [
            {
                "file": "01.png",
                "size": [320, 420],
                "regions": [{
                    "id": "001-001", "layout_id": "01-a",
                    "box": [40, 40, 180, 160], "text_box": [48, 48, 172, 152],
                    "direction": "vertical", "ja": "こんにちは", "zh": "你好",
                    "enabled": True, "confidence": 92, "note": "",
                }],
            },
            {
                "file": "02.png",
                "size": [320, 420],
                "regions": [
                    {
                        "id": "002-001", "layout_id": "12-h",
                        "box": [40, 40, 180, 160], "text_box": [48, 48, 172, 152],
                        "direction": "vertical", "ja": "ぐっすり眠れたな", "zh": "终于可以好好睡一觉了",
                        "enabled": True, "confidence": 89, "note": "",
                    },
                    {
                        "id": "002-002", "layout_id": "12-k",
                        "box": [40, 220, 180, 340], "text_box": [48, 228, 172, 332],
                        "direction": "vertical", "ja": "お姉さん、さようなちら…",
                        "ja_raw_ocr": "お姉さん、 さようなちら…",
                        "zh": "姐姐，请稍等一下……",
                        "enabled": False, "confidence": 73, "note": "",
                        "needs_review": "OCR 置信度偏低，待复核。",
                    },
                ],
            },
        ],
    }
    subtitles.save(root / "pages.json", project)
    manga.render(root, manga.DEFAULT_FONT)
    return project


@unittest.skipUnless(available, "manga web dependencies are optional")
class MangaWorkbenchTests(unittest.TestCase):
    def test_displaced_text_is_queued_without_changing_art(self):
        if not manga.DEFAULT_FONT.is_file():
            self.skipTest("default Windows font unavailable")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = _make_sample_project(root)
            page = root / "001"
            region = project["pages"][0]["regions"][0]
            region.update(text_box=[110, 60, 170, 120], reviewed=True)
            mask = np.zeros((120, 140), dtype=np.uint8)
            mask[22:53, 15:32] = 255
            Image.fromarray(mask).save(page / "mask-001-001.png")
            manga.render_page(root, manga.DEFAULT_FONT, 1, edited_project=project)
            queue = subtitles.read(root / "review-queue.json")
            self.assertEqual(queue["summary"]["layout_risk_count"], 1)
            self.assertEqual(queue["summary"]["overflow_count"], 0)
            self.assertEqual(queue["items"][0]["kind"], "layout_risk")
            with Image.open(page / "original.png") as image:
                original = np.asarray(image).copy()
            for name in ("clean.png", "translated.png"):
                with Image.open(page / name) as image:
                    self.assertTrue(np.array_equal(np.asarray(image), original))

    def test_layout_edits_create_masks_and_wait_for_confirmation(self):
        if not manga.DEFAULT_FONT.is_file():
            self.skipTest("default Windows font unavailable")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = _make_sample_project(root)
            page = root / "001"
            original = Image.new("RGB", (320, 420), "white")
            draw = ImageDraw.Draw(original)
            draw.rectangle((65, 63, 70, 82), fill="black")
            draw.rectangle((126, 62, 132, 83), fill="black")
            draw.rectangle((197, 68, 204, 88), fill="black")
            original.save(page / "original.png")
            boxes = [(54, 55, 94, 110), (115, 54, 152, 110)]
            selected, masks = manga.edit_layout(root, project, 1, "split", region_id="001-001", boxes=boxes)
            self.assertEqual(selected, "001-001")
            regions = project["pages"][0]["regions"]
            self.assertEqual([r["id"] for r in regions], ["001-001", "001-002"])
            self.assertTrue(all(r["ja_initial"] == "こんにちは" and not r["enabled"] for r in regions))
            added, extra = manga.edit_layout(root, project, 1, "add", boxes=[(189, 58, 228, 113)])
            self.assertEqual(added, "001-003")
            manga.edit_layout(root, project, 1, "move", region_id=added, position=2)
            self.assertEqual([r["id"] for r in regions], ["001-001", "001-003", "001-002"])
            manga.apply_region_edit(regions[0], zh="甲", enabled=True)
            manga.render_page(root, manga.DEFAULT_FONT, 1, edited_project=project, new_masks={**masks, **extra})
            with Image.open(page / "translated.png") as image:
                self.assertTrue(np.array_equal(np.asarray(image), np.asarray(original)))
            queue = subtitles.read(root / "review-queue.json")
            self.assertEqual(queue["items"][0]["kind"], "manual_confirmation")
            self.assertTrue((page / "mask-001-003.png").is_file())
            manga.apply_region_edit(regions[0], reviewed=True)
            manga.render_page(root, manga.DEFAULT_FONT, 1, edited_project=project)
            with Image.open(page / "translated.png") as image:
                changed = np.any(np.asarray(image) != np.asarray(original), axis=2)
            self.assertTrue(changed[55:110, 54:94].any())
            changed[55:110, 54:94] = False
            self.assertFalse(changed.any())
            selected, rebuilt = manga.edit_layout(root, project, 1, "redraw",
                                                  region_id="001-001", boxes=[(53, 52, 96, 112)])
            self.assertEqual(selected, "001-001")
            self.assertEqual(regions[0]["zh"], "甲")
            self.assertFalse(regions[0]["reviewed"])
            manga.render_page(root, manga.DEFAULT_FONT, 1, edited_project=project, new_masks=rebuilt)
            with Image.open(page / "translated.png") as image:
                self.assertTrue(np.array_equal(np.asarray(image), np.asarray(original)))
            with self.assertRaises(ValueError):
                manga.edit_layout(root, project, 1, "split", region_id="001-001", boxes=[boxes[0], boxes[0]])

    def test_single_page_render_review_approval_provenance_and_exports(self):
        if not manga.DEFAULT_FONT.is_file():
            self.skipTest("default Windows font unavailable")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_sample_project(root)
            queue0 = subtitles.read(root / "review-queue.json")
            self.assertEqual(queue0["summary"]["review_count"], 1)
            self.assertEqual(queue0["summary"]["unreviewed_enabled_count"], 2)
            self.assertEqual(queue0["summary"]["reviewed_count"], 0)
            p1_before = (root / "001/translated.png").read_bytes()
            p1_mtime = (root / "001/translated.png").stat().st_mtime_ns

            # Fix low-confidence 12-k, enable typesetting, mark reviewed, and re-render ONLY page 2.
            project = subtitles.read(root / "pages.json")
            r_k = project["pages"][1]["regions"][1]
            manga.apply_region_edit(
                r_k, ja="お姉さん、さようなら…", zh="姐姐，再见……", enabled=True, reviewed=True,
            )
            subtitles.save(root / "pages.json", project)
            blocked = manga.render(root, manga.DEFAULT_FONT, page_index=2)
            self.assertEqual(blocked, [])
            # Page 1 was NOT touched by single-page re-render of page 2.
            self.assertEqual((root / "001/translated.png").read_bytes(), p1_before)
            self.assertEqual((root / "001/translated.png").stat().st_mtime_ns, p1_mtime)

            # Original OCR provenance is preserved while stale review alert is cleared.
            saved = subtitles.read(root / "pages.json")
            saved_k = saved["pages"][1]["regions"][1]
            self.assertEqual(saved_k["ja_initial"], "お姉さん、さようなちら…")
            self.assertEqual(saved_k["ja_raw_ocr"], "お姉さん、 さようなちら…")
            self.assertEqual(saved_k["confidence"], 73)
            self.assertEqual(saved_k["initial_needs_review"], "OCR 置信度偏低，待复核。")
            self.assertTrue(saved_k["reviewed"])
            queue1 = subtitles.read(root / "review-queue.json")
            self.assertEqual(queue1["summary"]["review_count"], 0)
            self.assertEqual(queue1["summary"]["reviewed_count"], 1)

            # High-confidence 12-h can also be edited and approved.
            r_h = saved["pages"][1]["regions"][0]
            manga.apply_region_edit(r_h, zh="睡得真舒服", reviewed=True)
            subtitles.save(root / "pages.json", saved)
            manga.render(root, manga.DEFAULT_FONT, page_index=2)
            queue2 = subtitles.read(root / "review-queue.json")
            self.assertEqual(queue2["summary"]["reviewed_count"], 2)
            self.assertEqual(queue2["summary"]["unreviewed_enabled_count"], 1)

            # Overflow MUST remain in review queue even if marked reviewed=True.
            saved2 = subtitles.read(root / "pages.json")
            manga.apply_region_edit(saved2["pages"][1]["regions"][0], zh="这是一段极长极长肯定超出气泡范围的中文译文" * 8, reviewed=True)
            subtitles.save(root / "pages.json", saved2)
            blocked_over = manga.render(root, manga.DEFAULT_FONT, page_index=2)
            self.assertEqual([item["id"] for item in blocked_over], ["002-001"])
            queue3 = subtitles.read(root / "review-queue.json")
            self.assertEqual(queue3["summary"]["blocked_count"], 1)
            self.assertEqual([item["kind"] for item in queue3["items"]], ["overflow"])

            # Whole-book PDF & ZIP export.
            pdf_bytes = manga.export_book_pdf(root, "translated")
            self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
            pdf_file = root / "out.pdf"
            pdf_file.write_bytes(pdf_bytes)
            self.assertEqual(manga.pdf_page_count(pdf_file), 2)
            zip_bytes = manga.export_book_zip(root)
            with ZipFile(BytesIO(zip_bytes)) as zf:
                names = set(zf.namelist())
                self.assertIn("pages.json", names)
                self.assertIn("review-queue.json", names)
                self.assertIn("translated/01.png", names)
                self.assertIn("translated/02.png", names)
                self.assertIn("clean/02.png", names)
                self.assertIn("001/original.png", names)
                self.assertIn("002/reference.png", names)
                self.assertIn("002/mask-002-002.png", names)
                restored = root / "restored"
                zf.extractall(restored)
            self.assertEqual(manga.render(restored, manga.DEFAULT_FONT), blocked_over)
            self.assertEqual(subtitles.read(restored / "pages.json"), saved2)
            self.assertEqual((restored / "002/translated.png").read_bytes(),
                             (root / "002/translated.png").read_bytes())

    def test_failed_page_publication_restores_previous_render_and_metadata(self):
        if not manga.DEFAULT_FONT.is_file():
            self.skipTest("default Windows font unavailable")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = _make_sample_project(root)
            page = root / "002"
            originals = (page / "clean.png", page / "translated.png", root / "pages.json",
                         root / "render-status.json", root / "review-queue.json", page / "mask-002-001.png")
            before = [path.read_bytes() for path in originals]
            manga.apply_region_edit(project["pages"][1]["regions"][0], zh="睡得真舒服", reviewed=True)
            replace = Path.replace

            def fail_final_commit(source, destination):
                if destination == root / "pages.json":
                    raise PermissionError("forced write failure")
                return replace(source, destination)

            with patch.object(Path, "replace", fail_final_commit):
                with self.assertRaises(PermissionError):
                    manga.render_page(root, manga.DEFAULT_FONT, 2, edited_project=project,
                                      new_masks={"002-001": np.full((120, 140), 255, dtype=np.uint8)})
            self.assertEqual([path.read_bytes() for path in originals], before)

    def test_book_style_rolls_back_on_invalid_second_page(self):
        if not manga.DEFAULT_FONT.is_file():
            self.skipTest("default Windows font unavailable")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = _make_sample_project(root)
            paths = [root / "001/translated.png", root / "002/translated.png", root / "pages.json",
                     root / "review-queue.json", root / "render-status.json"]
            before = [path.read_bytes() for path in paths]
            project["style"] = {**manga.DEFAULT_STYLE, "font_size": 22, "outline": "off"}
            Image.new("L", (1, 1), 0).save(root / "002/mask-002-001.png")
            with self.assertRaises(ValueError):
                manga.render_page(root, manga.DEFAULT_FONT, None, edited_project=project)
            self.assertEqual([path.read_bytes() for path in paths], before)

    def test_web_api_edit_conflict_upload_and_export(self):
        if not manga.DEFAULT_FONT.is_file():
            self.skipTest("default Windows font unavailable")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_dir = root / "data/output/manga/sample-book"
            _make_sample_project(proj_dir)
            app = studio_web.create_app(root)
            config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
            server = uvicorn.Server(config)
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            while not server.started:
                threading.Event().wait(0.02)
            port = server.servers[0].sockets[0].getsockname()[1]
            base = f"http://127.0.0.1:{port}"
            client = build_opener(ProxyHandler({}))
            try:
                def get_json(path):
                    with client.open(base + path) as resp:
                        return json.loads(resp.read().decode("utf-8"))

                lib = get_json("/api/manga/library")
                self.assertEqual([p["id"] for p in lib["projects"]], ["sample-book"])

                proj = get_json("/api/manga/projects/sample-book")
                self.assertEqual(len(proj["pages"]), 2)
                self.assertTrue(proj["pages"][0]["has_reference"])
                rev = proj["revision"]

                # Edit 12-k via PUT and approve
                req = Request(
                    f"{base}/api/manga/projects/sample-book/pages/2/regions/002-002",
                    data=json.dumps({
                        "revision": rev, "ja": "お姉さん、さようなら…", "zh": "姐姐，再见……",
                        "enabled": True, "reviewed": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PUT",
                )
                mask = proj_dir / "002/mask-002-002.png"
                original_mask = mask.read_bytes()
                page = proj_dir / "002"
                files = (proj_dir / "pages.json", proj_dir / "review-queue.json",
                         proj_dir / "render-status.json", page / "clean.png", page / "translated.png")
                before = [path.read_bytes() for path in files]
                Image.new("L", (1, 1), 0).save(mask)
                with self.assertRaises(HTTPError) as failed:
                    client.open(req)
                self.assertEqual(failed.exception.code, 422)
                self.assertEqual([path.read_bytes() for path in files], before)
                self.assertEqual(get_json("/api/manga/projects/sample-book")["revision"], rev)
                mask.write_bytes(original_mask)
                with client.open(req) as resp:
                    updated = json.loads(resp.read().decode("utf-8"))
                self.assertNotEqual(updated["revision"], rev)
                self.assertEqual(updated["review_queue"]["summary"]["review_count"], 0)
                self.assertEqual(updated["region"]["ja_initial"], "お姉さん、さようなちら…")

                # Stale revision must be rejected with 409
                stale = Request(
                    f"{base}/api/manga/projects/sample-book/pages/2/regions/002-001",
                    data=json.dumps({"revision": rev, "zh": "睡得真舒服"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PUT",
                )
                with self.assertRaises(HTTPError) as ctx:
                    client.open(stale)
                self.assertEqual(ctx.exception.code, 409)

                layout = Request(
                    f"{base}/api/manga/projects/sample-book/pages/2/layout",
                    data=json.dumps({"revision": updated["revision"], "action": "move",
                                     "region_id": "002-002", "position": 1}).encode(),
                    headers={"Content-Type": "application/json"}, method="PUT",
                )
                with client.open(layout) as resp:
                    moved = json.load(resp)
                self.assertEqual([r["id"] for r in moved["regions"]], ["002-002", "002-001"])
                with client.open(f"{base}/api/manga/projects/sample-book/pages/2/regions/002-002/mask") as resp:
                    self.assertEqual(resp.headers.get_content_type(), "image/png")

                project_url = f"{base}/api/manga/projects/sample-book"
                style = {**lib["recommended_style"], "font_size": 22, "fill": "#ab1432",
                         "outline": "always", "outline_color": "#3750ad"}
                self.assertIn(style["font"], [font["id"] for font in lib["typefaces"]])
                preview_url = f"{project_url}/pages/1/style-preview?region_id=001-001"
                style_req = {**style, "revision": moved["revision"]}

                def send_style(url, body, method="POST"):
                    return client.open(Request(url, data=json.dumps(body).encode(),
                                               headers={"Content-Type": "application/json"}, method=method))

                pages = [proj_dir / f"{index:03}/translated.png" for index in (1, 2)]
                originals = [proj_dir / f"{index:03}/original.png" for index in (1, 2)]
                original_bytes = [path.read_bytes() for path in originals]
                before_preview = [path.read_bytes() for path in pages + [proj_dir / "pages.json"]]
                with send_style(preview_url, style_req) as resp:
                    self.assertEqual(resp.headers.get_content_type(), "image/png")
                    self.assertEqual(resp.headers["X-Manga-Style-Blocked"], "0")
                    with Image.open(BytesIO(resp.read())) as image:
                        preview = np.array(image)
                with send_style(preview_url, {**style_req, "outline": "off"}) as resp:
                    with Image.open(BytesIO(resp.read())) as image:
                        self.assertFalse(np.any(np.all(np.asarray(image) == [55, 80, 173], axis=-1)))
                self.assertEqual([path.read_bytes() for path in pages + [proj_dir / "pages.json"]], before_preview)
                with self.assertRaises(HTTPError) as bad_font:
                    send_style(preview_url, {**style_req, "font": "../missing"})
                self.assertEqual(bad_font.exception.code, 422)
                with send_style(f"{project_url}/style", style_req, "PUT") as resp:
                    styled = json.load(resp)
                self.assertEqual(styled["style"], style)
                self.assertNotEqual(styled["revision"], moved["revision"])
                with self.assertRaises(HTTPError) as stale_style:
                    send_style(f"{project_url}/style", style_req, "PUT")
                self.assertEqual(stale_style.exception.code, 409)
                self.assertEqual([path.read_bytes() for path in originals], original_bytes)
                for path, previous in zip(pages, before_preview):
                    self.assertNotEqual(path.read_bytes(), previous)
                    with Image.open(path) as image:
                        pixels = np.asarray(image)
                        self.assertTrue(np.any(np.all(pixels == [171, 20, 50], axis=-1)))
                        self.assertTrue(np.any(np.all(pixels == [55, 80, 173], axis=-1)))
                with Image.open(pages[0]) as image:
                    np.testing.assert_array_equal(preview, np.asarray(image.crop((22, 22, 198, 178))))
                with client.open(f"{project_url}/export/zip") as resp, ZipFile(BytesIO(resp.read())) as exported:
                    self.assertEqual(json.loads(exported.read("pages.json"))["style"], style)

                # Reject invalid non-PDF upload
                bad_upload = Request(
                    f"{base}/api/manga/upload?filename=bad.pdf",
                    data=b"not a pdf",
                    headers={"Content-Type": "application/pdf"},
                    method="POST",
                )
                with self.assertRaises(HTTPError) as ctx:
                    client.open(bad_upload)
                self.assertEqual(ctx.exception.code, 422)

                # Export PDF & re-upload it cleanly
                with client.open(f"{base}/api/manga/projects/sample-book/export/pdf") as resp:
                    exported_pdf = resp.read()
                self.assertTrue(exported_pdf.startswith(b"%PDF-"))

                good_upload = Request(
                    f"{base}/api/manga/upload?filename=sample.pdf",
                    data=exported_pdf,
                    headers={"Content-Type": "application/pdf"},
                    method="POST",
                )
                with client.open(good_upload) as resp:
                    uploaded = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(uploaded["name"], "sample.pdf")
                self.assertEqual(uploaded["pages"], 2)
            finally:
                server.should_exit = True
                thread.join(timeout=5)

    def test_batch_replace_only_rerenders_affected_pages_and_rolls_back(self):
        import studio_web
        import uvicorn

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manga_out = root / "data/output/manga"
            proj_dir = manga_out / "three-page-book"
            # Build a 3-page project where page 1 and page 3 will be replaced, page 2 untouched.
            pages = []
            for p_idx, text in ((1, "小弟弟早上好"), (2, "小弟弟不改这页"), (3, "小弟弟再见")):
                pdir = proj_dir / f"{p_idx:03}"
                pdir.mkdir(parents=True, exist_ok=True)
                img = Image.new("RGB", (320, 240), (255, 255, 255))
                img.save(pdir / "original.png")
                mask = Image.new("L", (140, 120), 0)
                mask_arr = np.array(mask)
                mask_arr[30:90, 40:100] = 255
                Image.fromarray(mask_arr).save(pdir / f"mask-{p_idx:03}-001.png")
                pages.append({
                    "file": f"{p_idx:03}.png",
                    "size": [320, 240],
                    "regions": [{
                        "id": f"{p_idx:03}-001",
                        "box": [40, 40, 180, 160],
                        "text_box": [48, 48, 172, 152],
                        "direction": "vertical",
                        "ja": "僕くん",
                        "zh": text,
                        "enabled": True,
                        "confidence": 92,
                        "reviewed": False,
                        "note": "",
                    }],
                })
            subtitles.save(proj_dir / "pages.json", {"schema": 1, "pages": pages})
            manga.render(proj_dir, manga.DEFAULT_FONT)

            app = studio_web.create_app(root, output=root / "data/output/subtitles")
            server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            while not server.started:
                threading.Event().wait(0.02)
            port = server.servers[0].sockets[0].getsockname()[1]
            base = f"http://127.0.0.1:{port}"
            client = build_opener(ProxyHandler({}))
            try:
                with client.open(f"{base}/api/manga/projects/three-page-book") as resp:
                    proj = json.load(resp)
                rev = proj["revision"]

                p1_before = (proj_dir / "001/translated.png").read_bytes()
                p2_before = (proj_dir / "002/translated.png").read_bytes()
                p2_mtime = (proj_dir / "002/translated.png").stat().st_mtime_ns
                p3_before = (proj_dir / "003/translated.png").read_bytes()
                pages_json_before = (proj_dir / "pages.json").read_bytes()

                def post_batch(payload):
                    req = Request(
                        f"{base}/api/manga/projects/three-page-book/batch-replace",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    return client.open(req)

                # Corrupt page 3 mask -> batch replace must fail 422 and roll back page 1 & pages.json
                mask3 = proj_dir / "003/mask-003-001.png"
                orig_mask3 = mask3.read_bytes()
                Image.new("L", (1, 1), 0).save(mask3)
                updates = [
                    {"page_index": 1, "region_id": "001-001", "zh": "阿弟早上好"},
                    {"page_index": 3, "region_id": "003-001", "zh": "阿弟再见"},
                ]
                with self.assertRaises(HTTPError) as failed:
                    post_batch({"revision": rev, "updates": updates})
                self.assertEqual(failed.exception.code, 422)
                self.assertEqual((proj_dir / "001/translated.png").read_bytes(), p1_before)
                self.assertEqual((proj_dir / "002/translated.png").read_bytes(), p2_before)
                self.assertEqual((proj_dir / "pages.json").read_bytes(), pages_json_before)

                # Restore mask 3 -> batch replace succeeds, only pages 1 & 3 re-rendered, page 2 untouched
                mask3.write_bytes(orig_mask3)
                with post_batch({"revision": rev, "updates": updates}) as resp:
                    res = json.load(resp)
                self.assertEqual(res["updated_count"], 2)
                self.assertEqual(res["affected_pages"], [1, 3])
                self.assertNotEqual(res["revision"], rev)
                self.assertEqual(res["pages"]["1"][0]["zh"], "阿弟早上好")
                self.assertEqual(res["pages"]["1"][0]["zh_initial"], "小弟弟早上好")
                self.assertEqual(res["pages"]["3"][0]["zh"], "阿弟再见")
                self.assertNotEqual((proj_dir / "001/translated.png").read_bytes(), p1_before)
                self.assertNotEqual((proj_dir / "003/translated.png").read_bytes(), p3_before)
                self.assertEqual((proj_dir / "002/translated.png").read_bytes(), p2_before)
                self.assertEqual((proj_dir / "002/translated.png").stat().st_mtime_ns, p2_mtime)

                # Stale revision returns 409
                with self.assertRaises(HTTPError) as stale:
                    post_batch({"revision": rev, "updates": updates})
                self.assertEqual(stale.exception.code, 409)

                # Page thumbnail endpoint returns a lightweight JPEG <= 132x188
                with client.open(f"{base}/api/manga/projects/three-page-book/pages/1/thumb") as resp:
                    self.assertEqual(resp.headers.get_content_type(), "image/jpeg")
                    with Image.open(BytesIO(resp.read())) as thumb:
                        self.assertLessEqual(thumb.width, 132)
                        self.assertLessEqual(thumb.height, 188)

                # Per-region SFX style preset renders crimson fill on page 1 without altering page 2
                rev2 = res["revision"]
                sfx_req = Request(
                    f"{base}/api/manga/projects/three-page-book/pages/1/regions/001-001",
                    data=json.dumps({"revision": rev2, "style_preset": "sfx_accent"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PUT",
                )
                with client.open(sfx_req) as resp:
                    sfx_res = json.load(resp)
                self.assertEqual(sfx_res["region"]["style_preset"], "sfx_accent")
                with Image.open(proj_dir / "001/translated.png") as im:
                    pixels = np.asarray(im)
                    # sfx_accent fill is #b32433 (179, 36, 51)
                    self.assertTrue(np.any((pixels[:, :, 0] > 150) & (pixels[:, :, 1] < 65) & (pixels[:, :, 2] < 80)))
                self.assertEqual((proj_dir / "002/translated.png").read_bytes(), p2_before)

                # Invalid style preset rejected with 422; empty string clears override
                bad_sfx = Request(
                    f"{base}/api/manga/projects/three-page-book/pages/1/regions/001-001",
                    data=json.dumps({"revision": sfx_res["revision"], "style_preset": "unknown_sfx"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PUT",
                )
                with self.assertRaises(HTTPError) as bad_ctx:
                    client.open(bad_sfx)
                self.assertEqual(bad_ctx.exception.code, 422)

                clear_sfx = Request(
                    f"{base}/api/manga/projects/three-page-book/pages/1/regions/001-001",
                    data=json.dumps({"revision": sfx_res["revision"], "style_preset": ""}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PUT",
                )
                with client.open(clear_sfx) as resp:
                    cleared = json.load(resp)
                self.assertNotIn("style_preset", cleared["region"])
            finally:
                server.should_exit = True
                thread.join(timeout=5)

    def test_single_region_recognize_ocr_and_translate(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        import manga_web

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manga_out = root / "data/output/manga"
            proj_dir = manga_out / "box-demo"
            pdir = proj_dir / "001"
            pdir.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (320, 240), (255, 255, 255)).save(pdir / "original.png")
            subtitles.save(proj_dir / "pages.json", {
                "schema": 1,
                "pages": [{
                    "file": "001.png",
                    "size": [320, 240],
                    "regions": [{
                        "id": "001-001",
                        "box": [40, 40, 180, 160],
                        "text_box": [40, 40, 180, 160],
                        "direction": "vertical",
                        "ja": "",
                        "zh": "",
                        "enabled": False,
                        "confidence": 0,
                        "reviewed": False,
                        "note": "",
                    }],
                }],
            })
            app = FastAPI()
            manga_web.register_manga_routes(app, root, root / "data/cache", {}, manga_output=manga_out)
            client = TestClient(app, base_url="http://127.0.0.1")

            proj = client.get("/api/manga/projects/box-demo").json()
            rev = proj["revision"]

            fake_result = {
                "ja": "おはよう！",
                "zh": "早上好！",
                "confidence": 91,
                "direction": "vertical",
                "note": "",
                "needs_review": "",
                "ja_raw_ocr": None,
                "ja_primary_ocr": "おはよう！",
                "ja_ocr": None,
            }
            with patch.object(manga, "ocr_and_translate_region", return_value=fake_result):
                # 409 on stale revision
                stale = client.post("/api/manga/projects/box-demo/pages/1/regions/001-001/recognize", json={
                    "revision": "wrong-rev", "ocr": True, "translate": True,
                })
                self.assertEqual(stale.status_code, 409)

                # 404 on unknown region
                missing = client.post("/api/manga/projects/box-demo/pages/1/regions/001-999/recognize", json={
                    "revision": rev, "ocr": True, "translate": True,
                })
                self.assertEqual(missing.status_code, 404)

                # 200 on valid single-box OCR + translate
                ok = client.post("/api/manga/projects/box-demo/pages/1/regions/001-001/recognize", json={
                    "revision": rev, "ocr": True, "translate": True, "direction": "vertical", "provider": "local",
                })
                self.assertEqual(ok.status_code, 200, ok.text)
                body = ok.json()
                self.assertEqual(body["region"]["ja"], "おはよう！")
                self.assertEqual(body["region"]["zh"], "早上好！")
                self.assertEqual(body["region"]["confidence"], 91)
                self.assertFalse(body["region"]["enabled"])
                rev2 = body["revision"]

            # Translate-only with ja_override and cloud unconfigured -> 422
            no_cloud = client.post("/api/manga/projects/box-demo/pages/1/regions/001-001/recognize", json={
                "revision": rev2, "ocr": False, "translate": True, "ja_override": "こんばんは", "provider": "cloud",
            })
            self.assertEqual(no_cloud.status_code, 422)


if __name__ == "__main__":
    unittest.main()
