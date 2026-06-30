from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
import re

import pandas as pd

from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe
from modules.news_fetcher import NEWS_ITEM_COLUMNS, read_news_items
from modules.stock_master import resolve_stock_name
from modules.video_analyzer import (
    POSITIVE_KEYWORDS,
    RISK_KEYWORDS,
    THEME_KEYWORDS,
    build_stock_dictionary,
    extract_keywords,
    split_list_cell,
)


NEWS_ANALYSIS_COLUMNS = [
    "analyzed_at",
    "source_name",
    "published",
    "title",
    "summary",
    "url",
    "mentioned_stocks",
    "mentioned_stock_ids",
    "theme_keywords",
    "risk_keywords",
    "positive_keywords",
    "analysis_note",
]

EVENT_RADAR_COLUMNS = [
    "stock_id",
    "stock_name",
    "event_score",
    "mention_count",
    "source_count",
    "sources",
    "themes",
    "risk_keywords",
    "positive_keywords",
    "latest_published",
    "latest_title",
    "latest_url",
    "radar_status",
    "risk_notes",
    "updated_at",
]

EXTRA_THEME_KEYWORDS = [
    "AI",
    "AI PC",
    "CoWoS",
    "HBM",
    "PCB",
    "ABF",
    "玻纖布",
    "機器人",
    "電動車",
    "低軌衛星",
    "電源",
    "散熱",
    "矽光子",
    "記憶體",
    "DRAM",
    "NAND",
    "半導體",
    "晶圓代工",
    "封測",
    "被動元件",
    "金融",
    "航運",
    "軍工",
    "能源",
    "重電",
    "利率",
    "匯率",
    "關稅",
    "戰爭",
]

EXTRA_RISK_KEYWORDS = [
    "下修",
    "衰退",
    "禁令",
    "制裁",
    "戰爭",
    "跌破",
    "虧損",
    "減產",
    "砍單",
    "違約",
    "匯損",
    "關稅",
    "調查",
    "罰款",
    "降評",
    "賣壓",
]

EXTRA_POSITIVE_KEYWORDS = [
    "創高",
    "轉強",
    "擴產",
    "接單",
    "上修",
    "成長",
    "旺季",
    "受惠",
    "利多",
    "買超",
    "復甦",
]

GENERIC_SHORT_STOCK_NAMES = {
    "世界",
    "冠軍",
    "大同",
    "大立",
    "大成",
    "大量",
    "中華",
    "東元",
    "華新",
    "南亞",
    "第一",
    "統一",
}

SAFE_SHORT_STOCK_IDS = {
    "2330",
    "2317",
    "2303",
    "2382",
    "2327",
    "3481",
    "2409",
    "2356",
    "2357",
    "2603",
    "2609",
    "2615",
    "2881",
    "2882",
    "2408",
    "2344",
    "9910",
}


def now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def news_analysis_path():
    return get_data_path("news_analysis_results.csv")


def event_radar_path():
    return get_data_path("news_event_radar.csv")


def analyze_news_items(news_items: pd.DataFrame | None = None) -> pd.DataFrame:
    data = read_news_items() if news_items is None else news_items.copy()
    if data.empty:
        return pd.DataFrame(columns=NEWS_ANALYSIS_COLUMNS)
    for column in NEWS_ITEM_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    ok_items = data[data["fetch_status"].astype(str).str.lower().eq("ok")].copy()
    if ok_items.empty:
        return pd.DataFrame(columns=NEWS_ANALYSIS_COLUMNS)

    stock_dictionary = build_stock_dictionary()
    theme_candidates = sorted(set(THEME_KEYWORDS + EXTRA_THEME_KEYWORDS), key=len, reverse=True)
    rows: list[dict[str, str]] = []
    for _, item in ok_items.fillna("").iterrows():
        title = str(item.get("title", "") or "")
        summary = str(item.get("summary", "") or "")
        text = f"{title} {summary}".strip()
        mentions = extract_news_stock_mentions(text, stock_dictionary)
        themes = extract_keywords(text, theme_candidates)
        mentioned_stocks = "、".join(f"{row['stock_id']} {row['stock_name']}" for row in mentions)
        mentioned_ids = "、".join(row["stock_id"] for row in mentions)
        if mentioned_ids:
            note = "已辨識明確股票；僅作中性快訊，不參與評分。"
        elif themes:
            note = "未辨識明確股票；僅列出可能題材，不自動加入觀察名單。"
        else:
            note = "未辨識股票或題材，保留新聞候選。"
        rows.append(
            {
                "analyzed_at": now_text(),
                "source_name": str(item.get("source_name", "") or ""),
                "published": str(item.get("published", "") or ""),
                "title": title,
                "summary": summary,
                "url": str(item.get("url", "") or ""),
                "mentioned_stocks": mentioned_stocks or "未偵測",
                "mentioned_stock_ids": mentioned_ids,
                "theme_keywords": "、".join(themes) or "未偵測",
                "risk_keywords": "未評估",
                "positive_keywords": "未評估",
                "analysis_note": note,
            }
        )
    return pd.DataFrame(rows, columns=NEWS_ANALYSIS_COLUMNS)


def build_event_radar(news_analysis: pd.DataFrame | None = None) -> pd.DataFrame:
    data = read_news_analysis_results() if news_analysis is None else news_analysis.copy()
    if data.empty or "mentioned_stock_ids" not in data.columns:
        return pd.DataFrame(columns=EVENT_RADAR_COLUMNS)

    grouped: dict[str, dict] = defaultdict(
        lambda: {
            "mention_count": 0,
            "sources": Counter(),
            "themes": Counter(),
            "risks": Counter(),
            "positives": Counter(),
            "latest_published": "",
            "latest_title": "",
            "latest_url": "",
        }
    )

    for _, row in data.fillna("").iterrows():
        stock_ids = split_list_cell(row.get("mentioned_stock_ids", ""))
        if not stock_ids:
            continue
        source = str(row.get("source_name", "") or "")
        published = str(row.get("published", "") or "")
        title = str(row.get("title", "") or "")
        url = str(row.get("url", "") or "")
        themes = [item for item in split_list_cell(row.get("theme_keywords", "")) if item != "未偵測"]
        risks = [item for item in split_list_cell(row.get("risk_keywords", "")) if item != "未偵測"]
        positives = [item for item in split_list_cell(row.get("positive_keywords", "")) if item != "未偵測"]

        for stock_id in stock_ids:
            item = grouped[stock_id]
            item["mention_count"] += 1
            if source:
                item["sources"][source] += 1
            item["themes"].update(themes)
            item["risks"].update(risks)
            item["positives"].update(positives)
            if is_newer(published, item["latest_published"]):
                item["latest_published"] = published
                item["latest_title"] = title
                item["latest_url"] = url

    rows: list[dict[str, str | int | float]] = []
    updated_at = now_text()
    for stock_id, item in grouped.items():
        stock_name = resolve_stock_name(stock_id, stock_id)
        risk_count = sum(item["risks"].values())
        positive_count = sum(item["positives"].values())
        theme_count = len(item["themes"])
        source_count = len(item["sources"])
        mention_count = int(item["mention_count"])
        event_score = calculate_event_score(mention_count, source_count, theme_count, positive_count, risk_count)
        if risk_count >= 3:
            status = "⚠️ 風險升高"
        elif event_score >= 28:
            status = "🔥 題材升溫"
        else:
            status = "👀 題材觀察"
        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": stock_name,
                "event_score": event_score,
                "mention_count": mention_count,
                "source_count": source_count,
                "sources": format_counter(item["sources"]),
                "themes": format_counter(item["themes"]),
                "risk_keywords": format_counter(item["risks"]) or "未偵測",
                "positive_keywords": format_counter(item["positives"]) or "未偵測",
                "latest_published": item["latest_published"],
                "latest_title": item["latest_title"],
                "latest_url": item["latest_url"],
                "radar_status": status,
                "risk_notes": "、".join(list(item["risks"].keys())[:5]) if item["risks"] else "無",
                "updated_at": updated_at,
            }
        )

    radar = pd.DataFrame(rows, columns=EVENT_RADAR_COLUMNS)
    if radar.empty:
        return radar
    radar["event_score"] = pd.to_numeric(radar["event_score"], errors="coerce").fillna(0)
    return radar.sort_values(["event_score", "mention_count"], ascending=False).reset_index(drop=True)


def calculate_event_score(mention_count: int, source_count: int, theme_count: int, positive_count: int, risk_count: int) -> int:
    # 新聞目前只保留中性快訊；未讀全文時不做分數、方向或風險扣分。
    return 0


def extract_news_stock_mentions(text: str, stock_dictionary: dict[str, str]) -> list[dict[str, str]]:
    source = str(text or "")
    found: dict[str, str] = {}
    for stock_id, stock_name in stock_dictionary.items():
        clean_id = str(stock_id or "").strip()
        clean_name = str(stock_name or "").strip()
        if not clean_id or not clean_name:
            continue
        code_match = bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(clean_id)}(?![A-Za-z0-9])", source))
        name_match = clean_name in source and is_safe_news_stock_name(clean_id, clean_name, code_match)
        if code_match or name_match:
            found[clean_id] = clean_name

    aliases = {
        "台積": "2330",
        "TSMC": "2330",
        "鴻海": "2317",
        "聯發": "2454",
        "發哥": "2454",
        "聯電": "2303",
        "南亞科": "2408",
        "華邦電": "2344",
        "國巨": "2327",
        "廣達": "2382",
        "緯創": "3231",
        "群創": "3481",
        "友達": "2409",
        "長榮航": "2618",
        "元大台灣50正2": "00631L",
        "台灣50正2": "00631L",
        "0050正2": "00631L",
        "元大台灣50": "0050",
    }
    for alias, stock_id in aliases.items():
        if alias in source and stock_id in stock_dictionary:
            found[stock_id] = stock_dictionary[stock_id]
    return [{"stock_id": stock_id, "stock_name": name} for stock_id, name in sorted(found.items())]


def is_safe_news_stock_name(stock_id: str, stock_name: str, code_match: bool) -> bool:
    if code_match:
        return True
    if stock_name in GENERIC_SHORT_STOCK_NAMES:
        return False
    if len(stock_name) <= 2 and stock_id not in SAFE_SHORT_STOCK_IDS:
        return False
    return True


def is_newer(candidate: str, current: str) -> bool:
    if not current:
        return True
    candidate_dt = pd.to_datetime(candidate, errors="coerce", utc=True)
    current_dt = pd.to_datetime(current, errors="coerce", utc=True)
    if pd.notna(candidate_dt) and pd.notna(current_dt):
        return candidate_dt > current_dt
    return str(candidate) > str(current)


def format_counter(counter: Counter) -> str:
    return "、".join(f"{item} x{count}" for item, count in counter.most_common(6))


def save_news_analysis_results(df: pd.DataFrame, path=None) -> bool:
    data = df.copy() if df is not None else pd.DataFrame(columns=NEWS_ANALYSIS_COLUMNS)
    for column in NEWS_ANALYSIS_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return save_csv_safe(data[NEWS_ANALYSIS_COLUMNS], path or news_analysis_path())


def read_news_analysis_results(path=None) -> pd.DataFrame:
    data = read_csv_safe(path or news_analysis_path())
    for column in NEWS_ANALYSIS_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[NEWS_ANALYSIS_COLUMNS].fillna("")


def save_news_event_radar(df: pd.DataFrame, path=None) -> bool:
    data = df.copy() if df is not None else pd.DataFrame(columns=EVENT_RADAR_COLUMNS)
    for column in EVENT_RADAR_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return save_csv_safe(data[EVENT_RADAR_COLUMNS], path or event_radar_path())


def read_news_event_radar(path=None) -> pd.DataFrame:
    data = read_csv_safe(path or event_radar_path())
    for column in EVENT_RADAR_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[EVENT_RADAR_COLUMNS].fillna("")


def refresh_news_event_pipeline(sources: pd.DataFrame | None = None, limit_per_source: int = 8) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    from modules.news_fetcher import fetch_news_from_sources, save_news_items

    items = fetch_news_from_sources(sources, limit_per_source=limit_per_source)
    save_news_items(items)
    analysis = analyze_news_items(items)
    save_news_analysis_results(analysis)
    radar = build_event_radar(analysis)
    save_news_event_radar(radar)
    return items, analysis, radar


def event_score_frame(radar: pd.DataFrame | None = None) -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "stock_id",
            "stock_name",
            "event_score",
            "analyst_score",
            "mentioned_analysts",
            "themes",
            "bullish_count",
            "neutral_count",
            "bearish_count",
            "risk_notes",
        ]
    )


def extract_watchlist_rows_from_events(radar: pd.DataFrame, min_score: int = 24) -> list[dict[str, str]]:
    return []


def build_event_report(radar: pd.DataFrame, analysis: pd.DataFrame) -> dict[str, str]:
    if radar is None or radar.empty:
        return {
            "hot_stocks": "目前沒有辨識到明確股票事件。",
            "themes": summarize_analysis_counter(analysis, "theme_keywords", "目前沒有明確題材。"),
            "risks": summarize_analysis_counter(analysis, "risk_keywords", "目前沒有明確風險詞。"),
            "gaps": summarize_gap_news(analysis),
        }
    hot = "、".join(
        f"{row.get('stock_name')}({row.get('stock_id')}) {int(float(row.get('event_score', 0) or 0))}分"
        for _, row in radar.head(8).iterrows()
    )
    return {
        "hot_stocks": hot,
        "themes": summarize_analysis_counter(analysis, "theme_keywords", "目前沒有明確題材。"),
        "risks": summarize_analysis_counter(analysis, "risk_keywords", "目前沒有明確風險詞。"),
        "gaps": summarize_gap_news(analysis),
    }


def build_topic_impact_cards(analysis: pd.DataFrame, radar: pd.DataFrame | None = None) -> list[dict[str, str]]:
    if analysis is None or analysis.empty:
        return []

    grouped: dict[str, dict] = defaultdict(
        lambda: {
            "news_count": 0,
            "sources": Counter(),
            "stocks": Counter(),
            "risks": Counter(),
            "positives": Counter(),
            "latest_title": "",
            "latest_url": "",
            "latest_published": "",
        }
    )
    topicless_stock_rows: list[pd.Series] = []

    for _, row in analysis.fillna("").iterrows():
        themes = [item for item in split_list_cell(row.get("theme_keywords", "")) if item != "未偵測"]
        if not themes and str(row.get("mentioned_stock_ids", "")).strip():
            topicless_stock_rows.append(row)
            themes = ["個股事件"]
        if not themes:
            continue

        source = str(row.get("source_name", "") or "")
        stocks = [item for item in split_list_cell(row.get("mentioned_stocks", "")) if item != "未偵測"]
        risks = [item for item in split_list_cell(row.get("risk_keywords", "")) if item != "未偵測"]
        positives = [item for item in split_list_cell(row.get("positive_keywords", "")) if item != "未偵測"]
        title = str(row.get("title", "") or "")
        url = str(row.get("url", "") or "")
        published = str(row.get("published", "") or "")

        for theme in themes:
            item = grouped[theme]
            item["news_count"] += 1
            if source:
                item["sources"][source] += 1
            item["stocks"].update(stocks)
            item["risks"].update(risks)
            item["positives"].update(positives)
            if is_newer(published, item["latest_published"]):
                item["latest_title"] = title
                item["latest_url"] = url
                item["latest_published"] = published

    cards: list[dict[str, str]] = []
    for theme, item in grouped.items():
        risk_count = sum(item["risks"].values())
        status = "⚠️ 風險升高" if risk_count >= 2 else "🔥 題材升溫" if item["news_count"] >= 2 else "👀 題材觀察"
        cards.append(
            {
                "topic": theme,
                "news_count": str(item["news_count"]),
                "source_count": str(len(item["sources"])),
                "sources": format_counter(item["sources"]) or "未偵測",
                "related_stocks": format_counter(item["stocks"]) or "沒有明確股票",
                "positive_keywords": format_counter(item["positives"]) or "未偵測",
                "risk_keywords": format_counter(item["risks"]) or "未偵測",
                "latest_title": item["latest_title"],
                "latest_url": item["latest_url"],
                "impact_note": build_topic_impact_note(theme, item),
                "impact_status": status,
                "latest_published": item["latest_published"],
            }
        )

    return sorted(cards, key=lambda row: (int(row["news_count"]), int(row["source_count"])), reverse=True)


def build_stock_impact_cards(radar: pd.DataFrame, watchlist: pd.DataFrame | None = None) -> list[dict[str, str]]:
    if radar is None or radar.empty:
        return []
    data = radar.copy()
    data["event_score_num"] = pd.to_numeric(data.get("event_score", 0), errors="coerce").fillna(0)
    watch_ids: set[str] = set()
    if watchlist is not None and not watchlist.empty and "stock_id" in watchlist.columns:
        watch_ids = set(watchlist["stock_id"].fillna("").astype(str).str.strip())

    cards: list[dict[str, str]] = []
    for _, row in data.sort_values(["event_score_num", "mention_count"], ascending=False).fillna("").iterrows():
        stock_id = str(row.get("stock_id", "") or "")
        risk_keywords = str(row.get("risk_keywords", "") or "")
        technical_gate = "技術分仍需回個股頁確認；新聞事件不直接當買進訊號。"
        if risk_keywords and risk_keywords not in {"未偵測", "無"}:
            action_note = "先檢查風險與停損，不追新聞熱度。"
        elif float(row.get("event_score_num", 0) or 0) >= 24:
            action_note = "可列入觀察名單，但需等技術分與停損條件確認。"
        else:
            action_note = "維持題材觀察，暫不因單則新聞加碼。"
        cards.append(
            {
                "stock_id": stock_id,
                "stock_name": str(row.get("stock_name", "") or stock_id),
                "event_score": str(row.get("event_score", "")),
                "mention_count": str(row.get("mention_count", "")),
                "source_count": str(row.get("source_count", "")),
                "sources": str(row.get("sources", "") or "未偵測"),
                "themes": str(row.get("themes", "") or "未偵測"),
                "risk_keywords": risk_keywords or "未偵測",
                "positive_keywords": str(row.get("positive_keywords", "") or "未偵測"),
                "latest_title": str(row.get("latest_title", "") or ""),
                "latest_url": str(row.get("latest_url", "") or ""),
                "radar_status": str(row.get("radar_status", "") or "👀 題材觀察"),
                "watchlist_status": "已在觀察名單" if stock_id in watch_ids else "尚未加入觀察名單",
                "impact_note": f"{action_note} {technical_gate}",
            }
        )
    return cards


def build_topic_impact_note(theme: str, item: dict) -> str:
    stocks = list(item["stocks"].keys())
    risks = list(item["risks"].keys())
    positives = list(item["positives"].keys())
    parts = [f"{theme} 相關新聞 {item['news_count']} 則"]
    if stocks:
        parts.append(f"可能影響：{'、'.join(stocks[:6])}")
    else:
        parts.append("目前只形成題材熱度，尚未辨識明確股票")
    if positives:
        parts.append(f"正向詞：{'、'.join(positives[:4])}")
    if risks:
        parts.append(f"風險詞：{'、'.join(risks[:4])}")
    return "；".join(parts) + "。"


def summarize_analysis_counter(df: pd.DataFrame, column: str, empty_text: str) -> str:
    counter: Counter[str] = Counter()
    if df is not None and not df.empty and column in df.columns:
        for value in df[column].fillna("").astype(str):
            for item in split_list_cell(value):
                if item and item != "未偵測":
                    counter[item] += 1
    if not counter:
        return empty_text
    return "、".join(f"{item} x{count}" for item, count in counter.most_common(8))


def summarize_gap_news(df: pd.DataFrame) -> str:
    if df is None or df.empty:
        return "尚無新聞分析結果。"
    no_stock = df[df.get("mentioned_stock_ids", "").fillna("").astype(str).str.strip().eq("")]
    if no_stock.empty:
        return "所有已分析新聞都有明確股票。"
    titles = [str(title)[:42] for title in no_stock["title"].fillna("").astype(str).head(6)]
    return "、".join(titles) if titles else "沒有可列出的資料缺口。"
