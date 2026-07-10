from collections import Counter
from datetime import timedelta

import pandas as pd
import streamlit as st

from modules.csv_manager import normalize_stock_id
from modules.data_loader import get_data_path, read_csv_safe
from modules.chip_data import build_capital_rotation_rows, read_chip_cache
from modules.cnyes_openapi import cnyes_openapi_status
from modules.news_analyzer import analyze_news_items, build_news_impact_events, read_news_impact_events, save_news_impact_events
from modules.news_rotation_crosscheck import build_news_rotation_crosscheck
from modules.theme_backtest import build_theme_backtest, read_theme_backtest, summarize_theme_backtest
from modules.news_fetcher import (
    DEFAULT_NEWS_SOURCES,
    ensure_default_news_sources,
    fetch_news_from_sources,
    read_news_items,
    read_news_sources,
    save_news_items,
    save_news_sources,
)
from modules.stock_master import read_stock_master
from modules.ui_components import apply_theme, bullet_card, empty_state, metric_card, render_hero, render_record_card, render_top_nav, section_header


RISK_TERMS = [
    "下修",
    "衰退",
    "虧損",
    "跌",
    "停工",
    "減產",
    "禁令",
    "制裁",
    "關稅",
    "調查",
    "訴訟",
    "匯損",
    "低於預期",
    "保守",
    "出貨降",
]


st.set_page_config(page_title="操盤雷達", layout="wide")
apply_theme()
render_top_nav("操盤雷達")
render_hero(
    "操盤雷達",
    "把公開事件整理成持股必看、觀察追蹤與背景資訊；事件只決定研究優先序，不直接產生買賣指令。",
    "Trading radar",
)


def split_cell(value: object) -> list[str]:
    text = str(value or "").replace(",", "、").replace("，", "、").replace("|", "、")
    return [item.strip() for item in text.split("、") if item.strip() and item.strip() not in {"未偵測", "未評估", "無"}]


def load_stock_id_set(filename: str, holdings: bool = False) -> set[str]:
    data = read_csv_safe(get_data_path(filename))
    if data is None or data.empty or "stock_id" not in data.columns:
        return set()
    work = data.copy()
    if holdings and "shares" in work.columns:
        work["_shares"] = pd.to_numeric(work["shares"], errors="coerce").fillna(0)
        work = work[work["_shares"] > 0].copy()
    if "enabled" in work.columns:
        work = work[work["enabled"].fillna("TRUE").astype(str).str.upper() != "FALSE"].copy()
    return {normalize_stock_id(stock_id) for stock_id in work["stock_id"].fillna("").astype(str) if normalize_stock_id(stock_id)}


def row_stock_ids(row: dict) -> set[str]:
    return {normalize_stock_id(item) for item in split_cell(row.get("mentioned_stock_ids", "")) if normalize_stock_id(item)}


def row_risk_hits(row: dict) -> list[str]:
    existing = [item for item in split_cell(row.get("risk_keywords", "")) if item != "未評估"]
    if existing:
        return existing[:4]
    text = f"{row.get('title', '')} {row.get('summary', '')}"
    return [term for term in RISK_TERMS if term in text][:4]


def stock_labels(row: dict, target_ids: set[str]) -> list[str]:
    labels = []
    raw_labels = split_cell(row.get("mentioned_stocks", ""))
    for label in raw_labels:
        stock_id = normalize_stock_id(label.split(" ", 1)[0])
        if stock_id in target_ids:
            labels.append(label)
    if labels:
        return labels
    return sorted(row_stock_ids(row) & target_ids)


def action_status(ids: set[str], holding_ids: set[str], watch_ids: set[str], risk_hits: list[str]) -> str:
    if ids & holding_ids:
        return "持股必看"
    if ids & watch_ids:
        return "觀察追蹤"
    return "背景資訊"


def next_step_for_status(status: str, risk_hits: list[str]) -> str:
    if status == "持股必看" and risk_hits:
        return "先檢查停損價、部位占比與是否需要降曝險。"
    if status == "持股必看":
        return "確認是否影響既有持股假設，不因新聞直接加碼。"
    if status == "觀察追蹤":
        return "放入觀察，不追價；回個股頁等技術與風控條件確認。"
    return "只作市場背景，沒有持股或觀察名單關聯前先不行動。"


def build_radar_summary(news_flash: pd.DataFrame, holding_ids: set[str], watch_ids: set[str]) -> dict[str, int]:
    if news_flash is None or news_flash.empty:
        return {"market_heat": 0, "holding_related": 0, "watch_related": 0, "risk_events": 0}
    market_heat = 0
    holding_related = 0
    watch_related = 0
    risk_events = 0
    for row in news_flash.fillna("").to_dict("records"):
        ids = row_stock_ids(row)
        themes = split_cell(row.get("theme_keywords", ""))
        risks = row_risk_hits(row)
        if ids or themes:
            market_heat += 1
        if ids & holding_ids:
            holding_related += 1
        if ids & watch_ids:
            watch_related += 1
        if risks:
            risk_events += 1
    return {
        "market_heat": market_heat,
        "holding_related": holding_related,
        "watch_related": watch_related,
        "risk_events": risk_events,
    }


def build_topic_priority_rows(news_flash: pd.DataFrame, holding_ids: set[str], watch_ids: set[str]) -> list[dict]:
    grouped: dict[str, dict] = {}
    if news_flash is None or news_flash.empty:
        return []
    for row in news_flash.fillna("").to_dict("records"):
        ids = row_stock_ids(row)
        themes = split_cell(row.get("theme_keywords", ""))
        if not themes and ids:
            themes = ["個股事件"]
        if not themes:
            continue
        risks = row_risk_hits(row)
        source = str(row.get("source_name", "") or "")
        for theme in themes:
            item = grouped.setdefault(
                theme,
                {
                    "topic": theme,
                    "news_count": 0,
                    "sources": Counter(),
                    "holding_ids": set(),
                    "watch_ids": set(),
                    "risk_hits": Counter(),
                    "latest_title": "",
                },
            )
            item["news_count"] += 1
            if source:
                item["sources"][source] += 1
            item["holding_ids"].update(ids & holding_ids)
            item["watch_ids"].update(ids & watch_ids)
            item["risk_hits"].update(risks)
            if not item["latest_title"]:
                item["latest_title"] = str(row.get("title", "") or "")

    rows = []
    for item in grouped.values():
        holding_count = len(item["holding_ids"])
        watch_count = len(item["watch_ids"])
        risk_count = sum(item["risk_hits"].values())
        source_count = len(item["sources"])
        score = item["news_count"] * 2 + source_count * 4 + holding_count * 18 + watch_count * 10 + risk_count * 8
        status = "持股必看" if holding_count else "觀察追蹤" if watch_count else "背景資訊"
        risks = "、".join(key for key, _ in item["risk_hits"].most_common(4)) or "未偵測"
        rows.append(
            {
                "topic": item["topic"],
                "status": status,
                "score": score,
                "news_count": item["news_count"],
                "source_count": source_count,
                "holding_count": holding_count,
                "watch_count": watch_count,
                "risks": risks,
                "latest_title": item["latest_title"],
            }
        )
    return sorted(rows, key=lambda row: (row["score"], row["holding_count"], row["watch_count"], row["news_count"]), reverse=True)


def build_related_news_cards(news_flash: pd.DataFrame, target_ids: set[str], holding_ids: set[str], watch_ids: set[str], mode: str) -> list[dict]:
    cards = []
    if news_flash is None or news_flash.empty or not target_ids:
        return cards
    for row in news_flash.fillna("").to_dict("records"):
        ids = row_stock_ids(row)
        matched = ids & target_ids
        if not matched:
            continue
        risks = row_risk_hits(row)
        status = action_status(ids, holding_ids, watch_ids, risks)
        if mode == "watch" and status == "持股必看":
            continue
        labels = stock_labels(row, matched)
        score = 80 if status == "持股必看" else 58
        score += min(len(risks) * 6, 18)
        cards.append(
            {
                "title": str(row.get("title", "") or "未命名事件"),
                "subtitle": f"{row.get('source_name') or '未知來源'}｜{str(row.get('published', ''))[:16]}",
                "status": status,
                "score": score,
                "tone": "tone-warn" if status == "持股必看" and risks else "tone-accent" if status == "持股必看" else "tone-muted",
                "bullets": {
                    "原因": f"關聯：{'、'.join(labels) if labels else '未列出'}",
                    "風險": "、".join(risks) if risks else "未偵測明確風險詞",
                    "下一步": next_step_for_status(status, risks),
                },
            }
        )
    return sorted(cards, key=lambda row: row["score"], reverse=True)


def _published_timestamp(value: object) -> pd.Timestamp | None:
    timestamp = pd.to_datetime(value, errors="coerce")
    if pd.isna(timestamp):
        return None
    try:
        if timestamp.tzinfo is not None:
            timestamp = timestamp.tz_convert("Asia/Taipei").tz_localize(None)
    except Exception:
        try:
            timestamp = timestamp.tz_localize(None)
        except Exception:
            pass
    return timestamp


def _format_timestamp(value: pd.Timestamp | None) -> str:
    if value is None or pd.isna(value):
        return "時間未提供"
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(value)[:16]


def _event_expiry(published: pd.Timestamp | None, status: str, risks: list[str]) -> str:
    if published is None or pd.isna(published):
        return "資料不足"
    days = 3 if status == "持股必看" or risks else 2 if status == "觀察追蹤" else 1
    return _format_timestamp(published + timedelta(days=days))


def _event_next_check(status: str, risks: list[str]) -> str:
    if status == "持股必看" and risks:
        return "今天先檢查停損、部位占比與是否需要降曝險。"
    if status == "持股必看":
        return "確認事件是否改變原持股假設，不因事件直接加碼。"
    if status == "風險追蹤":
        return "列為風險背景，等個股關聯或官方資料確認。"
    if status == "觀察追蹤":
        return "回個股頁確認技術分、買點與停損，不因事件追價。"
    return "只作市場背景，沒有持股或觀察名單關聯前不行動。"


def build_event_decision_rows(
    news_flash: pd.DataFrame,
    holding_ids: set[str],
    watch_ids: set[str],
    portfolio_risk=None,
    watch_rank_cache=None,
) -> list[dict]:
    if news_flash is None or news_flash.empty:
        return []

    title_sources: dict[str, set[str]] = {}
    for row in news_flash.fillna("").to_dict("records"):
        title = str(row.get("title", "") or "未命名事件")
        source = str(row.get("source_name", "") or "")
        title_sources.setdefault(title, set())
        if source:
            title_sources[title].add(source)

    rows: list[dict] = []
    for row in news_flash.fillna("").to_dict("records"):
        ids = row_stock_ids(row)
        risks = row_risk_hits(row)
        themes = split_cell(row.get("theme_keywords", ""))
        holding_labels = stock_labels(row, ids & holding_ids)
        watch_labels = stock_labels(row, ids & watch_ids)
        title = str(row.get("title", "") or "未命名事件")
        source_count = max(len(title_sources.get(title, set())), 1)

        if holding_labels:
            status = "持股必看"
        elif risks:
            status = "風險追蹤"
        elif watch_labels:
            status = "觀察追蹤"
        else:
            status = "背景資訊"

        score = 0
        score += 1000 if holding_labels else 0
        score += 300 if risks else 0
        score += source_count * 50
        score += 120 if watch_labels else 0
        score += min(len(themes) * 20, 80)
        score += 30 if ids else 0

        published = _published_timestamp(row.get("published") or row.get("analyzed_at"))
        event_type = themes[0] if themes else "個股事件" if ids else "市場背景"
        rows.append(
            {
                "title": title,
                "event_type": event_type,
                "priority_status": status,
                "priority_score": score,
                "related_holdings": "、".join(holding_labels) if holding_labels else "無",
                "related_watchlist": "、".join(watch_labels) if watch_labels else "無",
                "risk_terms": "、".join(risks) if risks else "未偵測",
                "source_count": source_count,
                "published_at": _format_timestamp(published),
                "expires_at": _event_expiry(published, status, risks),
                "next_check": _event_next_check(status, risks),
                "source_name": str(row.get("source_name", "") or "未知來源"),
                "summary": str(row.get("summary", "") or "僅標題/摘要判讀"),
                "url": str(row.get("url", "") or ""),
                "data_scope": "僅標題/摘要判讀",
            }
        )
    return sorted(rows, key=lambda item: (item["priority_score"], item["source_count"], item["published_at"]), reverse=True)


def build_event_decision_summary(rows: list[dict], news_items: pd.DataFrame) -> dict[str, str | int]:
    statuses = Counter(row.get("priority_status", "") for row in rows)
    theme_count = len({row.get("event_type", "") for row in rows if row.get("event_type") not in {"", "市場背景"}})
    latest_time = "尚未抓取"
    time_candidates = []
    for source in [news_items, pd.DataFrame(rows)]:
        if source is None or source.empty:
            continue
        for column in ["fetched_at", "published_at", "published"]:
            if column in source.columns:
                parsed = pd.to_datetime(source[column], errors="coerce").dropna()
                for value in parsed:
                    normalized = _published_timestamp(value)
                    if normalized is not None:
                        time_candidates.append(normalized)
    if time_candidates:
        latest_time = _format_timestamp(max(time_candidates))
    return {
        "holding_must": statuses.get("持股必看", 0),
        "risk_events": statuses.get("風險追蹤", 0) + sum(1 for row in rows if row.get("risk_terms") != "未偵測"),
        "watch_related": statuses.get("觀察追蹤", 0),
        "theme_spread": theme_count,
        "freshness": latest_time,
    }


def render_event_decision_card(row: dict, tone: str) -> None:
    bullet_card(
        row.get("title", "未命名事件"),
        f"{row.get('priority_status')}｜{row.get('source_name')}｜{row.get('published_at')}",
        {
            "原因": f"持股 {row.get('related_holdings')}；觀察 {row.get('related_watchlist')}；來源 {row.get('source_count')} 個。",
            "風險": f"{row.get('risk_terms')}｜{row.get('data_scope')}",
            "下一步": row.get("next_check", "照既定風控流程追蹤。"),
        },
        badges=[row.get("priority_status", ""), row.get("event_type", ""), f"有效到 {row.get('expires_at')}"],
        score=row.get("priority_score", ""),
        tone=tone,
    )


news_sources = read_news_sources()
news_items = read_news_items()
news_flash = analyze_news_items(news_items)
news_impacts = read_news_impact_events()
if news_impacts.empty and not news_flash.empty:
    news_impacts = build_news_impact_events(news_flash)
holding_ids = load_stock_id_set("holdings.csv", holdings=True)
watch_ids = load_stock_id_set("watchlist.csv")
holdings_df = read_csv_safe(get_data_path("holdings.csv"))
watchlist_df = read_csv_safe(get_data_path("watchlist.csv"))
rotation_rows = build_capital_rotation_rows(read_chip_cache(), read_stock_master(auto_refresh=False), watchlist=watchlist_df, holdings=holdings_df)
summary = build_radar_summary(news_flash, holding_ids, watch_ids)
event_rows = build_event_decision_rows(news_flash, holding_ids, watch_ids)
event_summary = build_event_decision_summary(event_rows, news_items)

top_cols = st.columns([1, 1, 2])
with top_cols[0]:
    limit = st.slider("每來源抓取筆數", 3, 15, 8)
with top_cols[1]:
    st.write("")
    if st.button("更新操盤雷達", type="primary"):
        with st.spinner("正在抓取公開事件..."):
            news_items = fetch_news_from_sources(news_sources, limit_per_source=limit)
            save_news_items(news_items)
            news_flash = analyze_news_items(news_items)
            news_impacts = build_news_impact_events(news_flash)
            save_news_impact_events(news_impacts)
            summary = build_radar_summary(news_flash, holding_ids, watch_ids)
            event_rows = build_event_decision_rows(news_flash, holding_ids, watch_ids)
            event_summary = build_event_decision_summary(event_rows, news_items)
        st.success(f"已更新公開事件 {len(news_items)} 筆。")
        st.rerun()
with top_cols[2]:
    st.write("")
    st.caption("事件只做研究優先序：先看持股風險，再看觀察名單，最後才看市場熱度。")

section_header("今日事件決策台", "先看是否影響持股，再看觀察名單，最後才看題材熱度；研究參考，不構成投資建議。")
radar_cols = st.columns(5)
with radar_cols[0]:
    metric_card("持股必看", str(event_summary["holding_must"]), "先檢查停損與部位", "tone-warn" if event_summary["holding_must"] else "tone-muted")
with radar_cols[1]:
    metric_card("風險事件", str(event_summary["risk_events"]), "僅標題/摘要判讀", "tone-warn" if event_summary["risk_events"] else "tone-muted")
with radar_cols[2]:
    metric_card("觀察關聯", str(event_summary["watch_related"]), "回個股頁確認條件", "tone-accent" if event_summary["watch_related"] else "tone-muted")
with radar_cols[3]:
    metric_card("題材擴散", str(event_summary["theme_spread"]), "同題材事件數", "tone-accent" if event_summary["theme_spread"] else "tone-muted")
with radar_cols[4]:
    metric_card("資料新鮮度", str(event_summary["freshness"]), "公開來源 metadata", "tone-accent" if event_rows else "tone-warn")

section_header("重大新聞雷達", "官方公告與高可信來源優先；分數代表需要確認，不是買賣訊號。")
if news_impacts.empty:
    empty_state("目前沒有重大新聞事件。可按上方「更新操盤雷達」重新抓取與回補。")
else:
    impact_cols = st.columns(2)
    for index, row in enumerate(news_impacts.fillna("").head(8).to_dict("records"), start=1):
        score = row.get("impact_score", "")
        level = str(row.get("impact_level", ""))
        tone = "tone-warn" if level in {"重大", "高"} else "tone-accent"
        with impact_cols[(index - 1) % 2]:
            bullet_card(
                f"#{index} {row.get('title', '未命名重大事件')}",
                f"{row.get('impact_level')}｜{row.get('source_name')}｜{str(row.get('published', ''))[:16]}",
                {
                    "主題": row.get("theme_keywords", "未偵測"),
                    "影響候選": row.get("affected_stocks", "未偵測"),
                    "下一步": row.get("next_check", "只作研究背景，不追新聞。"),
                },
                badges=[row.get("impact_level", ""), row.get("confidence", ""), row.get("included_in_report", "")],
                score=score,
                tone=tone,
            )

section_header("新聞 × 資金交叉驗證", "把重大新聞主題與細產業資金輪動放在一起看；新聞熱不代表可以追價。")
crosscheck_rows = build_news_rotation_crosscheck(news_impacts, rotation_rows=rotation_rows)
if crosscheck_rows.empty:
    empty_state("目前新聞與資金資料不足；請先更新操盤雷達、籌碼快取與市場雷達。")
else:
    cross_cols = st.columns(2)
    priority = {"風險新聞且資金流出": 4, "新聞與資金同步轉強": 3, "新聞熱但資金未跟": 2, "資料不足": 1}
    cross_display = crosscheck_rows.copy()
    cross_display["_priority"] = cross_display["capital_status"].map(priority).fillna(0)
    cross_display = cross_display.sort_values(["_priority", "source_updated_at"], ascending=[False, False]).drop(columns=["_priority"])
    for index, row in enumerate(cross_display.head(8).to_dict("records"), start=1):
        status = str(row.get("capital_status", "資料不足"))
        tone = "tone-warn" if status in {"風險新聞且資金流出", "新聞熱但資金未跟"} else "tone-up" if status == "新聞與資金同步轉強" else "tone-accent"
        with cross_cols[(index - 1) % 2]:
            bullet_card(
                f"#{index} {row.get('topic', '未分類')}",
                status,
                {
                    "新聞狀態": row.get("news_status", "資料不足"),
                    "資金狀態": row.get("rotation_status", "資料不足"),
                    "關聯股票": row.get("affected_stocks", "未偵測"),
                    "下一步": row.get("next_check", "先確認資料。"),
                },
                badges=[row.get("news_status", ""), row.get("rotation_status", ""), str(row.get("source_updated_at", ""))[:10]],
                score=status,
                tone=tone,
            )

section_header("新聞 × 資金 × 股價反應", "把重大新聞事件後 1 / 3 / 5 日族群反應列為檢討資料；樣本不足時不硬編結論。")
backtest_detail = read_theme_backtest()
if backtest_detail.empty:
    backtest_detail, _backtest_status = build_theme_backtest(news_events=news_impacts, write_cache=False)
backtest_summary = summarize_theme_backtest(backtest_detail)
if backtest_summary.empty:
    empty_state("目前沒有可用族群回測資料；請先更新新聞雷達、價格快取與市場雷達。")
else:
    backtest_cols = st.columns(2)
    for index, row in enumerate(backtest_summary.head(6).to_dict("records"), start=1):
        status = str(row.get("status", "資料不足"))
        avg_3d = float(row.get("avg_3d_pct") or 0) if str(row.get("avg_3d_pct", "")).strip() else 0
        tone = "tone-up" if avg_3d > 0 else "tone-warn" if avg_3d < 0 else "tone-accent"
        with backtest_cols[(index - 1) % 2]:
            bullet_card(
                f"#{index} {row.get('topic', '未分類')}",
                f"3日平均 {row.get('avg_3d_pct', '--')}%｜3日勝率 {row.get('win_rate_3d_pct', '--')}%",
                {
                    "樣本": f"事件 {row.get('event_count', 0)} 筆、股票 {row.get('stock_count', 0)} 檔",
                    "1/3/5日": f"{row.get('avg_1d_pct', '--')}% / {row.get('avg_3d_pct', '--')}% / {row.get('avg_5d_pct', '--')}%",
                    "最近事件": row.get("latest_event", "資料不足"),
                    "狀態": status,
                },
                badges=[status, str(row.get("source_updated_at", ""))[:10]],
                score=row.get("win_rate_3d_pct", ""),
                tone=tone,
            )

section_header("細產業資金輪動雷達", "依外資、投信、自營與三大法人買賣超彙總到產業類股；先看資金流向，再回個股確認買點。")
if rotation_rows.empty:
    empty_state("目前沒有足夠籌碼或股票主檔資料可判斷資金輪動；請先更新籌碼快取。")
else:
    rotation_cols = st.columns(2)
    for index, row in enumerate(rotation_rows.head(8).to_dict("records"), start=1):
        status = str(row.get("rotation_status", "資料不足"))
        tone = "tone-up" if status in {"法人同步流入", "投信主導", "外資回補"} else "tone-warn" if status == "資金流出" else "tone-accent"
        with rotation_cols[(index - 1) % 2]:
            bullet_card(
                f"#{index} {row.get('sub_industry') or row.get('industry', '未分類')}",
                status,
                {
                    "大產業 / 題材": f"{row.get('industry', '未分類')} / {row.get('theme_group', '未分類')}",
                    "原因": f"外資 {float(row.get('foreign_net', 0) or 0):,.0f}、投信 {float(row.get('trust_net', 0) or 0):,.0f}、自營 {float(row.get('dealer_net', 0) or 0):,.0f}。",
                    "名單": f"觀察 {row.get('watch_count', 0)} 檔、持股 {row.get('holding_count', 0)} 檔；代表股：{row.get('top_stocks', '資料不足')}",
                    "下一步": row.get("risk_note", "回個股確認買點與停損。"),
                },
                badges=[status, row.get("theme_group", "未分類"), f"買超 {row.get('buy_count', 0)} 檔", f"賣超 {row.get('sell_count', 0)} 檔"],
                score=row.get("rotation_score", ""),
                tone=tone,
            )

section_header("持股影響矩陣", "只列和目前持股有關的事件；先處理風控，不因事件直接加碼。")
holding_event_rows = [row for row in event_rows if row.get("priority_status") == "持股必看"]
if not holding_event_rows:
    empty_state("目前沒有事件直接關聯到持股。")
else:
    holding_cols = st.columns(2)
    for index, row in enumerate(holding_event_rows[:8], start=1):
        with holding_cols[(index - 1) % 2]:
            render_event_decision_card(row, "tone-warn" if row.get("risk_terms") != "未偵測" else "tone-accent")

section_header("觀察候選門檻", "只列 watchlist 相關事件；必須回個股頁確認技術分、買點與停損，不追價。")
watch_event_rows = [row for row in event_rows if row.get("priority_status") == "觀察追蹤"]
if not watch_event_rows:
    empty_state("目前沒有事件直接關聯到觀察名單。")
else:
    watch_cols = st.columns(2)
    for index, row in enumerate(watch_event_rows[:8], start=1):
        with watch_cols[(index - 1) % 2]:
            render_event_decision_card(row, "tone-accent")

section_header("題材優先序", "依持股關聯、風險詞、來源數、觀察名單關聯與題材熱度排序；過期事件降權。")
topic_rows = build_topic_priority_rows(news_flash, holding_ids, watch_ids)
if not topic_rows:
    empty_state("目前沒有可辨識題材；可先更新操盤雷達。")
else:
    topic_cols = st.columns(2)
    for index, item in enumerate(topic_rows[:8], start=1):
        matched_event = next((row for row in event_rows if row.get("event_type") == item["topic"]), {})
        with topic_cols[(index - 1) % 2]:
            bullet_card(
                f"#{index} {item['topic']}",
                item["status"],
                {
                    "原因": f"{item['news_count']} 則、{item['source_count']} 個來源；持股 {item['holding_count']}、觀察 {item['watch_count']}。",
                    "風險": f"{item['risks']}｜僅標題/摘要判讀",
                    "下一步": f"{next_step_for_status(item['status'], [] if item['risks'] == '未偵測' else [item['risks']])} 有效到 {matched_event.get('expires_at', '資料不足')}。",
                },
                badges=[item["status"], f"來源 {item['source_count']}"],
                score=item["score"],
                tone="tone-warn" if item["status"] == "持股必看" and item["risks"] != "未偵測" else "tone-accent" if item["status"] != "背景資訊" else "tone-muted",
            )

with st.expander("後台管理：新聞來源、資料限制與原始候選", expanded=False):
    section_header("資料限制", "避免把標題情緒誤判成投資訊號。")
    notice_cols = st.columns(2)
    with notice_cols[0]:
        render_record_card(
            "目前規則",
            "新聞只做背景資訊與操盤優先序",
            {
                "不做": "利多 / 利空定論、買賣指令、事件分自動加碼",
                "不會": "自動加入觀察名單、影響總分、覆蓋停損規則",
                "仍可用": "快速看到哪些持股與觀察名單被新聞提到",
            },
            badges=["風控優先", "資料不足不硬編"],
        )
    with notice_cols[1]:
        render_record_card(
            "升級條件",
            "未來若要恢復新聞評估",
            {
                "必要條件": "穩定全文來源或可信新聞 API",
                "評估方式": "全文語意、事件類型、公司關聯、時間與來源可信度",
                "目前替代": "技術、籌碼、月營收、交易勝率與停損規則",
            },
            badges=["後續升級"],
        )

    source_tab, raw_tab, candidate_tab = st.tabs(["新聞來源", "原始事件", "抓取狀態"])

    with source_tab:
        api_status = cnyes_openapi_status()
        render_record_card(
            "鉅亨 OpenAPI 狀態",
            api_status.get("status", "未授權"),
            {
                "目前策略": api_status.get("message", "OpenAPI 未授權，使用公開新聞頁與本機資料。"),
                "可參考資料": "新聞、個股新聞、資金流向板塊、三大法人、產業鏈、概念鏈、報價",
                "安全規則": "未設定正式授權金鑰時不呼叫受權限保護端點，不顯示任何 token。",
            },
            badges=["鉅亨", api_status.get("status", "未授權")],
            score=api_status.get("status", "未授權"),
            score_tone="tone-accent" if api_status.get("enabled") else "tone-muted",
        )
        source_actions = st.columns(2)
        with source_actions[0]:
            if st.button("補齊預設新聞來源"):
                news_sources = ensure_default_news_sources(include_existing=True)
                st.success("已補齊預設來源，包含鉅亨網台股新聞。")
                st.rerun()
        with source_actions[1]:
            if st.button("重建預設新聞來源"):
                if save_news_sources(pd.DataFrame(DEFAULT_NEWS_SOURCES)):
                    st.success("已重建預設新聞來源。")
                    st.rerun()
                st.error("重建預設來源失敗。")

        source_cols = st.columns(2)
        for index, row in enumerate(news_sources.fillna("").to_dict("records"), start=1):
            with source_cols[(index - 1) % 2]:
                render_record_card(
                    row.get("source_name", "") or f"來源 #{index}",
                    row.get("source_url", ""),
                    {
                        "類型": row.get("source_type", ""),
                        "分類": row.get("category", ""),
                        "啟用": row.get("enabled", ""),
                        "備註": row.get("note", ""),
                    },
                    badges=[row.get("source_type", ""), row.get("enabled", "")],
                )

    with raw_tab:
        if news_flash.empty:
            empty_state("目前沒有可顯示的公開事件。請先按「更新操盤雷達」。")
        else:
            raw_cols = st.columns(2)
            for index, row in enumerate(news_flash.fillna("").head(30).to_dict("records"), start=1):
                with raw_cols[(index - 1) % 2]:
                    render_record_card(
                        f"#{index} {row.get('title') or '未命名事件'}",
                        f"{row.get('source_name') or '未知來源'}｜{str(row.get('published', ''))[:16]}",
                        {
                            "可能股票": row.get("mentioned_stocks", "未偵測"),
                            "可能題材": row.get("theme_keywords", "未偵測"),
                            "摘要": row.get("summary", ""),
                            "連結": row.get("url", ""),
                        },
                        badges=["中性事件", "不參與評分"],
                        score="事件",
                        score_tone="tone-muted",
                    )

    with candidate_tab:
        if news_items.empty:
            empty_state("尚未抓取新聞候選。")
        else:
            candidate_cols = st.columns(2)
            for index, row in enumerate(news_items.fillna("").head(30).to_dict("records"), start=1):
                with candidate_cols[(index - 1) % 2]:
                    render_record_card(
                        row.get("title", "") or f"候選 #{index}",
                        row.get("source_name", ""),
                        {
                            "時間": row.get("published", ""),
                            "狀態": row.get("fetch_status", ""),
                            "摘要": row.get("summary", ""),
                            "連結": row.get("url", ""),
                        },
                        badges=[row.get("fetch_status", ""), "中性候選"],
                    )
