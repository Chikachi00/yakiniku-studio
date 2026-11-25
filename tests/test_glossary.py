import unittest

from glossary import cue_term_hints, glossary_tsv, local_correction, matching_terms, merge_terms, parse_glossary, recognition_prompt, series_terms
from subtitles import review_row


class GlossaryTests(unittest.TestCase):
    def test_normalizes_aliases_and_keeps_unrelated_terms_out(self):
        terms = parse_glossary("4th Live\t4th Live\tForce Live\nスクフェス\tSIF")
        self.assertEqual(matching_terms(terms, [{"ja": "１８日のＦＯＲＣＥ　ＬＩＶＥ"}]), [terms[0]])
        self.assertEqual(matching_terms(terms, [{"ja": "これはバス停です"}]), [])
        self.assertEqual(recognition_prompt(terms), "4th Live、スクフェス。")

    def test_rejects_missing_columns_and_duplicate_canonical_terms(self):
        for text in ("Aqours", "Aqours\tAqours\nＡＱＯＵＲＳ\t其他写法"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_glossary(text)

    def test_limits_transcription_hint_length(self):
        terms = parse_glossary(f"{'日' * 119}\t第一项\n{'語' * 119}\t第二项\nAqours\tAqours")
        self.assertEqual(recognition_prompt(terms), f"{'日' * 119}、Aqours。")

    def test_full_hashtag_beats_an_overlapping_shorter_term(self):
        terms = parse_glossary("スクフェス\tSIF\tスクーベース\n#スクフェス4500万人\t#スクフェス4500万人\tスクーベース4500万人")
        for phrase in ("スクフェス4500万人", "#スクフェス4500万人", "スクーベース4500万人"):
            self.assertEqual(matching_terms(terms, [{"ja": phrase}]), [terms[1]])
        self.assertEqual(matching_terms(terms, [{"ja": "スクフェス4500万人"}, {"ja": "スクフェスです"}]), terms)

    def test_local_correction_preserves_neighbors_and_hashtag_punctuation(self):
        terms = parse_glossary("4th Live\t4th Live\tフォースライブ|Force Live\n#スクフェス4500万人\t#スクフェス4500万人\tスクーベース4500万人\nスクフェス\tSIF\tスクーベース")
        raw = "まずフォースライブ東京ドーム公演会場、＃スクーベース4500万人です。"
        result, changes = local_correction(raw, terms)
        self.assertEqual(result, "まず4th Live東京ドーム公演会場、＃スクフェス4500万人です。")
        self.assertEqual(changes, [("フォースライブ", "4th Live"), ("スクーベース4500万人", "スクフェス4500万人")])
        self.assertEqual(local_correction("AForce LiveShow", terms), ("AForce LiveShow", []))
        self.assertEqual(local_correction("ﾌｫｰｽﾗｲﾌﾞ", terms), ("ﾌｫｰｽﾗｲﾌﾞ", []))

    def test_review_suggestion_uses_same_timing_without_model_rewrite(self):
        terms = parse_glossary("4th Live\t4th Live\tフォースライブ")
        cue = dict(id="u01", start_ms=500, end_ms=1500, ja="フォースライブ東京ドーム公演会場")
        reply = dict(zh="4th Live 东京巨蛋演出现场", note="复核演出名称",
                     suggestion=dict(ja="4th Live東京ドーム声解除", zh="另一版"))
        result = review_row(cue, "", reply, "", terms)
        self.assertEqual((result["start_ms"], result["end_ms"], result["ja"]), (500, 1500, cue["ja"]))
        self.assertEqual(result["suggestion"], dict(ja="4th Live東京ドーム公演会場", zh=reply["zh"]))

    def test_merge_prefers_local_term_and_removes_conflicting_series_alias(self):
        local = parse_glossary("フリース\t本集译名\tFleece\n4th Live\t第四场\tフォース")
        shared = parse_glossary("フリース\t摇粒绒\tフリース地\n暖房\t暖气\t弾棒|Fleece\n#フォース\t别的")
        merged = merge_terms(local, shared)
        self.assertEqual([term["ja"] for term in merged], ["フリース", "4th Live", "暖房"])
        self.assertEqual(merged[0]["zh"], "本集译名")
        self.assertEqual(merged[0]["aliases"], ["Fleece", "フリース地"])
        self.assertEqual(merged[2]["aliases"], ["弾棒"])
        self.assertEqual(parse_glossary(glossary_tsv(merged)), merged)

    def test_series_rejects_ambiguous_aliases_and_empty_terms(self):
        for rows in ([{"ja": " ", "zh": "暖气", "aliases": []}],
                     parse_glossary("暖房\t暖气\tだんぼう\n弾棒\t弹弓\tだんぼう")):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                series_terms(rows)

    def test_hints_leave_the_existing_translation_intact(self):
        rows = [{"id": "u1", "ja": "弾棒を着けるし", "zh": "人工译文"}]
        terms = parse_glossary("暖房\t开暖气\t弾棒")
        self.assertEqual(cue_term_hints(rows, terms)["u1"], {"source": "弾棒を着けるし", "suggested": "暖房を着けるし",
                                                              "terms": [{"ja": "暖房", "zh": "开暖气"}]})
        self.assertEqual(rows[0]["zh"], "人工译文")
