from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi import HTTPException
from fastapi.testclient import TestClient

import cloud_translation
import studio_web


class Wave3SecurityAndModularizationTests(unittest.TestCase):
    def test_security_headers_present_on_api_responses(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = studio_web.create_app(root)
            client = TestClient(app, base_url="http://127.0.0.1")
            res = client.get("/api/library")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.headers.get("x-content-type-options"), "nosniff")
            self.assertEqual(res.headers.get("x-frame-options"), "DENY")
            self.assertEqual(res.headers.get("referrer-policy"), "no-referrer")
            self.assertEqual(
                res.headers.get("permissions-policy"),
                "camera=(), microphone=(), geolocation=()",
            )

    def test_ensure_within_blocks_path_traversal(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp) / "workspace"
            base.mkdir()
            inside = base / "proj" / "file.json"
            self.assertEqual(studio_web.ensure_within(base, inside), inside.resolve())

            escaped = base / ".." / "outside.txt"
            with self.assertRaises(HTTPException) as ctx:
                studio_web.ensure_within(base, escaped)
            self.assertEqual(ctx.exception.status_code, 400)

    def test_cloud_translation_rejects_non_http_url_schemes(self):
        bad_urls = [
            "file:///etc/passwd",
            "ftp://example.com/v1",
            "javascript:alert(1)",
            "http://",
            "https://api.example.com/v1\r\nX-Injected: 1",
        ]
        for bad in bad_urls:
            with self.subTest(url=bad):
                with self.assertRaises(ValueError):
                    cloud_translation.validate_config({
                        "provider": "openai",
                        "base_url": bad,
                        "model": "gpt-4o-mini",
                        "api_key": "sk-test-1234567890",
                        "timeout_s": 30,
                    })
                with self.assertRaises(ValueError):
                    cloud_translation._http_post_json(bad, {}, {}, 10)

    def test_split_router_endpoints_mounted_and_working(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = studio_web.create_app(root)
            client = TestClient(app, base_url="http://127.0.0.1")

            gl = client.get("/api/glossaries")
            self.assertEqual(gl.status_code, 200)
            self.assertIn("glossaries", gl.json())
            self.assertIn("builtin_glossaries", gl.json())

            presets = client.get("/api/caption-presets")
            self.assertEqual(presets.status_code, 200)
            self.assertEqual(presets.json(), {"presets": []})

            missing = client.get("/api/projects/does-not-exist/lyrics")
            self.assertEqual(missing.status_code, 404)


if __name__ == "__main__":
    unittest.main()
