import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import env_doctor
import studio_web


def _fake_runner_factory(
    *,
    python_version="Python 3.12.14",
    ffmpeg_ok=True,
    libx264=True,
    node_ok=True,
    gpu_name="",
    modules=None,
):
    mods = dict(modules or {})

    def runner(cmd, env=None, timeout=15):
        exe = str(cmd[0]).lower()
        args = [str(a) for a in cmd[1:]]
        if "--version" in args and "python" in exe:
            return (0, python_version, "") if python_version else (1, "", "python failed")
        if "-c" in args and "python" in exe:
            return 0, json.dumps(mods), ""
        if "-version" in args and "ffmpeg" in exe:
            if ffmpeg_ok:
                return 0, "ffmpeg version 7.0-full_build", ""
            return 1, "", "ffmpeg failed"
        if "-encoders" in args and "ffmpeg" in exe:
            if ffmpeg_ok and libx264:
                return 0, " V....D libx264              libx264 H.264 / AVC", ""
            return 0, " V....D mpeg4                MPEG-4 part 2", ""
        if "-v" in args and "node" in exe:
            return (0, "v24.14.1", "") if node_ok else (1, "", "node failed")
        if "nvidia-smi" in exe:
            return (0, gpu_name, "") if gpu_name else (1, "", "no gpu")
        return 127, "", f"unexpected command: {cmd}"

    return runner


def _populate_models_and_frontend(root: Path, *, corrupt_gguf=False):
    cache = root / "data/cache"
    for model_name in ("faster-whisper-small", "kotoba-whisper-v2.0-faster"):
        d = cache / "models" / model_name
        d.mkdir(parents=True, exist_ok=True)
        (d / "model.bin").write_bytes(b"0" * 2048)
        (d / "config.json").write_text("{}", encoding="utf-8")

    llama_name = "llama-server.exe" if os.name == "nt" else "llama-server"
    llama_bin = cache / "local-translation/llama" / llama_name
    llama_bin.parent.mkdir(parents=True, exist_ok=True)
    llama_bin.write_bytes(b"MZ")

    gguf = cache / "models" / env_doctor.MODEL_FILE
    gguf.parent.mkdir(parents=True, exist_ok=True)
    gguf.write_bytes((b"BAD!" if corrupt_gguf else b"GGUF") + b"\x00" * 2048)

    overlap = cache / "models/pyannote-segmentation-3.0/model.int8.onnx"
    overlap.parent.mkdir(parents=True, exist_ok=True)
    overlap.write_bytes(b"onnx" * 512)

    tess = cache / "manga/tessdata"
    tess.mkdir(parents=True, exist_ok=True)
    (tess / "jpn.traineddata").write_bytes(b"tess")
    (tess / "jpn_vert.traineddata").write_bytes(b"tess")

    (root / "web/dist/assets").mkdir(parents=True, exist_ok=True)
    (root / "web/dist/index.html").write_text("<!doctype html>", encoding="utf-8")
    (root / "web/dist/assets/index.js").write_text("console.log(1)", encoding="utf-8")

    ocr_pkg = root / "manga_ocr/node_modules/tesseract.js/package.json"
    ocr_pkg.parent.mkdir(parents=True, exist_ok=True)
    ocr_pkg.write_text('{"name":"tesseract.js"}', encoding="utf-8")


class EnvDoctorTests(unittest.TestCase):
    def test_clean_workspace_reports_missing_required_and_optional_items(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_py = root / "python.exe"
            fake_py.write_bytes(b"")
            runner = _fake_runner_factory(
                ffmpeg_ok=False,
                node_ok=False,
                modules={m: False for m in ("faster_whisper", "fastapi", "uvicorn", "PIL", "cv2", "numpy", "pypdfium2", "onnxruntime")},
            )
            report = env_doctor.run_diagnostics(
                root,
                runner=runner,
                which=lambda name: None,
                font_dirs=[root / "empty-fonts"],
                default_python=str(fake_py),
            )
            by_id = {c["id"]: c for c in report["checks"]}
            self.assertEqual(by_id["python"]["status"], "ok")
            self.assertEqual(by_id["ffmpeg"]["status"], "fail")
            self.assertEqual(by_id["py_asr"]["status"], "fail")
            self.assertEqual(by_id["py_web"]["status"], "fail")
            self.assertEqual(by_id["web_dist"]["status"], "fail")
            self.assertEqual(by_id["py_manga"]["status"], "info")
            self.assertEqual(by_id["model_hymt"]["status"], "warn")
            self.assertFalse(any(report["ready"].values()))
            self.assertGreater(report["summary"]["fail"], 0)

    def test_fully_configured_workspace_is_all_ready(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _populate_models_and_frontend(root)
            fake_py = root / "bin/python.exe"
            fake_ff = root / "bin/ffmpeg.exe"
            fake_node = root / "bin/node.exe"
            for p in (fake_py, fake_ff, fake_node):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"")
            fonts = root / "fonts"
            fonts.mkdir()
            (fonts / "msyh.ttc").write_bytes(b"font")
            (root / "data/cache/cuda-runtime").mkdir(parents=True, exist_ok=True)
            (root / "data/cache/cuda-runtime/cudnn.dll").write_bytes(b"dll")
            (root / "data/cache/runtime.json").write_text(
                json.dumps({
                    "python": str(fake_py),
                    "ffmpeg": str(fake_ff),
                    "node": str(fake_node),
                    "recheck_device": "cuda",
                }),
                encoding="utf-8",
            )
            all_mods = {m: True for m in ("faster_whisper", "fastapi", "uvicorn", "PIL", "cv2", "numpy", "pypdfium2", "onnxruntime")}
            runner = _fake_runner_factory(gpu_name="NVIDIA RTX 4060", modules=all_mods)
            which = lambda name: {"npm.cmd": "C:/node/npm.cmd", "npm": "/usr/bin/npm", "nvidia-smi": "nvidia-smi"}.get(name)
            report = env_doctor.run_diagnostics(root, runner=runner, which=which, font_dirs=[fonts])
            self.assertEqual(report["summary"]["fail"], 0)
            self.assertEqual(report["summary"]["warn"], 0)
            self.assertTrue(all(report["ready"].values()))
            text = env_doctor.format_report(report)
            self.assertIn("全部核心与推荐项已就绪", text)

    def test_stale_runtime_paths_and_missing_libx264_and_corrupt_gguf(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _populate_models_and_frontend(root, corrupt_gguf=True)
            (root / "data/cache/runtime.json").write_text(
                json.dumps({
                    "python": "C:/OldPC/nonexistent/python.exe",
                    "ffmpeg": "C:/OldPC/nonexistent/ffmpeg.exe",
                }),
                encoding="utf-8",
            )
            fake_py = root / "python.exe"
            fake_py.write_bytes(b"")
            fonts = root / "fonts"
            fonts.mkdir()
            (fonts / "msyh.ttc").write_bytes(b"font")
            all_mods = {m: True for m in ("faster_whisper", "fastapi", "uvicorn", "PIL", "cv2", "numpy", "pypdfium2", "onnxruntime")}
            runner = _fake_runner_factory(libx264=False, modules=all_mods)
            which = lambda name: {
                "python": str(fake_py),
                "ffmpeg": "C:/ffmpeg/bin/ffmpeg.exe",
                "node": "C:/node/node.exe",
                "npm.cmd": "C:/node/npm.cmd",
            }.get(name)
            report = env_doctor.run_diagnostics(root, runner=runner, which=which, font_dirs=[fonts])
            by_id = {c["id"]: c for c in report["checks"]}
            self.assertEqual(by_id["runtime_json"]["status"], "warn")
            self.assertIn("不存在的路径", by_id["runtime_json"]["detail"])
            self.assertEqual(by_id["ffmpeg"]["status"], "warn")
            self.assertIn("libx264", by_id["ffmpeg"]["detail"])
            self.assertEqual(by_id["model_hymt"]["status"], "warn")
            self.assertIn("GGUF", by_id["model_hymt"]["detail"])
            self.assertTrue(report["ready"]["subtitle_web"])
            self.assertFalse(report["ready"]["share_video"])
            self.assertFalse(report["ready"]["subtitle_offline_translate"])

    def test_malformed_runtime_json_is_flagged_as_fail(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data/cache").mkdir(parents=True)
            (root / "data/cache/runtime.json").write_text("{broken json", encoding="utf-8")
            report = env_doctor.run_diagnostics(
                root,
                runner=_fake_runner_factory(),
                which=lambda _: None,
                font_dirs=[],
            )
            by_id = {c["id"]: c for c in report["checks"]}
            self.assertEqual(by_id["runtime_json"]["status"], "fail")

    def test_resolve_runtime_executable_handles_blank_and_stale_paths(self):
        self.assertEqual(env_doctor.resolve_runtime_executable(None, "ffmpeg", which=lambda _: None), "ffmpeg")
        self.assertEqual(env_doctor.resolve_runtime_executable("", "ffmpeg", which=lambda _: "/bin/ffmpeg"), "/bin/ffmpeg")
        self.assertEqual(
            env_doctor.resolve_runtime_executable("C:/Missing/old-ffmpeg.exe", "ffmpeg", which=lambda _: "C:/Real/ffmpeg.exe"),
            "C:/Real/ffmpeg.exe",
        )
        with TemporaryDirectory() as tmp:
            existing = Path(tmp) / "custom-ffmpeg.exe"
            existing.write_bytes(b"")
            self.assertEqual(
                env_doctor.resolve_runtime_executable(str(existing), "ffmpeg", which=lambda _: None),
                str(existing),
            )

    def test_cli_json_and_strict_exit_codes(self):
        fake_report = {
            "root": "X:/repo",
            "runtime_path": "X:/repo/data/cache/runtime.json",
            "resolved": {"python": "python", "ffmpeg": "ffmpeg", "node": "node", "npm": "npm"},
            "summary": {"ok": 10, "warn": 1, "fail": 0, "info": 2},
            "ready": {"subtitle_web": True, "subtitle_offline_translate": False, "share_video": True, "manga": False},
            "checks": [],
        }
        with patch.object(env_doctor, "run_diagnostics", return_value=fake_report):
            buf = io.StringIO()
            with patch("sys.stdout", buf):
                code_normal = env_doctor.main(["--json"])
            self.assertEqual(code_normal, 0)
            self.assertEqual(json.loads(buf.getvalue())["summary"]["warn"], 1)

            buf2 = io.StringIO()
            with patch("sys.stdout", buf2):
                code_strict = env_doctor.main(["--json", "--strict"])
            self.assertEqual(code_strict, 1)

    def test_studio_web_create_app_survives_partial_and_stale_runtime_json(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data/cache").mkdir(parents=True)
            (root / "data/cache/runtime.json").write_text(
                json.dumps({"python": None, "ffmpeg": "C:/Nonexistent/ffmpeg.exe", "node": ""}),
                encoding="utf-8",
            )
            app = studio_web.create_app(root)
            self.assertIsNotNone(app)


if __name__ == "__main__":
    unittest.main()
