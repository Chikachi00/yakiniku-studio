import json
import unittest

import manual_review


class ManualReviewTests(unittest.TestCase):
    def setUp(self):
        self.source = {"start_ms": 120000, "duration_ms": 30000, "media": "test.wav"}
        self.cue = dict(id="u0001", start_ms=120700, end_ms=122100, ja="雨", zh="雨")
        self.scene = manual_review.exchange("clip-a", self.source, self.cue, "cue", "u0001", [self.cue])
        self.response = dict(packet=self.scene["packet"], target_id="u0001", start_ms=120700,
                             end_ms=122100, ja="飴", zh="糖果", note="", uncertain=False)

    def test_accepts_fenced_json_and_clamps_audio_to_project_start(self):
        text = "```json\n" + json.dumps(self.response, ensure_ascii=False) + "\n```"
        result = manual_review.parse_suggestion(text, self.scene)
        self.assertEqual(result["ja"], "飴")
        self.assertEqual(self.scene["clip_start_ms"], 120000)
        self.assertEqual(self.scene["clip_end_ms"], 124300)

    def test_rejects_a_result_from_a_different_project_or_edited_cue(self):
        other = manual_review.exchange("clip-b", self.source, self.cue, "cue", "u0001", [self.cue])
        edited = dict(self.cue, zh="糖")
        current = manual_review.exchange("clip-a", self.source, edited, "cue", "u0001", [edited])
        for scene in (other, current):
            with self.subTest(scene=scene), self.assertRaisesRegex(ValueError, "不匹配"):
                manual_review.parse_suggestion(json.dumps(self.response), scene)

    def test_rejects_changed_timestamps_and_non_boolean_uncertainty(self):
        for replacement in ({"end_ms": 122150}, {"start_ms": "120700"}, {"uncertain": 0}):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                manual_review.parse_suggestion(json.dumps(dict(self.response, **replacement)), self.scene)

    def test_overlap_prompt_keeps_other_speech_separate_from_the_primary_cue(self):
        overlap = dict(id="overlap-1", start_ms=121000, end_ms=121800, ja="", zh="")
        scene = manual_review.exchange("clip-a", self.source, overlap, "overlap", "u0001", [self.cue])
        text = manual_review.prompt(scene)
        self.assertIn("禁止把另一人的接话替换进主句", text)
        self.assertIn("写入字幕 ID：u0001", text)


if __name__ == "__main__":
    unittest.main()
