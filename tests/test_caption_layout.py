import unittest

from caption_layout import render_ass, validate


def layer(identifier, kind, **options):
    return dict(dict(id=identifier, kind=kind, name=identifier, enabled=True, font="Microsoft YaHei",
                     size=38, fill="#ffffff", stroke="#a97517", outline=3, shadow=1, bold=True,
                     x=0.5, y=0.9, align="center", startMs=0, endMs=2000, text=""), **options)


class CaptionLayoutTests(unittest.TestCase):
    def test_layers_keep_absolute_time_and_escape_ass_overrides(self):
        data = dict(version=1, aspect=16 / 9, layers=[
            layer("dialogue", "zh"),
            layer("hidden", "ja", enabled=False),
            layer("intro", "card", text="观前说明\n{\\pos(0,0)}", x=0.05, align="left"),
            layer("credit", "note", text="片源", startMs=3000, endMs=5000),
        ])
        source = dict(start_ms=120000, duration_ms=7000)
        cues = [dict(start_ms=122500, end_ms=124800, ja="見ない", zh="先说"),
                dict(start_ms=123000, end_ms=123500, ja="見ない", zh="插话")]
        result = render_ass(cues, source, data)
        self.assertIn("Dialogue: 32,0:02:00.00,0:02:02.00,Track3", result)
        self.assertIn("Dialogue: 20,0:02:00.00,0:02:02.00,CardMatte", result)
        self.assertIn(r"{\an4\pos(64,648)}观前说明\N｛＼pos(0,0)｝", result)
        self.assertIn("0:02:03.00,0:02:05.00,Track4", result)
        self.assertIn("0:02:02.50,0:02:03.00,Track1", result)
        self.assertIn("0:02:03.00,0:02:03.50,Track1", result)
        self.assertIn("0:02:03.50,0:02:04.80,Track1", result)
        self.assertNotIn("見ない", result)
        self.assertIn("&H001775a9", result)

    def test_rejects_duplicate_layer_ids_bad_time_and_malformed_font(self):
        for layers in ([layer("one", "ja"), layer("one", "zh")],
                       [layer("one", "note", startMs=1000, endMs=1000)],
                       [layer("one", "ja", font="Arial,72")]):
            with self.subTest(layers=layers), self.assertRaises(ValueError):
                validate(dict(version=1, aspect=16 / 9, layers=layers), 2000)
