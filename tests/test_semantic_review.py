import unittest

from semantic_review import findings


def cue(identifier, ja, zh, start=0, end=1000):
    return dict(id=identifier, ja=ja, zh=zh, start_ms=start, end_ms=end)


class SemanticReviewTests(unittest.TestCase):
    def test_rhetorical_accusation_and_colloquial_affirmation(self):
        draft = [cue("a", "犯人じゃないか、コラ!", "这不是犯人吧！"),
                 cue("b", "たりめえだ", "不可能的", 1500, 2500)]
        self.assertEqual({key: issues[0]["kind"] for key, issues in findings(draft).items()},
                         {"a": "rhetorical", "b": "polarity"})
        draft[0]["zh"] = "这不就是你干的吗！"
        draft[1]["zh"] = "那还用说！"
        self.assertEqual(findings(draft), {})

    def test_negated_action_requires_a_matching_affirmative_translation(self):
        self.assertEqual(findings([cue("a", "僕は食べてませんよ", "我吃了布丁。")])["a"][0]["kind"], "polarity")
        for ja, zh in [
            ("僕は食べてませんよ", "啊？我并没有吃啊。"),
            ("僕は食べてませんよ", "我忘了吃了。"),
            ("僕は食べてませんよ", "我昨天买了布丁。"),
            ("僕は食べてませんか?", "我吃了吗？"),
            ("僕は食べてないわけじゃない", "我是吃了。"),
            ("この人が犯人じゃないか?", "这人不是嫌疑人吧？"),
            ("いいんじゃないか！", "这不是很好吗！"),
        ]:
            with self.subTest(ja=ja, zh=zh):
                self.assertEqual(findings([cue("a", ja, zh)]), {})

    def test_borrowed_neighbor_clause_clears_after_editing(self):
        original = cue("previous", "じゃああいた編集長の席を4人で奪い合うってことっすね!",
                       "那么，就是四个人争夺编辑长的位置了啊！")
        next_cue = cue("next", "何で決めます?フォロワース?",
                       "那么，编辑长的位置就要由四个人来争夺了！不过，这肯定会是ルーファが胜出的吧。", 1400, 2400)
        self.assertEqual({key: issues[0].get("related") for key, issues in findings([original, next_cue]).items()},
                         {"next": "previous"})
        self.assertEqual(findings([original, dict(next_cue, zh="拿什么来比？粉丝数吗？")]), {})
        self.assertEqual(findings([original, dict(next_cue, start_ms=4000, end_ms=5000)]), {})
        self.assertEqual(findings([original, dict(next_cue, ja=original["ja"])]), {})

    def test_adjacent_mixed_lines_can_both_be_suspect(self):
        draft = [cue("a", "こんなゲームで決められてたまっか!", "真是个愚蠢的游戏！？ 我喜欢这种一目了然的方式啊！"),
                 cue("b", "僕はこういう分かりやすいのを好きっすよ!",
                     "我喜欢这种容易理解的台词！在这种无聊的游戏里被决定胜负，真是无趣至极！", 1500, 2500)]
        self.assertEqual({key: issues[0].get("related") for key, issues in findings(draft).items()},
                         {"a": "b", "b": "a"})
