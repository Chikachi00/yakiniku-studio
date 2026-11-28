from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import wave

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import manga_web
import studio_web
import subtitles


def _make_wav_bytes(duration_ms: int = 400, freq_hz: int = 440) -> bytes:
    import math
    import struct
    sr = 16000
    n = sr * duration_ms // 1000
    buf = BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * freq_hz * i / sr))) for i in range(n))
        wf.writeframes(frames)
    return buf.getvalue()


class ProjectManagementAndUploadTests(unittest.TestCase):
    def test_subtitle_project_rename_and_delete_cleans_radio_catalog(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "data/output/subtitles/demo-sub"
            source = dict(
                schema=1, media="voice.wav", media_size=128, audio_track=0,
                start_ms=0, duration_ms=5000, model="small", language="ja", prompt="",
                cues=[dict(id="u0001", start_ms=0, end_ms=2000, ja="おはよう。")],
            )
            subtitles.save(out / "source.ja.json", source)
            subtitles.save(out / "translation.json", dict(
                source_hash=subtitles.fingerprint(source),
                cues=[dict(id="u0001", ja_edit="", zh="早上好。", note="")],
            ))
            subtitles.save(root / "data/output/subtitles/.radio-series.json", {
                "series": {"0123456789abcdef0123456789abcdef": "测试广播"},
                "episodes": {"demo-sub": {"series_id": "0123456789abcdef0123456789abcdef", "number": 1, "title": "第一集"}},
            })
            client = TestClient(studio_web.create_app(root), base_url="http://127.0.0.1")

            # Rename subtitle project
            ren = client.patch("/api/projects/demo-sub", json={"title": "函馆生放送精校版"})
            self.assertEqual(ren.status_code, 200, ren.text)
            self.assertEqual(ren.json()["title"], "函馆生放送精校版")
            lib = client.get("/api/library").json()
            self.assertEqual(lib["projects"][0]["title"], "函馆生放送精校版")

            # Delete subtitle project and verify .radio-series.json cleanup
            dele = client.delete("/api/projects/demo-sub")
            self.assertEqual(dele.status_code, 200, dele.text)
            self.assertFalse(out.exists())
            catalog = subtitles.read(root / "data/output/subtitles/.radio-series.json")
            self.assertNotIn("demo-sub", catalog["episodes"])

    def test_manga_project_rename_and_delete(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manga_out = root / "data/output/manga"
            proj_dir = manga_out / "manga-demo"
            (proj_dir / "001").mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (200, 200), (255, 255, 255)).save(proj_dir / "001/original.png")
            subtitles.save(proj_dir / "pages.json", {"schema": 1, "pages": [{"file": "001.png", "size": [200, 200], "regions": []}]})
            app = FastAPI()
            manga_web.register_manga_routes(app, root, root / "data/cache", {}, manga_output=manga_out)
            client = TestClient(app, base_url="http://127.0.0.1")

            ren = client.patch("/api/manga/projects/manga-demo", json={"title": "怪医黑杰克 第1话"})
            self.assertEqual(ren.status_code, 200, ren.text)
            self.assertEqual(ren.json()["name"], "怪医黑杰克 第1话")

            dele = client.delete("/api/manga/projects/manga-demo")
            self.assertEqual(dele.status_code, 200, dele.text)
            self.assertFalse(proj_dir.exists())

    def test_streaming_media_upload_validates_dedupes_and_rejects_corrupt(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Point runtime.json at real FFmpeg if present in repo cache so real decoding runs
            real_rt = Path(r"D:\My_program\yakiniku-studio\data\cache\runtime.json")
            if real_rt.is_file():
                (root / "data/cache").mkdir(parents=True, exist_ok=True)
                (root / "data/cache/runtime.json").write_bytes(real_rt.read_bytes())

            client = TestClient(studio_web.create_app(root), base_url="http://127.0.0.1")
            wav1 = _make_wav_bytes(400, 440)
            wav2 = _make_wav_bytes(400, 660)

            # 1. Valid WAV uploads to data/input/audio/
            r1 = client.post("/api/media/upload?filename=clip.wav", content=wav1)
            self.assertEqual(r1.status_code, 201, r1.text)
            body1 = r1.json()
            self.assertTrue(body1["audio_only"])
            self.assertEqual(body1["name"], "clip.wav")
            self.assertTrue((root / "data/input/audio/clip.wav").is_file())

            # 2. Identical upload reuses existing filename
            r1_dup = client.post("/api/media/upload?filename=clip.wav", content=wav1)
            self.assertEqual(r1_dup.status_code, 201)
            self.assertEqual(r1_dup.json()["name"], "clip.wav")

            # 3. Different bytes with same filename gets hash suffix
            r2 = client.post("/api/media/upload?filename=clip.wav", content=wav2)
            self.assertEqual(r2.status_code, 201)
            self.assertNotEqual(r2.json()["name"], "clip.wav")
            self.assertTrue(r2.json()["name"].startswith("clip-"))

            # 4. Corrupt bytes rejected with 422 and no stray temp file left
            bad = client.post("/api/media/upload?filename=corrupt.mp3", content=b"not-a-valid-audio-file")
            self.assertEqual(bad.status_code, 422)
            self.assertFalse((root / "data/input/audio/corrupt.mp3").is_file())


if __name__ == "__main__":
    unittest.main()
