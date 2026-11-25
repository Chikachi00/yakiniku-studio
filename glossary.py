"""Load per-video Japanese and Simplified Chinese terminology."""

import unicodedata


def parse_glossary(content):
    terms = []
    seen = set()
    for line_number, line in enumerate(content.splitlines(), 1):
        if not line.strip():
            continue
        columns = [column.strip() for column in line.split("\t")]
        if len(columns) not in (2, 3) or not all(columns[:2]):
            raise ValueError(f"词表第 {line_number} 行需要日文术语和简中写法，以制表符分隔。")
        ja, zh = columns[:2]
        aliases = [alias.strip() for alias in columns[2].split("|") if alias.strip()] if len(columns) == 3 else []
        key = normalized(ja)
        if key in seen:
            raise ValueError(f"词表第 {line_number} 行的日文术语重复。")
        if max(map(len, [ja, zh, *aliases])) > 120 or len(aliases) > 12:
            raise ValueError(f"词表第 {line_number} 行过长。")
        seen.add(key)
        terms.append(dict(ja=ja, zh=zh, aliases=aliases))
    if len(terms) > 80:
        raise ValueError("一个视频的词表最多支持 80 个术语。")
    return terms


def read_glossary(path):
    with path.open("rb") as file:
        content = file.read(24_001)
    if len(content) > 24_000:
        raise ValueError("词表文件不能超过 24 KB。")
    return content.decode("utf-8-sig")


def glossary_tsv(terms):
    rows = []
    for term in terms:
        ja, zh, aliases = term["ja"].strip(), term["zh"].strip(), [alias.strip() for alias in term["aliases"]]
        if not ja or not zh:
            raise ValueError("请填写日文术语和简中译名。")
        if any(any(ord(char) < 32 or char in "\u2028\u2029" for char in value) for value in (ja, zh, *aliases)):
            raise ValueError("词条不能包含换行或制表符。")
        if any("|" in alias for alias in aliases):
            raise ValueError("每个别名必须单独填写。")
        rows.append(f"{ja}\t{zh}" + ("\t" + "|".join(aliases) if aliases else ""))
    content = "\n".join(rows)
    if len(content.encode()) > 24_000:
        raise ValueError("词表不能超过 24 KB。")
    parse_glossary(content)
    return content


def merge_terms(local, series):
    """Prefer per-media terminology and preserve compatible series aliases."""
    terms = {normalized(term["ja"]): dict(term, aliases=list(term["aliases"])) for term in local}
    used = {form: normalized(name) for form, name in reversed(term_forms(local))}
    for term in series:
        key = normalized(term["ja"])
        names = spelling_forms(term["ja"])
        if key not in terms and any(used.get(form, key) != key for form in names):
            continue
        current = terms.setdefault(key, dict(term, aliases=[]))
        for form in names:
            used.setdefault(form, key)
        for alias in term["aliases"]:
            forms = spelling_forms(alias)
            if len(current["aliases"]) < 12 and not any(form in used for form in forms):
                current["aliases"].append(alias)
                for form in forms:
                    used[form] = key
    if len(terms) > 80:
        raise ValueError("合并后的词表最多支持 80 个术语。")
    return list(terms.values())


def series_terms(entries):
    terms = parse_glossary(glossary_tsv(entries))
    owners = {}
    for form, name in term_forms(terms):
        if owners.setdefault(form, name) != name:
            raise ValueError(f"「{form}」同时指向多个术语，请核对日文或别名。")
    return terms


def cue_term_hints(rows, terms):
    hints = {}
    for cue in rows:
        matched = matching_terms(terms, [cue])
        if matched:
            corrected, changes = local_correction(cue["ja"], matched)
            hints[cue["id"]] = dict(source=cue["ja"], suggested=corrected if changes else "",
                                    terms=[{"ja": term["ja"], "zh": term["zh"]} for term in matched])
    return hints


def normalized(text):
    return unicodedata.normalize("NFKC", text).casefold()


def spelling_forms(text):
    form = normalized(text)
    return (form, form[1:]) if form.startswith("#") and len(form) > 1 else (form,)


def term_forms(terms):
    forms = []
    for term in terms:
        for text in (term["ja"], *term["aliases"]):
            forms.extend((form, term["ja"]) for form in spelling_forms(text))
    return sorted(forms, key=lambda item: -len(item[0]))


def matching_terms(terms, cues):
    context = "\n".join(normalized(cue["ja"]) for cue in cues)
    matches = set()
    for form, name in term_forms(terms):
        if form in context:
            matches.add(name)
            # A match inside a longer term should only count if it occurs elsewhere too.
            context = context.replace(form, "\n")
    return [term for term in terms if term["ja"] in matches]


def word_char(char):
    return char.isascii() and char.isalnum()


def local_correction(text, terms):
    source = normalized(text)
    # Offset-safe replacements preserve all surrounding spelling and punctuation.
    if len(source) != len(text):
        return text, []
    context = source
    edits = []
    for form, name in term_forms(terms):
        start = context.find(form)
        while start != -1:
            end = start + len(form)
            left_word = start > 0 and word_char(form[0]) and word_char(source[start - 1])
            right_word = end < len(source) and word_char(form[-1]) and word_char(source[end])
            observed = text[start:end]
            if not left_word and not right_word and normalized(observed) == form:
                replacement = name if form.startswith("#") else name.removeprefix("#")
                if normalized(replacement) != form:
                    edits.append((start, end, observed, replacement))
                context = context[:start] + "\n" * len(form) + context[end:]
            start = context.find(form, end)
    for start, end, observed, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text, [(observed, replacement) for _, _, observed, replacement in sorted(edits)]


def recognition_prompt(terms):
    names = []
    remaining = 160
    for term in terms:
        size = len(term["ja"]) + 1
        if size <= remaining:
            names.append(term["ja"])
            remaining -= size
    return "、".join(names) + "。" if names else ""
