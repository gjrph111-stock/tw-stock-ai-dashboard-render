from __future__ import annotations

from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.stock_master import lookup_stock


SAVINGS_MARKET_KEYWORDS = ["ETF", "ETN", "基金"]
FINANCIAL_KEYWORDS = ["金融", "金融保險", "銀行", "保險", "證券", "金控"]
SEMICONDUCTOR_KEYWORDS = ["半導體", "晶圓", "IC", "封測", "記憶體", "電子通路"]
ELECTRONICS_KEYWORDS = ["電子", "電腦", "光電", "通信", "資訊", "零組件", "其他電子"]
BIOTECH_KEYWORDS = ["生技", "醫療", "製藥"]
SHIPPING_KEYWORDS = ["航運", "運輸"]


def _contains_any(text: str, keywords: list[str]) -> str:
    for keyword in keywords:
        if keyword and keyword in text:
            return keyword
    return ""


def classify_asset(stock_id: Any, stock_name: Any = "") -> dict[str, Any]:
    """將商品分成主動操作股票、金融股或儲蓄資產。

    ETF、ETN、基金維持儲蓄資產；金融股要進入分析行列，但保留金融股標籤。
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

    if is_etf:
        asset_type = "savings"
    elif is_financial:
        asset_type = "financial"
    else:
        asset_type = "active"
    if is_etf:
        analysis_category = "ETF / 儲蓄資產"
        category_group = "ETF"
        is_analysis_candidate = False
    elif is_financial:
        analysis_category = "金融股"
        category_group = "金融"
        is_analysis_candidate = True
    else:
        analysis_category = "一般股票"
        if _contains_any(combined, SEMICONDUCTOR_KEYWORDS):
            category_group = "半導體"
        elif _contains_any(combined, ELECTRONICS_KEYWORDS):
            category_group = "電子股"
        elif _contains_any(combined, BIOTECH_KEYWORDS):
            category_group = "生技"
        elif _contains_any(combined, SHIPPING_KEYWORDS):
            category_group = "航運"
        else:
            category_group = industry or "未分類"
        is_analysis_candidate = True

    return {
        "stock_id": clean_id,
        "stock_name": name or master_name or clean_id,
        "asset_type": asset_type,
        "analysis_category": analysis_category,
        "category_group": category_group,
        "is_analysis_candidate": bool(is_analysis_candidate),
        "is_savings": bool(is_etf),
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
