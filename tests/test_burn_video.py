from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import burn_video
import caption_layout
import studio_web
import subtitles


class BurnVideoUnitTests(unittest.TestCase):
    def test_parse_video_dimensions_and_even_rounding(self):
        sample = (
            "Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'demo.mp4':\n"
            "  Duration: 00:01:00.00, start: 0.000000, bitrate: 1500 kb/s\n"
            "  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709), 1280x720 [SAR 1:1 DAR 16:9], 29.97 fps\n"
        )
        self.assertEqual(burn_video.parse_video_dimensions(sample), (1280, 720))

        odd_sample = "  Stream #0:0: Video: h264, yuv420p, 853x481, 30 fps\n"
        self.assertEqual(burn_video.parse_video_dimensions(odd_sample), (852, 480))

        with self.assertRaises(ValueError):
            burn_video.parse_video_dimensions("Stream #0:0: Audio: aac, 48000 Hz, stereo\n")

    def test_check_settings_validates_clip_and_full_ranges(self):
        source = dict(start_ms=10_000, duration_ms=60_000)
        burn_video.check_settings(burn_video.Settings(scope="clip", start_ms=10_000, end_ms=25_000), source)
        burn_video.check_settings(burn_video.Settings(scope="full", start_ms=0, end_ms=0), source)

        with self.assertRaises(ValueError):
            burn_video.check_settings(burn_video.Settings(scope="clip", start_ms=10_000, end_ms=10_500), source)
        with self.assertRaises(ValueError):
            burn_video.check_settings(burn_video.Settings(scope="clip", start_ms=5_000, end_ms=20_000), source)
        with self.assertRaises(ValueError):
            burn_video.check_settings(
                burn_video.Settings(scope="clip", start_ms=10_000, end_ms=200_000),
                dict(start_ms=10_000, duration_ms=300_000),
            )

    def test_compose_overlay_alpha_for_empty_dialogue_and_card(self):
        layers = caption_layout.default_video_layout()["layers"]
        empty = burn_video.compose_overlay((640, 360), (False, ()), layers)
        self.assertEqual(empty.mode, "RGBA")
        self.assertEqual(empty.getchannel("A").getextrema(), (0, 0))

        dialogue = burn_video.compose_overlay((640, 360), (False, ((0, "おはよう"), (1, "早上好"))), layers)
        alpha = dialogue.getchannel("A")
        self.assertEqual(alpha.getextrema()[1], 255)
        # Bottom half outside top subtitle band remains completely transparent
        self.assertEqual(alpha.crop((0, 260, 640, 360)).getextrema(), (0, 0))

        card_layer = dict(layers[0], id="card1", kind="card", y=0.5, text="观前说明")
        card = burn_video.compose_overlay((640, 360), (True, ((0, "观前说明"),)), [card_layer])
        self.assertEqual(card.getchannel("A").getextrema(), (255, 255))


class BurnVideoApiTests(unittest.TestCase):
    def _create_projects(self, root: Path):
        video_file = root / "data/input/videos/demo.mp4"
        video_file.parent.mkdir(parents=True, exist_ok=True)
        video_file.write_bytes(b"fake-mp4-bytes")

        audio_file = root / "data/input/videos/voice.mp3"
        audio_file.write_bytes(b"fake-mp3-bytes")

        for proj_name, media_name in (("vid-demo", "demo.mp4"), ("aud-demo", "voice.mp3")):
            out = root / "data/output/subtitles" / proj_name
            source = dict(
                schema=1, media=media_name, media_size=(root / "data/input/videos" / media_name).stat().st_size,
                audio_track=0, start_ms=0, duration_ms=20_000, model="small", language="ja", prompt="",
                cues=[dict(id="u0001", start_ms=1000, end_ms=5000, ja="函館に着きました。",)],
            )
            subtitles.save(out / "source.ja.json", source)
            subtitles.save(out / "translation.json", dict(
                source_hash=subtitles.fingerprint(source),
                cues=[dict(id="u0001", ja_edit="", zh="到了函馆啦。", note="")],
            ))

    def test_burn_video_routes_and_audio_rejection(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._create_projects(root)
            client = TestClient(studio_web.create_app(root), base_url="http://127.0.0.1")

            # Audio project is rejected with 422
            self.assertEqual(client.get("/api/projects/aud-demo/burn-video").status_code, 422)

            # Video project default settings
            initial = client.get("/api/projects/vid-demo/burn-video")
            self.assertEqual(initial.status_code, 200)
            settings = initial.json()["settings"]
            self.assertEqual(settings["scope"], "clip")
            self.assertEqual(settings["end_ms"], 20_000)

            # Save custom settings
            settings["start_ms"] = 1000
            settings["end_ms"] = 6000
            settings["crf"] = 18
            put_res = client.put("/api/projects/vid-demo/burn-video", json=settings)
            self.assertEqual(put_res.status_code, 200)

            def fake_render(_ffmpeg, _media, _track, _source, _settings, _layout, _rows, directory, **_kwargs):
                out = Path(directory) / "video.mp4"
                out.write_bytes(b"\x00\x00\x00\x18ftypmp42")
                return out, (1280, 720)

            with patch.object(burn_video, "render", side_effect=fake_render):
                post_res = client.post("/api/projects/vid-demo/burn-video/render", json=settings)
                self.assertEqual(post_res.status_code, 202)
                job_id = post_res.json()["id"]

                deadline = time.monotonic() + 5
                status_body = None
                while time.monotonic() < deadline:
                    status_body = client.get("/api/projects/vid-demo/burn-video/status").json()
                    if status_body and status_body["state"] != "running":
                        break
                    time.sleep(0.05)

            self.assertIsNotNone(status_body)
            self.assertEqual(status_body["state"], "done")
            self.assertEqual(status_body["width"], 1280)
            self.assertEqual(status_body["height"], 720)
            self.assertEqual(status_body["duration_ms"], 5000)

            mp4_res = client.get(f"/api/projects/vid-demo/burn-video/results/{job_id}/video.mp4")
            self.assertEqual(mp4_res.status_code, 200)
            self.assertEqual(mp4_res.content, b"\x00\x00\x00\x18ftypmp42")

            ass_res = client.get(f"/api/projects/vid-demo/burn-video/results/{job_id}/ja-zh.ass")
            self.assertEqual(ass_res.status_code, 200)
            self.assertIn("Dialogue:", ass_res.text)
            self.assertIn("到了函馆啦。", ass_res.text)

    def test_bilingual_overlap_resolution(self):
        ja = {"layer": {"kind": "ja"}, "left": 100, "top": 580, "block_w": 800, "block_h": 84, "margin": 16}
        zh = {"layer": {"kind": "zh"}, "left": 120, "top": 620, "block_w": 760, "block_h": 84, "margin": 16}
        burn_video._resolve_bilingual_overlap([ja, zh], height=720)
        gap = max(3, round(720 * 0.008))
        self.assertLessEqual(ja["top"] + ja["block_h"] + gap, zh["top"])
        self.assertGreaterEqual(ja["top"], ja["margin"])
        self.assertLessEqual(zh["top"] + zh["block_h"], 720 - zh["margin"])


if __name__ == "__main__":
    unittest.main()
