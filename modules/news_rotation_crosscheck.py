from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from modules.market_radar import read_market_radar_snapshot
from modules.news_analyzer import read_news_impact_events
from modules.chip_data import build_capital_rotation_rows, read_chip_cache
from modules.stock_master import read_stock_master


CROSSCHECK_COLUMNS = [
    "topic",
    "news_status",
    "rotation_status",
    "capital_status",
    "affected_stocks",
    "next_check",
    "source_updated_at",
]

TOPIC_ALIASES = {
    "DRAM": "記憶體",
    "NAND": "記憶體",
    "存儲芯片": "記憶體",
    "兆易創新": "記憶體",
    "兆易创新": "記憶體",
    "GigaDevice": "記憶體",
    "PCB": "PCB / 載板",
    "載板": "PCB / 載板",
}


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=CROSSCHECK_COLUMNS)


def _split_topics(value: Any) -> list[str]:
    text = str(value or "").replace(",", "、").replace("，", "、").replace("/", "、")
    topics = []
    for item in text.split("、"):
        clean = item.strip()
        if clean and clean not in {"未偵測", "無"}:
            topics.append(TOPIC_ALIASES.get(clean, clean))
    return list(dict.fromkeys(topics))


def _is_risk_news(rows: pd.DataFrame) -> bool:
    text = " ".join(
        rows.fillna("")
        .astype(str)
        .agg(" ".join, axis=1)
        .tolist()
    )
    return any(keyword in text for keyword in ["風險", "風險提示", "澄清", "崩跌", "重挫", "警示", "價格回落"])


def _major_news_status(rows: pd.DataFrame) -> str:
    levels = set(rows.get("impact_level", pd.Series(dtype=str)).fillna("").astype(str))
    return "重大新聞" if levels & {"高", "中"} or _is_risk_news(rows) else "題材觀察"


def _topic_mask(data: pd.DataFrame, topic: str) -> pd.Series:
    if data is None or data.empty:
        return pd.Series(dtype=bool)
    mask = pd.Series(False, index=data.index)
    for column in ["sub_industry", "theme_group", "industry", "topic"]:
        if column in data.columns:
            mask = mask | data[column].fillna("").astype(str).str.contains(topic, case=False, na=False)
    return mask


def _rotation_for_topic(radar_data: pd.DataFrame, topic: str) -> tuple[str, float | None]:
    if radar_data is None or radar_data.empty:
        return "資料不足", None
    matched = radar_data[_topic_mask(radar_data, topic)]
    if matched.empty:
        return "資料不足", None
    changes = pd.to_numeric(matched.get("change_pct", 0), errors="coerce").dropna()
    if changes.empty:
        return "資料不足", None
    avg_change = float(changes.mean())
    if avg_change >= 0.8:
        return "族群轉強", avg_change
    if avg_change <= -0.8:
        return "族群轉弱", avg_change
    return "震盪觀察", avg_change


def _capital_for_topic(rotation_rows: pd.DataFrame, topic: str) -> tuple[str, float | None]:
    if rotation_rows is None or rotation_rows.empty:
        return "資料不足", None
    matched = rotation_rows[_topic_mask(rotation_rows, topic)]
    if matched.empty:
        return "資料不足", None
    status_text = " ".join(matched.fillna("").astype(str).agg(" ".join, axis=1).tolist())
    amount = None
    for column in ["institutional_net", "net_buy", "foreign_net_buy", "total_net_buy"]:
        if column in matched.columns:
            values = pd.to_numeric(matched[column], errors="coerce").dropna()
            if not values.empty:
                amount = float(values.sum())
                break
    if "資金流出" in status_text or (amount is not None and amount < 0):
        return "資金流出", amount
    if any(keyword in status_text for keyword in ["資金流入", "轉強", "買超"]) or (amount is not None and amount > 0):
        return "資金流入", amount
    return "資料不足", amount


def _capital_status(news_status: str, risk_news: bool, rotation_status: str, capital_status: str) -> str:
    if news_status == "資料不足":
        return "資料不足"
    if risk_news and capital_status == "資金流出":
        return "風險新聞且資金流出"
    if news_status == "重大新聞" and (rotation_status == "族群轉強" or capital_status == "資金流入"):
        return "新聞與資金同步轉強"
    if news_status == "重大新聞":
        return "新聞熱但資金未跟"
    return "資料不足"


def build_news_rotation_crosscheck(
    news_events: pd.DataFrame | None = None,
    radar_data: pd.DataFrame | None = None,
    rotation_rows: pd.DataFrame | None = None,
) -> pd.DataFrame:
    news = read_news_impact_events() if news_events is None else news_events.copy()
    if news is None or news.empty:
        return _empty()

    radar = read_market_radar_snapshot() if radar_data is None else radar_data.copy()
    if rotation_rows is None:
        try:
            rotation = build_capital_rotation_rows(read_chip_cache(), read_stock_master(auto_refresh=False))
        except Exception:
            rotation = pd.DataFrame()
    else:
        rotation = rotation_rows.copy()

    work = news.copy().fillna("")
    topic_rows: list[dict[str, Any]] = []
    for _, row in work.iterrows():
        topics = _split_topics(row.get("theme_keywords") or row.get("topic") or row.get("theme"))
        for topic in topics:
            item = row.to_dict()
            item["topic"] = topic
            topic_rows.append(item)
    if not topic_rows:
        return _empty()

    expanded = pd.DataFrame(topic_rows).fillna("")
    rows: list[dict[str, Any]] = []
    for topic, group in expanded.groupby("topic", dropna=False):
        topic_text = str(topic or "").strip()
        if not topic_text:
            continue
        news_status = _major_news_status(group)
        risk_news = _is_risk_news(group)
        rotation_status, _ = _rotation_for_topic(radar, topic_text)
        capital_flow, _ = _capital_for_topic(rotation, topic_text)
        affected = "、".join(
            dict.fromkeys(
                [
                    item.strip()
                    for text in group.get("affected_stocks", pd.Series(dtype=str)).fillna("").astype(str)
                    for item in text.replace(",", "、").replace("，", "、").split("、")
                    if item.strip()
                ]
            )
        )
        status = _capital_status(news_status, risk_news, rotation_status, capital_flow)
        latest = ""
        if "published" in group.columns:
            latest = str(group["published"].astype(str).max() or "")
        rows.append(
            {
                "topic": topic_text,
                "news_status": news_status,
                "rotation_status": rotation_status,
                "capital_status": status,
                "affected_stocks": affected,
                "next_check": "先看資金是否延續，再檢查個股量價，不追價。" if status != "資料不足" else "資料不足，先補新聞與市場雷達快取。",
                "source_updated_at": latest or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        )
    return pd.DataFrame(rows, columns=CROSSCHECK_COLUMNS).fillna("")
