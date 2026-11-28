"""Discover high-frequency proper nouns, katakana terms, and low-confidence repeats before translation."""

from __future__ import annotations

import re
from glossary import normalized, term_forms


KATAKANA_RE = re.compile(r"[ァ-ヶー・]{2,16}")
PERSON_RE = re.compile(r"([一-龥々ヶ]{1,4}|[ァ-ヶー]{2,8}|[ぁ-ん]{2,5})(さん|ちゃん|くん|様|さま|先輩|先生|部長|社長|店長|監督)")
PLACE_RE = re.compile(
    r"[一-龥々ヶァ-ヶー]{2,8}(?:駅|市|区|町|村|県|都|府|山|川|港|島|橋|寺|神社|城|公園|タワー|ホテル|通り|商店街|大学|高校|中学|病院|劇場|ホール|カフェ)"
)
HASHTAG_RE = re.compile(r"#[A-Za-z0-9_一-龥ぁ-んァ-ヶー]{2,24}")
LATIN_PROPER_RE = re.compile(r"\b(?:[A-Z][a-z]+[A-Z][A-Za-z0-9]*|[A-Z]{2,8})\b")

KATAKANA_STOPWORDS = {
    "テレビ", "カメラ", "マイク", "コメント", "チャンネル", "スタート", "ストップ",
    "オーケー", "オッケー", "スタッフ", "スタジオ", "イベント", "メール", "スマホ",
    "ページ", "タイム", "ゲーム", "アニメ", "マンガ", "ライブ", "ラジオ", "ビデオ",
    "コーヒー", "ランチ", "ディナー", "ホテル", "トイレ", "バス", "タクシー",
    "スーパー", "コンビニ", "パソコン", "ネット", "サイト", "アプリ", "レベル",
    "ポイント", "チャンス", "イメージ", "テーマ", "パターン", "バランス", "タイプ",
    "サイズ", "カラー", "シリーズ", "メンバー", "チーム", "グループ", "ファン",
    "ゲスト", "コーナー", "ランキング", "アンケート", "メッセージ", "タイトル",
    "エンディング", "オープニング", "ニュース", "チェック", "テスト", "メニュー",
    "シーン", "カット", "アップ", "ダウン", "トップ", "ベスト", "ラスト", "フリー",
    "リアル", "テンション", "リアクション", "アピール", "アドバイス", "サプライズ",
    "プレゼント", "グッズ", "チケット", "ステージ", "ツアー", "アルバム", "シングル",
    "キャラクター", "キャラ", "ストーリー", "エピソード", "バージョン", "スタイル",
    "システム", "データ", "ファイル", "リスト", "ランク", "クラス", "コース",
    "セット", "パック", "ボックス", "ケース", "バッグ", "カード", "ボタン", "スイッチ",
    "ドア", "テーブル", "ベッド", "ソファー", "キッチン", "リビング", "ベランダ",
    "ジュース", "ミルク", "ビール", "ワイン", "ケーキ", "パン", "ラーメン", "カレー",
    "サラダ", "スープ", "パスタ", "ピザ", "アイス", "チョコ", "チーズ", "バター",
    "フルーツ", "バナナ", "リンゴ", "オレンジ", "レモン", "イチゴ", "メロン",
    "ピンク", "ブルー", "レッド", "グリーン", "イエロー", "ホワイト", "ブラック",
    "オレンジ", "パープル", "シルバー", "ゴールド",
    "マジ", "ヤバ", "ヤバい", "ガチ", "エモ", "ウケ", "キモ", "ダメ", "ムリ",
    "ホント", "ホンマ", "ゼッタイ", "スゴイ", "カワイイ", "カッコイイ",
    "バイバイ", "ハロー", "サンキュー", "ソーリー", "イエス", "ノー",
    "ワン", "ツー", "スリー", "フォー", "ファイブ", "シックス", "セブン", "エイト", "ナイン", "テン",
    "ゼロ", "プラス", "マイナス", "パーセント", "メートル", "キロ", "グラム", "センチ",
    "ミリ", "リットル", "カロリー", "ページ",
    "アハハ", "アハハハ", "ハハハ", "フフフ", "ウフフ", "キャー", "ワァ", "ワー", "オー", "エー",
}

PERSON_PREFIX_STOPWORDS = {
    "みな", "みんな", "お姉", "お兄", "お母", "お父", "おじい", "おばあ", "お嬢", "お坊",
    "お客", "店員", "相手", "自分", "誰", "だれ", "何", "なん", "これ", "それ", "あれ",
    "あの", "この", "その", "どの", "お前", "あなた", "きみ", "君", "僕", "私", "俺",
    "みんな", "皆さん", "お二", "お一", "ご主", "奥", "旦那", "彼女", "彼氏", "友達",
    "子供", "赤", "坊", "嬢", "姉", "兄", "母", "父", "医者", "警察", "運転手",
    "スタッフ", "メンバー", "ゲスト", "ファン", "リスナー", "視聴者",
}

PLACE_STOPWORDS = {
    "駅前", "市内", "町内", "県内", "都内", "府内", "国内", "海外", "地元",
    "山道", "山頂", "川沿", "海岸", "商店街", "大学", "高校", "中学", "病院",
    "公園", "ホテル", "カフェ", "ホール", "劇場", "神社", "タワー",
}

LATIN_STOPWORDS = {
    "OK", "NG", "TV", "CM", "BGM", "SNS", "URL", "PDF", "MP4", "MP3", "WAV",
    "CPU", "GPU", "API", "AI", "NO", "YES", "ID", "VS", "END", "TOP", "NEW",
    "OFF", "ON", "UP", "IN", "OUT", "ALL", "ONE", "TWO", "USA", "UK", "JP",
}

CATEGORY_BONUS = {
    "tag": 14,
    "place": 12,
    "person": 11,
    "katakana": 8,
    "latin": 7,
}

CATEGORY_LABELS = {
    "tag": "话题标签",
    "place": "地名机构",
    "person": "人名称谓",
    "katakana": "高频片假名",
    "latin": "英文专名",
}


def _clean_katakana(token: str) -> str:
    return token.strip("・ー")


def _extract_from_text(text: str) -> list[tuple[str, str]]:
    """Return list of (surface, category) candidates found in one Japanese utterance."""
    found: list[tuple[str, str]] = []
    seen_local: set[str] = set()

    def add(surface: str, category: str):
        surface = surface.strip()
        if not surface or len(surface) > 32:
            return
        key = normalized(surface)
        if not key or key in seen_local:
            return
        seen_local.add(key)
        found.append((surface, category))

    for match in HASHTAG_RE.finditer(text):
        add(match.group(0), "tag")

    for match in PERSON_RE.finditer(text):
        prefix, suffix = match.group(1), match.group(2)
        if prefix in PERSON_PREFIX_STOPWORDS or normalized(prefix) in {normalized(w) for w in PERSON_PREFIX_STOPWORDS}:
            continue
        if len(prefix) == 1 and re.fullmatch(r"[ぁ-んァ-ヶ]", prefix):
            continue
        add(prefix + suffix, "person")

    for match in PLACE_RE.finditer(text):
        word = match.group(0)
        if word in PLACE_STOPWORDS:
            continue
        add(word, "place")

    for match in KATAKANA_RE.finditer(text):
        raw = match.group(0)
        cleaned = _clean_katakana(raw)
        if len(cleaned) < 2:
            continue
        # Skip single repeated character laughs like ーーー, アアア
        if len(set(cleaned.replace("ー", ""))) <= 1:
            continue
        if cleaned in KATAKANA_STOPWORDS or raw in KATAKANA_STOPWORDS:
            continue
        add(raw if not raw.startswith("・") and not raw.endswith("・") else cleaned, "katakana")

    for match in LATIN_PROPER_RE.finditer(text):
        word = match.group(0)
        if word.upper() in LATIN_STOPWORDS:
            continue
        add(word, "latin")

    return found


def _known_term_keys(existing_terms) -> set[str]:
    if not existing_terms:
        return set()
    return {form for form, _ in term_forms(existing_terms)}


def _rank_candidates(buckets: dict[str, dict], *, limit: int) -> list[dict]:
    ranked = []
    for key, info in buckets.items():
        count = info["count"]
        low_count = info["low_confidence_count"]
        category = info["category"]
        surface = info["surface"]
        # Filter noise: keep if repeated >= 2, or person/place/tag >= 1, or low-conf katakana >= 3 chars
        if count < 2:
            if category == "katakana" and not (low_count > 0 and len(surface) >= 3):
                continue
            if category == "latin" and len(surface) < 4:
                continue
        score = count * 10 + low_count * 6 + CATEGORY_BONUS.get(category, 0) + min(len(surface), 8)
        examples = sorted(
            info["examples"],
            key=lambda ex: (not ex.get("low_confidence", False), len(ex.get("ja", ""))),
        )[:3]
        ranked.append({
            "term": surface,
            "category": category,
            "category_label": CATEGORY_LABELS.get(category, category),
            "count": count,
            "low_confidence_count": low_count,
            "cue_ids": info["cue_ids"],
            "examples": examples,
            "score": score,
        })
    ranked.sort(key=lambda item: (-item["score"], -item["count"], item["term"]))
    for item in ranked:
        item.pop("score", None)
    return ranked[:limit]


def discover_subtitle_terms(cues: list[dict], existing_terms=(), *, limit: int = 30) -> list[dict]:
    """Scan subtitle cues and return ranked proper-noun / katakana / low-confidence candidates."""
    known = _known_term_keys(existing_terms)
    buckets: dict[str, dict] = {}
    for cue in cues:
        ja = (cue.get("ja") or "").strip()
        if not ja:
            continue
        low_conf = bool(
            (cue.get("avg_logprob") is not None and cue["avg_logprob"] < -0.55)
            or (cue.get("no_speech_prob") is not None and cue["no_speech_prob"] > 0.45)
        )
        for surface, category in _extract_from_text(ja):
            key = normalized(surface)
            if key in known or any(key in k or k in key for k in known if len(k) >= 2 and len(key) >= 2 and key == k):
                continue
            bucket = buckets.get(key)
            if bucket is None:
                bucket = {
                    "surface": surface,
                    "category": category,
                    "count": 0,
                    "low_confidence_count": 0,
                    "cue_ids": [],
                    "examples": [],
                }
                buckets[key] = bucket
            elif CATEGORY_BONUS.get(category, 0) > CATEGORY_BONUS.get(bucket["category"], 0):
                bucket["category"] = category
                bucket["surface"] = surface
            bucket["count"] += 1
            if low_conf:
                bucket["low_confidence_count"] += 1
            bucket["cue_ids"].append(cue["id"])
            bucket["examples"].append({
                "id": cue["id"],
                "start": cue.get("start_ms", cue.get("start", 0)),
                "end": cue.get("end_ms", cue.get("end", 0)),
                "ja": ja,
                "zh": (cue.get("zh") or "").strip(),
                "low_confidence": low_conf,
            })
    return _rank_candidates(buckets, limit=limit)


def discover_manga_terms(project: dict, existing_terms=(), *, limit: int = 30) -> list[dict]:
    """Scan manga pages.json and return ranked proper-noun / katakana / low-confidence candidates."""
    known = _known_term_keys(existing_terms)
    buckets: dict[str, dict] = {}
    for page_idx, page in enumerate(project.get("pages", []), 1):
        for region in page.get("regions", []):
            ja = (region.get("ja") or "").strip()
            if not ja:
                continue
            conf = region.get("confidence", 100)
            low_conf = bool(conf and conf < 78) or bool(region.get("needs_review"))
            for surface, category in _extract_from_text(ja):
                key = normalized(surface)
                if key in known:
                    continue
                bucket = buckets.get(key)
                if bucket is None:
                    bucket = {
                        "surface": surface,
                        "category": category,
                        "count": 0,
                        "low_confidence_count": 0,
                        "cue_ids": [],
                        "examples": [],
                    }
                    buckets[key] = bucket
                elif CATEGORY_BONUS.get(category, 0) > CATEGORY_BONUS.get(bucket["category"], 0):
                    bucket["category"] = category
                    bucket["surface"] = surface
                bucket["count"] += 1
                if low_conf:
                    bucket["low_confidence_count"] += 1
                bucket["cue_ids"].append(region["id"])
                bucket["examples"].append({
                    "id": region["id"],
                    "page_index": page_idx,
                    "ja": ja,
                    "zh": (region.get("zh") or "").strip(),
                    "low_confidence": low_conf,
                })
    return _rank_candidates(buckets, limit=limit)
