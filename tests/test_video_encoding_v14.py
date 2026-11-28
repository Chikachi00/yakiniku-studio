import io
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import burn_video
import caption_layout
import share_video
import studio_web
import subtitles


def _find_ffmpeg():
    runtime_file = Path(__file__).resolve().parent.parent / "data/cache/runtime.json"
    if runtime_file.is_file():
        try:
            cfg = json.loads(runtime_file.read_text("utf-8"))
            cand = cfg.get("ffmpeg")
            if cand and Path(cand).is_file():
                return cand
        except (OSError, ValueError):
            pass
    return shutil.which("ffmpeg")


class VideoEncodingV14Tests(unittest.TestCase):
    def test_run_ffmpeg_with_progress_parses_pct_and_eta(self):
        fake_stdout = io.StringIO(
            "out_time_us=1000000\n"
            "progress=continue\n"
            "out_time_us=5000000\n"
            "progress=continue\n"
            "out_time_us=10000000\n"
            "progress=end\n"
        )

        class FakeProc:
            stdout = fake_stdout
            returncode = 0

            def communicate(self, timeout=None):
                return "", ""

            def kill(self):
                pass

        updates = []
        with patch("subprocess.Popen", return_value=FakeProc()):
            share_video.run_ffmpeg_with_progress(
                ["ffmpeg", "-i", "in.mp4", "out.mp4"],
                10_000,
                on_progress=lambda pct, eta: updates.append((pct, eta)),
            )
        pcts = [p for p, _ in updates]
        self.assertIn(10, pcts)
        self.assertIn(50, pcts)
        self.assertEqual(pcts[-1], 100)

    def test_softsub_mux_and_dynamic_wave_real_ffmpeg(self):
        ffmpeg = _find_ffmpeg()
        if not ffmpeg:
            self.skipTest("FFmpeg not available")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Generate a tiny 2-second test MP4 (video + sine audio)
            videos = root / "data/input/videos"
            audio_dir = root / "data/input/audio"
            videos.mkdir(parents=True, exist_ok=True)
            audio_dir.mkdir(parents=True, exist_ok=True)
            sample_mp4 = videos / "clip.mp4"
            sample_wav = audio_dir / "ep1.wav"
            subprocess.run([
                ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=0x223344:s=320x180:d=2:r=25",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                str(sample_mp4),
            ], check=True, timeout=30)
            subprocess.run([
                ffmpeg, "-y", "-nostdin", "-loglevel", "error",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                str(sample_wav),
            ], check=True, timeout=30)

            # 1) Test video softsub MKV & MP4 muxing via HTTP endpoint
            vproj = root / "data/output/subtitles/vdemo"
            vsource = dict(
                schema=1, media="clip.mp4", media_size=sample_mp4.stat().st_size,
                audio_track=0, start_ms=0, duration_ms=2000, model="small", language="ja", prompt="",
                cues=[dict(id="u0001", start_ms=200, end_ms=1600, ja="テスト字幕")],
            )
            subtitles.save(vproj / "source.ja.json", vsource)
            subtitles.save(vproj / "translation.json", dict(
                source_hash=subtitles.fingerprint(vsource),
                cues=[dict(id="u0001", ja_edit="", zh="测试字幕", note="")],
            ))

            # 2) Test audio share-video dynamic_wave + progress_bar + series template
            aproj1 = root / "data/output/subtitles/ep1"
            aproj2 = root / "data/output/subtitles/ep2"
            for folder in (aproj1, aproj2):
                asource = dict(
                    schema=1, media="ep1.wav", media_size=sample_wav.stat().st_size,
                    audio_only=True, audio_track=0, start_ms=0, duration_ms=2000,
                    model="small", language="ja", prompt="",
                    cues=[dict(id="u0001", start_ms=200, end_ms=1600, ja="ラジオテスト")],
                )
                subtitles.save(folder / "source.ja.json", asource)
                subtitles.save(folder / "translation.json", dict(
                    source_hash=subtitles.fingerprint(asource),
                    cues=[dict(id="u0001", ja_edit="", zh="广播剧测试", note="")],
                ))
            subtitles.save(root / "data/output/subtitles/.radio-series.json", {
                "schema": 1,
                "series": {"s1": "测试广播剧"},
                "episodes": {
                    "ep1": {"series_id": "s1", "number": 1, "title": "第一集"},
                    "ep2": {"series_id": "s1", "number": 2, "title": "第二集"},
                },
            })

            subtitles.save(root / "data/cache/runtime.json", {"ffmpeg": ffmpeg})
            client = TestClient(studio_web.create_app(root), base_url="http://127.0.0.1")

            # Softsub MKV & MP4
            burn_cfg = {"scope": "full", "start_ms": 0, "end_ms": 2000, "captions": "layout", "crf": 20}
            mkv = client.post("/api/projects/vdemo/burn-video/softsub", json={"settings": burn_cfg, "container": "mkv"})
            self.assertEqual(mkv.status_code, 200)
            self.assertGreater(len(mkv.content), 1000)

            mp4 = client.post("/api/projects/vdemo/burn-video/softsub", json={"settings": burn_cfg, "container": "mp4"})
            self.assertEqual(mp4.status_code, 200)
            self.assertGreater(len(mp4.content), 1000)

            # Save series template on ep1 with dynamic_wave + progress_bar
            ep1_cfg = client.get("/api/projects/ep1/share-video").json()
            self.assertEqual(ep1_cfg["series_id"], "s1")
            s1_settings = dict(
                ep1_cfg["settings"],
                aspect="9:16",
                credit="翻译：测试组",
                dynamic_wave=True,
                progress_bar=True,
            )
            tpl_res = client.put("/api/projects/ep1/share-video/series-template", json=s1_settings)
            self.assertEqual(tpl_res.status_code, 200)

            # ep2 (no settings.json yet) automatically inherits series template!
            ep2_cfg = client.get("/api/projects/ep2/share-video").json()
            self.assertTrue(ep2_cfg["has_series_template"])
            self.assertEqual(ep2_cfg["settings"]["aspect"], "9:16")
            self.assertEqual(ep2_cfg["settings"]["credit"], "翻译：测试组")
            self.assertTrue(ep2_cfg["settings"]["dynamic_wave"])
            self.assertTrue(ep2_cfg["settings"]["progress_bar"])
            self.assertEqual(ep2_cfg["settings"]["title"], "第二集")

            # Real FFmpeg render with dynamic_wave + progress_bar
            settings_obj = share_video.Settings(**s1_settings)
            rows = [{"id": "u0001", "start_ms": 200, "end_ms": 1600, "ja": "ラジオテスト", "zh": "广播剧测试", "speaker": ""}]
            source_obj = subtitles.read(aproj1 / "source.ja.json")
            layout = caption_layout.default_audio_layout()
            timeline, active_layers = share_video.build_timeline(rows, source_obj, settings_obj, layout)
            base = share_video.base_image(
                settings_obj, aproj1 / "share-video", "第一集", "测试广播剧", [200] * 32,
                has_layers=bool(active_layers), for_render=True,
            )
            seen_progress = []
            out_dir = root / "render-out"
            out_dir.mkdir()
            out_mp4 = share_video.render(
                ffmpeg, sample_wav, 0, source_obj, settings_obj, timeline, active_layers, base, out_dir,
                on_progress=lambda pct, eta: seen_progress.append(pct),
            )
            self.assertTrue(out_mp4.is_file() and out_mp4.stat().st_size > 2000)
            self.assertTrue(any(p == 100 for p in seen_progress))


if __name__ == "__main__":
    unittest.main()
