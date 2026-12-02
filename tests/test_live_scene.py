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

    def test_bilingual_and_lrc_parsing_and_song_cards(self):
        # 1. Alternating ja/zh + inline separator
        raw_bilingual = (
            "=== 赠你迷人的花束！ ===\n"
            "素敵な花束を君に贈ろう\n"
            "将迷人的花束赠予你。\n"
            "夕焼けの赤い頬より || 比晚霞更绯红的脸颊\n"
        )
        songs = live_scene.parse_reference_lyrics(raw_bilingual)
        self.assertEqual(len(songs), 1)
        self.assertTrue(songs[0]["has_bilingual"])
        self.assertEqual(songs[0]["entries"][0]["ja"], "素敵な花束を君に贈ろう")
        self.assertEqual(songs[0]["entries"][0]["zh"], "将迷人的花束赠予你")
        self.assertEqual(songs[0]["entries"][1]["ja"], "夕焼けの赤い頬より")
        self.assertEqual(songs[0]["entries"][1]["zh"], "比晚霞更绯红的脸颊")

        # 2. Bilingual .lrc with [ti:] and same-timestamp paired translations
        raw_lrc = (
            "[ti:Dream Believers]\n"
            "[ar:Hasunosora]\n"
            "[00:10.50]夢を信じて走ろう\n"
            "[00:10.50]相信梦想向前奔跑\n"
            "[01:20.00]夢を信じて走ろう\n"
            "[01:20.00]第二次副歌奔跑吧\n"
        )
        lrc_songs = live_scene.parse_reference_lyrics(raw_lrc)
        self.assertEqual(len(lrc_songs), 1)
        self.assertEqual(lrc_songs[0]["title"], "Dream Believers")
        self.assertTrue(lrc_songs[0]["has_timestamps"])
        self.assertTrue(lrc_songs[0]["has_bilingual"])
        self.assertEqual(len(lrc_songs[0]["entries"]), 2)
        self.assertEqual(lrc_songs[0]["entries"][0]["time_ms"], 10500)
        self.assertEqual(lrc_songs[0]["entries"][0]["zh"], "相信梦想向前奔跑")
        self.assertEqual(lrc_songs[0]["entries"][1]["time_ms"], 80000)

        # Time-proximity bonus disambiguates repeated chorus at 80s
        cues = [{"id": "u0001", "start_ms": 81000, "end_ms": 84500, "ja": "夢を信じて走ろう"}]
        aligned = live_scene.align_cues_with_lyrics(cues, raw_lrc, min_similarity=0.4)
        self.assertEqual(len(aligned), 1)
        self.assertEqual(aligned[0]["matched_zh"], "第二次副歌奔跑吧")

        cards = live_scene.song_title_cards(aligned, project_start_ms=0, project_duration_ms=120000)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["title"], "Dream Believers")
        self.assertEqual(cards[0]["start_ms"], 81000)
        self.assertEqual(cards[0]["end_ms"], 89000)

    def test_builtin_glossaries_and_project_hot_toggle_and_bilingual_apply(self):
        builtins = live_scene.builtin_glossaries_payload()
        self.assertEqual([b["scene"] for b in builtins], ["livestream", "live"])
        self.assertGreaterEqual(builtins[0]["count"], 16)
        self.assertGreaterEqual(builtins[1]["count"], 24)

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "data/input/videos"
            output = root / "data/output/subtitles"
            cache = root / "data/cache"
            media.mkdir(parents=True)
            output.mkdir(parents=True)
            cache.mkdir(parents=True)
            (media / "live.mp4").write_bytes(b"fake-video")
            folder = output / "live-polish"
            folder.mkdir()
            source_data = {
                "schema": 1, "media": "live.mp4", "audio_track": 0,
                "start_ms": 0, "duration_ms": 30000, "model": "small", "language": "ja",
                "scene": "live",
                "cues": [
                    {"id": "u0001", "start_ms": 1000, "end_ms": 4000, "ja": "夕焼けの赤い微妙に"},
                    {"id": "u0002", "start_ms": 6000, "end_ms": 9000, "ja": "ハスノソラありがとう"},
                ],
            }
            subtitles.save(folder / "source.ja.json", source_data)
            subtitles.save(folder / "translation.json", {
                "schema": 1,
                "source_hash": subtitles.fingerprint(source_data),
                "cues": [
                    {"id": "u0001", "ja_edit": "", "zh": "旧译文", "note": ""},
                    {"id": "u0002", "ja_edit": "", "zh": "谢谢莲之空", "note": ""},
                ],
            })

            app = studio_web.create_app(root, output)
            client = TestClient(app, base_url="http://127.0.0.1")

            # 1. GET /api/glossaries returns builtin_glossaries
            gl_resp = client.get("/api/glossaries")
            self.assertEqual(gl_resp.status_code, 200)
            self.assertEqual(len(gl_resp.json()["builtin_glossaries"]), 2)

            # 2. Create a custom shared glossary & hot-attach to existing project
            created = client.post("/api/glossaries", json={
                "name": "莲之空词库",
                "terms": [{"ja": "蓮ノ空", "zh": "莲之空", "aliases": ["ハスノソラ"]}],
            }).json()
            gid = created["id"]

            hot = client.put("/api/projects/live-polish/glossaries", json={"glossary_ids": [gid]})
            self.assertEqual(hot.status_code, 200)
            hot_data = hot.json()
            self.assertEqual(hot_data["glossary_ids"], [gid])
            self.assertIn("u0002", hot_data["term_hints"])

            # 3. Apply bilingual lyrics alignment with apply_zh=True
            proj = client.get("/api/projects/live-polish").json()
            self.assertEqual(proj["glossary_ids"], [gid])
            aligned = client.post("/api/projects/live-polish/lyrics/align", json={
                "revision": proj["revision"],
                "lyrics": "=== 赠你迷人的花束！ ===\n夕焼けの赤い頬より\n比晚霞更绯红的脸颊。\n",
                "min_similarity": 0.4,
                "apply": True,
                "apply_zh": True,
                "mark_lyric": True,
            })
            self.assertEqual(aligned.status_code, 200)
            adata = aligned.json()
            self.assertEqual(adata["filled_zh_ids"], ["u0001"])
            self.assertEqual(len(adata["song_cards"]), 1)
            self.assertEqual(adata["song_cards"][0]["title"], "赠你迷人的花束！")
            u1 = next(c for c in adata["project"]["cues"] if c["id"] == "u0001")
            self.assertEqual(u1["ja"], "夕焼けの赤い頬より")
            self.assertEqual(u1["zh"], "比晚霞更绯红的脸颊")
            self.assertEqual(u1["segment_type"], "lyric")

            # 4. Validate generated song-card layer passes caption_layout.validate
            layout = caption_layout.default_live_video_layout()
            card = adata["song_cards"][0]
            layout["layers"].append({
                "id": "song-card-1", "kind": "card", "name": f"歌名：{card['title']}",
                "font": "Microsoft YaHei", "size": 28, "fill": "#fff8fc", "stroke": "#7a2e58",
                "outline": 2, "shadow": 1, "align": "right", "x": 0.96, "y": 0.08,
                "bold": True, "enabled": True, "text": f"♪ {card['title']}",
                "startMs": card["start_ms"], "endMs": card["end_ms"],
            })
            save_layout = client.put("/api/projects/live-polish/caption-layout", json=layout)
            self.assertEqual(save_layout.status_code, 200)


if __name__ == "__main__":
    unittest.main()
