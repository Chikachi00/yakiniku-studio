import io
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
import zipfile

import download_models


class DownloadModelsTests(unittest.TestCase):
    def test_resolve_components_profiles_and_only(self):
        self.assertEqual(download_models.resolve_components("subtitle", None), ["whisper", "kotoba", "hymt", "llama"])
        self.assertEqual(download_models.resolve_components("manga", None), ["hymt", "llama", "tessdata"])
        self.assertEqual(download_models.resolve_components("all", None), list(download_models.PROFILES["all"]))
        self.assertEqual(download_models.resolve_components("subtitle", "whisper-turbo"), ["whisper-turbo"])
        self.assertEqual(download_models.resolve_components("subtitle", "hymt, tessdata, hymt"), ["hymt", "tessdata"])
        with self.assertRaises(ValueError):
            download_models.resolve_components("subtitle", "unknown_model")

    def test_select_llama_asset_prefers_vulkan_and_falls_back_to_cpu_in_auto(self):
        release = {
            "assets": [
                {"name": "llama-b9999-bin-win-cpu-x64.zip", "browser_download_url": "https://example/cpu.zip"},
                {"name": "llama-b9999-bin-win-vulkan-x64.zip", "browser_download_url": "https://example/vulkan.zip"},
            ]
        }
        self.assertEqual(
            download_models.select_llama_asset(release, "vulkan"),
            ("llama-b9999-bin-win-vulkan-x64.zip", "https://example/vulkan.zip"),
        )
        self.assertEqual(
            download_models.select_llama_asset(release, "cpu"),
            ("llama-b9999-bin-win-cpu-x64.zip", "https://example/cpu.zip"),
        )
        cpu_only = {"assets": [release["assets"][0]]}
        self.assertEqual(
            download_models.select_llama_asset(cpu_only, "auto"),
            ("llama-b9999-bin-win-cpu-x64.zip", "https://example/cpu.zip"),
        )

    def test_build_plan_uses_custom_hf_endpoint_and_detects_present_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            tess = root / "data/cache/manga/tessdata"
            tess.mkdir(parents=True)
            (tess / "jpn.traineddata").write_bytes(b"jpn")
            (tess / "jpn_vert.traineddata").write_bytes(b"vert")

            plan = download_models.build_plan(
                root,
                ["hymt", "tessdata"],
                hf_endpoint="https://hf-mirror.com/",
            )
            by_comp = {item["component"]: item for item in plan}
            self.assertFalse(by_comp["hymt"]["present"])
            self.assertEqual(
                by_comp["hymt"]["items"][0]["url"],
                "https://hf-mirror.com/tencent/HY-MT1.5-1.8B-GGUF/resolve/main/HY-MT1.5-1.8B-Q4_K_M.gguf",
            )
            self.assertTrue(by_comp["tessdata"]["present"])

    def test_execute_plan_downloads_validates_gguf_and_extracts_archives(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            release = {
                "assets": [
                    {"name": "llama-b1-bin-win-vulkan-x64.zip", "browser_download_url": "https://example/llama.zip"},
                ]
            }
            plan = download_models.build_plan(
                root,
                ["hymt", "llama", "pyannote"],
                json_fetcher=lambda _: release,
            )

            def fake_download(url, dest, force=False):
                dest.parent.mkdir(parents=True, exist_ok=True)
                if url.endswith(".gguf"):
                    dest.write_bytes(b"GGUF" + b"\x00" * 2048)
                elif url.endswith(".zip"):
                    with zipfile.ZipFile(dest, "w") as zf:
                        zf.writestr("nested/llama-server.exe", b"MZ")
                        zf.writestr("nested/ggml-vulkan.dll", b"DLL")
                        zf.writestr("nested/readme.txt", b"ignored")
                elif url.endswith(".tar.bz2"):
                    with tarfile.open(dest, "w:bz2") as tf:
                        data = b"ONNX" * 512
                        info = tarfile.TarInfo("sherpa-onnx-pyannote/model.int8.onnx")
                        info.size = len(data)
                        tf.addfile(info, io.BytesIO(data))
                return dest

            logs = []
            results = download_models.execute_plan(plan, downloader=fake_download, printer=logs.append)
            self.assertEqual([r["status"] for r in results], ["downloaded", "downloaded", "downloaded"])
            self.assertTrue((root / "data/cache/models/HY-MT1.5-1.8B-Q4_K_M.gguf").is_file())
            self.assertTrue((root / "data/cache/local-translation/llama/llama-server.exe").is_file())
            self.assertTrue((root / "data/cache/local-translation/llama/ggml-vulkan.dll").is_file())
            self.assertFalse((root / "data/cache/local-translation/llama/readme.txt").exists())
            self.assertTrue((root / "data/cache/models/pyannote-segmentation-3.0/model.int8.onnx").is_file())

            # Second pass skips all already-present components
            plan2 = download_models.build_plan(root, ["hymt", "llama", "pyannote"], json_fetcher=lambda _: release)
            results2 = download_models.execute_plan(plan2, downloader=fake_download, printer=logs.append)
            self.assertEqual([r["status"] for r in results2], ["skipped", "skipped", "skipped"])

    def test_build_plan_uses_redirect_resolver_by_default_without_github_api(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = download_models.build_plan(
                root,
                ["llama"],
                llama_backend="cpu",
                redirect_resolver=lambda backend: (
                    f"llama-b7777-bin-win-{backend}-x64.zip",
                    f"https://github.com/ggml-org/llama.cpp/releases/download/b7777/llama-b7777-bin-win-{backend}-x64.zip",
                ),
            )
            self.assertEqual(
                plan[0]["items"][0]["url"],
                "https://github.com/ggml-org/llama.cpp/releases/download/b7777/llama-b7777-bin-win-cpu-x64.zip",
            )

    def test_execute_plan_rejects_corrupt_gguf(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = download_models.build_plan(root, ["hymt"])

            def bad_download(url, dest, force=False):
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"HTML error page" * 200)
                return dest

            with self.assertRaises(RuntimeError):
                download_models.execute_plan(plan, downloader=bad_download, printer=lambda _: None)


if __name__ == "__main__":
    unittest.main()
