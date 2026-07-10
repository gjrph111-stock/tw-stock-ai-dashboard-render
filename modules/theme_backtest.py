from __future__ import annotations

import re
from datetime import datetime
from typing import Any

import pandas as pd

from modules.data_loader import fetch_stock_price, get_data_path, read_csv_safe, save_csv_safe
from modules.market_radar import filter_radar_by_theme, read_market_radar_snapshot
from modules.news_analyzer import read_news_impact_events
from modules.news_rotation_crosscheck import TOPIC_ALIASES, build_news_rotation_crosscheck
from modules.stock_master import resolve_stock_name


SUPPORTED_TOPICS = ["記憶體", "AI 伺服器", "PCB / 載板", "光通訊", "晶圓代工", "IC 設計"]

DETAIL_COLUMNS = [
    "event_id",
    "event_date",
    "topic",
    "title",
    "impact_level",
    "impact_score",
    "capital_status",
    "rotation_status",
    "stock_id",
    "stock_name",
    "base_close",
    "return_1d_pct",
    "return_3d_pct",
    "return_5d_pct",
    "volume_change_pct",
    "data_status",
    "source_updated_at",
]

SUMMARY_COLUMNS = [
    "topic",
    "event_count",
    "stock_count",
    "avg_1d_pct",
    "avg_3d_pct",
    "avg_5d_pct",
    "win_rate_1d_pct",
    "win_rate_3d_pct",
    "win_rate_5d_pct",
    "latest_event",
    "status",
    "source_updated_at",
]


def theme_backtest_path() -> Any:
    return get_data_path("theme_backtest_results.csv")


def _empty_detail() -> pd.DataFrame:
    return pd.DataFrame(columns=DETAIL_COLUMNS)


def _empty_summary() -> pd.DataFrame:
    return pd.DataFrame(columns=SUMMARY_COLUMNS)


def _now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _display_pct(value: Any) -> str:
    text = str(value if value is not None else "").strip()
    if not text:
        return "--"
    number = pd.to_numeric(text, errors="coerce")
    if pd.isna(number):
        return "--"
    return f"{float(number):.2f}%"


def _clean_topic(value: Any) -> str:
    text = str(value or "").strip()
    return TOPIC_ALIASES.get(text, text)


def _split_topics(value: Any) -> list[str]:
    text = str(value or "").replace(",", "、").replace("，", "、")
    topics: list[str] = []
    for item in re.split(r"[、/|]", text):
        topic = _clean_topic(item)
        if topic and topic not in {"未偵測", "無"} and topic in SUPPORTED_TOPICS:
            topics.append(topic)
    return list(dict.fromkeys(topics))


def _stock_ids_from_text(value: Any) -> list[str]:
    text = str(value or "")
    ids = re.findall(r"(?<!\d)(\d{4}[A-Z]?)(?!\d)", text)
    return list(dict.fromkeys(ids))


def _stock_ids_for_event(row: pd.Series, topic: str, radar_data: pd.DataFrame | None = None, limit: int = 8) -> list[str]:
    ids = _stock_ids_from_text(row.get("affected_stock_ids", ""))
    ids.extend(_stock_ids_from_text(row.get("affected_stocks", "")))
    if not ids and radar_data is not None and not radar_data.empty:
        themed = filter_radar_by_theme(radar_data, topic)
        if not themed.empty and "stock_id" in themed.columns:
            ids.extend(themed["stock_id"].dropna().astype(str).head(limit).tolist())
    return list(dict.fromkeys(str(item).strip() for item in ids if str(item).strip()))[:limit]


def _event_date(value: Any) -> pd.Timestamp | None:
    timestamp = pd.to_datetime(value, errors="coerce")
    if pd.isna(timestamp):
        return None
    try:
        if timestamp.tzinfo is not None:
            timestamp = timestamp.tz_convert("Asia/Taipei").tz_localize(None)
    except Exception:
        pass
    return pd.Timestamp(timestamp.date())


def _future_close(prices: pd.DataFrame, base_date: pd.Timestamp, calendar_days: int) -> tuple[float | None, float | None]:
    target_date = base_date + pd.Timedelta(days=calendar_days)
    future = prices[prices["date"] >= target_date]
    if future.empty:
        return None, None
    row = future.iloc[0]
    close = pd.to_numeric(row.get("close"), errors="coerce")
    volume = pd.to_numeric(row.get("volume"), errors="coerce")
    return (None if pd.isna(close) else float(close), None if pd.isna(volume) else float(volume))


def _stock_reaction(stock_id: str, event_date: pd.Timestamp) -> dict[str, Any]:
    prices = fetch_stock_price(stock_id, period="6mo", source="auto")
    if prices is None or prices.empty:
        return {"data_status": "資料不足", "source_updated_at": "", "base_close": "", "return_1d_pct": "", "return_3d_pct": "", "return_5d_pct": "", "volume_change_pct": ""}
    data = prices.copy()
    data["date"] = pd.to_datetime(data["date"], errors="coerce").dt.tz_localize(None)
    data = data.dropna(subset=["date", "close"]).sort_values("date").reset_index(drop=True)
    if data.empty:
        return {"data_status": "資料不足", "source_updated_at": "", "base_close": "", "return_1d_pct": "", "return_3d_pct": "", "return_5d_pct": "", "volume_change_pct": ""}
    base_rows = data[data["date"] >= event_date]
    if base_rows.empty:
        return {"data_status": "資料不足", "source_updated_at": str(data["date"].max().date()), "base_close": "", "return_1d_pct": "", "return_3d_pct": "", "return_5d_pct": "", "volume_change_pct": ""}
    base = base_rows.iloc[0]
    base_close = pd.to_numeric(base.get("close"), errors="coerce")
    base_volume = pd.to_numeric(base.get("volume"), errors="coerce")
    if pd.isna(base_close) or float(base_close) <= 0:
        return {"data_status": "資料不足", "source_updated_at": str(data["date"].max().date()), "base_close": "", "return_1d_pct": "", "return_3d_pct": "", "return_5d_pct": "", "volume_change_pct": ""}

    output: dict[str, Any] = {
        "base_close": round(float(base_close), 4),
        "source_updated_at": str(data["date"].max().date()),
    }
    missing = False
    volume_5d = None
    for days in [1, 3, 5]:
        close, volume = _future_close(data, pd.Timestamp(base["date"]), days)
        if close is None:
            output[f"return_{days}d_pct"] = ""
            missing = True
        else:
            output[f"return_{days}d_pct"] = round((close - float(base_close)) / float(base_close) * 100, 2)
        if days == 5:
            volume_5d = volume
    if volume_5d is None or pd.isna(base_volume) or float(base_volume) <= 0:
        output["volume_change_pct"] = ""
    else:
        output["volume_change_pct"] = round((float(volume_5d) - float(base_volume)) / float(base_volume) * 100, 2)
    output["data_status"] = "資料不足" if missing else "ok"
    return output


def build_theme_backtest(
    news_events: pd.DataFrame | None = None,
    radar_data: pd.DataFrame | None = None,
    write_cache: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    news = read_news_impact_events() if news_events is None else news_events.copy()
    if news is None or news.empty:
        return _empty_detail(), {"status": "empty", "message": "尚無重大新聞事件可回測。"}
    radar = read_market_radar_snapshot() if radar_data is None else radar_data.copy()
    crosscheck = build_news_rotation_crosscheck(news_events=news, radar_data=radar)
    cross_lookup = {str(row.get("topic", "")): row for row in crosscheck.fillna("").to_dict("records")} if not crosscheck.empty else {}

    rows: list[dict[str, Any]] = []
    for _, event in news.fillna("").iterrows():
        event_date = _event_date(event.get("published") or event.get("detected_at"))
        if event_date is None:
            continue
        topics = _split_topics(event.get("theme_keywords") or event.get("topic") or event.get("theme"))
        for topic in topics:
            stock_ids = _stock_ids_for_event(event, topic, radar_data=radar)
            if not stock_ids:
                rows.append(
                    {
                        "event_id": event.get("event_id", ""),
                        "event_date": str(event_date.date()),
                        "topic": topic,
                        "title": event.get("title", ""),
                        "impact_level": event.get("impact_level", ""),
                        "impact_score": event.get("impact_score", ""),
                        "capital_status": (cross_lookup.get(topic) or {}).get("capital_status", "資料不足"),
                        "rotation_status": (cross_lookup.get(topic) or {}).get("rotation_status", "資料不足"),
                        "stock_id": "",
                        "stock_name": "",
                        "base_close": "",
                        "return_1d_pct": "",
                        "return_3d_pct": "",
                        "return_5d_pct": "",
                        "volume_change_pct": "",
                        "data_status": "資料不足",
                        "source_updated_at": "",
                    }
                )
                continue
            for stock_id in stock_ids:
                reaction = _stock_reaction(stock_id, event_date)
                rows.append(
                    {
                        "event_id": event.get("event_id", ""),
                        "event_date": str(event_date.date()),
                        "topic": topic,
                        "title": event.get("title", ""),
                        "impact_level": event.get("impact_level", ""),
                        "impact_score": event.get("impact_score", ""),
                        "capital_status": (cross_lookup.get(topic) or {}).get("capital_status", "資料不足"),
                        "rotation_status": (cross_lookup.get(topic) or {}).get("rotation_status", "資料不足"),
                        "stock_id": stock_id,
                        "stock_name": resolve_stock_name(stock_id, stock_id),
                        **reaction,
                    }
                )

    detail = pd.DataFrame(rows, columns=DETAIL_COLUMNS).fillna("") if rows else _empty_detail()
    if write_cache and not detail.empty:
        save_csv_safe(detail, theme_backtest_path())
    ok_count = int((detail.get("data_status", pd.Series(dtype=str)).astype(str) == "ok").sum()) if not detail.empty else 0
    status = "empty" if detail.empty else "ok" if ok_count == len(detail) else "partial"
    return detail, {"status": status, "row_count": int(len(detail)), "ok_count": ok_count, "updated_at": _now_text()}


def read_theme_backtest() -> pd.DataFrame:
    data = read_csv_safe(theme_backtest_path())
    for column in DETAIL_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[DETAIL_COLUMNS].fillna("")


def summarize_theme_backtest(data: pd.DataFrame | None = None) -> pd.DataFrame:
    detail = read_theme_backtest() if data is None else data.copy()
    if detail is None or detail.empty:
        return _empty_summary()
    work = detail.copy().fillna("")
    for column in ["return_1d_pct", "return_3d_pct", "return_5d_pct"]:
        work[column] = pd.to_numeric(work[column], errors="coerce")
    rows: list[dict[str, Any]] = []
    for topic, group in work.groupby("topic", dropna=False):
        clean_topic = str(topic or "").strip()
        if not clean_topic:
            continue
        ok = group[group["data_status"].astype(str) == "ok"].copy()
        latest = str(group["event_date"].astype(str).max() or "")
        rows.append(
            {
                "topic": clean_topic,
                "event_count": int(group["event_id"].replace("", pd.NA).dropna().nunique() or len(group)),
                "stock_count": int(group["stock_id"].replace("", pd.NA).dropna().nunique()),
                "avg_1d_pct": round(float(ok["return_1d_pct"].mean()), 2) if not ok.empty else "",
                "avg_3d_pct": round(float(ok["return_3d_pct"].mean()), 2) if not ok.empty else "",
                "avg_5d_pct": round(float(ok["return_5d_pct"].mean()), 2) if not ok.empty else "",
                "win_rate_1d_pct": round(float((ok["return_1d_pct"] > 0).mean() * 100), 1) if not ok.empty else "",
                "win_rate_3d_pct": round(float((ok["return_3d_pct"] > 0).mean() * 100), 1) if not ok.empty else "",
                "win_rate_5d_pct": round(float((ok["return_5d_pct"] > 0).mean() * 100), 1) if not ok.empty else "",
                "latest_event": latest,
                "status": "ok" if len(ok) == len(group) else "資料不足",
                "source_updated_at": str(group["source_updated_at"].astype(str).max() or ""),
            }
        )
    return pd.DataFrame(rows, columns=SUMMARY_COLUMNS).fillna("")


def format_theme_backtest_reply(limit: int = 5) -> str:
    detail = read_theme_backtest()
    if detail.empty:
        detail, _ = build_theme_backtest(write_cache=True)
    summary = summarize_theme_backtest(detail)
    lines = ["【族群回測中心】"]
    if summary.empty:
        lines.append("目前沒有可用的重大新聞與股價反應資料，請先更新新聞雷達與市場雷達。")
        return "\n".join(lines)
    summary = summary.sort_values(["latest_event", "event_count"], ascending=[False, False])
    for _, row in summary.head(limit).iterrows():
        lines.append(
            f"- {row.get('topic')}：事件 {row.get('event_count')} 筆｜樣本 {row.get('stock_count')} 檔｜"
            f"1/3/5日平均 {_display_pct(row.get('avg_1d_pct'))} / {_display_pct(row.get('avg_3d_pct'))} / {_display_pct(row.get('avg_5d_pct'))}｜"
            f"勝率 {_display_pct(row.get('win_rate_3d_pct'))}｜{row.get('status')}"
        )
    lines.append("提醒：回測只看歷史反應與資料品質，不構成買賣建議。")
    return "\n".join(lines)
