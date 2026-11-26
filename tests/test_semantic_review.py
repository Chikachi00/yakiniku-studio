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

    def test_manga_semantic_issues_catches_numbers_negation_mood_and_expansion(self):
        from semantic_review import borrows_from_neighbor, looks_cross_column_garble, manga_semantic_issues

        # Number mismatch vs valid Arabic/Chinese numeral preservation
        num_issues = manga_semantic_issues("患者は20歳の男性 30分前に転倒", "这位男性大约3分钟前摔倒了。")
        self.assertEqual([k for k, _ in num_issues], ["number_mismatch"])
        self.assertEqual(manga_semantic_issues("患者は20歳の男性 30分前に転倒", "患者是二十岁男性，三十分钟前摔倒。"), [])

        # Swapped numbers across units, substring false matches, and same-unit order swaps must be caught
        self.assertEqual(
            [k for k, _ in manga_semantic_issues("患者は20歳の男性 30分前に転倒", "患者是30岁的男性，20分钟前摔倒了。")],
            ["number_mismatch"],
        )
        self.assertEqual(
            [k for k, _ in manga_semantic_issues("20分前に転倒", "120分钟前摔倒了。")],
            ["number_mismatch"],
        )
        self.assertEqual(
            [k for k, _ in manga_semantic_issues("カンチョーしたら42点 採血したら12点", "灌肠一次12点，抽血一次42点。")],
            ["number_mismatch"],
        )
        self.assertEqual(
            [k for k, _ in manga_semantic_issues("カンチョーしたら42点 採血したら12点", "灌肠一次12分，抽血一次42分。")],
            ["number_mismatch"],
        )
        self.assertEqual(
            [k for k, _ in manga_semantic_issues("10分前に42点取った", "42分钟前拿了10分。")],
            ["number_mismatch"],
        )
        self.assertEqual(manga_semantic_issues("20円と30円", "二十日元和三十日元"), [])
        self.assertEqual(
            [k for k, _ in manga_semantic_issues("20円と30円", "三十日元和二十日元")],
            ["number_mismatch"],
        )
        # Equivalent time conversions must NOT false-positive
        self.assertEqual(manga_semantic_issues("30分前に転倒", "半小时前摔倒了。"), [])
        self.assertEqual(manga_semantic_issues("60分後に到着", "一小时后到达。"), [])
        self.assertEqual(manga_semantic_issues("1時間半かかった", "花了一个半小时。"), [])

        # "Until just now" past tense reversed into still ongoing
        self.assertEqual(
            [k for k, _ in manga_semantic_issues("うんさっきまで当直だったから", "因为直到现在还在值夜班呢")],
            ["tense_mismatch"],
        )
        self.assertEqual(manga_semantic_issues("うんさっきまで当直だったから", "嗯，因为刚才一直在值夜班。"), [])

        # Dropped negation vs preserved negation
        neg_issues = manga_semantic_issues("医者になりたいって思った事ないのよ…", "我一直都想成为一名医生。")
        self.assertEqual([k for k, _ in neg_issues], ["negation_mismatch"])
        self.assertEqual(manga_semantic_issues("医者になりたいって思った事ないのよ…", "我从来没想过要当医生……"), [])
        # Double negation / rhetorical must not false-positive
        self.assertEqual(manga_semantic_issues("行くしかない", "只能去了。"), [])

        # Declarative statement turned into a question
        mood_issues = manga_semantic_issues("さっきまで当直だったから", "刚才还是值夜班的时候吗？")
        self.assertEqual([k for k, _ in mood_issues], ["mood_mismatch"])
        self.assertEqual(manga_semantic_issues("さっきまで当直だったから", "因为刚才一直在值夜班。"), [])

        # Short non-sentence token over-expanded
        exp_issues = manga_semantic_issues("永大出", "永大出在今天的比赛中表现非常出色赢得了全场欢呼")
        self.assertEqual([k for k, _ in exp_issues], ["over_expansion"])
        self.assertEqual(manga_semantic_issues("永大出", "永大出"), [])

        # Cross-column garble and neighbor borrowing helpers
        self.assertTrue(looks_cross_column_garble("バ30男患イ分性者ク程!!はで前 20 転に歳倒の"))
        self.assertFalse(looks_cross_column_garble("患者は20歳の男性です"))
        self.assertTrue(borrows_from_neighbor("他说这件事情绝对不可能办到", "这件事绝对不可能办到啊"))
        self.assertFalse(borrows_from_neighbor("因为刚才在值夜班", "看起来很困啊，齐藤"))

    def test_manga_quantities_preserve_decimal_values_and_bound_units(self):
        from semantic_review import manga_semantic_issues

        accepted = (
            ("0.5時間後に出発します。", "半小时后出发。"),
            ("０．５時間後に出発します。", "零点五小时后出发。"),
            ("1.5時間かかった。", "花了一个半小时。"),
            ("1.5時間かかった。", "花了一小时30分钟。"),
            ("1時間30分かかった。", "花了90分钟。"),
            ("0.5分かかった。", "花了30秒。"),
            ("30秒かかった。", "花了半分钟。"),
            ("3.25%だった。", "结果是百分之三点二五。"),
            ("本を10冊買った。", "买了十本书。"),
            ("レポートは10ページある。", "报告有十页。"),
            ("紙を3枚用意して。", "请准备三张纸。"),
        )
        rejected = (
            ("0.5時間後に出発します。", "5小时后出发。"),
            ("0.5時間後に出発します。", "五小时后出发。"),
            ("0.5分かかった。", "花了5分钟。"),
            ("1.5時間かかった。", "花了一小时五分钟。"),
            ("3.25%だった。", "结果是百分之二十五。"),
            ("100点だった。成功率は3.25%。", "成功率是百分之三点二五。"),
            ("本を10冊買った。", "买了10页书。"),
            ("本を10冊買った。", "买了10。"),
            ("紙を3枚用意して。", "请准备三本纸。"),
        )
        for ja, zh in accepted:
            with self.subTest(ja=ja, zh=zh):
                self.assertEqual(manga_semantic_issues(ja, zh), [])
        for ja, zh in rejected:
            with self.subTest(ja=ja, zh=zh):
                self.assertEqual([kind for kind, _ in manga_semantic_issues(ja, zh)], ["number_mismatch"])

    def test_manga_quantity_roles_allow_rewording_without_accepting_swapped_values(self):
        from semantic_review import manga_semantic_issues

        ja = "20人検査して、陽性は2人だった。"
        self.assertEqual(manga_semantic_issues(ja, "阳性的是2人，共检测了20人。"), [])
        self.assertEqual(manga_semantic_issues(ja, "共有二十人接受检查，其中两人呈阳性。"), [])
        self.assertEqual(
            [kind for kind, _ in manga_semantic_issues(ja, "阳性的是20人，共检测了2人。")],
            ["number_mismatch"],
        )
        ja = "カンチョーしたら42点 採血したら12点"
        self.assertEqual(manga_semantic_issues(ja, "抽血一次12分，灌肠一次42分。"), [])
        self.assertEqual(
            [kind for kind, _ in manga_semantic_issues(ja, "抽血一次42分，灌肠一次12分。")],
            ["number_mismatch"],
        )
