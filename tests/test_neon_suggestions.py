import unittest

from subtitles import neon_results


class NeonSuggestionsTests(unittest.TestCase):
    def test_valid_suggestion_is_kept_separate_from_initial_translation(self):
        suggestion = {"ja": "次は4th Liveです。", "zh": "接下来是 4th Live。"}
        rows = [{"id": "u0001", "zh": "接下来是 Force Live。", "note": "疑似同音误识别。",
                 "suggestion": suggestion}]
        result, = neon_results(rows, ["u0001"])
        self.assertEqual(result["zh"], rows[0]["zh"])
        self.assertEqual(result["suggestion"], suggestion)

    def test_legacy_and_malformed_suggestions_keep_plain_review_note(self):
        rows = [
            {"id": "u0001", "zh": "请去会场。", "note": "复核地点。"},
            {"id": "u0002", "zh": "请去会场。", "note": "复核地点。",
             "suggestion": {"ja": "会場へ\n行ってください。", "zh": "请去会场。"}},
        ]
        results = neon_results(rows, ["u0001", "u0002"])
        self.assertTrue(all(row["note"] and row["suggestion"] is None for row in results))
