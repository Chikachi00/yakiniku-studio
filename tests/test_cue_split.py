import unittest

import subtitles
from cue_split import apply_split, split_hints


class CueSplitTests(unittest.TestCase):
    def test_supported_sentence_boundary_keeps_edited_text(self):
        cue = dict(start_ms=1000, end_ms=7000, ja="暖房をつけます。そうですね。", zh="把暖气开了。是啊。")
        words = [dict(start_ms=1000, end_ms=3600, text="弾棒をつけます。"),
                 dict(start_ms=4000, end_ms=7000, text="そうですね。")]
        suggestion, = split_hints(cue, words, [3800])
        self.assertEqual(suggestion["at_ms"], 3800)
        self.assertEqual(suggestion["left"], {"ja": "暖房をつけます。", "zh": "把暖气开了。"})
        self.assertEqual(suggestion["right"], {"ja": "そうですね。", "zh": "是啊。"})
        self.assertIn("第二套转写", suggestion["reason"])

    def test_split_preserves_original_cue_and_partitions_time(self):
        source = [dict(id="u0001", start_ms=1000, end_ms=7000, ja="暖房をつけます。そうですね。")]
        edits = {"cues": [dict(id="u0001", ja_edit="", zh="把暖气开了。是啊。")]}
        left = dict(ja="暖房をつけます。", zh="把暖气开了。")
        right = dict(ja="そうですね。", zh="是啊。")
        with self.assertRaises(ValueError):
            apply_split(source, edits, "u0001", 1000, left, right, "split1")
        apply_split(source, edits, "u0001", 3800, left, right, "split1")
        rows = subtitles.merged_cues(source, edits)
        self.assertEqual(source[0]["end_ms"], 7000)
        self.assertEqual([(item["id"], item["start_ms"], item["end_ms"]) for item in rows],
                         [("u0001", 1000, 3800), ("split1", 3800, 7000)])
        self.assertEqual(rows[1]["split_from"], "u0001")
