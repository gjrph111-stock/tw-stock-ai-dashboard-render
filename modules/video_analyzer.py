from __future__ import annotations

import html as html_lib
import re
from collections import Counter
from datetime import datetime
from urllib.parse import parse_qs, urlparse

import pandas as pd

from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

try:
    from youtube_transcript_api import YouTubeTranscriptApi
except Exception:  # pragma: no cover - Streamlit will show the dependency hint.
    YouTubeTranscriptApi = None


COMMON_TW_STOCKS: dict[str, str] = {
    "0050": "元大台灣50",
    "00631L": "元大台灣50正2",
    "2330": "台積電",
    "2317": "鴻海",
    "2382": "廣達",
    "2454": "聯發科",
    "2303": "聯電",
    "6282": "康舒",
    "2408": "南亞科",
    "2344": "華邦電",
    "8299": "群聯",
    "2327": "國巨",
    "2492": "華新科",
    "6173": "信昌電",
    "3231": "緯創",
    "6669": "緯穎",
    "3711": "日月光投控",
    "2308": "台達電",
    "2376": "技嘉",
    "2368": "金像電",
    "2383": "台光電",
    "3037": "欣興",
    "6274": "台燿",
    "3017": "奇鋐",
    "3324": "雙鴻",
    "3665": "貿聯-KY",
    "3706": "神達",
    "3005": "神基",
    "2301": "光寶科",
    "2059": "川湖",
    "2603": "長榮",
    "2609": "陽明",
    "2615": "萬海",
    "1301": "台塑",
    "1303": "南亞",
    "3481": "群創",
    "2409": "友達",
    "2356": "英業達",
    "2357": "華碩",
    "2353": "宏碁",
    "3443": "創意",
    "3034": "聯詠",
    "3661": "世芯-KY",
    "3105": "穩懋",
    "8358": "金居",
    "1717": "長興",
    "1519": "華城",
    "1605": "華新",
    "2882": "國泰金",
    "2881": "富邦金",
}

STOCK_ALIASES: dict[str, str] = {
    "台灣50": "0050",
    "元大50": "0050",
    "0050正2": "00631L",
    "台灣50正2": "00631L",
    "元大台灣50正2": "00631L",
    "台積": "2330",
    "TSMC": "2330",
    "聯發": "2454",
    "發哥": "2454",
    "鴻海": "2317",
    "廣達": "2382",
    "聯電": "2303",
    "南亞科": "2408",
    "華邦電": "2344",
    "國巨": "2327",
    "金居": "8358",
    "長興": "1717",
    "穩懋": "3105",
    "群創": "3481",
    "友達": "2409",
}

ALIAS_BLOCKERS: dict[str, list[str]] = {
    "台灣50": ["台灣50正2", "0050正2"],
    "元大台灣50": ["元大台灣50正2", "0050正2"],
    "南亞": ["南亞科"],
    "華新": ["華新科"],
}

THEME_KEYWORDS = [
    "AI",
    "AI伺服器",
    "半導體",
    "記憶體",
    "被動元件",
    "PCB",
    "載板",
    "矽光子",
    "低軌",
    "封測",
    "設備",
    "散熱",
    "電源",
    "航運",
]

RISK_KEYWORDS = [
    "逃命",
    "危險",
    "風險",
    "回檔",
    "跌破",
    "不買",
    "未爆彈",
    "震盪",
    "修正",
    "高檔",
    "利空",
]

POSITIVE_KEYWORDS = [
    "續漲",
    "大漲",
    "轉強",
    "強勢",
    "搶股票",
    "抄底",
    "低點反轉",
    "反彈",
    "送暖",
    "贏家",
]


def extract_video_id(video_url: str) -> str:
    parsed = urlparse(str(video_url or "").strip())
    host = parsed.netloc.lower()
    path_parts = [part for part in parsed.path.split("/") if part]

    if "youtu.be" in host and path_parts:
        return path_parts[0]
    if "youtube.com" in host:
        query_id = parse_qs(parsed.query).get("v", [""])[0]
        if query_id:
            return query_id
        if path_parts and path_parts[0] in {"shorts", "embed", "live"} and len(path_parts) > 1:
            return path_parts[1]
    return ""


def build_stock_dictionary() -> dict[str, str]:
    stocks = dict(COMMON_TW_STOCKS)
    source_files = ["stock_master.csv", "holdings.csv", "watchlist.csv", "analyst_mentions.csv"]
    for filename in source_files:
        data = read_csv_safe(get_data_path(filename))
        if data.empty or "stock_id" not in data.columns or "stock_name" not in data.columns:
            continue
        for _, row in data.fillna("").iterrows():
            stock_id = str(row.get("stock_id", "")).strip()
            stock_name = str(row.get("stock_name", "")).strip()
            if stock_id and stock_name:
                stocks[stock_id] = stock_name
    return stocks


def build_alias_dictionary(stock_dictionary: dict[str, str] | None = None) -> dict[str, str]:
    stock_dictionary = stock_dictionary or build_stock_dictionary()
    aliases = dict(STOCK_ALIASES)
    for stock_id, stock_name in stock_dictionary.items():
        if stock_id and stock_name:
            aliases[str(stock_name)] = str(stock_id)
            aliases[str(stock_id)] = str(stock_id)
    return aliases


def fetch_video_metadata_text(video_url: str) -> tuple[str, str]:
    if not video_url:
        return "", "沒有影片網址"
    if requests is None:
        return "", "缺少 requests 套件"
    try:
        response = requests.get(
            video_url,
            timeout=10,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
            },
        )
        response.raise_for_status()
        html_text = response.text
    except Exception as exc:
        return "", f"metadata 不可用：{exc}"

    chunks: list[str] = []
    meta_match = re.search(r'<meta\s+name="description"\s+content="([^"]*)"', html_text)
    if meta_match:
        chunks.append(html_lib.unescape(meta_match.group(1)))
    short_match = re.search(r'"shortDescription":"(.*?)","isCrawlable"', html_text)
    if short_match:
        raw = short_match.group(1)
        try:
            chunks.append(bytes(raw, "utf-8").decode("unicode_escape"))
        except Exception:
            chunks.append(raw.replace("\\n", " "))
    text = " ".join(chunk for chunk in chunks if chunk).strip()
    return text[:5000], "ok" if text else "metadata 沒有描述"


def fetch_transcript_text(video_id: str) -> tuple[str, str]:
    if not video_id:
        return "", "沒有 video_id"
    if YouTubeTranscriptApi is None:
        return "", "逐字稿套件未安裝，請先執行 pip install -r requirements.txt"

    languages = ["zh-Hant", "zh-TW", "zh", "zh-Hans", "en"]
    try:
        api = YouTubeTranscriptApi()
        transcript = api.fetch(video_id, languages=languages)
        return _transcript_items_to_text(transcript), "ok"
    except Exception as first_error:
        if hasattr(YouTubeTranscriptApi, "get_transcript"):
            try:
                transcript = YouTubeTranscriptApi.get_transcript(video_id, languages=languages)
                return _transcript_items_to_text(transcript), "ok"
            except Exception as second_error:
                return "", simplify_transcript_error(second_error or first_error)
        return "", simplify_transcript_error(first_error)


def simplify_transcript_error(error: Exception | str) -> str:
    text = str(error or "")
    if "Subtitles are disabled" in text:
        return "逐字稿不可用：影片沒有字幕或 YouTube 不允許取得字幕"
    if "No transcripts were found" in text:
        return "逐字稿不可用：找不到可用字幕"
    if "Video unavailable" in text:
        return "逐字稿不可用：影片目前無法觀看"
    if "Too Many Requests" in text or "429" in text:
        return "逐字稿不可用：YouTube 暫時限制請求"
    clean = " ".join(text.replace("\n", " ").split())
    return f"逐字稿不可用：{clean[:120]}" if clean else "逐字稿不可用"


def _transcript_items_to_text(items) -> str:
    texts: list[str] = []
    for item in items:
        if isinstance(item, dict):
            text = str(item.get("text", "")).strip()
        else:
            text = str(getattr(item, "text", "")).strip()
        if text:
            texts.append(text.replace("\n", " "))
    return " ".join(texts)


def extract_stock_mentions(text: str, stock_dictionary: dict[str, str] | None = None) -> list[dict[str, str]]:
    stock_dictionary = stock_dictionary or build_stock_dictionary()
    alias_dictionary = build_alias_dictionary(stock_dictionary)
    found: dict[str, str] = {}
    normalized_text = str(text or "")

    for stock_id, stock_name in stock_dictionary.items():
        if not stock_id or not stock_name:
            continue
        code_pattern = rf"(?<![A-Za-z0-9]){re.escape(stock_id)}(?![A-Za-z0-9])"
        code_match = re.search(code_pattern, normalized_text)
        name_match = stock_name in normalized_text and not is_blocked_alias(stock_name, normalized_text)
        if code_match or name_match:
            found[stock_id] = stock_name

    for alias, stock_id in alias_dictionary.items():
        if not alias or not stock_id:
            continue
        if alias in normalized_text and not is_blocked_alias(alias, normalized_text):
            stock_name = stock_dictionary.get(stock_id, alias)
            found[stock_id] = stock_name

    if "00631L" in found and ("0050正2" in normalized_text or "台灣50正2" in normalized_text):
        exact_0050 = re.search(r"(?<![A-Za-z0-9])0050(?!正2)(?![A-Za-z0-9])", normalized_text)
        if not exact_0050 and "0050 " not in normalized_text:
            found.pop("0050", None)

    return [{"stock_id": stock_id, "stock_name": name} for stock_id, name in sorted(found.items())]


def is_blocked_alias(alias: str, text: str) -> bool:
    blockers = ALIAS_BLOCKERS.get(alias, [])
    return any(blocker and blocker in text for blocker in blockers)


def extract_keywords(text: str, candidates: list[str]) -> list[str]:
    source = str(text or "")
    return [keyword for keyword in candidates if keyword and keyword in source]


def analyze_video_row(row: pd.Series, stock_dictionary: dict[str, str] | None = None) -> dict[str, str]:
    stock_dictionary = stock_dictionary or build_stock_dictionary()
    title = str(row.get("video_title", "") or "")
    video_url = str(row.get("video_url", "") or "")
    video_id = extract_video_id(video_url)
    metadata_text, metadata_status = fetch_video_metadata_text(video_url)
    transcript_text, transcript_status = fetch_transcript_text(video_id)
    combined_text = f"{title} {metadata_text} {transcript_text}".strip()

    mentions = extract_stock_mentions(combined_text, stock_dictionary)
    themes = extract_keywords(combined_text, THEME_KEYWORDS)
    risks = extract_keywords(combined_text, RISK_KEYWORDS)
    positives = extract_keywords(combined_text, POSITIVE_KEYWORDS)
    stocks_text = "、".join(f"{item['stock_id']} {item['stock_name']}" for item in mentions)
    summary = build_row_summary(stocks_text, themes, risks, positives, transcript_status)

    return {
        "analyzed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_name": str(row.get("source_name", "") or ""),
        "analyst": str(row.get("analyst", "") or ""),
        "published": str(row.get("published", "") or ""),
        "video_title": title,
        "video_url": video_url,
        "video_id": video_id,
        "metadata_status": metadata_status,
        "transcript_status": transcript_status,
        "mentioned_stocks": stocks_text or "未偵測",
        "mentioned_stock_ids": "、".join(item["stock_id"] for item in mentions),
        "theme_keywords": "、".join(themes) or "未偵測",
        "risk_keywords": "、".join(risks) or "未偵測",
        "positive_keywords": "、".join(positives) or "未偵測",
        "summary": summary,
    }


def build_row_summary(stocks_text: str, themes: list[str], risks: list[str], positives: list[str], transcript_status: str) -> str:
    parts = []
    parts.append(f"提到股票：{stocks_text}" if stocks_text else "未偵測到明確股票。")
    if themes:
        parts.append(f"主題集中在：{'、'.join(themes[:5])}。")
    if positives:
        parts.append(f"偏多或熱度詞：{'、'.join(positives[:5])}。")
    if risks:
        parts.append(f"風險詞：{'、'.join(risks[:5])}。")
    if transcript_status != "ok":
        parts.append("逐字稿不可用，本筆主要依標題整理。")
    return " ".join(parts)


def analyze_latest_videos(latest_items: pd.DataFrame, limit: int | None = None) -> pd.DataFrame:
    if latest_items is None or latest_items.empty:
        return pd.DataFrame()
    candidates = latest_items.copy()
    if "fetch_status" in candidates.columns:
        candidates = candidates[candidates["fetch_status"].astype(str).str.lower() == "ok"]
    if limit:
        candidates = candidates.head(limit)

    stock_dictionary = build_stock_dictionary()
    rows = [analyze_video_row(row, stock_dictionary) for _, row in candidates.fillna("").iterrows()]
    return pd.DataFrame(rows)


def filter_latest_date_videos(latest_items: pd.DataFrame) -> pd.DataFrame:
    if latest_items is None or latest_items.empty or "published" not in latest_items.columns:
        return pd.DataFrame()

    data = latest_items.copy()
    if "fetch_status" in data.columns:
        data = data[data["fetch_status"].astype(str).str.lower() == "ok"]
    data["published_dt"] = pd.to_datetime(data["published"], errors="coerce", utc=True)
    valid = data.dropna(subset=["published_dt"])
    if valid.empty:
        return data.drop(columns=["published_dt"], errors="ignore")

    latest_date = valid["published_dt"].dt.date.max()
    latest = valid[valid["published_dt"].dt.date == latest_date].copy()
    return latest.drop(columns=["published_dt"], errors="ignore").reset_index(drop=True)


def analyze_latest_date_videos(latest_items: pd.DataFrame) -> pd.DataFrame:
    return analyze_latest_videos(filter_latest_date_videos(latest_items))


def has_detected_stocks(results: pd.DataFrame) -> bool:
    if results is None or results.empty or "mentioned_stock_ids" not in results.columns:
        return False
    return results["mentioned_stock_ids"].fillna("").astype(str).str.strip().ne("").any()


def latest_recent_candidates(latest_items: pd.DataFrame, per_channel_limit: int = 5) -> pd.DataFrame:
    if latest_items is None or latest_items.empty:
        return pd.DataFrame()
    data = latest_items.copy()
    if "fetch_status" in data.columns:
        data = data[data["fetch_status"].astype(str).str.lower() == "ok"]
    data["published_dt"] = pd.to_datetime(data.get("published", ""), errors="coerce", utc=True)
    data = data.dropna(subset=["published_dt"]).sort_values("published_dt", ascending=False)
    if data.empty:
        return pd.DataFrame()
    group_key = "channel_id" if "channel_id" in data.columns else "source_url"
    selected = data.groupby(group_key, group_keys=False).head(per_channel_limit)
    return selected.drop(columns=["published_dt"], errors="ignore").reset_index(drop=True)


def analyze_latest_or_recent_stock_videos(latest_items: pd.DataFrame, per_channel_limit: int = 5) -> pd.DataFrame:
    latest_results = analyze_latest_date_videos(latest_items)
    recent = latest_recent_candidates(latest_items, per_channel_limit=per_channel_limit)
    if has_detected_stocks(latest_results):
        latest_results = latest_results.copy()
        latest_results["analysis_scope"] = "最新日期"
        missing_channels = set(
            latest_results.loc[
                latest_results["mentioned_stock_ids"].fillna("").astype(str).str.strip() == "",
                "source_name",
            ]
            .astype(str)
            .tolist()
        )
        if not missing_channels or recent.empty:
            return latest_results

        recent_subset = recent[recent["source_name"].astype(str).isin(missing_channels)].copy()
        recent_results = analyze_latest_videos(recent_subset)
        with_stocks = recent_results[recent_results["mentioned_stock_ids"].fillna("").astype(str).str.strip() != ""].copy()
        if with_stocks.empty:
            return latest_results
        with_stocks["analysis_scope"] = "同日未偵測，回看近5支"
        combined = pd.concat([latest_results, with_stocks], ignore_index=True)
        combined = combined.drop_duplicates(subset=["video_url", "mentioned_stock_ids"], keep="first")
        return combined.reset_index(drop=True)

    recent_results = analyze_latest_videos(recent)
    if recent_results.empty:
        latest_results = latest_results.copy()
        if not latest_results.empty:
            latest_results["analysis_scope"] = "最新日期無股票，回看無候選"
        return latest_results

    with_stocks = recent_results[recent_results["mentioned_stock_ids"].fillna("").astype(str).str.strip() != ""].copy()
    if with_stocks.empty:
        recent_results = recent_results.copy()
        recent_results["analysis_scope"] = "近5支回看仍無明確股票"
        return recent_results
    with_stocks["analysis_scope"] = "最新日期無股票，回看近5支"
    return with_stocks.reset_index(drop=True)


def extract_watchlist_rows(video_results: pd.DataFrame) -> list[dict[str, str]]:
    if video_results is None or video_results.empty:
        return []

    stocks = build_stock_dictionary()
    rows_by_stock: dict[str, dict[str, str]] = {}
    for _, row in video_results.fillna("").iterrows():
        stock_ids = split_list_cell(row.get("mentioned_stock_ids", ""))
        if not stock_ids:
            continue
        source_name = str(row.get("source_name", "")).strip()
        published = str(row.get("published", "")).strip()[:10]
        title = str(row.get("video_title", "")).strip()
        themes = str(row.get("theme_keywords", "")).strip()
        for stock_id in stock_ids:
            stock_name = stocks.get(stock_id, stock_id)
            note_parts = [part for part in [published, source_name, title[:48]] if part]
            note = "影片提到：" + "｜".join(note_parts)
            existing = rows_by_stock.get(stock_id)
            if existing:
                if themes and themes != "未偵測" and themes not in existing["theme"]:
                    existing["theme"] = f"{existing['theme']}、{themes}" if existing["theme"] else themes
                if source_name and source_name not in existing["note"]:
                    existing["note"] = f"{existing['note']}；{note}"
            else:
                rows_by_stock[stock_id] = {
                    "stock_id": stock_id,
                    "stock_name": stock_name,
                    "theme": "" if themes == "未偵測" else themes,
                    "note": note,
                }
    return list(rows_by_stock.values())


def save_video_analysis_results(df: pd.DataFrame, path=None) -> bool:
    return save_csv_safe(df, path or get_data_path("video_analysis_results.csv"))


def read_video_analysis_results(path=None) -> pd.DataFrame:
    return read_csv_safe(path or get_data_path("video_analysis_results.csv"))


def build_video_report(results: pd.DataFrame) -> dict[str, str]:
    if results is None or results.empty:
        return {
            "hot_stocks": "尚無影片分析結果。",
            "themes": "尚無影片分析結果。",
            "signals": "尚無影片分析結果。",
            "risks": "尚無影片分析結果。",
            "missing_data": "尚無影片分析結果。",
        }

    stock_counter: Counter[str] = Counter()
    theme_counter: Counter[str] = Counter()
    risk_counter: Counter[str] = Counter()
    positive_counter: Counter[str] = Counter()
    missing_titles: list[str] = []

    for _, row in results.fillna("").iterrows():
        for value, counter in [
            (row.get("mentioned_stocks", ""), stock_counter),
            (row.get("theme_keywords", ""), theme_counter),
            (row.get("risk_keywords", ""), risk_counter),
            (row.get("positive_keywords", ""), positive_counter),
        ]:
            for item in split_list_cell(value):
                if item and item != "未偵測":
                    counter[item] += 1
        if str(row.get("transcript_status", "")) != "ok":
            missing_titles.append(str(row.get("video_title", ""))[:60])

    return {
        "hot_stocks": format_counter(stock_counter, "目前沒有偵測到明確股票。"),
        "themes": format_counter(theme_counter, "目前沒有偵測到明確題材。"),
        "signals": format_counter(positive_counter, "目前沒有偵測到明確偏多或熱度詞。"),
        "risks": format_counter(risk_counter, "目前沒有偵測到明確風險詞。"),
        "missing_data": "、".join(missing_titles[:5]) if missing_titles else "所有已分析影片都有成功取得逐字稿。",
    }


def split_list_cell(value) -> list[str]:
    return [item.strip() for item in str(value or "").split("、") if item.strip()]


def format_counter(counter: Counter[str], empty_text: str) -> str:
    if not counter:
        return empty_text
    return "、".join(f"{item} x{count}" for item, count in counter.most_common(8))
