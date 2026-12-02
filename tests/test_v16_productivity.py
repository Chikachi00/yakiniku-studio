"""Unit and API tests for v1.6 productivity trio:
1. Cross-project caption & oshi-color presets (caption_presets.py)
2. Automatic leading speaker tag extraction in bilingual lyrics (live_scene.py)
3. Direct external SRT/ASS import, timeline shift, and HD media rebind (subtitle_import.py & studio_web.py)
"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

import caption_layout
import caption_presets
import live_scene
import studio_web
import subtitle_import
import subtitles


class CaptionPresetStoreTests(unittest.TestCase):
    def test_preset_crud_strips_timed_cards_and_applies_cleanly(self):
        with TemporaryDirectory() as tmp:
            store = caption_presets.CaptionPresetStore(Path(tmp) / ".caption-presets.json")
            layout = caption_layout.default_live_video_layout()
            layout["speaker_colors"] = {
                "花帆": {"stroke": "#f58220"},
                "梢": {"stroke": "#2e9e66"},
            }
            layout["layers"].append({
                "id": "song-card-1", "kind": "card", "name": "歌名",
                "font": "Microsoft YaHei", "size": 28, "fill": "#ffffff", "stroke": "#222222",
                "outline": 2, "shadow": 1, "align": "right", "x": 0.96, "y": 0.08,
                "bold": True, "enabled": True, "text": "♪ Test", "startMs": 0, "endMs": 8000,
            })

            created = store.create("莲之空 104期", layout)
            self.assertEqual(created["speaker_count"], 2)
            # Timed card stripped from reusable preset
            self.assertTrue(all(layer["kind"] in ("ja", "zh") for layer in created["layout"]["layers"]))
            self.assertEqual(len(store.list_presets()), 1)

            # Apply preset to another layout that has its own timed note layer
            other = caption_layout.default_video_layout()
            other["layers"].append({
                "id": "note-1", "kind": "note", "name": "观前",
                "font": "Microsoft YaHei", "size": 24, "fill": "#ffffff", "stroke": "#222222",
                "outline": 2, "shadow": 1, "align": "center", "x": 0.5, "y": 0.5,
                "bold": False, "enabled": True, "text": "注释", "startMs": 0, "endMs": 3000,
            })
            applied = caption_presets.apply_preset_to_layout(other, created["layout"])
            self.assertIn("花帆", applied["speaker_colors"])
            self.assertTrue(any(layer["id"] == "note-1" for layer in applied["layers"]))

            updated = store.update(created["id"], name="莲之空 104期（更新）")
            self.assertEqual(updated["name"], "莲之空 104期（更新）")
            store.delete(created["id"])
            self.assertEqual(store.list_presets(), [])


class LyricLeadingSpeakerTests(unittest.TestCase):
    def test_extract_leading_speaker_and_align(self):
        self.assertEqual(live_scene.extract_leading_speaker("[花帆] 素敵な花束を"), ("花帆", "素敵な花束を"))
        self.assertEqual(live_scene.extract_leading_speaker("【梢】 夕焼けの赤い頬より"), ("梢", "夕焼けの赤い頬より"))
        self.assertEqual(live_scene.extract_leading_speaker("（綴理） 一緒に歌おう"), ("綴理", "一緒に歌おう"))
        self.assertEqual(live_scene.extract_leading_speaker("全員： 夢を信じて"), ("全員", "夢を信じて"))
        # Section tags must NOT be mistaken for speakers
        self.assertEqual(live_scene.extract_leading_speaker("[サビ] 素敵な花束を"), ("", "[サビ] 素敵な花束を"))
        self.assertEqual(live_scene.extract_leading_speaker("[1番] 夕焼けの赤い頬より"), ("", "[1番] 夕焼けの赤い頬より"))

        lyrics = (
            "=== 赠你迷人的花束！ ===\n"
            "[花帆] 素敵な花束を君に贈ろう\n"
            "将迷人的花束赠予你\n"
            "梢： 夕焼けの赤い頬より\n"
            "比晚霞更绯红的脸颊\n"
        )
        songs = live_scene.parse_reference_lyrics(lyrics)
        self.assertTrue(songs[0]["has_speakers"])
        self.assertEqual(songs[0]["entries"][0]["speaker"], "花帆")
        self.assertEqual(songs[0]["entries"][0]["ja"], "素敵な花束を君に贈ろう")
        self.assertEqual(songs[0]["entries"][0]["zh"], "将迷人的花束赠予你")
        self.assertEqual(songs[0]["entries"][1]["speaker"], "梢")

        cues = [
            {"id": "u0001", "start_ms": 1000, "end_ms": 4000, "ja": "素敵な花束を君に贈ろ"},
            {"id": "u0002", "start_ms": 5000, "end_ms": 8000, "ja": "夕焼けの赤い微妙に"},
        ]
        matches = live_scene.align_cues_with_lyrics(cues, lyrics, min_similarity=0.4)
        self.assertEqual(len(matches), 2)
        self.assertEqual(matches[0]["matched_speaker"], "花帆")
        self.assertEqual(matches[0]["matched_zh"], "将迷人的花束赠予你")
        self.assertEqual(matches[1]["matched_speaker"], "梢")


class SubtitleImportTests(unittest.TestCase):
    def test_parse_bilingual_srt_and_dual_track_ass(self):
        srt = (
            "\ufeff1\n"
            "00:00:01,000 --> 00:00:04,500\n"
            "♪ 素敵な花束を君に贈ろう\n"
            "将迷人的花束赠予你\n\n"
            "2\n"
            "00:00:05,000 --> 00:00:08,000\n"
            "ありがとうございました\n"
            "非常感谢大家\n"
        )
        srt_cues = subtitle_import.parse_subtitles(srt, "live.srt")
        self.assertEqual(len(srt_cues), 2)
        self.assertEqual(srt_cues[0]["segment_type"], "lyric")
        self.assertEqual(srt_cues[0]["ja"], "素敵な花束を君に贈ろう")
        self.assertEqual(srt_cues[0]["zh"], "将迷人的花束赠予你")
        self.assertEqual(srt_cues[1]["segment_type"], "dialogue")

        ass = (
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:01.00,0:00:04.50,Track1Lyric,花帆,0,0,0,,{\\an5\\pos(640,600)}♪ 素敵な花束を\n"
            "Dialogue: 1,0:00:01.00,0:00:04.50,Track2Lyric,花帆,0,0,0,,{\\an5\\pos(640,660)}♪ 赠你花束\n"
            "Dialogue: 20,0:00:00.00,0:00:06.00,CardMatte,,0,0,0,,{\\an7\\pos(0,0)\\p1}m 0 0 l 1280 0\n"
        )
        ass_cues = subtitle_import.parse_subtitles(ass, "live.ass")
        self.assertEqual(len(ass_cues), 1)
        self.assertEqual(ass_cues[0]["ja"], "素敵な花束を")
        self.assertEqual(ass_cues[0]["zh"], "赠你花束")
        self.assertEqual(ass_cues[0]["speaker"], "花帆")
        self.assertEqual(ass_cues[0]["segment_type"], "lyric")


class StudioWebV16ApiTests(unittest.TestCase):
    def test_presets_import_shift_rebind_and_speaker_align_e2e(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "data/input/videos"
            output = root / "data/output/subtitles"
            cache = root / "data/cache"
            media.mkdir(parents=True)
            output.mkdir(parents=True)
            cache.mkdir(parents=True)
            (media / "stream-sd.mp4").write_bytes(b"sd-video-bytes")
            (media / "concert-bd.mp4").write_bytes(b"bd-video-bytes")

            app = studio_web.create_app(root, output)
            client = TestClient(app, base_url="http://127.0.0.1")

            lib = client.get("/api/library").json()
            sd_id = next(v["id"] for v in lib["videos"] if v["name"] == "stream-sd.mp4")
            bd_id = next(v["id"] for v in lib["videos"] if v["name"] == "concert-bd.mp4")

            # 1. Create a cross-project caption & oshi-color preset
            preset_layout = caption_layout.default_live_video_layout()
            preset_layout["speaker_colors"] = {"花帆": {"stroke": "#f58220"}}
            p_res = client.post("/api/caption-presets", json={"name": "莲之空预设", "layout": preset_layout})
            self.assertEqual(p_res.status_code, 201)
            preset_id = p_res.json()["id"]
            self.assertEqual(len(client.get("/api/caption-presets").json()["presets"]), 1)

            # 2. Import external SRT directly with preset applied
            srt_content = (
                "1\n00:00:02,000 --> 00:00:05,000\n素敵な花束を君に贈ろ\n旧翻译\n\n"
                "2\n00:00:06,000 --> 00:00:09,000\nありがとう\n谢谢\n"
            )
            imp = client.post("/api/projects/import-subtitles", json={
                "media": sd_id,
                "filename": "flower.srt",
                "content": srt_content,
                "title": "赠你花束测试",
                "scene": "live",
                "caption_preset_id": preset_id,
            })
            self.assertEqual(imp.status_code, 201)
            proj_id = imp.json()["id"]
            proj = imp.json()["project"]
            self.assertEqual(proj["caption_layout"]["speaker_colors"]["花帆"]["stroke"], "#f58220")
            source_before = (output / proj_id / "source.ja.json").read_text(encoding="utf-8")

            # 3. Align bilingual lyrics with leading speaker tag -> fills ja, zh, speaker, lyric in one call
            al = client.post(f"/api/projects/{proj_id}/lyrics/align", json={
                "revision": proj["revision"],
                "lyrics": "=== 赠你迷人的花束！ ===\n[花帆] 素敵な花束を君に贈ろう\n将迷人的花束赠予你\n",
                "min_similarity": 0.4,
                "apply": True,
                "apply_zh": True,
                "apply_speaker": True,
                "mark_lyric": True,
            })
            self.assertEqual(al.status_code, 200)
            self.assertEqual(al.json()["filled_speaker_ids"], ["u0001"])
            proj2 = al.json()["project"]
            self.assertEqual(proj2["cues"][0]["speaker"], "花帆")
            self.assertEqual(proj2["cues"][0]["zh"], "将迷人的花束赠予你")

            # 4. Shift timing by +1500ms on all cues
            sh = client.post(f"/api/projects/{proj_id}/shift-timing", json={
                "revision": proj2["revision"],
                "offset_ms": 1500,
            })
            self.assertEqual(sh.status_code, 200)
            self.assertEqual(sh.json()["shifted"], 2)
            proj3 = sh.json()["project"]
            self.assertEqual(proj3["cues"][0]["start"], 3500)
            self.assertEqual(proj3["cues"][1]["start"], 7500)

            # 5. Rebind to HD Blu-ray video without mutating source.ja.json
            rb = client.put(f"/api/projects/{proj_id}/media", json={"media": bd_id})
            self.assertEqual(rb.status_code, 200)
            self.assertEqual(rb.json()["project"]["media"], bd_id)
            self.assertEqual(rb.json()["project"]["name"], "concert-bd.mp4")
            self.assertEqual((output / proj_id / "source.ja.json").read_text(encoding="utf-8"), source_before)


if __name__ == "__main__":
    unittest.main()
