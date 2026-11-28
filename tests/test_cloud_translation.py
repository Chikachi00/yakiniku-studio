import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import batch_translation
import cloud_translation
import studio_web
import subtitles


class CloudTranslationUnitTests(unittest.TestCase):
    def test_config_validation_masking_and_persistence(self):
        with TemporaryDirectory() as tmp:
            cache = Path(tmp)
            self.assertIsNone(cloud_translation.load_config(cache))
            self.assertFalse(cloud_translation.public_config(None)["configured"])

            with self.assertRaises(ValueError):
                cloud_translation.validate_config({"provider": "openai", "base_url": "file:///etc/passwd", "model": "m", "api_key": "k"})
            with self.assertRaises(ValueError):
                cloud_translation.validate_config({"provider": "invalid", "base_url": "https://api.openai.com/v1", "model": "m", "api_key": "k"})

            saved = cloud_translation.save_config(cache, {
                "provider": "openai",
                "base_url": "https://api.deepseek.com/v1/",
                "model": "deepseek-chat",
                "api_key": "sk-1234567890abcdef",
                "timeout_s": 45,
            })
            self.assertEqual(saved["base_url"], "https://api.deepseek.com/v1")
            pub = cloud_translation.public_config(cloud_translation.load_config(cache))
            self.assertTrue(pub["configured"])
            self.assertEqual(pub["api_key_hint"], "sk-***cdef")
            self.assertNotIn("api_key", pub)
            self.assertNotIn("1234567890", json.dumps(pub))

            cloud_translation.delete_config(cache)
            self.assertIsNone(cloud_translation.load_config(cache))

    def test_translate_batch_parses_fenced_json_and_validates_ids(self):
        cfg = cloud_translation.validate_config({
            "provider": "openai",
            "base_url": "https://api.example.com/v1",
            "model": "demo-model",
            "api_key": "sk-test-secret-key",
        })
        req = {
            "request_id": "req1",
            "cues": [dict(id="u0001", ja="函館に行こう。"), dict(id="u0002", ja="結構すごいね。")],
            "context": [dict(id="u0000", ja="おはよう")],
            "glossary": [dict(ja="函館", zh="函馆", aliases=[])],
        }
        fenced = '```json\n{"cues":[{"id":"u0001","zh":"去函馆吧。","note":""},{"id":"u0002","zh":"相当厉害呢。","note":""}]}\n```'
        with patch.object(cloud_translation, "_call_llm", return_value=fenced):
            out = cloud_translation.translate_batch(cfg, req, kind="subtitle")
        self.assertEqual(out["request_id"], "req1")
        self.assertEqual([c["zh"] for c in out["cues"]], ["去函馆吧。", "相当厉害呢。"])

        # Missing cue ID raises ValueError
        bad = '{"cues":[{"id":"u0001","zh":"去函馆吧。","note":""}]}'
        with patch.object(cloud_translation, "_call_llm", return_value=bad):
            with self.assertRaises(ValueError):
                cloud_translation.translate_batch(cfg, req, kind="subtitle")

    def test_translate_subtitle_subset_sends_5_cue_context_window(self):
        cfg = cloud_translation.validate_config({
            "provider": "gemini",
            "base_url": "https://generativelanguage.googleapis.com",
            "model": "gemini-2.5-flash",
            "api_key": "AIzaSyTestKey12345",
        })
        merged = [dict(id=f"u{i:04}", start_ms=i * 1000, end_ms=(i + 1) * 1000, ja=f"台詞{i}", zh=f"译文{i}")
                  for i in range(1, 16)]
        captured_requests = []

        def fake_batch(_cfg, req, **_kwargs):
            captured_requests.append(req)
            return {"request_id": req["request_id"], "cues": [dict(id=c["id"], zh="润色" + c["id"], note="") for c in req["cues"]]}

        with patch.object(cloud_translation, "translate_batch", side_effect=fake_batch):
            res = cloud_translation.translate_subtitle_subset(cfg, merged, ["u0008"], [], batch_size=12, context_radius=5)

        self.assertEqual(len(captured_requests), 1)
        ctx_ids = [c["id"] for c in captured_requests[0]["context"]]
        self.assertEqual(ctx_ids, ["u0003", "u0004", "u0005", "u0006", "u0007", "u0009", "u0010", "u0011", "u0012", "u0013"])
        self.assertEqual(res["cues"][0]["zh"], "润色u0008")

    def test_batch_translation_cloud_config_resumes_and_hides_api_key_in_manifest(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "proj"
            source = dict(start_ms=0, duration_ms=4000, cues=[
                dict(id="u0001", start_ms=0, end_ms=2000, ja="おはよう。"),
                dict(id="u0002", start_ms=2000, end_ms=4000, ja="行きましょう。"),
            ])
            edits = dict(source_hash=subtitles.fingerprint(source), cues=[
                dict(id="u0001", ja_edit="", zh="", note=""),
                dict(id="u0002", ja_edit="", zh="", note=""),
            ])
            subtitles.save(proj / "source.ja.json", source)
            subtitles.save(proj / "translation.json", edits)
            cfg_path = root / "llm-api.json"
            cloud_translation.save_config(root, {
                "provider": "openai",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "api_key": "sk-super-secret-value",
            })
            args = SimpleNamespace(
                out=proj, run=root / "run", responses=None, start=None, duration=None,
                glossary=None, batch_size=1, gemini=None, local_model=None, llama_server=None,
                gpu_layers="auto", cloud_config=cfg_path,
            )
            calls = []

            def fake_translate(_cfg, req, **_kwargs):
                calls.append(req["cues"][0]["id"])
                return {"request_id": req["request_id"], "cues": [dict(id=req["cues"][0]["id"], zh="在线译文。", note="")]}

            with patch.object(cloud_translation, "translate_batch", side_effect=fake_translate):
                batch_translation.run(args)
                # Second run should reuse accepted checkpoints without calling API again
                batch_translation.run(args)

            self.assertEqual(calls, ["u0001", "u0002"])
            run_json = (args.run / "run.json").read_text(encoding="utf-8")
            self.assertNotIn("sk-super-secret-value", run_json)
            self.assertIn("cloud:openai", run_json)
            self.assertTrue((args.run / "translated/ja-zh.srt").is_file())


class CloudApiRoutesTests(unittest.TestCase):
    def test_llm_config_and_cloud_retranslate_routes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "data/output/subtitles/demo"
            source = dict(
                schema=1, media="demo.mp4", media_size=128, audio_track=0,
                start_ms=0, duration_ms=6000, model="small", language="ja", prompt="",
                cues=[
                    dict(id="u0001", start_ms=0, end_ms=2000, ja="おはよう。"),
                    dict(id="u0002", start_ms=2000, end_ms=4000, ja="結構すごいね！"),
                ],
            )
            subtitles.save(out / "source.ja.json", source)
            subtitles.save(out / "translation.json", dict(
                source_hash=subtitles.fingerprint(source),
                cues=[
                    dict(id="u0001", ja_edit="", zh="早上好。", note=""),
                    dict(id="u0002", ja_edit="", zh="旧译文。", note=""),
                ],
                web_resolved=["u0001", "u0002"],
            ))
            client = TestClient(studio_web.create_app(root), base_url="http://127.0.0.1")

            # Initially unconfigured -> cloud retranslate returns 422
            proj = client.get("/api/projects/demo").json()
            r422 = client.post("/api/projects/demo/retranslate", json={
                "revision": proj["revision"], "ids": ["u0002"], "provider": "cloud",
            })
            self.assertEqual(r422.status_code, 422)

            # Save config via PUT /api/llm-config
            put_res = client.put("/api/llm-config", json={
                "provider": "openai",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "api_key": "sk-abcdef1234567890",
                "timeout_s": 30,
            })
            self.assertEqual(put_res.status_code, 200)
            self.assertTrue(put_res.json()["configured"])
            self.assertEqual(put_res.json()["api_key_hint"], "sk-***7890")

            # Update model without re-entering api_key preserves saved key
            put_res2 = client.put("/api/llm-config", json={
                "provider": "openai",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-reasoner",
                "api_key": "",
                "timeout_s": 45,
            })
            self.assertEqual(put_res2.status_code, 200)
            self.assertEqual(put_res2.json()["model"], "deepseek-reasoner")
            self.assertEqual(put_res2.json()["api_key_hint"], "sk-***7890")

            # Test connection endpoint
            with patch.object(cloud_translation, "test_connection", return_value={"ok": True, "model": "deepseek-reasoner", "latency_ms": 120}):
                test_res = client.post("/api/llm-config/test", json={
                    "provider": "openai", "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-reasoner", "api_key": "", "timeout_s": 30,
                })
                self.assertEqual(test_res.status_code, 200)
                self.assertTrue(test_res.json()["ok"])

            # Cloud retranslate updates only u0002
            with patch.object(cloud_translation, "translate_subtitle_subset", return_value={
                "cues": [dict(id="u0002", zh="相当厉害呢！", note="")]
            }):
                ret_res = client.post("/api/projects/demo/retranslate", json={
                    "revision": proj["revision"], "ids": ["u0002"], "provider": "cloud",
                })
                self.assertEqual(ret_res.status_code, 200)
                cues = {c["id"]: c for c in ret_res.json()["project"]["cues"]}
                self.assertEqual(cues["u0002"]["zh"], "相当厉害呢！")
                self.assertFalse(cues["u0002"]["resolved"])
                self.assertEqual(cues["u0001"]["zh"], "早上好。")
                self.assertTrue(cues["u0001"]["resolved"])

            # Delete config
            del_res = client.delete("/api/llm-config")
            self.assertEqual(del_res.status_code, 200)
            self.assertFalse(del_res.json()["configured"])


if __name__ == "__main__":
    unittest.main()
