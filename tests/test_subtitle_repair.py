import unittest

from glossary import parse_glossary
from subtitle_repair import confirm_candidate, merge_repairs, repaired_edits


class SubtitleRepairTests(unittest.TestCase):
    def test_confirmation_needs_agreement_activity_and_a_free_interval(self):
        candidate = dict(id="gap0001", ja="ポテトだ！", start_ms=1000, end_ms=2300,
                         avg_logprob=-0.4, no_speech_prob=0.1)
        agreement = dict(candidate, ja="ぽてとだー！", start_ms=1430, end_ms=2080)
        gap = dict(start_ms=1050, end_ms=2500)
        tracks = ([(1460, 2010)],)
        result = confirm_candidate(candidate, [agreement], gap, tracks, [])
        self.assertEqual((result["start_ms"], result["end_ms"]), (1430, 2080))
        self.assertIsNone(confirm_candidate(candidate, [agreement], gap, (), []))
        self.assertIsNone(confirm_candidate(candidate, [dict(agreement, ja="すごいね")], gap, tracks, []))
        overlapped = [dict(agreement, start_ms=1400, end_ms=1500, ja="次の話")]
        self.assertIsNone(confirm_candidate(candidate, [agreement], gap, tracks, overlapped))
        duplicate = [dict(agreement, start_ms=2100, end_ms=2500)]
        self.assertIsNone(confirm_candidate(candidate, [agreement], gap, tracks, duplicate))

    def test_clipped_candidate_can_use_adjacent_word_alignment_only_for_exact_text(self):
        candidate = dict(id="gap", ja="凄いですね", start_ms=1980, end_ms=2050,
                         avg_logprob=-0.4, no_speech_prob=0.1)
        alternate = dict(candidate, ja="すごいですね", start_ms=1230, end_ms=1950)
        gap = dict(start_ms=1100, end_ms=3000)
        speech = ([(1200, 1950)],)
        self.assertEqual(confirm_candidate(candidate, [alternate], gap, speech, [])["start_ms"], 1230)
        self.assertIsNone(confirm_candidate(candidate, [dict(alternate, ja="凄いですよ")], gap, speech, []))

    def test_keeps_original_japanese_and_does_not_override_manual_repairs(self):
        rows = [
            dict(id="a", ja="斉藤しかです", start_ms=1000, end_ms=2000),
            dict(id="b", ja="斉藤しかかな", start_ms=2600, end_ms=3300),
        ]
        edits = dict(source_hash="unchanged", cues=[
            dict(id="a", ja_edit="", zh="", note=""),
            dict(id="b", ja_edit="朱夏かな", zh="可能是朱夏", note="人工修订"),
        ])
        report = dict(source_hash="unchanged", cues=[
            dict(id="gap0001", ja="いいですね", confirmation=dict(start_ms=2030, end_ms=2450)),
            dict(id="gap0002", ja="いいえ、違います", confirmation=dict(start_ms=1740, end_ms=2080)),
            dict(id="short-1", ja="うん", kind="short-gap", confirmation=dict(start_ms=3500, end_ms=3850)),
        ])
        glossary = parse_glossary("斉藤朱夏\t齐藤朱夏\t斉藤しか")
        repaired = repaired_edits(rows, edits, rows, report, glossary)
        self.assertEqual(repaired["cues"][0]["ja_edit"], "斉藤朱夏です")
        self.assertEqual(rows[0]["ja"], "斉藤しかです")
        self.assertEqual(repaired["cues"][1], edits["cues"][1])
        self.assertEqual([cue["id"] for cue in repaired["insertions"]], ["gap0001"])
        self.assertEqual(edits["cues"][0]["ja_edit"], "")
        self.assertNotIn("insertions", edits)
        edits["cues"][0]["ja_edit"] = "旧稿の手直しです"
        merge_repairs(rows, edits, repaired, rows)
        self.assertEqual(edits["cues"][0]["ja_edit"], "旧稿の手直しです")
        merge_repairs(rows, edits, repaired, rows + edits["insertions"])
        self.assertEqual(len(edits["insertions"]), 1)


if __name__ == "__main__":
    unittest.main()
