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


def normalized(text):
    return unicodedata.normalize("NFKC", text).casefold()


def term_forms(terms):
    forms = []
    for term in terms:
        for text in (term["ja"], *term["aliases"]):
            form = normalized(text)
            forms.append((form, term["ja"]))
            if form.startswith("#") and len(form) > 1:
                forms.append((form[1:], term["ja"]))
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
