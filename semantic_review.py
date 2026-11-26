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


_ZH_DIGITS = "零一二三四五六七八九"
_ZH_DIGIT_VAL = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_ZH_NUM_CHARS = "零〇一二两兩三四五六七八九十百千万廿"
JA_MANGA_NEGATION = re.compile(
    r"(?:(?:たく|てい|でい|て|で|じゃ|では)(?:ない|なかった)|(?:事|こと)ない|ません|なかった|ないのよ|ないよ|ないぞ|ないわ|ないね|ないんだ)[。….!！\s]*$"
)
JA_MANGA_DOUBLE_NEG = re.compile(
    r"ないわけ(?:が|は)?ない|なくはない|ないこともない|ないでもない|ざるを得ない|"
    r"なければなら|なきゃなら|なくてはいけ|ないと(?:だめ|ダメ)|しかない"
)
JA_MANGA_QUESTION = re.compile(r"(?:じゃないか|ではないか|じゃね[えぇー]か|ないか|ないのか|ないの[?？]|[?？])$")
ZH_ANY_NEGATION = re.compile(
    r"[不没未无别非莫岂勿休]|懒得|少来|哪会|怎会|怎么会|怎么可能|难道|才怪|谈不上|算不上|并非|未必|毫无|绝无|从未|从没"
)
JA_DECLARATIVE_END = re.compile(
    r"(?:(?:だった|だ|んだ|てる|ている|た|ない)から|なんだぞ|んだよ|のよ|だぞ|だよ)[。….!！\s]*$"
)
JA_PAST_UNTIL_NOW = re.compile(r"さっきまで.*?(?:だった|ていた|てた|た(?:から|んだ|の|よ|ね|[。….!！\s]|$))")
ZH_STILL_ONGOING = re.compile(r"(?:直到|到)现在还在?|现在还在")
JA_PUNCT_STRIP = re.compile(r"[\s。、，．！？!?…・:：\-—「」『』（）()]+")
JA_COUNTER_AFTER_NUM = re.compile(r"^[歳才分時間日年月円人回階秒個本枚冊万千百%％]")

_JA_UNIT_MAP = (
    (re.compile(r"^歳|^才"), "age", 1),
    (re.compile(r"^時間半"), "duration_min", 60),  # handled with +30
    (re.compile(r"^時間"), "duration_min", 60),
    (re.compile(r"^分(?:間|程)?"), "duration_min", 1),
    (re.compile(r"^秒(?:間)?"), "duration_sec", 1),
    (re.compile(r"^日(?:間)?"), "day", 1),
    (re.compile(r"^(?:ヶ|か|カ|箇)月"), "month", 1),
    (re.compile(r"^年(?:間)?"), "year", 1),
    (re.compile(r"^円"), "money", 1),
    (re.compile(r"^人"), "person", 1),
    (re.compile(r"^点"), "point", 1),
    (re.compile(r"^[%％]"), "percent", 1),
    (re.compile(r"^[回階個本枚冊]"), "count", 1),
)
_ZH_UNIT_MAP = (
    (re.compile(r"^(?:多|余|来|几)?岁"), "age", 1),
    (re.compile(r"^(?:个)?半(?:小时|钟头)"), "duration_min", 60),  # handled with +30
    (re.compile(r"^(?:多|余|来|几)?(?:个)?(?:小时|钟头)"), "duration_min", 60),
    (re.compile(r"^(?:多|余|来|几)?分钟"), "duration_min", 1),
    (re.compile(r"^(?:多|余|来|几)?分(?!钟)"), "fen", 1),  # can mean either duration_min or point
    (re.compile(r"^(?:多|余|来|几)?秒(?:钟)?"), "duration_sec", 1),
    (re.compile(r"^(?:多|余|来|几)?(?:日元|日圆|圆|元|块钱|块)"), "money", 1),
    (re.compile(r"^(?:多|余|来|几)?[天日]"), "day", 1),
    (re.compile(r"^(?:多|余|来|几)?(?:个)?月"), "month", 1),
    (re.compile(r"^(?:多|余|来|几)?年"), "year", 1),
    (re.compile(r"^(?:多|余|来|几)?(?:个|名|位)?人|^(?:多|余|来|几)?(?:名|位)"), "person", 1),
    (re.compile(r"^(?:多|余|来|几)?点"), "point", 1),
    (re.compile(r"^[%％]"), "percent", 1),
    (re.compile(r"^(?:多|余|来|几)?[次回层楼个根支张枚册本]"), "count", 1),
)


def _parse_zh_number(token):
    """Parse an Arabic or Chinese numeral token into an integer, or return None."""
    if token.isdigit():
        return int(token)
    if token == "廿":
        return 20
    total = 0
    section = 0
    current = 0
    seen_digit = False
    for ch in token:
        if ch in _ZH_DIGIT_VAL:
            current = _ZH_DIGIT_VAL[ch]
            seen_digit = True
        elif ch == "廿":
            section += 20
            current = 0
            seen_digit = True
        elif ch in ("十", "百", "千"):
            unit = {"十": 10, "百": 100, "千": 1000}[ch]
            if not seen_digit:
                current = 1
            section += current * unit
            current = 0
            seen_digit = False
        elif ch == "万":
            section = (section + current) * 10000
            total += section
            section = 0
            current = 0
            seen_digit = False
        else:
            return None
    return total + section + current


def _extract_ja_quantities(text):
    """Extract standalone (unit_group, canonical_value, raw_str) quantities from Japanese text."""
    out = []
    # Handle 半時間 -> 30 min
    for match in re.finditer(r"半時間", text):
        out.append(("duration_min", 30, match.group(0), match.start()))
    for match in re.finditer(r"(?<![0-9])([0-9]+)(?![0-9])", text):
        raw = match.group(1)
        val = int(raw)
        after = text[match.end():].lstrip()
        unit_group, scale, extra = "none", 1, 0
        for pat, ugroup, mult in _JA_UNIT_MAP:
            m = pat.match(after)
            if m:
                unit_group, scale = ugroup, mult
                if m.group(0) == "時間半":
                    extra = 30
                break
        if unit_group == "none" and len(raw) < 2:
            continue
        out.append((unit_group, val * scale + extra, raw, match.start()))
    out.sort(key=lambda item: item[3])
    return [(u, v, r) for u, v, r, _ in out]


def _extract_zh_quantities(text):
    """Extract standalone (unit_group, canonical_value, raw_str) quantities from Chinese text."""
    out = []
    # Match standalone half-hour expressions: 半小时 / 半个小时 / 半钟头 (not preceded by a number like 一个半小时)
    for match in re.finditer(rf"(?<![0-9{_ZH_NUM_CHARS}个])半(?:个)?(?:小时|钟头)", text):
        out.append(("duration_min", 30, match.group(0), match.start()))
    # Match standalone Arabic or Chinese numbers (never substrings of longer numbers)
    num_pat = re.compile(rf"(?<![0-9])([0-9]+)(?![0-9])|(?<![{_ZH_NUM_CHARS}])([{_ZH_NUM_CHARS}]+)(?![{_ZH_NUM_CHARS}])")
    for match in num_pat.finditer(text):
        raw = match.group(1) or match.group(2)
        val = _parse_zh_number(raw)
        if val is None:
            continue
        before = text[:match.start()]
        after = text[match.end():].lstrip()
        # Avoid false unit matches on common idioms like "一会/一下/一定/一起/一直/一般/一样/一切/一点点/一贯/一律"
        if not raw.isdigit() and raw == "一" and re.match(r"^(?:会|下|定|起|直|般|样|切|律|贯|向|边|面|方面|开始|旦|再|度)", after):
            continue
        unit_group, scale, extra = "none", 1, 0
        if before.endswith("百分之"):
            unit_group = "percent"
        else:
            for pat, ugroup, mult in _ZH_UNIT_MAP:
                m = pat.match(after)
                if m:
                    unit_group, scale = ugroup, mult
                    if "半" in m.group(0):
                        extra = 30
                    # Disambiguate "分" (minute vs point): "点" is always point; "分" after 钟 is always duration_min
                    break
        out.append((unit_group, val * scale + extra, raw, match.start()))
    out.sort(key=lambda item: item[3])
    return [(u, v, r) for u, v, r, _ in out]


def _check_quantity_alignment(ja_norm, zh_norm):
    """Verify numbers, unit bindings, equivalent time conversions, and same-unit ordering."""
    ja_q = _extract_ja_quantities(ja_norm)
    if not ja_q:
        return None
    zh_q = _extract_zh_quantities(zh_norm)

    # Track remaining ZH quantities by unit group (for multiset consumption)
    zh_by_unit = defaultdict(list)
    zh_bare = []
    for idx, (u, v, raw) in enumerate(zh_q):
        if u == "none":
            zh_bare.append((idx, v, raw))
        else:
            zh_by_unit[u].append((idx, v, raw))

    used_zh = set()
    missing = []
    swapped = []
    matched_by_ja_unit = defaultdict(list)

    # 1. Check unit-bound Japanese quantities first so swapped units (20岁/30分 vs 30岁/20分) are caught immediately.
    for u, v, raw in ja_q:
        if u == "none":
            continue
        # Bare Chinese "分" (tagged "fen") can translate either "分" (duration_min) or "点" (point),
        # whereas "分钟" ("duration_min") is strictly duration and never matches "点".
        candidates = [(i, val) for i, val, _ in zh_by_unit.get(u, ()) if i not in used_zh]
        if u in ("duration_min", "point"):
            candidates += [(i, val) for i, val, _ in zh_by_unit.get("fen", ()) if i not in used_zh]
        match_idx = next((i for i, val in candidates if val == v), None)
        if match_idx is not None:
            used_zh.add(match_idx)
            matched_by_ja_unit[u].append((match_idx, v))
            continue
        # If ZH has a DIFFERENT number explicitly bound to this exact unit, it's a mismatch/swap (do NOT fall back to bare!)
        if any(val != v for _, val in candidates):
            swapped.append(raw)
            continue
        # Fallback: ZH wrote the exact standalone value without a recognized unit (e.g. "20的男性" or "总计42")
        bare_idx = next((i for i, val, _ in zh_bare if i not in used_zh and val == v), None)
        if bare_idx is not None:
            used_zh.add(bare_idx)
            matched_by_ja_unit[u].append((bare_idx, v))
            continue
        missing.append(raw)

    # 2. Check bare multi-digit Japanese quantities against remaining standalone ZH values
    for u, v, raw in ja_q:
        if u != "none":
            continue
        all_remaining = [(i, val) for i, (zu, val, _) in enumerate(zh_q) if i not in used_zh]
        match_idx = next((i for i, val in all_remaining if val == v), None)
        if match_idx is not None:
            used_zh.add(match_idx)
        else:
            missing.append(raw)

    if swapped:
        return ("number_mismatch", f"疑似数字与单位错位：原文含 {'、'.join(dict.fromkeys(swapped))}，简中对应单位的数值不一致。")
    if missing:
        return ("number_mismatch", f"疑似数字漏译或错位：原文含 {'、'.join(dict.fromkeys(missing))}，简中未对应体现。")

    # 3. Check same-unit value ordering (e.g. "42点...12点" translated as "12点...42点" or "12分...42分")
    for u, pairs in matched_by_ja_unit.items():
        if len(pairs) >= 2 and len({val for _, val in pairs}) >= 2:
            ja_order = [val for _, val in pairs]
            zh_order = [val for _, val in sorted(pairs, key=lambda item: item[0])]
            if ja_order != zh_order:
                return ("number_mismatch", "疑似同单位数值顺序颠倒，请核对原文与译文的对应关系。")
    return None


def looks_cross_column_garble(ja):
    """Detect horizontal OCR strings that likely read across vertical Japanese columns."""
    text = normalized(ja)
    if len(text) < 8:
        return False
    # Multi-digit number wedged directly inside CJK characters without a valid counter following it
    for match in re.finditer(r"([\u30a1-\u30fa\u4e00-\u9fff])([0-9]{2,})([\u3041-\u3096\u30a1-\u30fa\u4e00-\u9fff])", text):
        if not JA_COUNTER_AFTER_NUM.match(match.group(3)):
            return True
    tokens = text.split()
    if len(tokens) >= 6:
        short_ratio = sum(len(t) <= 2 for t in tokens) / len(tokens)
        has_digits = any(any(ch.isdigit() for ch in t) for t in tokens)
        if short_ratio >= 0.75 and has_digits:
            return True
    return False


def borrows_from_neighbor(zh, neighbor_zh):
    """Return True if zh shares a suspiciously similar clause with an adjacent translation."""
    first_clauses = clauses(normalized(zh))
    other_clauses = clauses(normalized(neighbor_zh))
    return any(resembles(a, b) for a in first_clauses for b in other_clauses)


def manga_semantic_issues(ja, zh):
    """Return a list of (kind, detail) semantic warnings for one translated manga bubble."""
    ja_norm, zh_norm = normalized(ja), normalized(zh)
    if not ja_norm or not zh_norm or "待复核" in zh_norm:
        return []
    issues = []

    # 1. Existing polarity/rhetorical checks
    hint = polarity(ja_norm, zh_norm)
    if hint:
        issues.append(hint)

    # 2. Standalone number, unit-binding, time-equivalence, and order check
    qty_issue = _check_quantity_alignment(ja_norm, zh_norm)
    if qty_issue:
        issues.append(qty_issue)

    # 3. Negation preservation check
    if (not hint and JA_MANGA_NEGATION.search(ja_norm)
            and not JA_MANGA_QUESTION.search(ja_norm)
            and not JA_MANGA_DOUBLE_NEG.search(ja_norm)
            and not ZH_ANY_NEGATION.search(zh_norm)):
        issues.append(("negation_mismatch", "疑似漏掉否定：日文含否定表达，简中未体现否定含义。"))

    # 4. Declarative statement turned into a question
    if (JA_DECLARATIVE_END.search(ja_norm)
            and "?" not in ja_norm and "？" not in ja_norm
            and (zh_norm.endswith(("?", "？")) or re.search(r"吗[。！!\s]*$", zh_norm))):
        issues.append(("mood_mismatch", "疑似语气反转：日文为陈述句，简中译成了疑问句。"))

    # 5. "Until just now (past)" reversed into "still ongoing now"
    if (JA_PAST_UNTIL_NOW.search(ja_norm)
            and not re.search(r"今も|まだ", ja_norm)
            and ZH_STILL_ONGOING.search(zh_norm)):
        issues.append(("tense_mismatch", "疑似时态反转：日文「さっきまで＋过去式」表示到刚才为止，简中写成了现在仍在进行。"))

    # 6. Short non-sentence token over-expanded into a long hallucinated sentence
    ja_core = JA_PUNCT_STRIP.sub("", ja_norm)
    zh_hanzi = len(CJK_CHAR.findall(zh_norm))
    has_hiragana = bool(re.search(r"[\u3041-\u3096]", ja_core))
    if 1 <= len(ja_core) <= 5 and not has_hiragana and zh_hanzi >= max(12, int(len(ja_core) * 3.5)):
        issues.append(("over_expansion", "译文较短原文明显扩写，疑似脑补，请核对原图。"))

    return issues
