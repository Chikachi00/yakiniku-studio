"""Find reviewable disagreements between Japanese and Chinese subtitle drafts."""

from collections import Counter, defaultdict
from difflib import SequenceMatcher
import re
import unicodedata


CLAUSE_BREAK = re.compile(
    r"[。？?；;，,…\n]+|!+(?![》』\"']|\s+[A-Za-z])|\.{2,}|(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])"
)
CJK_CHAR = re.compile(r"[\u3400-\u9fff]")
ASCII_TOKEN = re.compile(r"[a-z0-9]{2,}")
STOP_HANZI = frozenset("的一是不了在人有我他她它这那们着过地得和也就都会要可到说为之而以于从把被让给对跟比很太更最再又还却但并或所个么吗呢吧啊呀哦嗯")
JA_TO_ZH = str.maketrans({
    "夢": "梦", "資": "资", "編": "编", "輯": "辑", "長": "长", "記": "记", "予": "预", "発": "发",
    "動": "动", "画": "画", "実": "实", "際": "际", "計": "计", "画": "画", "会": "会", "議": "议",
    "語": "语", "読": "读", "書": "书", "買": "买", "売": "卖", "車": "车", "電": "电", "話": "话",
    "気": "气", "楽": "乐", "変": "变", "対": "对", "戦": "战", "勝": "胜", "負": "负", "頭": "头",
    "顔": "颜", "声": "声", "円": "圆", "国": "国", "学": "学", "員": "员", "機": "机", "様": "样",
    "違": "违", "進": "进", "連": "连", "運": "运", "過": "过", "選": "选", "達": "达", "決": "决",
    "済": "济", "満": "满", "減": "减", "準": "准", "備": "备", "認": "认", "証": "证", "説": "说",
    "論": "论", "試": "试", "験": "验", "訳": "译", "許": "许", "設": "设", "訪": "访", "問": "问",
    "題": "题", "類": "类", "願": "愿", "頼": "赖", "続": "续", "終": "终", "結": "结", "経": "经",
    "給": "给", "絶": "绝", "組": "组", "統": "统", "絵": "绘", "総": "总", "練": "练", "習": "习",
    "観": "观", "覚": "觉", "見": "见", "親": "亲", "視": "视", "規": "规", "覧": "览", "転": "转",
    "軽": "轻", "輪": "轮", "輸": "输", "農": "农", "遅": "迟", "還": "还", "遺": "遗", "郵": "邮",
    "郷": "乡", "鉄": "铁", "銀": "银", "銭": "钱", "録": "录", "鏡": "镜", "閉": "闭", "開": "开",
    "関": "关", "間": "间", "時": "时", "闘": "斗", "険": "险", "隠": "隐", "離": "离", "難": "难",
    "雲": "云", "響": "响", "頂": "顶", "順": "顺", "領": "领", "額": "额", "風": "风", "飛": "飞",
    "飯": "饭", "飲": "饮", "養": "养", "館": "馆", "馬": "马", "駅": "站", "騒": "骚", "驚": "惊",
    "魚": "鱼", "鮮": "鲜", "鳥": "鸟", "鳴": "鸣", "鶏": "鸡", "麺": "面", "歯": "齿", "齢": "龄",
    "奪": "夺", "専": "专", "広": "广", "応": "应", "張": "张", "弾": "弹", "強": "强", "従": "从",
    "復": "复", "抜": "拔", "拠": "据", "拡": "扩", "挙": "举", "換": "换", "揺": "摇", "損": "损",
    "撃": "击", "断": "断", "東": "东", "栄": "荣", "桜": "樱", "検": "检", "権": "权", "歳": "岁",
    "歴": "历", "残": "残", "殺": "杀", "無": "无", "煙": "烟", "熱": "热", "燃": "燃", "愛": "爱",
    "独": "独", "獲": "获", "現": "现", "産": "产", "異": "异", "療": "疗", "監": "监", "県": "县",
    "確": "确", "種": "种", "積": "积", "競": "竞", "筆": "笔", "節": "节", "簡": "简", "約": "约",
    "紅": "红", "納": "纳", "純": "纯", "紙": "纸", "級": "级", "細": "细", "絡": "络", "継": "继",
    "網": "网", "緊": "紧", "緑": "绿", "線": "线", "締": "缔", "縁": "缘", "縮": "缩", "績": "绩",
    "織": "织", "罰": "罚", "義": "义", "聖": "圣", "聞": "闻", "聴": "听", "職": "职", "脳": "脑",
    "臓": "脏", "臨": "临", "興": "兴", "艦": "舰", "芸": "艺", "華": "华", "葉": "叶", "薬": "药",
    "衆": "众", "術": "术", "衛": "卫", "衝": "冲", "装": "装", "裏": "里", "補": "补", "製": "制",
    "複": "复", "襲": "袭", "触": "触", "訂": "订", "討": "讨", "訓": "训", "託": "托", "訴": "诉",
    "診": "诊", "評": "评", "詞": "词", "詩": "诗", "該": "该", "詳": "详", "誇": "夸", "誌": "志",
    "誘": "诱", "誠": "诚", "誤": "误", "誰": "谁", "課": "课", "調": "调", "談": "谈", "請": "请",
    "諸": "诸", "講": "讲", "謝": "谢", "識": "识", "譲": "让", "護": "护", "豊": "丰", "財": "财",
    "貧": "贫", "貨": "货", "販": "贩", "貫": "贯", "責": "责", "貯": "贮", "貴": "贵", "貸": "贷",
    "費": "费", "貿": "贸", "賀": "贺", "賃": "赁", "賞": "赏", "賢": "贤", "質": "质", "購": "购",
    "贈": "赠", "跡": "迹", "躍": "跃", "軍": "军", "軟": "软", "較": "较", "載": "载", "輝": "辉",
    "週": "周", "適": "适", "悪": "恶",
})
JA_RHETORICAL = re.compile(r"[^のん\W](?:(?:じゃ|では)ないか|じゃね[えぇー]か)(?:[、,\s]*(?:コラ|こら|おい|ほら))?[!。]*$")
JA_EMPHASIS = re.compile(r"(?:コラ|こら|おい|ほら)[!。]*$|^(?:ほら|やっぱり|どう見ても)")
ZH_NEGATIVE_CLAIM = re.compile(r"(?:不是|并非|不会是)[^吗么？?]*$")
ZH_RHETORICAL = re.compile(r"(?:不就是|岂不|难道|莫非|怎么会|吗|么)")
JA_OF_COURSE = re.compile(r"(?:当たり(?:前|まえ)|当?たりめ[えぇー])(?:だ|です)?(?:よ|な|ぜ|ろ)?[!。]*$")
ZH_IMPOSSIBLE = re.compile(r"(?:^|[，,。!！])\s*(?:这|那)?(?:是)?(?:不可能|没可能)(?:的|吧|啊|了|呀)?[!！。]*$")

# A negation check requires an explicit completed action in Chinese with the
# same predicate. Question forms, double negation and multi-clause lines can
# change the scope and are left for other review methods.
NEGATED_ACTIONS = (
    (r"食べ", r"吃"), (r"飲[まみん]", r"喝"), (r"聞[かきい]", r"听"),
    (r"読[まみん]", r"读|念"), (r"見", r"看|见"), (r"買[わいっ]", r"买"),
    (r"行[かきっ]", r"去"), (r"起き", r"起床|醒"), (r"寝", r"睡"),
)
JA_NEGATIVE_END = r"(?:ていません|てません|でいません|でません|ていない|てない|でいない|でない|ません|なかった)(?:よ|ね|よね)?[!。]*$"
ZH_UNASSERTED_ACTION = re.compile(r"[不没未别无非甭吗么?？]|能否|是否|差点|忘记|忘了|想要|打算|准备|本该|本想|应该")
ZH_SYNONYMS = re.compile(r"一目了然|简单明了|容易理解|容易看懂|通俗易懂")
JA_NO_CHANCE = r"(?:わけ|訳)(?:が|は)?(?:ない|ね[えぇー]?)(?:だろ(?:う)?|でしょ(?:う)?|よ|な|ぞ)?[!。?…\s]*$"
ZH_NEGATED_CHANCE = re.compile(r"不可能|没有可能|没可能|不会|不能|不一定|绝无可能|别想|不见得|来不及|赶不上|怎么(?:可能|会|能)?|岂能|不\s*$")
POSSIBILITY_RULES = (
    (r"間に合う", r"(?:应该|肯定|大概|当然)?\s*(?:还是|还|是)?\s*(?:可以|能够|能)?\s*(?:来得及|赶得上)(?:的|吧|啊|呀|呢|了)*[。！？!?]*$", "怎么可能来得及！"),
    (r"忘れ(?:ら)?れる", r"(?:其实)?(?:也是|是)?\s*(?:能够|可以|能)\s*(?:被)?(?:遗忘|忘记|忘掉)(?:的|吧|啊|呀|呢|了)*[。！？!?]*$", "怎么可能忘得掉！"),
)


def normalized(text):
    return unicodedata.normalize("NFKC", text).strip()


def characters(text):
    return "".join(char for char in text.casefold() if char.isalnum())


def reversed_possibility(ja, zh):
    """Return the start and correction of a clear reversal at the end of a cue."""
    ja, zh = normalized(ja), zh.strip()
    for action, positive, replacement in POSSIBILITY_RULES:
        if not re.search(action + JA_NO_CHANCE, ja):
            continue
        match = re.search(positive, zh)
        if match:
            prefix = re.split(r"[，,。；;!?！？，]", zh[:match.start()])[-1]
            if not ZH_NEGATED_CHANCE.search(prefix):
                return match.start(), replacement
    return None


def polarity(ja, zh):
    if reversed_possibility(ja, zh):
        return "polarity", "疑似译反了。日语用「わけがない」否定可能性，简中写成了有可能。"
    if JA_OF_COURSE.fullmatch(ja) and ZH_IMPOSSIBLE.search(zh):
        return "polarity", "疑似反义误译。日语在表示理所当然，简中译成了不可能。"
    if (JA_RHETORICAL.search(ja) and JA_EMPHASIS.search(ja)
            and ZH_NEGATIVE_CLAIM.search(zh) and not ZH_RHETORICAL.search(zh)):
        return "rhetorical", "疑似反问误译。日语用反问强调判断，简中可能读成否定。"
    if (CLAUSE_BREAK.search(zh.rstrip("。!")) or CLAUSE_BREAK.search(ja.rstrip("。!"))
            or ZH_UNASSERTED_ACTION.search(zh)):
        return None
    for source, target in NEGATED_ACTIONS:
        if (re.search(source + JA_NEGATIVE_END, ja)
                and re.search(rf"(?:{target})(?:完|到|见)?(?:了|过)", zh)):
            return "polarity", "疑似漏掉否定。日语在否定这个动作，简中写成了动作已经发生。"
    return None


def clauses(zh):
    return [text for part in CLAUSE_BREAK.split(zh)
            if len(text := characters(ZH_SYNONYMS.sub("易懂", part))) >= 4]


def resembles(first, second):
    if min(len(first), len(second)) < 7:
        return False
    if first == second:
        return True
    matcher = SequenceMatcher(None, first, second, autojunk=False)
    if matcher.ratio() >= 0.74:
        return True
    # A line can borrow a whole thought with the subject and object reordered.
    if min(len(first), len(second)) < 10 or matcher.find_longest_match().size < 5:
        return False
    shared = sum((Counter(first) & Counter(second)).values())
    return shared * 2 / (len(first) + len(second)) >= 0.68


def shared_anchor_support(ja_text, prior_clauses, current_clauses, pairs):
    """Score how strongly ja_text supports the shared Chinese clauses in pairs."""
    folded = ja_text.translate(JA_TO_ZH)
    ja_ascii = set(ASCII_TOKEN.findall(folded))
    ja_hanzi = set(CJK_CHAR.findall(folded))
    matched_ascii = set()
    matched_hanzi = set()
    for i, j in pairs:
        first, second = prior_clauses[i], current_clauses[j]
        matched_ascii.update(set(ASCII_TOKEN.findall(first)) & set(ASCII_TOKEN.findall(second)))
        matched_hanzi.update((set(CJK_CHAR.findall(first)) & set(CJK_CHAR.findall(second))) - STOP_HANZI)
    return 2 * len(matched_ascii & ja_ascii) + len(matched_hanzi & ja_hanzi)


def findings(cues):
    """Return suggestions keyed by cue ID using current drafts and their timing."""
    results = defaultdict(list)
    previous = None
    for cue in cues:
        ja, zh = normalized(cue["ja"]), normalized(cue["zh"])
        hint = polarity(ja, zh)
        if hint:
            kind, detail = hint
            results[cue["id"]].append(dict(kind=kind, detail=detail))
        ja_text, zh_parts = characters(ja), clauses(zh)
        if previous:
            prior, prior_ja, prior_zh = previous
            if (cue["start_ms"] - prior["end_ms"] <= 2500 and zh_parts and prior_zh
                    and min(len(ja_text), len(prior_ja)) >= 4
                    and SequenceMatcher(None, prior_ja, ja_text, autojunk=False).ratio() < 0.44):
                pairs = [(i, j) for i, first in enumerate(prior_zh) for j, second in enumerate(zh_parts)
                         if resembles(first, second)]
                if pairs:
                    prior_support = shared_anchor_support(prior_ja, prior_zh, zh_parts, pairs)
                    current_support = shared_anchor_support(ja_text, prior_zh, zh_parts, pairs)
                    if prior_support > 0 and current_support == 0:
                        flag_prior, flag_current = False, True
                    elif current_support > 0 and prior_support == 0:
                        flag_prior, flag_current = True, False
                    else:
                        prior_extra = len({i for i, _ in pairs}) < len(prior_zh)
                        current_extra = len({j for _, j in pairs}) < len(zh_parts)
                        # A mixed line that repeats a standalone neighbor is the likely culprit.
                        flag_prior = prior_extra or not current_extra
                        flag_current = current_extra or not prior_extra
                    for target, neighbor, flag in ((prior, cue, flag_prior), (cue, prior, flag_current)):
                        if flag:
                            results[target["id"]].append(dict(
                                kind="neighbor", related=neighbor["id"],
                                detail="疑似串句。两句日语不同，简中却有一段意思重合。"))
        previous = cue, ja_text, zh_parts
    return dict(results)
