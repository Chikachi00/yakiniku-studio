from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
from PIL import Image, ImageDraw

import manga
import manga_web
import subtitles


class MangaRefinementsTests(unittest.TestCase):
    def _build_demo_book(self, root: Path, name: str = "demo-book"):
        folder = root / "data/output/manga" / name
        page1 = folder / "001"
        page2 = folder / "002"
        page1.mkdir(parents=True, exist_ok=True)
        page2.mkdir(parents=True, exist_ok=True)

        for idx, page_dir in enumerate((page1, page2), 1):
            img = Image.new("RGB", (320, 440), (248, 245, 240))
            draw = ImageDraw.Draw(img)
            draw.rectangle([28, 36, 260, 220], outline=(20, 20, 20), width=3)
            draw.rectangle([70, 75, 110, 150], fill=(20, 20, 20))
            img.save(page_dir / "original.png")

            mask = np.zeros((184, 232), dtype=np.uint8)
            mask[35:115, 40:90] = 255
            Image.fromarray(mask).save(page_dir / f"mask-{idx:03}-001.png")

        project = {
            "schema": 1,
            "name": name,
            "direction": "vertical",
            "style": manga.recommended_style(),
            "pages": [
                {
                    "index": idx,
                    "file": f"page-{idx:03}.png",
                    "size": [320, 440],
                    "regions": [
                        {
                            "id": f"{idx:03}-001",
                            "layout_id": f"{idx:03}-001",
                            "layout_kind": "balloon",
                            "box": [28, 36, 260, 220],
                            "text_box": [40, 48, 248, 208],
                            "direction": "vertical",
                            "ja": "おはよう！",
                            "zh": "早上好！",
                            "enabled": True,
                            "confidence": 92,
                            "note": "",
                            "reviewed": False,
                        }
                    ],
                }
                for idx in (1, 2)
            ],
        }
        subtitles.save(folder / "pages.json", project)
        manga.render_pages(folder, manga.DEFAULT_FONT, [1, 2], edited_project=project)
        return folder

    def test_apply_region_edit_font_scale_and_mask_strokes(self):
        region = {"id": "001-001", "ja": "a", "zh": "b", "enabled": True}
        manga.apply_region_edit(region, font_scale=1.45)
        self.assertEqual(region["font_scale"], 1.45)
        manga.apply_region_edit(region, font_scale=1.0)
        self.assertNotIn("font_scale", region)
        with self.assertRaises(ValueError):
            manga.apply_region_edit(region, font_scale=2.2)

        mask = np.zeros((40, 40), dtype=np.uint8)
        mask[10:30, 10:30] = 255
        updated = manga.apply_mask_strokes(mask, [
            {"mode": "erase", "radius": 3, "points": [(4.0, 4.0), (8.0, 4.0)]},
            {"mode": "keep", "radius": 4, "points": [(20.0, 20.0)]},
        ])
        self.assertEqual(updated[4, 4], 255)
        self.assertEqual(updated[20, 20], 0)

    def test_mask_endpoint_font_scale_and_exports(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = self._build_demo_book(root)
            app = FastAPI()
            manga_web.register_manga_routes(
                app, root, root / "data/cache", {}, manga_output=root / "data/output/manga",
            )
            client = TestClient(app)

            proj = client.get("/api/manga/projects/demo-book").json()
            rev = proj["revision"]

            # Save font_scale = 1.35 on page 1 region
            upd = client.put("/api/manga/projects/demo-book/pages/1/regions/001-001", json={
                "revision": rev,
                "font_scale": 1.35,
            })
            self.assertEqual(upd.status_code, 200)
            self.assertEqual(upd.json()["region"]["font_scale"], 1.35)
            rev = upd.json()["revision"]

            # Apply brush + eraser strokes via PUT .../mask
            mask_res = client.put("/api/manga/projects/demo-book/pages/1/regions/001-001/mask", json={
                "revision": rev,
                "strokes": [
                    {"mode": "erase", "radius": 4, "points": [[12.0, 12.0], [18.0, 12.0]]},
                    {"mode": "keep", "radius": 5, "points": [[60.0, 60.0]]},
                ],
            })
            self.assertEqual(mask_res.status_code, 200)
            with Image.open(folder / "001/mask-001-001.png") as saved_mask:
                arr = np.array(saved_mask.convert("L"))
                self.assertEqual(arr[12, 12], 255)
                self.assertEqual(arr[60, 60], 0)

            # Side-by-side comparison ZIP
            cmp_res = client.get("/api/manga/projects/demo-book/export/compare-zip")
            self.assertEqual(cmp_res.status_code, 200)
            self.assertIn("application/zip", cmp_res.headers["content-type"])
            with ZipFile(BytesIO(cmp_res.content)) as zf:
                names = zf.namelist()
                self.assertIn("compare/001-compare.png", names)
                self.assertIn("compare/002-compare.png", names)
                with Image.open(BytesIO(zf.read("compare/001-compare.png"))) as cmp_im:
                    self.assertEqual(cmp_im.size, (320 + 16 + 320, 440))

            # Long-strip single PNG
            strip_res = client.get("/api/manga/projects/demo-book/export/long-strip")
            self.assertEqual(strip_res.status_code, 200)
            self.assertIn("image/png", strip_res.headers["content-type"])
            with Image.open(BytesIO(strip_res.content)) as strip_im:
                self.assertEqual(strip_im.size, (320, 880))

            # Long-strip chunked ZIP when max_strip_height exceeded
            ctype, zbytes, ext = manga.export_long_strip(folder, max_strip_height=500)
            self.assertEqual((ctype, ext), ("application/zip", ".zip"))
            with ZipFile(BytesIO(zbytes)) as szf:
                self.assertEqual(sorted(szf.namelist()), ["strip-01.png", "strip-02.png"])


if __name__ == "__main__":
    unittest.main()
