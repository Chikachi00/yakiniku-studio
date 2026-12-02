"""Unit tests for v1.5 Phase 3: on-demand offline vocal separation (vocal-sep)."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from urllib.error import URLError

import numpy as np
from fastapi.testclient import TestClient

import download_models
import env_doctor
import studio_web
import vocal_separation


class _MockInputMeta:
    def __init__(self, name: str, shape: list):
        self.name = name
        self.shape = shape


class _IdentityMdxSession:
    """Mock ONNX Runtime session that returns the input STFT tensor unchanged."""

    def __init__(self, dim_f: int = 128, dim_t: int = 32):
        self._meta = _MockInputMeta("input", [1, 4, dim_f, dim_t])
        self.calls = 0

    def get_inputs(self):
        return [self._meta]

    def run(self, output_names, feed_dict):
        self.calls += 1
        return [feed_dict["input"]]


class DownloadAndDoctorVocalSepTests(unittest.TestCase):
    def test_vocal_sep_is_opt_in_and_has_fallback_url(self):
        self.assertIn("vocal-sep", download_models.ALL_COMPONENTS)
        self.assertNotIn("vocal-sep", download_models.PROFILES["subtitle"])
        self.assertNotIn("vocal-sep", download_models.PROFILES["all"])
        self.assertEqual(download_models.resolve_components("subtitle", "vocal-sep"), ["vocal-sep"])

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = download_models.build_plan(root, ["vocal-sep"], hf_endpoint="https://hf-mirror.com")
            self.assertEqual(len(plan), 1)
            entry = plan[0]
            self.assertEqual(entry["component"], "vocal-sep")
            self.assertFalse(entry["present"])
            self.assertTrue(entry["target"].endswith("UVR-MDX-NET-Voc_FT.onnx"))
            item = entry["items"][0]
            self.assertIn("hf-mirror.com/aaatmy/uvr-mdx-net-onnx", item["url"])
            self.assertEqual(item["fallback_urls"], [download_models.VOCAL_SEP_FALLBACK_URL])

    def test_execute_plan_falls_back_when_primary_url_fails(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = download_models.build_plan(root, ["vocal-sep"], hf_endpoint="https://hf-mirror.com")
            attempted: list[str] = []

            def fake_downloader(url: str, dest: Path, *, force: bool = False):
                attempted.append(url)
                if "hf-mirror.com" in url:
                    raise URLError("primary unavailable")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"onnx-ok")
                return dest

            logs: list[str] = []
            results = download_models.execute_plan(plan, downloader=fake_downloader, printer=logs.append)
            self.assertEqual(results[0]["status"], "downloaded")
            self.assertEqual(len(attempted), 2)
            self.assertEqual(attempted[1], download_models.VOCAL_SEP_FALLBACK_URL)
            self.assertTrue(Path(plan[0]["target"]).is_file())

    def test_env_doctor_reports_vocal_sep_info_then_ok(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data/cache").mkdir(parents=True)
            report_missing = env_doctor.run_diagnostics(root)
            by_id = {c["id"]: c for c in report_missing["checks"]}
            self.assertIn("model_vocal_sep", by_id)
            self.assertEqual(by_id["model_vocal_sep"]["level"], "optional")
            self.assertEqual(by_id["model_vocal_sep"]["status"], "info")

            model_path = vocal_separation.default_model_path(root / "data/cache")
            model_path.parent.mkdir(parents=True, exist_ok=True)
            # Sparse-like dummy file > 10 MB
            with model_path.open("wb") as fp:
                fp.seek(11 * 1024 * 1024)
                fp.write(b"\0")

            report_present = env_doctor.run_diagnostics(root)
            by_id2 = {c["id"]: c for c in report_present["checks"]}
            self.assertIn(by_id2["model_vocal_sep"]["status"], ("ok", "warn"))
            if by_id2["model_vocal_sep"]["status"] == "ok":
                self.assertIn("UVR-MDX-NET-Voc_FT.onnx", by_id2["model_vocal_sep"]["detail"])


class VocalSeparationDspTests(unittest.TestCase):
    def test_stft_istft_roundtrip_accuracy(self):
        rng = np.random.default_rng(42)
        n_fft = 256
        hop = 64
        dim_t = 32
        dim_f = n_fft // 2 + 1  # full bins for exact reconstruction check
        chunk_size = hop * (dim_t - 1)
        stereo = rng.uniform(-0.8, 0.8, size=(2, chunk_size)).astype(np.float32)

        spec = vocal_separation.stft_chunk(stereo, n_fft=n_fft, hop=hop, dim_f=dim_f)
        self.assertEqual(spec.shape, (1, 4, dim_f, dim_t))
        reconstructed = vocal_separation.istft_chunk(spec, n_fft=n_fft, hop=hop, chunk_size=chunk_size)
        self.assertEqual(reconstructed.shape, (2, chunk_size))
        max_err = float(np.max(np.abs(reconstructed - stereo)))
        self.assertLess(max_err, 1e-4)

    def test_separate_stereo_array_short_multi_and_empty(self):
        n_fft = 256
        hop = 64
        dim_f = n_fft // 2 + 1
        dim_t = 32
        rng = np.random.default_rng(7)

        # Empty input
        sess_empty = _IdentityMdxSession(dim_f=dim_f, dim_t=dim_t)
        out_empty = vocal_separation.separate_stereo_array(np.zeros((2, 0), dtype=np.float32), sess_empty, n_fft=n_fft, hop=hop)
        self.assertEqual(out_empty.shape, (2, 0))
        self.assertEqual(sess_empty.calls, 0)

        # Short (< 1 chunk)
        sess_short = _IdentityMdxSession(dim_f=dim_f, dim_t=dim_t)
        short = rng.uniform(-0.6, 0.6, size=(2, 500)).astype(np.float32)
        out_short = vocal_separation.separate_stereo_array(short, sess_short, n_fft=n_fft, hop=hop)
        self.assertEqual(out_short.shape, short.shape)
        self.assertEqual(sess_short.calls, 1)
        self.assertLess(float(np.max(np.abs(out_short - short))), 1e-3)

        # Multi-chunk (> 2 chunks)
        sess_multi = _IdentityMdxSession(dim_f=dim_f, dim_t=dim_t)
        multi = rng.uniform(-0.6, 0.6, size=(2, 5000)).astype(np.float32)
        out_multi = vocal_separation.separate_stereo_array(multi, sess_multi, n_fft=n_fft, hop=hop)
        self.assertEqual(out_multi.shape, multi.shape)
        self.assertGreaterEqual(sess_multi.calls, 3)
        self.assertLess(float(np.max(np.abs(out_multi - multi))), 1e-3)


class StudioWebVocalSepApiTests(unittest.TestCase):
    def test_library_flag_and_422_guard_when_missing(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "data/input/videos"
            output = root / "data/output/subtitles"
            cache = root / "data/cache"
            media.mkdir(parents=True)
            output.mkdir(parents=True)
            cache.mkdir(parents=True)
            video = media / "live.mp4"
            video.write_bytes(b"fake-video-bytes")

            app = studio_web.create_app(root, output)
            client = TestClient(app, base_url="http://127.0.0.1")

            lib1 = client.get("/api/library").json()
            self.assertFalse(lib1["vocal_sep"])
            media_id = lib1["videos"][0]["id"]

            resp = client.post("/api/jobs", json={
                "media": media_id,
                "start": 0,
                "duration": 30,
                "scene": "live",
                "vocal_sep": True,
            })
            self.assertEqual(resp.status_code, 422)
            self.assertIn("vocal-sep", resp.json()["detail"])

            model_path = vocal_separation.default_model_path(cache)
            model_path.parent.mkdir(parents=True, exist_ok=True)
            with model_path.open("wb") as fp:
                fp.seek(11 * 1024 * 1024)
                fp.write(b"\0")

            lib2 = client.get("/api/library").json()
            self.assertTrue(lib2["vocal_sep"])


if __name__ == "__main__":
    unittest.main()
