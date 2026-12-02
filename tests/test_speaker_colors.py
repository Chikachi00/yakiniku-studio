"""Unit tests for member / speaker oshi-color subtitle styling across ASS, burn_video, share_video, and web API."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient
from PIL import Image

import burn_video
import caption_layout
import share_video
import studio_web
import subtitles


class SpeakerColorLayoutTests(unittest.TestCase):
    def test_validate_speaker_colors_valid_and_invalid(self):
        layout = caption_layout.default_live_video_layout()
        layout["speaker_colors"] = {
            "日野下花帆": {"stroke": "#f58220"},
            "乙宗梢": {"stroke": "#2e9e66", "fill": "#fff8fc"},
        }
        validated = caption_layout.validate(layout, 60_000)
        self.assertEqual(validated["speaker_colors"]["日野下花帆"]["stroke"], "#f58220")

        # Invalid hex
        bad_hex = caption_layout.default_live_video_layout()
        bad_hex["speaker_colors"] = {"花帆": {"stroke": "orange"}}
        with self.assertRaises(ValueError):
            caption_layout.validate(bad_hex, 60_000)

        # Too many entries (> 32)
        too_many = caption_layout.default_live_video_layout()
        too_many["speaker_colors"] = {f"成员{i}": {"stroke": "#f58220"} for i in range(33)}
        with self.assertRaises(ValueError):
            caption_layout.validate(too_many, 60_000)

        # Invalid speaker key with newline
        bad_key = caption_layout.default_live_video_layout()
        bad_key["speaker_colors"] = {"花帆\n梢": {"stroke": "#f58220"}}
        with self.assertRaises(ValueError):
            caption_layout.validate(bad_key, 60_000)

    def test_render_ass_emits_member_styles_and_preserves_lyric_prefix(self):
        layout = caption_layout.default_live_video_layout()
        layout["speaker_colors"] = {
            "花帆": {"stroke": "#f58220"},  # ASS BGR: &H002082f5
            "梢": {"stroke": "#2e9e66", "fill": "#f0fff4"},  # ASS BGR: &H00669e2e / &H00f4fff0
        }
        source = {"start_ms": 0, "duration_ms": 20_000}
        cues = [
            {"id": "u0001", "start_ms": 1000, "end_ms": 4000, "ja": "花束を贈ろう", "zh": "赠你花束", "speaker": "花帆", "segment_type": "lyric"},
            {"id": "u0002", "start_ms": 5000, "end_ms": 8000, "ja": "ありがとう", "zh": "谢谢大家", "speaker": "梢", "segment_type": "dialogue"},
            {"id": "u0003", "start_ms": 9000, "end_ms": 12000, "ja": "全員で歌おう", "zh": "全员合唱", "speaker": "", "segment_type": "lyric"},
        ]
        ass = caption_layout.render_ass(cues, source, layout)
        # Orange oshi stroke &H002082f5 and green oshi stroke &H00669e2e present in Styles
        self.assertIn("Track1Spk1", ass)
        self.assertIn("&H002082f5", ass)
        self.assertIn("&H00669e2e", ass)
        self.assertIn("&H00f4fff0", ass)
        # Lyric cue with speaker keeps ♪ prefix AND gets speaker name in ASS Name column
        self.assertIn(",Track1Spk1,花帆,0,0,0,,", ass)
        self.assertIn("♪ 赠你花束", ass)
        # Dialogue cue with speaker has no ♪ prefix and uses 梢 style
        self.assertIn(",梢,0,0,0,,", ass)
        # Lyric cue without speaker falls back to Track1Lyric
        self.assertIn(",Track1Lyric,,0,0,0,,", ass)
        self.assertIn("♪ 全员合唱", ass)

    def test_burn_video_and_share_video_render_distinct_speaker_colors(self):
        layout = caption_layout.default_live_video_layout()
        layout["speaker_colors"] = {
            "花帆": {"stroke": "#ff0000"},
            "梢": {"stroke": "#0000ff"},
        }
        source = {"start_ms": 0, "duration_ms": 10_000}
        rows = [
            {"id": "u0001", "start_ms": 500, "end_ms": 2500, "ja": "歌うよ", "zh": "唱歌吧", "speaker": "花帆", "segment_type": "lyric"},
            {"id": "u0002", "start_ms": 3000, "end_ms": 5000, "ja": "ありがとう", "zh": "谢谢", "speaker": "梢", "segment_type": "dialogue"},
        ]
        bsettings = burn_video.Settings(scope="full", start_ms=0, end_ms=10_000, captions="layout", crf=20)
        btimeline, blayers = burn_video.build_overlay_timeline(rows, source, bsettings, layout)
        # Find active states for u0001 and u0002
        s1 = next(state for start, end, state in btimeline if start <= 1000 < end)
        s2 = next(state for start, end, state in btimeline if start <= 4000 < end)
        img1 = burn_video.compose_overlay((640, 360), s1, blayers, lyric_style=layout["lyric_style"])
        img2 = burn_video.compose_overlay((640, 360), s2, blayers, lyric_style=layout["lyric_style"])
        # Confirm red-dominant stroke pixels on img1 and blue-dominant stroke pixels on img2
        px1 = [p for p in img1.get_flattened_data() if p[3] > 200]
        px2 = [p for p in img2.get_flattened_data() if p[3] > 200]
        self.assertTrue(any(r > 200 and g < 60 and b < 60 for r, g, b, _ in px1))
        self.assertTrue(any(b > 200 and r < 60 and g < 60 for r, g, b, _ in px2))

        # Share video timeline: backward compatible tuple when no speaker_colors, 4-tuple when speaker_colors set
        ssettings = share_video.Settings(
            title="Live", scope="full", start_ms=0, end_ms=10_000,
            captions="layout", aspect="16:9", speakers=True,
        )
        plain_layout = caption_layout.default_audio_layout()
        t_plain, _ = share_video.build_timeline(rows, source, ssettings, plain_layout)
        plain_items = next(state[2] for start, end, state in t_plain if start <= 1000 < end)
        self.assertEqual(len(plain_items[0]), 2)

        colored_audio_layout = caption_layout.default_audio_layout()
        colored_audio_layout["speaker_colors"] = {"花帆": {"stroke": "#ff0000"}}
        t_col, slayers = share_video.build_timeline(rows, source, ssettings, colored_audio_layout)
        col_state = next(state for start, end, state in t_col if start <= 1000 < end)
        self.assertEqual(len(col_state[2][0]), 4)
        self.assertEqual(col_state[2][0][3], "#ff0000")
        frame = share_video.compose_frame(Image.new("RGB", (640, 360), "#101010"), col_state, slayers)
        self.assertEqual(frame.size, (640, 360))

    def test_web_api_saves_speaker_on_video_and_exports_colored_ass(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "data/input/videos"
            output = root / "data/output/subtitles"
            cache = root / "data/cache"
            media.mkdir(parents=True)
            output.mkdir(parents=True)
            cache.mkdir(parents=True)
            (media / "live.mp4").write_bytes(b"fake-video")
            folder = output / "live-oshi"
            folder.mkdir()
            source_data = {
                "schema": 1, "media": "live.mp4", "audio_track": 0,
                "start_ms": 0, "duration_ms": 20_000, "model": "small", "language": "ja",
                "scene": "live",
                "cues": [{"id": "u0001", "start_ms": 1000, "end_ms": 4000, "ja": "花束を贈ろう"}],
            }
            subtitles.save(folder / "source.ja.json", source_data)
            subtitles.save(folder / "translation.json", {
                "schema": 1,
                "source_hash": subtitles.fingerprint(source_data),
                "cues": [{"id": "u0001", "ja_edit": "", "zh": "赠你花束", "note": "", "segment_type": "lyric"}],
            })

            app = studio_web.create_app(root, output)
            client = TestClient(app, base_url="http://127.0.0.1")

            proj = client.get("/api/projects/live-oshi").json()
            cue = proj["cues"][0]
            cue["speaker"] = "花帆"
            put_res = client.put("/api/projects/live-oshi", json={"revision": proj["revision"], "cues": [cue]})
            self.assertEqual(put_res.status_code, 200)

            layout = caption_layout.default_live_video_layout()
            layout["speaker_colors"] = {"花帆": {"stroke": "#f58220"}}
            ly_res = client.put("/api/projects/live-oshi/caption-layout", json=layout)
            self.assertEqual(ly_res.status_code, 200)

            ass_res = client.post("/api/projects/live-oshi/export/ja-zh.ass")
            self.assertEqual(ass_res.status_code, 200)
            ass_text = ass_res.content.decode("utf-8")
            self.assertIn("Track1Spk1", ass_text)
            self.assertIn("&H002082f5", ass_text)
            self.assertIn(",花帆,0,0,0,,", ass_text)


if __name__ == "__main__":
    unittest.main()
