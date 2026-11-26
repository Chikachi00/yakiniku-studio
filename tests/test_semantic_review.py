import unittest

from semantic_review import findings


def cue(identifier, ja, zh, start=0, end=1000):
    return dict(id=identifier, ja=ja, zh=zh, start_ms=start, end_ms=end)


class SemanticReviewTests(unittest.TestCase):
    def test_colloquial_impossibility_flags_an_affirmative_translation(self):
        ja = "今から撮影しても間に合うわけねだろ!"
        self.assertEqual(findings([cue("a", ja, "现在拍摄，应该还来得及吧！")])["a"][0]["kind"], "polarity")
        for zh in ("现在拍摄，怎么可能来得及！", "现在拍摄，肯定来不及！", "现在拍摄，不能来得及。"):
            self.assertEqual(findings([cue("a", ja, zh)]), {})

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

    def test_neighbor_hint_pinpoints_ungrounded_borrower(self):
        # Clean line carries 97% and ARuFa in Japanese; the next line copied it.
        draft = [
            cue("u0073", "確かに最近のアクセスの97%はARuFaが叩き出してるからねぇ",
                "确实，最近的访问中，有97%的访问量是由 ARuFa 带来的。", 0, 5000),
            cue("u0074", "ひとまかすなところは確かにやったんやさかい",
                "确实，最近的97%的访问量都是ARuFa带来的，没错吧", 5000, 8000),
        ]
        self.assertEqual({key: issues[0].get("related") for key, issues in findings(draft).items()},
                         {"u0074": "u0073"})

        # Clean line carries 夢 and 資格 in Japanese; the next line borrowed that ending.
        dream = [
            cue("u0085", "いつだって諦めない人にはこの夢を見る資格があるのですから",
                "无论何时，那些不放弃梦想的人，都有资格拥有这个梦想。", 0, 5000),
            cue("u0086", "そうだ、俺たちは初めてネット上に血を出したあの気持ち",
                "对吧，那些第一次在网络上流血的人，确实有资格拥有这样的梦想", 5500, 10000),
        ]
        self.assertEqual({key: issues[0].get("related") for key, issues in findings(dream).items()},
                         {"u0086": "u0085"})

        # Ellipsis-separated borrowed clause points to the line missing 予算.
        budget = [
            cue("u0066", "今からマリアナ開口ロケなんて間に合うわけねだろ!",
                "唉，对叔叔来说，我的新想法显然是无法理解的吧……预算也太不合理了……", 0, 3000),
            cue("u0067", "予算もあらへんしな…",
                "预算也太不合理了……", 3200, 5000),
        ]
        self.assertEqual({key: issues[0].get("related") for key, issues in findings(budget).items()},
                         {"u0066": "u0067"})

        # Exclamation marks inside proper-noun titles should not split and cause false positives.
        titles = [
            cue("a", "もちろん皆さんも知ってる通り、ラブライブ！シリーズの一員であって、",
                "大家也都知道，我们都是《Love Live!》系列的一员。", 0, 4000),
            cue("b", "私は『ラブライブ！サンシャイン!!』のAqoursとしてやってるのですが、",
                "我在《Love Live! Sunshine!!》的 Aqours 活动，", 4000, 8000),
        ]
        self.assertEqual(findings(titles), {})
