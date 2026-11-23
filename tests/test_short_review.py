import unittest

from subtitles import plausible_short_text, short_review_windows, speech_in_window


class ShortReviewTests(unittest.TestCase):
    def test_short_and_internal_windows_keep_distinct_origins(self):
        cues = [
            dict(id="a", start_ms=0, end_ms=6500, words=[
                dict(start_ms=0, end_ms=1900),
                dict(start_ms=1500, end_ms=2300),
                dict(start_ms=2800, end_ms=6500),
            ]),
            dict(id="b", start_ms=7200, end_ms=8000),
            dict(id="c", start_ms=12000, end_ms=13000),
        ]
        windows = short_review_windows(cues, 0, 13400, 3000)
        self.assertEqual([(w["start_ms"], w["end_ms"], w["kind"]) for w in windows],
                         [(2300, 2800, "in-cue"), (6500, 7200, "short-gap"), (13000, 13400, "short-gap")])
        self.assertEqual(windows[0]["cue_id"], "a")
        self.assertEqual((windows[1]["after"], windows[1]["before"]), ("a", "b"))

    def test_speech_on_adjacent_boundaries_does_not_open_an_empty_window(self):
        self.assertEqual(speech_in_window([(900, 1060), (1440, 1600)], 1000, 1500), 0)
        self.assertEqual(speech_in_window([(900, 1100), (1120, 1400)], 1000, 1500), 310)

    def test_half_second_hallucinated_phrase_is_rejected_but_acknowledgment_fits(self):
        self.assertFalse(plausible_short_text("ありがとうございました", 460))
        self.assertTrue(plausible_short_text("うん。", 460))
