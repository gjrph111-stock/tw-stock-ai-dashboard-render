from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from modules.data_loader import get_data_path, read_csv_safe
from modules.finmind_client import finmind_status
from modules.shioaji_client import get_shioaji_status


def _mtime_text(path: Path) -> str:
    try:
        if not path.exists():
            return ""
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ""


def _latest_date_from_csv(filename: str, date_columns: tuple[str, ...]) -> str:
    data = read_csv_safe(get_data_path(filename))
    if data.empty:
        return ""
    for column in date_columns:
        if column not in data.columns:
            continue
        parsed = pd.to_datetime(data[column], errors="coerce").dropna()
        if not parsed.empty:
            return parsed.max().strftime("%Y-%m-%d")
    return ""


def _row(source: str, status: str, latest_date: str, detail: str, cache_file: str = "") -> dict[str, Any]:
    safe_detail = str(detail or "").replace("token", "憑證").replace("Token", "憑證").replace("TOKEN", "憑證")
    return {
        "source": source,
        "status": status,
        "latest_date": latest_date or "資料不足",
        "detail": safe_detail,
        "cache_file": cache_file,
        "cache_updated_at": _mtime_text(get_data_path(cache_file)) if cache_file else "",
    }


def build_data_source_comparison() -> dict[str, Any]:
    shioaji = get_shioaji_status(check_login=False)
    finmind = finmind_status(check_usage=False)
    price_date = _latest_date_from_csv("full_market_stock_profiles.csv", ("price_date", "updated_at", "date"))
    revenue_date = _latest_date_from_csv("monthly_revenue_cache.csv", ("date", "revenue_month", "updated_at"))
    chip_date = _latest_date_from_csv("chip_cache.csv", ("date", "trade_date", "updated_at"))
    cache_date = _latest_date_from_csv("market_radar_snapshot.csv", ("snapshot_time", "date", "updated_at"))
    rows = [
        _row(
            "Shioaji",
            "可用" if shioaji.get("quote_available") else "待確認",
            price_date,
            str(shioaji.get("message") or shioaji.get("login") or "本機券商行情狀態摘要"),
            "realtime_market_snapshot.json",
        ),
        _row(
            "FinMind",
            str(finmind.get("status", "資料不足")),
            max([item for item in [revenue_date, chip_date] if item] or [""]),
            str(finmind.get("message", "FinMind 憑證未設定時使用既有資料源。")),
            "finmind_derivatives_summary.csv",
        ),
        _row(
            "yfinance",
            "備援",
            price_date,
            "用於美股指數、台股 Yahoo 備援與歷史走勢，不作券商帳務來源。",
            "realtime_market_snapshot.json",
        ),
        _row(
            "cache",
            "已建立" if cache_date or price_date else "缺資料",
            cache_date or price_date,
            "本機 CSV 快取，首頁與助理優先讀取快取摘要，避免即時重掃全市場。",
            "market_radar_snapshot.csv",
        ),
    ]
    return {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "rows": rows}
