import unittest

from subtitles import dedupe_chunk_cues, plausible_short_text, short_review_windows, speech_in_window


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

    def test_dedupe_chunk_cues_trims_seam_overlap_and_renumbers_monotonically(self):
        # Reproduce the 5:00 chunk seam overlap from 43.5m real audio
        raw = [
            dict(id="u0101", start_ms=296270, end_ms=297710, ja="これやばいよ!", words=[]),
            dict(id="u0102", start_ms=297910, end_ms=299770, ja="わもだんおやつ!", words=[]),
            dict(id="u0103", start_ms=297000, end_ms=303660, ja="やばいよ わもだんおやつ 今川焼き 食べたい", words=[
                dict(text="やばいよ", start_ms=297000, end_ms=297700),
                dict(text="わもだんおやつ", start_ms=297900, end_ms=299750),
                dict(text="今川焼き", start_ms=300100, end_ms=301800),
                dict(text="食べたい", start_ms=301900, end_ms=303660),
            ]),
        ]
        cleaned = dedupe_chunk_cues(raw)
        # u0102 (297910..299770) is completely contained inside u0103 (297710..303660) and deduplicated cleanly.
        self.assertEqual([c["id"] for c in cleaned], ["u0001", "u0002"])
        self.assertLessEqual(cleaned[0]["end_ms"], cleaned[1]["start_ms"])
        self.assertEqual(cleaned[1]["start_ms"], 297710)
        self.assertEqual(cleaned[1]["end_ms"], 303660)
        self.assertNotIn("やばいよ", cleaned[1]["ja"])
        self.assertIn("今川焼き", cleaned[1]["ja"])
