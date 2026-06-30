from __future__ import annotations

from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.stock_master import lookup_stock


SAVINGS_MARKET_KEYWORDS = ["ETF", "ETN", "基金"]
FINANCIAL_KEYWORDS = ["金融", "金融保險", "銀行", "保險", "證券", "金控"]


def _contains_any(text: str, keywords: list[str]) -> str:
    for keyword in keywords:
        if keyword and keyword in text:
            return keyword
    return ""


def classify_asset(stock_id: Any, stock_name: Any = "") -> dict[str, Any]:
    """將商品分成主動操作股票或儲蓄資產。

    ETF、ETN、基金與金融股視為儲蓄資產，不進入風控、助理與交易建議。
    """
    clean_id = normalize_stock_id(stock_id)
    name = str(stock_name or "").strip()
    info = lookup_stock(clean_id) if clean_id else {}
    market = str((info or {}).get("market") or "").strip()
    industry = str((info or {}).get("industry") or "").strip()
    master_name = str((info or {}).get("stock_name") or "").strip()
    combined = f"{clean_id} {name} {master_name} {market} {industry}"
    market_text = f"{market} {industry}"

    is_etf = clean_id.startswith("00") or bool(_contains_any(market_text, SAVINGS_MARKET_KEYWORDS))
    is_financial = clean_id.startswith("28") or bool(_contains_any(combined, FINANCIAL_KEYWORDS))

    if is_financial:
        reason = "金融保險類股"
    elif is_etf:
        reason = "ETF / 指數商品"
    else:
        reason = ""

    return {
        "stock_id": clean_id,
        "stock_name": name or master_name or clean_id,
        "asset_type": "savings" if is_etf or is_financial else "active",
        "is_savings": bool(is_etf or is_financial),
        "is_etf": bool(is_etf),
        "is_financial": bool(is_financial),
        "reason": reason,
        "market": market,
        "industry": industry,
    }


def is_savings_asset(stock_id: Any, stock_name: Any = "") -> bool:
    return classify_asset(stock_id, stock_name).get("is_savings", False)


def filter_active_rows(data: pd.DataFrame | None, id_col: str = "stock_id", name_col: str = "stock_name") -> pd.DataFrame:
    if data is None or data.empty or id_col not in data.columns:
        return pd.DataFrame() if data is None else data.copy()
    rows = []
    for _, row in data.fillna("").iterrows():
        stock_id = row.get(id_col, "")
        stock_name = row.get(name_col, "") if name_col in data.columns else ""
        if not is_savings_asset(stock_id, stock_name):
            rows.append(row)
    return pd.DataFrame(rows, columns=data.columns).reset_index(drop=True) if rows else data.iloc[0:0].copy()
