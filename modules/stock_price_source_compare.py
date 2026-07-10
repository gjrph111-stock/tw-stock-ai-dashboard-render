from __future__ import annotations

from typing import Callable

import pandas as pd

from modules.data_loader import fetch_stock_price, get_price_cache_path, read_csv_safe


SOURCE_LABELS = {
    "shioaji": "Shioaji",
    "finmind": "FinMind",
    "yfinance": "yfinance",
    "cache": "本機快取",
}


def _latest_date_text(data: pd.DataFrame) -> str:
    if data is None or data.empty or "date" not in data.columns:
        return "資料不足"
    parsed = pd.to_datetime(data["date"], errors="coerce").dropna()
    if parsed.empty:
        return "資料不足"
    return parsed.max().strftime("%Y-%m-%d")


def _latest_close(data: pd.DataFrame):
    if data is None or data.empty or "close" not in data.columns:
        return "--"
    close = pd.to_numeric(data.iloc[-1].get("close"), errors="coerce")
    if pd.isna(close):
        return "--"
    return float(close)


def _read_cache_frame(stock_id: str, period: str) -> pd.DataFrame:
    data = read_csv_safe(get_price_cache_path(stock_id, period))
    if not data.empty:
        data.attrs["source"] = "cache"
        data.attrs["source_status"] = "本機價格快取"
    return data


def describe_price_source(source_key: str, data: pd.DataFrame) -> dict:
    source_status = str((data.attrs or {}).get("source_status", "") if data is not None else "")
    quality_warning = str((data.attrs or {}).get("quality_warning", "") if data is not None else "")
    has_rows = data is not None and not data.empty
    return {
        "來源": SOURCE_LABELS.get(source_key, source_key),
        "狀態": "可用" if has_rows else "無資料",
        "最新日期": _latest_date_text(data),
        "資料筆數": int(len(data)) if data is not None else 0,
        "最後收盤": _latest_close(data),
        "即時合併": "有" if "snapshot" in source_status.lower() else "無",
        "品質提醒": quality_warning or "無",
        "說明": source_status or "尚無來源狀態",
    }


def compare_stock_price_sources(
    stock_id: str,
    period: str = "3mo",
    fetcher: Callable[..., pd.DataFrame] = fetch_stock_price,
) -> list[dict]:
    rows: list[dict] = []
    for source in ["shioaji", "finmind", "yfinance"]:
        try:
            data = fetcher(stock_id, period=period, source=source)
        except Exception as exc:
            data = pd.DataFrame()
            data.attrs["source"] = source
            data.attrs["source_status"] = f"{SOURCE_LABELS[source]} 讀取失敗：{type(exc).__name__}"
        rows.append(describe_price_source(source, data))

    try:
        cache_data = _read_cache_frame(stock_id, period)
    except Exception as exc:
        cache_data = pd.DataFrame()
        cache_data.attrs["source_status"] = f"本機快取讀取失敗：{type(exc).__name__}"
    rows.append(describe_price_source("cache", cache_data))
    return rows
