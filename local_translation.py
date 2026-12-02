"""Translate a batch with Hy-MT on a private loopback llama.cpp server."""

from contextlib import contextmanager
from hashlib import file_digest
import json
import re
import secrets
import socket
import subprocess
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

from glossary import matching_terms, normalized
import live_scene
from semantic_review import reversed_possibility


MODEL_FILE = "HY-MT1.5-1.8B-Q4_K_M.gguf"
PROMPT_VERSION = 4
JAPANESE_KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")
HAN = re.compile(r"[\u3400-\u9fff]")
COMMON_WORDS = (
    (re.compile(r"プリン(?![タトスセ体])"), "プリン", "布丁", re.compile(r"布丁|布甸"), re.compile(r"果[酱醬]|普林"), re.compile(r"ジャム")),
    (re.compile(r"(?:ご飯|飯|メシ)(?:に|へ)?行[こくき]"), "ご飯に行く", "吃饭", re.compile(r"吃饭|用餐|吃顿饭|去吃东西"),
     re.compile(r"吃面包"), re.compile(r"パン")),
    (re.compile(r"せーの"), "せーの", "预备", re.compile(r"预备|一、?二|一起|齐声"),
     re.compile(r"集合信号(?:已发出)?|结束"), re.compile(r"終わ|終了|集合")),
    (re.compile(r"結構(?![式図的])"), "結構", "相当", re.compile(r"相当|挺|蛮|还算|不少|足够|颇"),
     re.compile(r"结构|构造"), re.compile(r"構造")),
)
LIVE_COMMON_WORDS = (
    (re.compile(r"アンコール"), "アンコール", "安可", re.compile(r"安可|返场"),
     re.compile(r"安科|安柯"), re.compile(r"アンコ[一ー]?")),
    (re.compile(r"ペンライト|ペンラ"), "ペンライト", "应援棒", re.compile(r"应援棒|荧光棒|手灯"),
     re.compile(r"钢笔灯|笔灯"), re.compile(r"万年筆")),
    (re.compile(r"盛り上がっ"), "盛り上がって", "嗨起来", re.compile(r"嗨|热烈|燃|热闹|高涨|气氛"),
     re.compile(r"隆起|鼓起|堆高"), re.compile(r"地面|土")),
)
MANGA_COMMON_WORDS = (
    (re.compile(
        r"(?s)^(?!.*(?:購入|買|有料|チケット|料金|価格|販売|円|返品|返金|交換|レシート|領収書|商品|店舗?|レジ|会計|お支払))"
        r".*(?:こちら[、, ]*お求めの(?:毛布|タオル|ブランケット|枕|お?水|飲み物)"
        r"|お求めの(?:毛布|タオル|ブランケット|枕|お?水|飲み物)(?:です|でございます|をお持ちしました))"
    ),
     "お求めの", "要的", re.compile(r"(?:要|需要|所需|点)的"),
     re.compile(r"(?:想要|想)?购买(?:的)?"),
     re.compile(r"購入|買|有料|チケット|料金|価格|販売|円|返品|返金|交換|レシート|領収書|商品|店舗?|レジ|会計|お支払")),
    (re.compile(r"下半身"), "下半身", "下半身", re.compile(r"下半身|下体"), re.compile(r"上半身"), re.compile(r"上半身")),
    (re.compile(r"お水"), "お水", "水", re.compile(r"水"), re.compile(r"饮料"), re.compile(r"ドリンク|飲み物|ジュース")),
    (re.compile(r"ギャレー"), "ギャレー", "备餐间", re.compile(r"备餐间|准备间|配餐间|厨房"), re.compile(r"盖子"), re.compile(r"蓋|ふた")),
    (re.compile(r"通報"), "通報", "举报", re.compile(r"举报|通报|报警"), re.compile(r"通知大家"), re.compile(r"みんな|全員")),
    (re.compile(r"ムッツリ"), "ムッツリ", "闷骚", re.compile(r"闷骚"), re.compile(r"笨蛋|蠢货"), re.compile(r"バカ|馬鹿|アホ")),
    (re.compile(r"眠そう"), "眠そう", "困", re.compile(r"困|犯困|想睡|瞌睡|困倦"),
     re.compile(r"在睡觉|睡觉|睡着"), re.compile(r"寝て|眠って|睡眠")),
    (re.compile(r"人の心を失"), "人の心を失くす", "失去人性", re.compile(r"人性|良心|良知|人心"),
     re.compile(r"(?:人们的|他人的|大家的|别人的)?信任"), re.compile(r"信頼|信用")),
    (re.compile(r"さっきまで.*?(?:だった|ていた|てた)"), "さっきまで～だった", "刚才一直在",
     re.compile(r"刚才|刚刚|刚下|刚值完|刚结束|方才|刚才为止"),
     re.compile(r"(?:直到|到)现在还在?|现在还在"), re.compile(r"今も|まだ")),
    (re.compile(r"血算"), "血算", "血常规", re.compile(r"血常规|血球计数|全血细胞计数"),
     re.compile(r"计算"), re.compile(r"計算|算出")),
)


def installed_paths(cache):
    binary = "llama-server.exe" if hasattr(subprocess, "CREATE_NO_WINDOW") else "llama-server"
    return cache / "local-translation" / "llama" / binary, cache / "models" / MODEL_FILE


def model_identity(model):
    try:
        with model.open("rb") as file:
            if file.read(4) != b"GGUF":
                raise ValueError("本地翻译需要完整的 GGUF 模型。")
            file.seek(0)
            return file_digest(file, "sha256").hexdigest()
    except FileNotFoundError as error:
        raise ValueError(f"找不到本地翻译模型 {model.name}。") from error


@contextmanager
def server(executable, model, gpu_layers):
    if not executable.is_file():
        raise ValueError("找不到 llama-server。请先安装本地翻译运行程序。")
    with socket.socket() as port_probe:
        port_probe.bind(("127.0.0.1", 0))
        port = port_probe.getsockname()[1]
    key = secrets.token_urlsafe(24)
    url = f"http://127.0.0.1:{port}"
    client = build_opener(ProxyHandler({}))
    command = [str(executable), "--model", str(model), "--host", "127.0.0.1", "--port", str(port),
               "--api-key", key, "--offline", "--no-webui", "--ctx-size", "2048",
               "--parallel", "1", "--gpu-layers", gpu_layers, "--threads", "6",
               "--no-warmup", "--log-disable"]
    # Never inherit the parent's stdin or log any prompts to a subprocess transcript.
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        try:
            deadline = monotonic() + 60
            while monotonic() < deadline and process.poll() is None:
                try:
                    with client.open(url + "/health", timeout=1) as response:
                        if json.load(response).get("status") == "ok":
                            break
                except (URLError, TimeoutError, ValueError):
                    sleep(0.25)
            else:
                raise RuntimeError("本地翻译模型未能启动。请检查模型和 llama.cpp 版本，GPU 内存不足时可改用 CPU。")

            def complete(text):
                payload = dict(messages=[dict(role="user", content=text)], max_tokens=256,
                               temperature=0.2, top_k=20, top_p=0.6, repeat_penalty=1.05,
                               seed=42, stream=False)
                request = Request(url + "/v1/chat/completions", data=json.dumps(payload).encode(),
                                  headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
                try:
                    with client.open(request, timeout=45) as response:
                        choice = json.load(response)["choices"][0]
                        content = choice["message"]["content"]
                        if not isinstance(content, str):
                            return "", False
                        return " ".join(content.split()), choice.get("finish_reason") == "length"
                except (URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError) as error:
                    raise RuntimeError("本地翻译请求中断，已接受的批次可以继续。") from error
            yield complete
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def translate(complete, request, *, enforce_terms=False, kind="subtitle", scene="livestream"):
    result = []
    norm_scene = live_scene.normalize_scene(scene)
    if kind == "manga":
        default_instruction = "将以下漫画台词翻译为简体中文，只输出译文，不要额外解释或自行添词："
        rules = COMMON_WORDS + MANGA_COMMON_WORDS
    elif norm_scene == "live":
        default_instruction = "将以下Live演出现场MC日语台词翻译为热情自然的简体中文，只输出这条字幕的译文，不要额外解释："
        rules = COMMON_WORDS + LIVE_COMMON_WORDS
    else:
        default_instruction = "将以下文本翻译为简体中文，只输出这条字幕的译文，不要额外解释："
        rules = COMMON_WORDS
    lyric_instruction = "将以下日语歌词翻译为凝练、有韵律感的简体中文，只输出译文，不要加句末句号或额外解释："
    for cue in request["cues"]:
        is_lyric = kind != "manga" and cue.get("segment_type") == "lyric"
        instruction = lyric_instruction if is_lyric else default_instruction
        terms = matching_terms(request["glossary"], [cue])
        if enforce_terms and len(terms) == 1 and normalized(cue["ja"]).strip("。！？?!、，. ") == normalized(terms[0]["ja"]):
            zh_exact = live_scene.clean_lyric_punctuation(terms[0]["zh"]) if is_lyric else terms[0]["zh"]
            result.append(dict(id=cue["id"], zh=zh_exact, note=""))
            continue
        source = normalized(cue["ja"])
        terms_source = "\n".join(normalized(text) for term in terms for text in (term["ja"], *term["aliases"]))
        common = [rule for rule in rules if rule[0].search(source) and not rule[0].search(terms_source)]
        references = "\n".join([f"{term['ja']} 翻译成 {term['zh']}" for term in terms]
                               + [f"{rule[1]} 翻译成 {rule[2]}" for rule in common])
        # Translating one cue at a time prevents the 1.8B local model from copying adjacent lines.
        prefix = f"参考下面的翻译：\n{references}" if references else ""
        prompt = "\n\n".join(filter(None, [prefix, instruction, cue["ja"]]))
        zh, truncated = complete(prompt)
        if is_lyric and zh:
            zh = live_scene.clean_lyric_punctuation(zh)
        missing = sum(normalized(term["zh"]) not in normalized(zh) for term in terms) if enforce_terms else 0
        missing += sum(
            (not rule[3].search(zh)) or (bool(rule[4].search(zh)) and not rule[5].search(source))
            for rule in common
        )
        if missing:
            retry, retry_truncated = complete(
                f"参考下面的专名译法，译文应按原样写出这些简中词语。\n{references}\n\n{instruction}\n\n{cue['ja']}")
            retry_missing = sum(normalized(term["zh"]) not in normalized(retry) for term in terms) if enforce_terms else 0
            retry_missing += sum(
                (not rule[3].search(retry)) or (bool(rule[4].search(retry)) and not rule[5].search(source))
                for rule in common
            )
            if retry and not retry_truncated and retry_missing < missing:
                zh, truncated = retry, False
        note = []
        for _pattern, ja_word, zh_word, accepted, confusion, exception in common:
            has_confusion = bool(confusion.search(zh) and not exception.search(source))
            if not accepted.search(zh) and has_confusion:
                zh = confusion.sub(zh_word, zh)
                has_confusion = bool(confusion.search(zh) and not exception.search(source))
            if not accepted.search(zh) or has_confusion:
                note.append(f"「{ja_word}」的译法待复核。")
        if reversal := reversed_possibility(cue["ja"], zh):
            start, correction = reversal
            before = zh.strip()[:start].rstrip()
            separator = "，" if before and not before.endswith(("，", ",", "。", "！", "？", "!", "?", "；", ";")) else ""
            zh = before + separator + correction
        untranslated = (JAPANESE_KANA.search(zh) and normalized(zh) == normalized(cue["ja"])
                        and not any(normalized(term["zh"]) in normalized(zh) for term in terms))
        if not zh or untranslated or (truncated and not HAN.search(zh)):
            zh = "〔译文待复核〕"
            note.append("模型没有给出可用的简中译文。")
        elif truncated:
            note.append("译文可能被截断。")
        if any(normalized(term["zh"]) not in normalized(zh) for term in terms):
            note.append("译文与词表不一致。")
        unchecked = zh
        for term in terms:
            unchecked = unchecked.replace(term["zh"], "")
        if JAPANESE_KANA.search(unchecked):
            note.append("译文含有需回听确认的日语词。")
        if re.search(r"(.{2,16})\1{3,}", zh):
            note.append("译文有异常重复。")
        result.append(dict(id=cue["id"], zh=zh, note="".join(note)))
    return dict(request_id=request["request_id"], cues=result)


def translate_manga_with_context(complete, cue, *, prev_ja="", next_ja="", glossary=(), enforce_terms=False):
    """Re-translate one suspect manga cue using adjacent bubbles as read-only context."""
    instruction = "将以下漫画台词翻译为简体中文，只输出这一条台词的译文，严禁翻译参考上下文，不要额外解释："
    rules = COMMON_WORDS + MANGA_COMMON_WORDS
    terms = matching_terms(list(glossary), [cue])
    source = normalized(cue["ja"])
    terms_source = "\n".join(normalized(text) for term in terms for text in (term["ja"], *term["aliases"]))
    common = [rule for rule in rules if rule[0].search(source) and not rule[0].search(terms_source)]
    references = "\n".join([f"{term['ja']} 翻译成 {term['zh']}" for term in terms]
                           + [f"{rule[1]} 翻译成 {rule[2]}" for rule in common])
    context_lines = []
    if prev_ja.strip():
        context_lines.append(f"前一句：{prev_ja.strip()}")
    if next_ja.strip():
        context_lines.append(f"后一句：{next_ja.strip()}")
    sections = []
    if context_lines:
        sections.append("前后对白（仅供理解语境，不要翻译）：\n" + "\n".join(context_lines))
    if references:
        sections.append(f"参考下面的翻译：\n{references}")
    sections.extend([instruction, cue["ja"]])
    zh, truncated = complete("\n\n".join(sections))
    note = []
    for _pattern, ja_word, zh_word, accepted, confusion, exception in common:
        has_confusion = bool(confusion.search(zh) and not exception.search(source))
        if not accepted.search(zh) and has_confusion:
            zh = confusion.sub(zh_word, zh)
            has_confusion = bool(confusion.search(zh) and not exception.search(source))
        if not accepted.search(zh) or has_confusion:
            note.append(f"「{ja_word}」的译法待复核。")
    if reversal := reversed_possibility(cue["ja"], zh):
        start, correction = reversal
        before = zh.strip()[:start].rstrip()
        separator = "，" if before and not before.endswith(("，", ",", "。", "！", "？", "!", "?", "；", ";")) else ""
        zh = before + separator + correction
    untranslated = (JAPANESE_KANA.search(zh) and normalized(zh) == normalized(cue["ja"])
                    and not any(normalized(term["zh"]) in normalized(zh) for term in terms))
    if not zh or untranslated or (truncated and not HAN.search(zh)):
        zh = "〔译文待复核〕"
        note.append("模型没有给出可用的简中译文。")
    elif truncated:
        note.append("译文可能被截断。")
    if enforce_terms and any(normalized(term["zh"]) not in normalized(zh) for term in terms):
        note.append("译文与词表不一致。")
    unchecked = zh
    for term in terms:
        unchecked = unchecked.replace(term["zh"], "")
    if JAPANESE_KANA.search(unchecked):
        note.append("译文含有需回听确认的日语词。")
    if re.search(r"(.{2,16})\1{3,}", zh):
        note.append("译文有异常重复。")
    return dict(id=cue["id"], zh=zh, note="".join(note))
