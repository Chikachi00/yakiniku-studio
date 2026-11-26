"""Find reviewable disagreements between Japanese and Chinese subtitle drafts."""

from collections import Counter, defaultdict
from difflib import SequenceMatcher
from fractions import Fraction
import re
from typing import NamedTuple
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

_ARABIC_NUMBER = r"(?<![0-9])(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?![0-9])"
_JA_QUANTITY_NUMBER = re.compile(_ARABIC_NUMBER)
_ZH_DECIMAL_NUMBER = rf"[{_ZH_NUM_CHARS}]+[点點](?:[0-9]+|[{''.join(_ZH_DIGIT_VAL)}]+)"
_ZH_DECIMAL = (rf"(?<=百分之){_ZH_DECIMAL_NUMBER}|{_ZH_DECIMAL_NUMBER}"
               r"(?=\s*(?:个?(?:小时|钟头)|[岁分秒天日月年元圆%％。!！?？;；]|$))")
_ZH_QUANTITY_NUMBER = re.compile(rf"{_ZH_DECIMAL}|{_ARABIC_NUMBER}|[{_ZH_NUM_CHARS}]+")
_QUANTITY_CLAUSE_BREAK = re.compile(r"[,、，。!?！？;；:：\n]")


class Quantity(NamedTuple):
    unit: str
    value: Fraction | int
    raw: str
    start: int
    end: int
    scale: Fraction | int = 1


_JA_UNIT_MAP = (
    (re.compile(r"^歳|^才"), "age", 1),
    (re.compile(r"^時間半"), "duration_min", 60),  # handled with +30
    (re.compile(r"^時間"), "duration_min", 60),
    (re.compile(r"^分(?:間|程)?"), "duration_min", 1),
    (re.compile(r"^秒(?:間)?"), "duration_min", Fraction(1, 60)),
    (re.compile(r"^日(?:間)?"), "day", 1),
    (re.compile(r"^(?:ヶ|か|カ|箇)月"), "month", 1),
    (re.compile(r"^年(?:間)?"), "year", 1),
    (re.compile(r"^円"), "money", 1),
    (re.compile(r"^人"), "person", 1),
    (re.compile(r"^点"), "point", 1),
    (re.compile(r"^[%％]"), "percent", 1),
    (re.compile(r"^回"), "event_count", 1),
    (re.compile(r"^階"), "floor_count", 1),
    (re.compile(r"^[冊巻]"), "volume_count", 1),
    (re.compile(r"^(?:ページ|頁)"), "page_count", 1),
    (re.compile(r"^枚"), "sheet_count", 1),
    (re.compile(r"^本"), "long_item_count", 1),
    (re.compile(r"^個"), "item_count", 1),
)
_ZH_UNIT_MAP = (
    (re.compile(r"^(?:多|余|来|几)?岁"), "age", 1),
    (re.compile(r"^(?:个)?半(?:小时|钟头)"), "duration_min", 60),  # handled with +30
    (re.compile(r"^(?:多|余|来|几)?(?:个)?(?:小时|钟头)"), "duration_min", 60),
    (re.compile(r"^(?:多|余|来|几)?分钟"), "duration_min", 1),
    (re.compile(r"^(?:多|余|来|几)?分(?!钟)"), "fen", 1),  # can mean either duration_min or point
    (re.compile(r"^(?:多|余|来|几)?秒(?:钟)?"), "duration_min", Fraction(1, 60)),
    (re.compile(r"^(?:多|余|来|几)?(?:日元|日圆|圆|元|块钱|块)"), "money", 1),
    (re.compile(r"^(?:多|余|来|几)?[天日]"), "day", 1),
    (re.compile(r"^(?:多|余|来|几)?(?:个)?月"), "month", 1),
    (re.compile(r"^(?:多|余|来|几)?年"), "year", 1),
    (re.compile(r"^(?:多|余|来|几)?(?:个|名|位)?人|^(?:多|余|来|几)?(?:名|位)"), "person", 1),
    (re.compile(r"^(?:多|余|来|几)?点"), "point", 1),
    (re.compile(r"^[%％]"), "percent", 1),
    (re.compile(r"^(?:多|余|来|几)?[次回]"), "event_count", 1),
    (re.compile(r"^(?:多|余|来|几)?[层楼]"), "floor_count", 1),
    (re.compile(r"^(?:多|余|来|几)?[本册卷]"), "volume_count", 1),
    (re.compile(r"^(?:多|余|来|几)?[页頁]"), "page_count", 1),
    (re.compile(r"^(?:多|余|来|几)?[张枚片]"), "sheet_count", 1),
    (re.compile(r"^(?:多|余|来|几)?[根支条瓶]"), "long_item_count", 1),
    (re.compile(r"^(?:多|余|来|几)?[个件颗台部辆]"), "item_count", 1),
)

_QUANTITY_ROLE_PATTERNS = {
    "person": {
        "tested": (r"検査|検診|検測|調べ|合計|総数", r"检查|检测|筛查|筛检|受检|受测|合计|总共|总计|共"),
        "positive": (r"陽性", r"阳性"),
        "negative": (r"陰性", r"阴性"),
        "male": (r"男性|男子|男の子|男", r"男性|男子|男孩|男生|男"),
        "female": (r"女性|女子|女の子|女", r"女性|女子|女孩|女生|女"),
    },
    "point": {
        "enema": (r"浣腸|カンチョー", r"灌肠"),
        "blood_draw": (r"採血", r"抽血|采血|取血"),
    },
}


def _parse_zh_number(token):
    """Parse an Arabic or Chinese numeral without rounding decimal values."""
    if _JA_QUANTITY_NUMBER.fullmatch(token):
        return Fraction(token)
    decimal = re.split(r"[点點]", token, maxsplit=1)
    if len(decimal) == 2:
        whole, fraction = decimal
        digits = fraction if fraction.isascii() else "".join(str(_ZH_DIGIT_VAL[ch]) for ch in fraction)
        return _parse_zh_number(whole) + Fraction(int(digits), 10 ** len(digits))
    if all(ch in _ZH_DIGIT_VAL for ch in token):
        return int("".join(str(_ZH_DIGIT_VAL[ch]) for ch in token))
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


def _join_duration_parts(text, amounts):
    joined = []
    for amount in sorted(amounts, key=lambda item: item.start):
        previous = joined[-1] if joined else None
        if (previous and previous.unit == "duration_min" and amount.unit in ("duration_min", "fen")
                and previous.scale > amount.scale and not text[previous.end:amount.start].strip()):
            joined[-1] = previous._replace(value=previous.value + amount.value,
                                           raw=text[previous.start:amount.end], end=amount.end, scale=amount.scale)
        else:
            joined.append(amount)
    return joined


def _extract_ja_quantities(text):
    """Extract standalone (unit_group, canonical_value, raw_str) quantities from Japanese text."""
    out = []
    # Handle 半時間 -> 30 min
    for match in re.finditer(r"半時間", text):
        out.append(Quantity("duration_min", 30, match[0], *match.span(), 60))
    for match in _JA_QUANTITY_NUMBER.finditer(text):
        raw = match[0]
        val = Fraction(raw)
        suffix = text[match.end():]
        after = suffix.lstrip()
        end = match.end()
        unit_group, scale, extra = "none", 1, 0
        for pat, ugroup, mult in _JA_UNIT_MAP:
            m = pat.match(after)
            if m:
                unit_group, scale = ugroup, mult
                end += len(suffix) - len(after) + m.end()
                if m[0] == "時間半":
                    extra = 30
                break
        if unit_group == "none" and len(raw) < 2:
            continue
        out.append(Quantity(unit_group, val * scale + extra, raw, match.start(), end, scale))
    return _join_duration_parts(text, out)


def _extract_zh_quantities(text):
    """Extract standalone (unit_group, canonical_value, raw_str) quantities from Chinese text."""
    out = []
    # Match standalone half-hour expressions: 半小时 / 半个小时 / 半钟头 (not preceded by a number like 一个半小时)
    for match in re.finditer(rf"(?<![0-9{_ZH_NUM_CHARS}个])半(?:个)?(?:小时|钟头|分钟)", text):
        scale = 1 if match[0].endswith("分钟") else 60
        out.append(Quantity("duration_min", Fraction(scale, 2), match[0], *match.span(), scale))
    for match in _ZH_QUANTITY_NUMBER.finditer(text):
        raw = match[0]
        val = _parse_zh_number(raw)
        if val is None:
            continue
        before = text[:match.start()]
        suffix = text[match.end():]
        after = suffix.lstrip()
        end = match.end()
        if raw == "百" and after.startswith("分之"):
            continue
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
                    end += len(suffix) - len(after) + m.end()
                    if "半" in m[0]:
                        extra = 30
                    # Disambiguate "分" (minute vs point): "点" is always point; "分" after 钟 is always duration_min
                    break
        out.append(Quantity(unit_group, val * scale + extra, raw, match.start(), end, scale))
    return _join_duration_parts(text, out)


def _role_values(text, quantities, patterns, language):
    """Return role-to-value bindings only when each quantity has a distinct clear role."""
    result = {}
    for index, amount in enumerate(quantities):
        left = quantities[index - 1].end if index else 0
        right = quantities[index + 1].start if index + 1 < len(quantities) else len(text)
        prefix = _QUANTITY_CLAUSE_BREAK.split(text[left:amount.start])[-1][-16:]
        suffix = _QUANTITY_CLAUSE_BREAK.split(text[amount.end:right], maxsplit=1)[0][:16]
        scores = []
        for role, pair in patterns.items():
            before = list(re.finditer(pair[language], prefix))
            after = re.search(pair[language], suffix)
            distance = min(len(prefix) - before[-1].end() if before else 18,
                           after.start() + 4 if after else 18)
            if distance < 18:
                scores.append((distance, role))
        if not scores:
            return {}
        scores.sort()
        distance, role = scores[0]
        if role in result or (len(scores) > 1 and scores[1][0] == distance):
            return {}
        result[role] = amount.value
    return result


def _check_quantity_alignment(ja_norm, zh_norm):
    """Compare amounts and their units, then check roles for related same-unit values."""
    ja_q = _extract_ja_quantities(ja_norm)
    if not ja_q:
        return None
    zh_q = _extract_zh_quantities(zh_norm)
    zh_by_unit = defaultdict(list)
    for index, amount in enumerate(zh_q):
        zh_by_unit[amount.unit].append((index, amount.value))

    used_zh = set()
    missing = []
    swapped = []
    matched_by_ja_unit = defaultdict(list)

    # Resolve specific units before generic item counts can consume a match.
    for amount in sorted(ja_q, key=lambda item: item.unit == "item_count"):
        unit, value, raw = amount[:3]
        if unit == "none":
            continue
        alternates = ()
        if unit in ("duration_min", "point"):
            alternates = ("fen",)
        elif unit == "item_count":
            alternates = ("sheet_count", "volume_count", "long_item_count")
        candidates = [(i, val) for group in (unit, *alternates)
                      for i, val in zh_by_unit[group] if i not in used_zh]
        match_idx = next((i for i, val in candidates if val == value), None)
        if match_idx is not None:
            used_zh.add(match_idx)
            matched_by_ja_unit[unit].append((amount, zh_q[match_idx]))
            continue
        if candidates:
            swapped.append(raw)
            continue
        # Specific counters must survive translation. An untyped number cannot replace them.
        if unit.endswith("_count") and unit != "item_count":
            missing.append(raw)
            continue
        match_idx = next((i for i, val in zh_by_unit["none"] if i not in used_zh and val == value), None)
        if match_idx is not None:
            used_zh.add(match_idx)
            matched_by_ja_unit[unit].append((amount, zh_q[match_idx]))
            continue
        missing.append(raw)

    for amount in ja_q:
        if amount.unit != "none":
            continue
        match_idx = next((i for i, target in enumerate(zh_q)
                          if i not in used_zh and target.value == amount.value), None)
        if match_idx is not None:
            used_zh.add(match_idx)
        else:
            missing.append(amount.raw)

    if swapped:
        return ("number_mismatch", f"疑似数字与单位错位：原文含 {'、'.join(dict.fromkeys(swapped))}，简中对应单位的数值不一致。")
    if missing:
        return ("number_mismatch", f"疑似数字漏译或错位：原文含 {'、'.join(dict.fromkeys(missing))}，简中未对应体现。")

    for unit, pairs in matched_by_ja_unit.items():
        if len({source.value for source, _ in pairs}) < 2:
            continue
        jp = [source for source, _ in pairs]
        cn = sorted((target for _, target in pairs), key=lambda amount: amount.start)
        patterns = _QUANTITY_ROLE_PATTERNS.get(unit)
        if patterns:
            ja_roles = _role_values(ja_norm, jp, patterns, 0)
            zh_roles = _role_values(zh_norm, cn, patterns, 1)
            if ja_roles and ja_roles.keys() == zh_roles.keys():
                if ja_roles != zh_roles:
                    return ("number_mismatch", "疑似同单位数值所指对象错位，请核对原文与译文的对应关系。")
                continue
        if [q.value for q in jp] != [q.value for q in cn]:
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
