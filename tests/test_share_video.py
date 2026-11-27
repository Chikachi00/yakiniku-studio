from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from caption_layout import default_audio_layout
import share_video


def sample_source(start_ms=0, duration_ms=240_000):
    return dict(start_ms=start_ms, duration_ms=duration_ms, media="ep01.mp3")


def sample_settings(**overrides):
    data = dict(
        scope="clip", start_ms=10_000, end_ms=40_000, title="第1集",
        credit="翻译 / 校对：测试组", credit_ms=5000, cover=None,
        captions="layout", speakers=True,
    )
    data.update(overrides)
    return share_video.Settings(**data)


class ShareVideoTests(unittest.TestCase):
    def test_clip_and_full_scope_validation(self):
        source = sample_source(start_ms=0, duration_ms=240_000)
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            # Clip over 180s fails; full scope for 240s passes.
            with self.assertRaisesRegex(ValueError, "1–180"):
                share_video.check_settings(sample_settings(scope="clip", start_ms=0, end_ms=240_000), source, directory)
            full = sample_settings(scope="full", start_ms=10_000, end_ms=20_000)
            share_video.check_settings(full, source, directory)
            self.assertEqual(share_video.effective_range(full, source), (0, 240_000))
            # Full scope over 2 hours fails.
            with self.assertRaisesRegex(ValueError, "2 小时"):
                share_video.check_settings(full, sample_source(0, share_video.MAX_FULL_MS + 1000), directory)
            # Control chars in credit are rejected.
            with self.assertRaisesRegex(ValueError, "片头署名"):
                share_video.check_settings(sample_settings(credit="字幕\x00测试"), source, directory)

    def test_timeline_shares_layout_tracks_card_matte_and_intro_credit(self):
        source = sample_source(start_ms=0, duration_ms=10_000)
        layout = default_audio_layout()
        layout["layers"].append({
            "id": "card-1", "kind": "card", "name": "观前说明", "font": "Microsoft YaHei",
            "size": 48, "fill": "#80b8ee", "stroke": "#222222", "outline": 2, "shadow": 1,
            "align": "center", "x": 0.5, "y": 0.4, "bold": True, "enabled": True,
            "text": "片头提示", "startMs": 0, "endMs": 2000,
        })
        rows = [
            dict(start_ms=1000, end_ms=6000, ja="テストです", zh="测试台词", speaker="原宿"),
        ]
        settings = sample_settings(scope="full", credit="翻译：烤肉组", credit_ms=4000, captions="layout")
        timeline, active = share_video.build_timeline(rows, source, settings, layout)
        # Intervals cover [0, 10000) seamlessly without gaps or drift.
        self.assertEqual(timeline[0][0], 0)
        self.assertEqual(timeline[-1][1], 10_000)
        for prev, nxt in zip(timeline, timeline[1:]):
            self.assertEqual(prev[1], nxt[0])

        # At 1500ms: card matte is active, dialogue is suppressed, credit still displays.
        credit_1500, has_card_1500, items_1500 = share_video.state_at(timeline, 1500)
        self.assertEqual(credit_1500, "翻译：烤肉组")
        self.assertTrue(has_card_1500)
        self.assertEqual([active[idx]["kind"] for idx, _ in items_1500], ["card"])

        # At 2500ms: card ended, bilingual dialogue resumes with speaker once on zh, credit still on.
        credit_2500, has_card_2500, items_2500 = share_video.state_at(timeline, 2500)
        self.assertEqual(credit_2500, "翻译：烤肉组")
        self.assertFalse(has_card_2500)
        self.assertEqual([(active[idx]["kind"], txt) for idx, txt in items_2500],
                         [("zh", "原宿　测试台词"), ("ja", "テストです")])

        # At 4500ms: credit ended, dialogue remains.
        credit_4500, has_card_4500, items_4500 = share_video.state_at(timeline, 4500)
        self.assertEqual(credit_4500, "")
        self.assertFalse(has_card_4500)
        self.assertEqual(len(items_4500), 2)

        # At 7000ms: dialogue ended, clean canvas.
        self.assertEqual(share_video.state_at(timeline, 7000), ("", False, ()))

    def test_track_filtering_and_srt_follow_shared_layout(self):
        source = sample_source(start_ms=10_000, duration_ms=20_000)
        layout = default_audio_layout()
        # Disable Japanese track in shared layout.
        layout["layers"][1]["enabled"] = False
        rows = [dict(start_ms=12_000, end_ms=15_000, ja="おはよう", zh="早上好", speaker="加藤")]

        # captions="layout" obeys layout's enabled flags (zh only).
        settings_layout = sample_settings(scope="full", captions="layout", credit="")
        srt_rows = share_video.caption_rows(rows, source, settings_layout, layout)
        self.assertEqual(srt_rows, [{"start_ms": 2000, "end_ms": 5000, "text": "加藤　早上好"}])

        # captions="ja" overrides track filter while keeping custom ja layer styling.
        settings_ja = sample_settings(scope="full", captions="ja", credit="")
        srt_ja = share_video.caption_rows(rows, source, settings_ja, layout)
        self.assertEqual(srt_ja, [{"start_ms": 2000, "end_ms": 5000, "text": "加藤　おはよう"}])

        # captions="none" hides all tracks and returns no SRT rows.
        settings_none = sample_settings(scope="full", captions="none", credit="片头署名")
        self.assertEqual(share_video.caption_rows(rows, source, settings_none, layout), [])
        timeline, active = share_video.build_timeline(rows, source, settings_none, layout)
        self.assertEqual(active, [])
        self.assertEqual(share_video.state_at(timeline, 500), ("片头署名", False, ()))

    def test_preview_and_render_compose_identical_frames_with_custom_style(self):
        source = sample_source(start_ms=0, duration_ms=10_000)
        layout = default_audio_layout()
        layout["layers"][0].update(font="SimHei", size=44, fill="#ffee88", stroke="#972d45",
                                   outline=3, shadow=2, x=0.5, y=0.68)
        rows = [dict(start_ms=500, end_ms=3500, ja="テスト", zh="自定义样式字幕", speaker="")]
        settings = sample_settings(scope="full", credit="压制：测试", credit_ms=3000, captions="layout")
        timeline, active = share_video.build_timeline(rows, source, settings, layout)
        with TemporaryDirectory() as tmp:
            base = share_video.base_image(settings, Path(tmp), "标题", "系列 · 第 1 集", [200, 800, 400], has_layers=True)
            state = share_video.state_at(timeline, 1500)
            frame_a = share_video.jpeg(share_video.compose_frame(base, state, active))
            frame_b = share_video.jpeg(share_video.compose_frame(base, state, active))
            self.assertEqual(frame_a, frame_b)
            # Custom styled frame visibly differs from bare base image.
            self.assertNotEqual(frame_a, share_video.jpeg(base))

    def test_render_slices_long_static_tails_and_uses_fps_filter(self):
        from unittest.mock import patch

        source = sample_source(start_ms=0, duration_ms=45_000)
        rows = [dict(start_ms=0, end_ms=9_000, ja="テスト", zh="测试字幕", speaker="")]
        settings = sample_settings(scope="full", captions="bilingual")
        timeline, active = share_video.build_timeline(rows, source, settings)
        captured = {}

        def fake_run(cmd, **_kwargs):
            captured["cmd"] = cmd
            out_path = Path(cmd[-1])
            captured["ffconcat"] = (out_path.parent / "frames.ffconcat").read_text(encoding="utf-8")
            out_path.write_bytes(b"fake-mp4")

        with TemporaryDirectory() as tmp:
            base = share_video.base_image(settings, Path(tmp), "标题", "", [200, 800], has_layers=True)
            with patch.object(share_video.subprocess, "run", side_effect=fake_run):
                share_video.render("ffmpeg", Path(tmp) / "a.m4a", 0, source, settings, timeline, active, base, Path(tmp))
        self.assertIn("-vf", captured["cmd"])
        self.assertIn(f"fps={share_video.FPS}", captured["cmd"])
        durations = [float(line.split()[1]) for line in captured["ffconcat"].splitlines() if line.startswith("duration ")]
        self.assertTrue(all(d <= 2.001 for d in durations))
        self.assertAlmostEqual(sum(durations), 45.0, places=2)

    def test_vertical_9_16_preview_cover_waveform_and_bilingual_captions(self):
        from io import BytesIO
        from PIL import Image
        from pydantic import ValidationError

        # Backward compatibility: default aspect is 16:9; invalid aspect rejected.
        self.assertEqual(sample_settings().aspect, "16:9")
        with self.assertRaises(ValidationError):
            sample_settings(aspect="4:3")

        source = sample_source(start_ms=0, duration_ms=15_000)
        layout = default_audio_layout()
        layout["layers"].append({
            "id": "card-v", "kind": "card", "name": "观前说明", "font": "Microsoft YaHei",
            "size": 44, "fill": "#80b8ee", "stroke": "#222222", "outline": 2, "shadow": 1,
            "align": "center", "x": 0.5, "y": 0.4, "bold": True, "enabled": True,
            "text": "竖屏片头说明", "startMs": 0, "endMs": 1500,
        })
        rows = [
            dict(start_ms=2000, end_ms=8000, ja="ラジオドラマのテスト台詞です", zh="这是一段真实广播剧的双语竖屏测试字幕", speaker="原宿"),
        ]
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            buf = BytesIO()
            Image.new("RGB", (600, 600), "#d97a66").save(buf, "PNG")
            cover_key = share_video.save_cover(directory / "covers", buf.getvalue())

            settings_v = sample_settings(
                aspect="9:16", scope="full", cover=cover_key,
                credit="翻译 / 校对：测试组", credit_ms=4000, captions="layout",
            )
            share_video.check_settings(settings_v, source, directory)
            timeline, active = share_video.build_timeline(rows, source, settings_v, layout)

            base_with_cover = share_video.base_image(
                settings_v, directory, "广播剧第1话", "オモコロ · 第 1 集", [150, 900, 450, 700], has_layers=True,
            )
            self.assertEqual(base_with_cover.size, (1080, 1920))
            # Cover area (540x540 at 270, 148) visibly contains the uploaded cover color.
            self.assertGreater(base_with_cover.getpixel((540, 400))[0], 180)
            # Bottom caption band exists at y=1500.
            self.assertEqual(base_with_cover.getpixel((10, 1500)), (33, 23, 35))

            # Card matte frame at 500ms is full 1080x1920.
            card_frame = share_video.compose_frame(base_with_cover, share_video.state_at(timeline, 500), active)
            self.assertEqual(card_frame.size, (1080, 1920))

            # Bilingual dialogue + credit frame at 3000ms is 1080x1920 and differs from base.
            dialogue_frame = share_video.compose_frame(base_with_cover, share_video.state_at(timeline, 3000), active)
            self.assertEqual(dialogue_frame.size, (1080, 1920))
            self.assertNotEqual(share_video.jpeg(dialogue_frame), share_video.jpeg(base_with_cover))

            # Also verify no-cover & no-caption vertical mode renders cleanly at 1080x1920.
            settings_plain = sample_settings(aspect="9:16", scope="full", cover=None, captions="none")
            base_plain = share_video.base_image(settings_plain, directory, "纯音频封面", "", [300, 700], has_layers=False)
            self.assertEqual(base_plain.size, (1080, 1920))


if __name__ == "__main__":
    unittest.main()
