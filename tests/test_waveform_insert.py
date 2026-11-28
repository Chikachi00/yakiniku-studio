from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import cue_split
import studio_web
import subtitles


class WaveformAndInsertCueTests(unittest.TestCase):
    def _make_video_project(self, root: Path, name: str = "demo-video"):
        videos = root / "data/input/videos"
        videos.mkdir(parents=True, exist_ok=True)
        video_file = videos / "sample.mp4"
        video_file.write_bytes(b"\x00\x00\x00\x18ftypmp42")

        folder = root / "data/output/subtitles" / name
        source = dict(
            schema=1,
            media="sample.mp4",
            media_size=video_file.stat().st_size,
            audio_track=0,
            start_ms=0,
            duration_ms=10000,
            model="small",
            language="ja",
            prompt="",
            cues=[
                dict(id="u0001", start_ms=500, end_ms=2000, ja="おはよう"),
                dict(id="u0002", start_ms=5000, end_ms=7000, ja="ありがとう"),
            ],
        )
        subtitles.save(folder / "source.ja.json", source)
        subtitles.save(
            folder / "translation.json",
            dict(
                source_hash=subtitles.fingerprint(source),
                cues=[
                    dict(id="u0001", ja_edit="", zh="早上好", note=""),
                    dict(id="u0002", ja_edit="", zh="谢谢", note=""),
                ],
            ),
        )
        return folder

    def test_apply_insert_validates_and_preserves_order(self):
        rows = [
            {"id": "u0001", "start_ms": 500, "end_ms": 2000, "ja": "おはよう"},
            {"id": "u0002", "start_ms": 5000, "end_ms": 7000, "ja": "ありがとう"},
        ]
        edits = {
            "cues": [
                {"id": "u0001", "ja_edit": "", "zh": "早上好", "note": ""},
                {"id": "u0002", "ja_edit": "", "zh": "谢谢", "note": ""},
            ]
        }
        with self.assertRaises(ValueError):
            cue_split.apply_insert(rows, edits, 3000, 3050, "manual-short")

        new_id = cue_split.apply_insert(rows, edits, 2600, 4200, "manual-1")
        self.assertEqual(new_id, "manual-1")
        merged = subtitles.merged_cues(rows, edits, require_chinese=False)
        self.assertEqual([c["id"] for c in merged], ["u0001", "manual-1", "u0002"])
        self.assertEqual(merged[1]["ja"], "（待填日文）")
        self.assertEqual(merged[1]["zh"], "")

    def test_video_project_waveform_and_insert_cue_routes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = self._make_video_project(root)
            source_before = (folder / "source.ja.json").read_text(encoding="utf-8")
            client = TestClient(studio_web.create_app(root), base_url="http://127.0.0.1")

            with patch("audio_media.waveform_peaks", return_value=[120, 450, 800, 300]):
                wf = client.get("/api/projects/demo-video/waveform")
                self.assertEqual(wf.status_code, 200)
                self.assertEqual(wf.json()["peaks"], [120, 450, 800, 300])

            proj = client.get("/api/projects/demo-video").json()
            res = client.post("/api/projects/demo-video/insert-cue", json={
                "revision": proj["revision"],
                "start_ms": 2500,
                "end_ms": 4300,
            })
            self.assertEqual(res.status_code, 200)
            payload = res.json()
            self.assertTrue(payload["id"].startswith("manual-"))
            ids = [c["id"] for c in payload["project"]["cues"]]
            self.assertEqual(ids, ["u0001", payload["id"], "u0002"])

            bad = client.post("/api/projects/demo-video/insert-cue", json={
                "revision": payload["project"]["revision"],
                "start_ms": 4400,
                "end_ms": 4450,
            })
            self.assertEqual(bad.status_code, 422)
            self.assertEqual((folder / "source.ja.json").read_text(encoding="utf-8"), source_before)


if __name__ == "__main__":
    unittest.main()
