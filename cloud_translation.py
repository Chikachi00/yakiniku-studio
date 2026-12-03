"""Optional BYO-API-Key online LLM translation (OpenAI-compatible & Gemini APIs)."""

import json
from pathlib import Path
import re
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from glossary import matching_terms
import live_scene
import subtitles


PROMPT_VERSION = 1

PRESETS = {
    "deepseek": {
        "provider": "openai",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    "openai": {
        "provider": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "dashscope": {
        "provider": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
    },
    "gemini": {
        "provider": "gemini",
        "base_url": "https://generativelanguage.googleapis.com",
        "model": "gemini-2.5-flash",
    },
}


def config_path(cache) -> Path:
    return Path(cache) / "llm-api.json"


def _validate_http_url(url: str) -> str:
    cleaned = str(url or "").strip()
    if not cleaned or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise ValueError("Base URL 必须以 http:// 或 https:// 开头。")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("Base URL 必须以 http:// 或 https:// 开头。")
    return cleaned


def validate_config(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("模型 API 配置格式无效。")
    provider = str(data.get("provider") or "").strip().lower()
    if provider not in ("openai", "gemini"):
        raise ValueError("服务商仅支持 OpenAI 兼容（openai）或 Google Gemini（gemini）。")
    base_url = str(data.get("base_url") or "").strip().rstrip("/")
    if not base_url:
        base_url = PRESETS["gemini"]["base_url"] if provider == "gemini" else PRESETS["openai"]["base_url"]
    base_url = _validate_http_url(base_url)
    model = str(data.get("model") or "").strip()
    if not model or len(model) > 120 or any(ch.isspace() for ch in model):
        raise ValueError("请填写有效的模型名称（不含空白字符，最多 120 字）。")
    api_key = str(data.get("api_key") or "").strip()
    if not api_key or len(api_key) > 300:
        raise ValueError("请填写有效的 API Key。")
    raw_timeout = data.get("timeout_s", 60)
    if type(raw_timeout) is not int or not (5 <= raw_timeout <= 180):
        raise ValueError("超时时间需为 5–180 秒的整数。")
    return {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "timeout_s": raw_timeout,
    }


def load_config(cache) -> dict | None:
    path = config_path(cache)
    if not path.is_file():
        return None
    try:
        return validate_config(subtitles.read(path))
    except (OSError, ValueError):
        return None


def save_config(cache, data: dict) -> dict:
    validated = validate_config(data)
    subtitles.save(config_path(cache), validated)
    return validated


def delete_config(cache) -> None:
    path = config_path(cache)
    if path.is_file():
        path.unlink()


def mask_key(api_key: str) -> str:
    if not api_key:
        return ""
    if len(api_key) >= 10:
        return f"{api_key[:3]}***{api_key[-4:]}"
    return "***"


def public_config(config: dict | None) -> dict:
    if not config:
        return {
            "configured": False,
            "provider": "openai",
            "base_url": PRESETS["deepseek"]["base_url"],
            "model": PRESETS["deepseek"]["model"],
            "api_key_hint": "",
            "timeout_s": 60,
        }
    return {
        "configured": True,
        "provider": config["provider"],
        "base_url": config["base_url"],
        "model": config["model"],
        "api_key_hint": mask_key(config["api_key"]),
        "timeout_s": config.get("timeout_s", 60),
    }


def _extract_json_object(text: str) -> dict:
    cleaned = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start:end + 1]
    try:
        obj = json.loads(cleaned)
    except ValueError as error:
        raise ValueError("在线模型未返回可解析的 JSON 对象。") from error
    if not isinstance(obj, dict):
        raise ValueError("在线模型返回的 JSON 根节点不是对象。")
    return obj


def _http_post_json(url: str, headers: dict, payload: dict, timeout_s: int) -> dict:
    url = _validate_http_url(url)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last_error = None
    for attempt in range(3):
        req = Request(url, data=body, headers=headers, method="POST")
        try:
            with urlopen(req, timeout=timeout_s) as response:
                return json.loads(response.read().decode("utf-8", errors="replace"))
        except HTTPError as error:
            status = error.code
            detail = ""
            try:
                detail = error.read().decode("utf-8", errors="replace")[:260]
            except OSError:
                pass
            if status in (429, 502, 503, 504) and attempt < 2:
                sleep(1.0 * (attempt + 1))
                last_error = error
                continue
            raise RuntimeError(f"在线 API 返回 HTTP {status}：{detail or error.reason}") from error
        except (URLError, TimeoutError, OSError) as error:
            if attempt < 2:
                sleep(1.0 * (attempt + 1))
                last_error = error
                continue
            raise RuntimeError(f"无法连接在线 API：{error}") from error
    raise RuntimeError(f"在线 API 请求失败：{last_error}")


def _call_openai(config: dict, system_prompt: str, user_prompt: str, *, json_mode=True, max_tokens=2048) -> str:
    url = f"{config['base_url'].rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {config['api_key']}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": config["model"],
        "temperature": 0.2,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    try:
        data = _http_post_json(url, headers, payload, config["timeout_s"])
    except RuntimeError as error:
        if json_mode and "HTTP 400" in str(error):
            payload.pop("response_format", None)
            data = _http_post_json(url, headers, payload, config["timeout_s"])
        else:
            raise
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("在线 API 返回结构缺少 choices[0].message.content。") from error
    if not isinstance(content, str) or not content.strip():
        raise ValueError("在线 API 返回了空内容。")
    return content


def _call_gemini(config: dict, system_prompt: str, user_prompt: str, *, json_mode=True, max_tokens=2048) -> str:
    model = quote(config["model"], safe="")
    url = f"{config['base_url'].rstrip('/')}/v1beta/models/{model}:generateContent"
    headers = {
        "x-goog-api-key": config["api_key"],
        "Content-Type": "application/json",
    }
    gen_config = {"temperature": 0.2, "maxOutputTokens": max_tokens}
    if json_mode:
        gen_config["responseMimeType"] = "application/json"
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": gen_config,
    }
    data = _http_post_json(url, headers, payload, config["timeout_s"])
    try:
        parts = data["candidates"][0]["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("Gemini API 返回结构缺少 candidates 文本内容。") from error
    if not text.strip():
        raise ValueError("Gemini API 返回了空内容。")
    return text


def _call_llm(config: dict, system_prompt: str, user_prompt: str, *, json_mode=True, max_tokens=2048) -> str:
    if config["provider"] == "gemini":
        return _call_gemini(config, system_prompt, user_prompt, json_mode=json_mode, max_tokens=max_tokens)
    return _call_openai(config, system_prompt, user_prompt, json_mode=json_mode, max_tokens=max_tokens)


def test_connection(config: dict) -> dict:
    validated = validate_config(config)
    t0 = monotonic()
    reply = _call_llm(
        validated,
        "You are a connectivity test endpoint. Reply with valid JSON only.",
        'Reply with JSON: {"ok": true}',
        json_mode=True,
        max_tokens=32,
    )
    latency_ms = round((monotonic() - t0) * 1000)
    return {"ok": True, "model": validated["model"], "latency_ms": latency_ms, "reply": reply.strip()[:80]}


def translate_batch(config: dict, request: dict, *, kind="subtitle", scene="livestream") -> dict:
    validated = validate_config(config)
    cues = request["cues"]
    if not cues:
        return {"request_id": request["request_id"], "cues": []}
    norm_scene = live_scene.normalize_scene(scene)
    has_lyric = any(c.get("segment_type") == "lyric" for c in cues)
    if kind == "manga":
        system_prompt = (
            "你是专业日语漫画简体中文译者。把 cues 中的每条日文台词翻译成自然、口语化的简体中文。"
            "context 仅用于理解前后语境，严禁翻译 context；glossary 是本作品固定译名表，命中时必须遵守。"
            "只返回 JSON 对象：{\"cues\": [{\"id\": \"...\", \"zh\": \"...\", \"note\": \"...\"}]}。"
            "严格保留每条 id 且数量一致，zh 必须为单行非空简中，无疑点时 note 填空字符串。"
        )
    elif norm_scene == "live" or has_lyric:
        system_prompt = (
            "你是专业日语 Live 演唱会与声优舞台简体中文译者。"
            "cues 中可能同时包含歌词唱段（segment_type 为 lyric）和现场 MC 互动（dialogue）："
            "标为 lyric 的句子必须凝练、有诗意与韵律感、不强行补全省略主语、句末不加中文句号；"
            "标为 dialogue 的舞台 MC 句子要保持热情、简短、有现场感染力。"
            "context 仅供理解上下文衔接，严禁翻译 context；glossary 是本场固定词表，命中时严格使用约定译名。"
            "只返回 JSON 对象：{\"cues\": [{\"id\": \"...\", \"zh\": \"...\", \"note\": \"...\"}]}。"
            "严格保留每条 id 且不得合并或拆分，zh 必须为单行非空简中，听写或术语有疑点时在 note 简短说明，无疑点时 note 留空。"
        )
    else:
        system_prompt = (
            "你是专业日语生放送与广播剧简体中文译者。把 cues 中的每条日语字幕翻译成自然、贴合口语语气的简体中文。"
            "context 仅供理解上下文衔接与称谓，严禁翻译 context；glossary 是本节目的固定词表，命中时严格使用约定译名。"
            "只返回 JSON 对象：{\"cues\": [{\"id\": \"...\", \"zh\": \"...\", \"note\": \"...\"}]}。"
            "严格保留每条 id 且不得合并或拆分，zh 必须为单行非空简中，听写或术语有疑点时在 note 简短说明，无疑点时 note 留空。"
        )
    lyric_ids = {c["id"] for c in cues if c.get("segment_type") == "lyric"}
    payload = {
        "cues": [
            {"id": c["id"], "ja": c["ja"], **({"segment_type": c["segment_type"]} if c.get("segment_type") == "lyric" else {})}
            for c in cues
        ],
        "context": [{"id": c["id"], "ja": c["ja"], **({"zh": c["zh"]} if c.get("zh") else {})}
                    for c in request.get("context", [])],
        "glossary": [{"ja": t["ja"], "zh": t["zh"], **({"aliases": t["aliases"]} if t.get("aliases") else {})}
                     for t in request.get("glossary", [])],
    }
    raw = _call_llm(validated, system_prompt, json.dumps(payload, ensure_ascii=False), json_mode=True, max_tokens=2048)
    parsed = _extract_json_object(raw)
    rows = parsed.get("cues")
    expected_ids = [c["id"] for c in cues]
    expected_set = set(expected_ids)
    if not isinstance(rows, list) or len(rows) != len(expected_ids):
        raise ValueError("在线模型返回的字幕条数与请求不一致。")
    by_id = {}
    for item in rows:
        if not isinstance(item, dict):
            raise ValueError("在线模型返回了非对象条目。")
        cid = item.get("id")
        zh = item.get("zh")
        note = item.get("note", "")
        if not isinstance(cid, str) or cid not in expected_set or cid in by_id:
            raise ValueError(f"在线模型返回了无效或重复的字幕 ID：{cid}")
        if not isinstance(zh, str) or not zh.strip():
            raise ValueError(f"在线模型未给出 {cid} 的中文译文。")
        clean_zh = " ".join(zh.splitlines()).strip()
        if cid in lyric_ids:
            clean_zh = live_scene.clean_lyric_punctuation(clean_zh) or clean_zh
        clean_note = " ".join(note.splitlines()).strip() if isinstance(note, str) else ""
        by_id[cid] = {"id": cid, "zh": clean_zh[:4000], "note": clean_note[:4000]}
    return {"request_id": request["request_id"], "cues": [by_id[cid] for cid in expected_ids]}


def translate_subtitle_subset(config: dict, merged_cues: list[dict], target_ids: list[str], glossary: list[dict], *,
                              batch_size: int = 12, context_radius: int = 5, scene: str = "livestream") -> dict:
    validated = validate_config(config)
    index_by_id = {cue["id"]: idx for idx, cue in enumerate(merged_cues)}
    ordered_targets = sorted(dict.fromkeys(target_ids), key=lambda cid: index_by_id[cid])
    results_by_id = {}
    for start in range(0, len(ordered_targets), batch_size):
        chunk_ids = ordered_targets[start:start + batch_size]
        chunk_indices = [index_by_id[cid] for cid in chunk_ids]
        chunk_set = set(chunk_indices)
        nearby = {
            near
            for idx in chunk_indices
            for near in range(max(0, idx - context_radius), min(len(merged_cues), idx + context_radius + 1))
        }
        ctx_indices = sorted(nearby - chunk_set)
        chunk_cues = [
            dict(
                id=merged_cues[i]["id"],
                ja=merged_cues[i]["ja"],
                **({"segment_type": "lyric"} if merged_cues[i].get("segment_type") == "lyric" else {}),
            )
            for i in chunk_indices
        ]
        ctx_cues = [dict(id=merged_cues[i]["id"], ja=merged_cues[i]["ja"], zh=merged_cues[i].get("zh", ""))
                    for i in ctx_indices]
        terms = matching_terms(glossary, [merged_cues[i] for i in sorted(nearby)]) if glossary else []
        req = {
            "request_id": subtitles.fingerprint({"cues": chunk_cues, "ctx": [c["id"] for c in ctx_cues]}),
            "cues": chunk_cues,
            "context": ctx_cues,
            "glossary": terms,
        }
        reply = translate_batch(validated, req, kind="subtitle", scene=scene)
        for item in reply["cues"]:
            results_by_id[item["id"]] = item
    return {"cues": [results_by_id[cid] for cid in dict.fromkeys(target_ids)]}
