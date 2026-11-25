import unittest

from dialogue_review import hits


class DialogueReviewTests(unittest.TestCase):
    def test_reply_does_not_hide_a_homophone_error(self):
        cue = dict(id="u1", start_ms=0, end_ms=9700,
                   ja="フリースのジャケットも着るし、弾棒も着けます。今朝だから本当に着けてるし、冬のコートも出しました。")
        evidence = {"segments": [
            dict(start_ms=0, end_ms=2380, ja="フリースのジャケットも着るし"),
            dict(start_ms=2380, end_ms=4680, ja="はいはいもう暖房もつけます"),
            dict(start_ms=4680, end_ms=7000, ja="今朝だから本当につけてるし"),
            dict(start_ms=7000, end_ms=9800, ja="冬のコートも出しました"),
        ]}
        finding, reply = hits([cue], evidence)
        self.assertEqual((finding["ja"], finding["reference"], finding["start"]), ("弾棒", "暖房", 2380))
        self.assertEqual((reply["kind"], reply["start"]), ("turn", 2380))
        corrected = dict(cue, ja=cue["ja"].replace("弾棒", "暖房"))
        self.assertEqual([item["kind"] for item in hits([corrected], evidence)], ["turn"])

    def test_a_segment_primarily_in_the_next_cue_is_not_compared(self):
        cue = dict(id="u2", start_ms=0, end_ms=1400, ja="はい、今日も楽しみです")
        evidence = {"segments": [dict(start_ms=1000, end_ms=3600, ja="はい、今日も冬休みです")]}
        self.assertEqual(hits([cue], evidence), [])
