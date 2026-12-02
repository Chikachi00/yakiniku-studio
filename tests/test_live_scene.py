import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import burn_video
import caption_layout
import cloud_translation
import live_scene
import local_translation
import studio_web
import subtitles


class LiveSceneTests(unittest.TestCase):
    def test_builtin_glossaries_hallucination_and_punctuation(self):
        live_terms = live_scene.builtin_terms("live")
        ja_keys = {t["ja"] for t in live_terms}
        self.assertIn("アンコール", ja_keys)
        self.assertIn("ペンライト", ja_keys)
        self.assertIn("セトリ", ja_keys)

        self.assertTrue(live_scene.is_live_hallucination("ご視聴ありがとうございました！"))
        self.assertTrue(live_scene.is_live_hallucination("チャンネル登録お願いします"))
        self.assertTrue(live_scene.is_live_hallucination("お疲れ様でした。", no_speech_prob=0.8))
        self.assertFalse(live_scene.is_live_hallucination("素敵な花束を君に贈ろう", no_speech_prob=0.1))

        self.assertEqual(live_scene.clean_lyric_punctuation("送给你迷人的花束。"), "送给你迷人的花束")
        self.assertEqual(live_scene.clean_lyric_punctuation("送给你迷人的花束！"), "送给你迷人的花束！")
        self.assertEqual(live_scene.clean_lyric_punctuation("第一行。\n第二行，"), "第一行\n第二行")

    def test_multi_song_reference_lyrics_alignment_leaves_mc_untouched(self):
        ref = """
        === 赠你迷人的花束！ ===
        [Verse 1]
        素敵な花束を君に贈ろう
        笑顔が咲くように

        === 第二首 ===
        夜空に響くメロディー
        """
        songs = live_scene.parse_reference_lyrics(ref)
        self.assertEqual([s["title"] for s in songs], ["赠你迷人的花束！", "第二首"])
        self.assertEqual(len(songs[0]["lines"]), 2)

        cues = [
            {"id": "u0001", "start_ms": 0, "end_ms": 3000, "ja": "みんな今日は本当にありがとう！"},  # MC
            {"id": "u0002", "start_ms": 3500, "end_ms": 7000, "ja": "ステキな花束を君に送ろう"},      # singing typo
            {"id": "u0003", "start_ms": 7200, "end_ms": 10000, "ja": "笑顔が咲くように"},              # exact
            {"id": "u0004", "start_ms": 15000, "end_ms": 18000, "ja": "夜空に響くメロディ"},           # song 2
        ]
        matches = live_scene.align_cues_with_lyrics(cues, ref, min_similarity=0.5)
        matched_ids = [m["id"] for m in matches]
        self.assertNotIn("u0001", matched_ids)
        self.assertEqual(matched_ids, ["u0002", "u0003", "u0004"])
        self.assertEqual(matches[0]["matched_ja"], "素敵な花束を君に贈ろう")
        self.assertEqual(matches[0]["song"], "赠你迷人的花束！")
        self.assertEqual(matches[2]["song"], "第二首")

    def test_dual_track_local_and_cloud_translation(self):
        seen_prompts = []

        def fake_complete(prompt):
            seen_prompts.append(prompt)
            if "歌詞" in prompt or "歌词" in prompt:
                return "送给你迷人的花束。", False
            return "大家嗨起来了吗！", False

        req = {
            "request_id": "req-live",
            "cues": [
                {"id": "u0001", "ja": "盛り上がってるかー！", "segment_type": "dialogue"},
                {"id": "u0002", "ja": "素敵な花束を君に贈ろう", "segment_type": "lyric"},
            ],
            "context": [],
            "glossary": [],
        }
        res = local_translation.translate(fake_complete, req, scene="live")
        self.assertIn("Live演出现场MC", seen_prompts[0])
        self.assertIn("日语歌词", seen_prompts[1])
        self.assertEqual(res["cues"][1]["zh"], "送给你迷人的花束")

        fake_cfg = {
            "provider": "openai",
            "base_url": "https://api.example.com/v1",
            "model": "demo-model",
            "api_key": "sk-test1234567890",
            "timeout_s": 30,
        }
        captured_sys = []

        def fake_call_llm(_cfg, sys_prompt, _user_prompt, **_kwargs):
            captured_sys.append(sys_prompt)
            return json.dumps({
                "cues": [
                    {"id": "u0001", "zh": "大家嗨起来了吗！", "note": ""},
                    {"id": "u0002", "zh": "送给你迷人的花束。", "note": ""},
                ]
            }, ensure_ascii=False)

        with patch.object(cloud_translation, "_call_llm", side_effect=fake_call_llm):
            cloud_res = cloud_translation.translate_batch(fake_cfg, req, scene="live")
        self.assertIn("lyric", captured_sys[0])
        self.assertEqual(cloud_res["cues"][1]["zh"], "送给你迷人的花束")

    def test_live_ass_and_burn_overlay_lyric_style(self):
        layout = caption_layout.default_live_video_layout()
        source = {"start_ms": 0, "duration_ms": 8000}
        cues = [
            {"id": "u0001", "start_ms": 0, "end_ms": 3000, "ja": "ありがとう！", "zh": "谢谢大家！"},
            {"id": "u0002", "start_ms": 3500, "end_ms": 7000, "ja": "花束を贈ろう", "zh": "献上花束", "segment_type": "lyric"},
        ]
        ass = caption_layout.render_ass(cues, source, layout)
        self.assertIn("Track1Lyric", ass)
        self.assertIn("♪ 献上花束", ass)
        self.assertIn("谢谢大家！", ass)
        self.assertNotIn("♪ 谢谢大家！", ass)

        settings = burn_video.Settings(scope="full", start_ms=0, end_ms=8000, captions="layout", crf=20)
        timeline, _layers = burn_video.build_overlay_timeline(cues, source, settings, layout)
        lyric_states = [item for _s, _e, (_card, items) in timeline for item in items if len(item) > 2 and item[2]]
        self.assertTrue(any("♪ 献上花束" in item[1] for item in lyric_states))

    def test_web_api_scene_toggle_lyrics_align_segment_types_and_clean(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            videos = root / "data/input/videos"
            videos.mkdir(parents=True, exist_ok=True)
            vfile = videos / "live-clip.mp4"
            vfile.write_bytes(b"\x00\x00\x00\x18ftypmp42")

            folder = root / "data/output/subtitles/live-demo"
            source = dict(
                schema=1, media="live-clip.mp4", media_size=vfile.stat().st_size,
                audio_track=0, start_ms=0, duration_ms=10000, model="small", language="ja", prompt="",
                cues=[
                    dict(id="u0001", start_ms=0, end_ms=3000, ja="みんなありがとう！"),
                    dict(id="u0002", start_ms=3500, end_ms=7000, ja="ステキな花束を君に送ろう"),
                ],
            )
            subtitles.save(folder / "source.ja.json", source)
            subtitles.save(folder / "translation.json", dict(
                source_hash=subtitles.fingerprint(source),
                cues=[
                    dict(id="u0001", ja_edit="", zh="谢谢大家！", note=""),
                    dict(id="u0002", ja_edit="", zh="送给你迷人的花束。", note=""),
                ],
            ))
            source_before = (folder / "source.ja.json").read_text(encoding="utf-8")
            client = TestClient(studio_web.create_app(root), base_url="http://127.0.0.1")

            # Toggle project scene to live
            patched = client.patch("/api/projects/live-demo", json={"scene": "live"})
            self.assertEqual(patched.status_code, 200)
            self.assertEqual(patched.json()["scene"], "live")

            proj = client.get("/api/projects/live-demo").json()
            rev = proj["revision"]

            # Preview lyrics align
            lyrics = "=== 花束 ===\n素敵な花束を君に贈ろう\n"
            prev = client.post("/api/projects/live-demo/lyrics/align", json={
                "revision": rev, "lyrics": lyrics, "min_similarity": 0.45, "apply": False,
            })
            self.assertEqual(prev.status_code, 200)
            self.assertEqual([m["id"] for m in prev.json()["matches"]], ["u0002"])

            # Apply lyrics align
            applied = client.post("/api/projects/live-demo/lyrics/align", json={
                "revision": rev, "lyrics": lyrics, "min_similarity": 0.45, "apply": True,
                "selected_ids": ["u0002"], "mark_lyric": True,
            })
            self.assertEqual(applied.status_code, 200)
            self.assertEqual(applied.json()["applied_ids"], ["u0002"])
            cues_after = {c["id"]: c for c in applied.json()["project"]["cues"]}
            self.assertEqual(cues_after["u0002"]["ja"], "素敵な花束を君に贈ろう")
            self.assertEqual(cues_after["u0002"]["segment_type"], "lyric")
            self.assertEqual(cues_after["u0001"]["segment_type"], "dialogue")
            rev = applied.json()["project"]["revision"]

            # Clean lyric punctuation
            cleaned = client.post("/api/projects/live-demo/clean-lyric-punctuation", json={"revision": rev})
            self.assertEqual(cleaned.status_code, 200)
            self.assertEqual(cleaned.json()["cleaned"], 1)
            cues_clean = {c["id"]: c for c in cleaned.json()["project"]["cues"]}
            self.assertEqual(cues_clean["u0002"]["zh"], "送给你迷人的花束")

            # Batch segment types
            rev = cleaned.json()["project"]["revision"]
            batch = client.post("/api/projects/live-demo/segment-types", json={
                "revision": rev, "ids": ["u0001", "u0002"], "segment_type": "lyric",
            })
            self.assertEqual(batch.status_code, 200)
            self.assertEqual(batch.json()["updated"], 2)
            self.assertTrue(all(c["segment_type"] == "lyric" for c in batch.json()["project"]["cues"]))

            # source.ja.json never mutated
            self.assertEqual((folder / "source.ja.json").read_text(encoding="utf-8"), source_before)


if __name__ == "__main__":
    unittest.main()
