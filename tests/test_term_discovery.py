from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import download_models
import env_doctor
import manga_web
import studio_web
import subtitles
import term_discovery


class WhisperTurboAndTermDiscoveryTests(unittest.TestCase):
    def test_download_plan_and_doctor_support_whisper_turbo(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            comps = download_models.resolve_components("subtitle", "whisper-turbo")
            self.assertEqual(comps, ["whisper-turbo"])
            plan = download_models.build_plan(root, comps)
            self.assertEqual(len(plan), 1)
            self.assertEqual(plan[0]["component"], "whisper-turbo")
            self.assertIn("deepdml/faster-whisper-large-v3-turbo-ct2", plan[0]["items"][0]["url"])
            self.assertFalse(plan[0]["present"])

            # Doctor reports optional info when not downloaded (never warn/fail)
            diag1 = env_doctor.run_diagnostics(root)
            turbo_check1 = next(item for item in diag1["checks"] if item["id"] == "model_whisper_turbo")
            self.assertEqual(turbo_check1["status"], "info")

            # After creating model.bin + config.json, doctor reports ok
            model_dir = root / "data/cache/models/faster-whisper-large-v3-turbo"
            model_dir.mkdir(parents=True, exist_ok=True)
            (model_dir / "config.json").write_text("{}", encoding="utf-8")
            (model_dir / "model.bin").write_bytes(b"0" * 2048)
            diag2 = env_doctor.run_diagnostics(root)
            turbo_check2 = next(item for item in diag2["checks"] if item["id"] == "model_whisper_turbo")
            self.assertEqual(turbo_check2["status"], "ok")

    def test_discover_subtitle_terms_extracts_katakana_person_place_and_filters_known(self):
        cues = [
            dict(id="u0001", start_ms=0, end_ms=2000, ja="函館駅に着きました！アクアのみんな元気？", zh="", avg_logprob=-0.2),
            dict(id="u0002", start_ms=2000, end_ms=4000, ja="ルビィちゃん、アクアのライブ楽しみだね。", zh="", avg_logprob=-0.8),
            dict(id="u0003", start_ms=4000, end_ms=6000, ja="テレビとコーヒーとスクフェス最高！", zh="", avg_logprob=-0.7),
            dict(id="u0004", start_ms=6000, end_ms=8000, ja="スクフェスでルビィちゃんを引いたよ。", zh="", avg_logprob=-0.3),
        ]
        found = term_discovery.discover_subtitle_terms(cues, existing_terms=[dict(ja="アクア", zh="Aqours", aliases=[])])
        terms = {item["term"]: item for item in found}
        self.assertNotIn("アクア", terms)
        self.assertNotIn("テレビ", terms)
        self.assertNotIn("コーヒー", terms)
        self.assertIn("ルビィちゃん", terms)
        self.assertEqual(terms["ルビィちゃん"]["count"], 2)
        self.assertEqual(terms["ルビィちゃん"]["low_confidence_count"], 1)
        self.assertIn("スクフェス", terms)
        self.assertIn("函館駅", terms)

    def test_subtitle_and_manga_discover_apply_api_routes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "data/output/subtitles/demo"
            source = dict(
                schema=1, media="live.mp4", media_size=128, audio_track=0,
                start_ms=0, duration_ms=6000, model="small", language="ja", prompt="",
                cues=[
                    dict(id="u0001", start_ms=0, end_ms=2000, ja="スクーベースが楽しい！", avg_logprob=-0.7),
                    dict(id="u0002", start_ms=2000, end_ms=4000, ja="スクーベースでルビィちゃんと遊ぶ。", avg_logprob=-0.3),
                ],
            )
            subtitles.save(out / "source.ja.json", source)
            subtitles.save(out / "translation.json", dict(
                source_hash=subtitles.fingerprint(source),
                cues=[
                    dict(id="u0001", ja_edit="", zh="旧译文1", note=""),
                    dict(id="u0002", ja_edit="", zh="旧译文2", note=""),
                ],
            ))
            client = TestClient(studio_web.create_app(root), base_url="http://127.0.0.1")

            # Library exposes whisper_turbo flag
            lib = client.get("/api/library").json()
            self.assertIn("whisper_turbo", lib)
            self.assertFalse(lib["whisper_turbo"])

            disc = client.get("/api/projects/demo/discover-terms")
            self.assertEqual(disc.status_code, 200)
            cand_terms = [c["term"] for c in disc.json()["candidates"]]
            self.assertIn("スクーベース", cand_terms)

            proj = client.get("/api/projects/demo").json()
            applied = client.post("/api/projects/demo/apply-discovered-terms", json={
                "revision": proj["revision"],
                "terms": [{"ja": "スクフェス", "zh": "SIF", "aliases": ["スクーベース"]}],
                "target": "shared",
                "apply_ja_fixes": True,
            })
            self.assertEqual(applied.status_code, 200, applied.text)
            body = applied.json()
            self.assertEqual(body["added_count"], 1)
            self.assertEqual(body["replaced_ids"], ["u0001", "u0002"])
            self.assertIn("スクフェス", body["project"]["cues"][0]["ja"])
            self.assertTrue((out / ".project-glossary.json").is_file())

            # Manga discover & apply routes
            manga_out = root / "data/output/manga"
            m_dir = manga_out / "book1"
            (m_dir / "001").mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (200, 200), (255, 255, 255)).save(m_dir / "001/original.png")
            subtitles.save(m_dir / "pages.json", {
                "schema": 1,
                "pages": [{
                    "file": "001.png", "size": [200, 200],
                    "regions": [
                        {"id": "001-001", "box": [10, 10, 80, 80], "ja": "ブラックジャック先生！", "zh": "", "confidence": 72},
                        {"id": "001-002", "box": [90, 10, 160, 80], "ja": "ブラックジャック先生、助けて！", "zh": "", "confidence": 85},
                    ],
                }],
            })
            m_app = FastAPI()
            manga_web.register_manga_routes(m_app, root, root / "data/cache", {}, manga_output=manga_out)
            m_client = TestClient(m_app, base_url="http://127.0.0.1")
            m_disc = m_client.get("/api/manga/projects/book1/discover-terms")
            self.assertEqual(m_disc.status_code, 200)
            self.assertTrue(any("ブラックジャック" in c["term"] for c in m_disc.json()["candidates"]))

            m_apply = m_client.post("/api/manga/projects/book1/apply-discovered-terms", json={
                "terms": [{"ja": "ブラックジャック", "zh": "黑杰克", "aliases": []}],
            })
            self.assertEqual(m_apply.status_code, 200, m_apply.text)
            self.assertIn("ブラックジャック\t黑杰克", m_apply.json()["glossary_tsv"])


if __name__ == "__main__":
    unittest.main()
