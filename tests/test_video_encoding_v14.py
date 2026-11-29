import io
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

import burn_video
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
            for response, extension, codec in ((mkv, "mkv", "ass"), (mp4, "mp4", "mov_text")):
                media = root / f"softsub.{extension}"
                media.write_bytes(response.content)
                probe = subprocess.run(
                    [ffmpeg, "-hide_banner", "-i", str(media)],
                    capture_output=True, text=True, errors="replace", timeout=10,
                )
                self.assertIn(f"Subtitle: {codec}", probe.stderr)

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

            share_url = "/api/projects/ep1/share-video"
            burn_url = "/api/projects/vdemo/burn-video"

            def wait_for_render(url):
                deadline = monotonic() + 25
                while monotonic() < deadline:
                    status = client.get(f"{url}/status")
                    self.assertEqual(status.status_code, 200)
                    job = status.json()
                    if job["state"] != "running":
                        self.assertEqual(job["state"], "done", job)
                        return job
                    sleep(0.05)
                self.fail(f"Render timed out: {url}")

            # An on-disk running record with no worker is reported as interrupted.
            subtitles.save(aproj1 / "share-video/latest.json", {"id": "000000000000", "state": "running"})
            subtitles.save(vproj / "burn-video/latest.json", {"id": "000000000000", "state": "running"})
            self.assertEqual(client.get(f"{share_url}/status").json()["error"], "导出已中断，可以重新导出。")
            self.assertEqual(client.get(f"{burn_url}/status").json()["error"], "压制已中断，可以重新压制。")

            # Keep one export in progress long enough to check status and cross-route exclusion.
            entered = Event()
            release = Event()
            seen_progress = []
            real_render = share_video.render

            def gated_render(*args, on_progress, **kwargs):
                on_progress(25, 2)
                entered.set()
                if not release.wait(timeout=10):
                    raise TimeoutError("Waiting for progress assertions")

                def observe(percent, eta):
                    seen_progress.append(percent)
                    on_progress(percent, eta)

                return real_render(*args, on_progress=observe, **kwargs)

            for aspect, dimensions in (("9:16", (1080, 1920)), ("16:9", (1280, 720))):
                settings = dict(s1_settings, aspect=aspect)
                preview = client.post(f"{share_url}/preview", json={"settings": settings, "at_ms": 700})
                self.assertEqual(preview.status_code, 200)
                with Image.open(io.BytesIO(preview.content)) as still:
                    self.assertEqual(still.size, dimensions)
                if aspect == "9:16":
                    with patch.object(share_video, "render", side_effect=gated_render):
                        try:
                            started = client.post(f"{share_url}/render", json=settings)
                            self.assertEqual(started.status_code, 202)
                            self.assertTrue(entered.wait(timeout=10))
                            status = client.get(f"{share_url}/status").json()
                            self.assertEqual((status["progress_pct"], status["eta_seconds"]), (25, 2))
                            self.assertEqual(client.post(f"{burn_url}/render", json=burn_cfg).status_code, 409)
                            self.assertEqual(client.delete("/api/projects/vdemo").status_code, 409)
                        finally:
                            release.set()
                        job = wait_for_render(share_url)
                    self.assertIn(100, seen_progress)
                else:
                    self.assertEqual(client.post(f"{share_url}/render", json=settings).status_code, 202)
                    job = wait_for_render(share_url)
                self.assertEqual(job["aspect"], aspect)
                result_url = f"{share_url}/results/{job['id']}"
                self.assertEqual(client.get(f"{result_url}/video.mp4").status_code, 200)
                self.assertIn("广播剧测试", client.get(f"{result_url}/captions.srt").text)
                path = aproj1 / "share-video/renders" / job["id"] / "video.mp4"
                self.assertEqual(burn_video.video_dimensions(ffmpeg, path), dimensions)

            self.assertEqual(client.post(f"{burn_url}/render", json=burn_cfg).status_code, 202)
            burned = wait_for_render(burn_url)
            result_url = f"{burn_url}/results/{burned['id']}"
            download = client.get(f"{result_url}/video.mp4?download=true")
            self.assertEqual(download.status_code, 200)
            self.assertIn('filename="video.mp4"', download.headers["content-disposition"])
            self.assertIn("测试字幕", client.get(f"{result_url}/ja-zh.ass").text)
            path = vproj / "burn-video/renders" / burned["id"] / "video.mp4"
            self.assertEqual(burn_video.video_dimensions(ffmpeg, path), (320, 180))


if __name__ == "__main__":
    unittest.main()
