from __future__ import annotations

import contextlib
import io
from datetime import datetime
from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe, tw_stock_symbol
from modules.fundamentals import revenue_status_for_stock
from modules.stock_master import lookup_stock, resolve_stock_name

try:
    import yfinance as yf
except Exception:  # pragma: no cover
    yf = None


FINANCIAL_COLUMNS = [
    "updated_at",
    "stock_id",
    "stock_name",
    "eps_ttm",
    "gross_margin_pct",
    "operating_margin_pct",
    "dividend_yield_pct",
    "payout_ratio_pct",
    "free_cashflow",
    "source",
    "source_status",
]


def financial_metrics_path():
    return get_data_path("financial_metrics_cache.csv")


def _num(value: Any, multiplier: float = 1.0) -> Any:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return ""
    return round(float(number) * multiplier, 2)


def _is_etf(stock_id: str) -> bool:
    clean_id = normalize_stock_id(stock_id)
    info = lookup_stock(clean_id) or {}
    return clean_id.startswith("00") or str(info.get("industry", "")).upper() == "ETF" or str(info.get("market", "")).upper() == "ETF"


def _preferred_suffixes(stock_id: str) -> list[str]:
    info = lookup_stock(stock_id) or {}
    market = str(info.get("market", ""))
    if "上櫃" in market:
        return ["TWO", "TW"]
    return ["TW", "TWO"]


def fetch_financial_metrics(stock_id: str) -> dict[str, Any]:
    clean_id = normalize_stock_id(stock_id)
    if not clean_id:
        return {"status": "error", "message": "股票代號空白"}
    stock_name = resolve_stock_name(clean_id, clean_id)
    if _is_etf(clean_id):
        return {
            "status": "not_applicable",
            "row": {
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "stock_id": clean_id,
                "stock_name": stock_name,
                "eps_ttm": "",
                "gross_margin_pct": "",
                "operating_margin_pct": "",
                "dividend_yield_pct": "",
                "payout_ratio_pct": "",
                "free_cashflow": "",
                "source": "ETF 不適用",
                "source_status": "ETF / 指數商品不適用個股財報指標",
            },
            "message": "ETF 不適用個股財報指標。",
        }
    if yf is None:
        return {"status": "error", "message": "缺少 yfinance 套件"}

    last_status = ""
    for suffix in _preferred_suffixes(clean_id):
        try:
            ticker = yf.Ticker(tw_stock_symbol(clean_id, suffix))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                info = ticker.get_info()
            if not isinstance(info, dict) or not info:
                last_status = f"{suffix} 無 info"
                continue
            row = {
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "stock_id": clean_id,
                "stock_name": stock_name,
                "eps_ttm": _num(info.get("trailingEps")),
                "gross_margin_pct": _num(info.get("grossMargins"), 100),
                "operating_margin_pct": _num(info.get("operatingMargins"), 100),
                "dividend_yield_pct": _num(info.get("dividendYield"), 100),
                "payout_ratio_pct": _num(info.get("payoutRatio"), 100),
                "free_cashflow": _num(info.get("freeCashflow")),
                "source": f"yfinance {suffix}",
                "source_status": "ok",
            }
            meaningful = any(str(row.get(key, "")).strip() for key in ["eps_ttm", "gross_margin_pct", "operating_margin_pct", "dividend_yield_pct", "free_cashflow"])
            if meaningful:
                return {"status": "ok", "row": row, "message": "已取得基本面指標。"}
            last_status = f"{suffix} info 無主要財報欄位"
        except Exception as exc:
            last_status = f"{suffix} 抓取失敗：{type(exc).__name__}"
    return {"status": "error", "message": last_status or "抓不到基本面資料"}


def read_financial_metrics() -> pd.DataFrame:
    data = read_csv_safe(financial_metrics_path())
    for column in FINANCIAL_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[FINANCIAL_COLUMNS].fillna("")


def refresh_financial_metrics_for_stocks(stock_ids: list[str]) -> tuple[pd.DataFrame, dict[str, str]]:
    existing = read_financial_metrics()
    rows = [] if existing.empty else existing.to_dict("records")
    by_id = {normalize_stock_id(row.get("stock_id", "")): row for row in rows}
    statuses: dict[str, str] = {}
    for stock_id in stock_ids:
        clean_id = normalize_stock_id(stock_id)
        result = fetch_financial_metrics(clean_id)
        statuses[clean_id] = result.get("message", result.get("status", ""))
        if result.get("row"):
            by_id[clean_id] = result["row"]
    data = pd.DataFrame(by_id.values(), columns=FINANCIAL_COLUMNS)
    save_csv_safe(data, financial_metrics_path())
    return data, statuses


def financial_summary_for_stock(stock_id: str) -> dict[str, Any]:
    clean_id = normalize_stock_id(stock_id)
    cache = read_financial_metrics()
    matched = cache[cache["stock_id"].astype(str) == clean_id] if not cache.empty else pd.DataFrame()
    if matched.empty:
        result = fetch_financial_metrics(clean_id)
        if result.get("row"):
            cache = pd.concat([cache, pd.DataFrame([result["row"]], columns=FINANCIAL_COLUMNS)], ignore_index=True)
            cache = cache.drop_duplicates("stock_id", keep="last")
            save_csv_safe(cache, financial_metrics_path())
            row = result["row"]
        else:
            revenue = revenue_status_for_stock(clean_id)
            return {"status": "資料不足", "tone": "tone-warn", "message": result.get("message", "基本面資料不足"), "revenue": revenue}
    else:
        row = matched.iloc[-1].to_dict()
    revenue = revenue_status_for_stock(clean_id)
    eps = _num(row.get("eps_ttm"))
    gross = _num(row.get("gross_margin_pct"))
    opm = _num(row.get("operating_margin_pct"))
    if revenue.get("status") == "營收轉強" and (eps == "" or float(eps) >= 0):
        status = "基本面偏強"
        tone = "tone-up"
    elif revenue.get("status") == "營收轉弱" or (opm != "" and float(opm) < 0):
        status = "基本面轉弱"
        tone = "tone-warn"
    else:
        status = "基本面觀察"
        tone = "tone-accent"
    return {
        "status": status,
        "tone": tone,
        "message": f"{revenue.get('message', '月營收資料不足')}；EPS {eps if eps != '' else '資料不足'}",
        "revenue": revenue,
        **row,
    }
