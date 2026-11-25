"""Find reviewable disagreements between Japanese and Chinese subtitle drafts."""

from collections import Counter, defaultdict
from difflib import SequenceMatcher
import re
import unicodedata


CLAUSE_BREAK = re.compile(r"[。！？!?；;，,\n]+")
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


def normalized(text):
    return unicodedata.normalize("NFKC", text).strip()


def characters(text):
    return "".join(char for char in text.casefold() if char.isalnum())


def polarity(ja, zh):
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
    return shared * 2 / (len(first) + len(second)) >= 0.72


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
                    prior_extra = len({i for i, _ in pairs}) < len(prior_zh)
                    current_extra = len({j for _, j in pairs}) < len(zh_parts)
                    # A mixed line that repeats a standalone neighbor is the likely culprit.
                    for target, neighbor, flag in ((prior, cue, prior_extra or not current_extra),
                                                   (cue, prior, current_extra or not prior_extra)):
                        if flag:
                            results[target["id"]].append(dict(
                                kind="neighbor", related=neighbor["id"],
                                detail="疑似串句。两句日语不同，简中却有一段意思重合。"))
        previous = cue, ja_text, zh_parts
    return dict(results)
