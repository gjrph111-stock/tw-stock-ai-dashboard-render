from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe
from modules.stock_master import lookup_stock, resolve_stock_name

try:
    import requests
except Exception:  # pragma: no cover
    requests = None


REVENUE_COLUMNS = [
    "stock_id",
    "stock_name",
    "market",
    "revenue_month",
    "revenue",
    "mom_pct",
    "yoy_pct",
    "cumulative_revenue",
    "cumulative_yoy_pct",
    "source",
    "source_status",
    "updated_at",
]

REVENUE_ENDPOINTS = [
    ("上市", "TWSE t187ap05_L", "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"),
    ("上櫃", "TPEx mopsfin_t187ap05_O", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"),
]


def revenue_cache_path():
    return get_data_path("monthly_revenue_cache.csv")


def now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _num(value: Any) -> float:
    number = pd.to_numeric(str(value).replace(",", ""), errors="coerce")
    return 0.0 if pd.isna(number) else float(number)


def _month_text(value: Any) -> str:
    text = str(value or "").strip()
    if len(text) == 5 and text.isdigit():
        year = int(text[:3]) + 1911
        return f"{year}-{text[3:5]}"
    return text


def _fetch_json(url: str, timeout: int = 18) -> tuple[list[dict[str, Any]], str]:
    if requests is None:
        return [], "缺少 requests 套件"
    try:
        response = requests.get(
            url,
            timeout=timeout,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
            },
        )
        response.raise_for_status()
        data = response.json()
        if isinstance(data, list):
            return data, "ok"
        return [], "API 回傳格式不是 list"
    except Exception as exc:
        return [], f"抓取失敗：{exc}"


def _normalize_revenue_rows(rows: list[dict[str, Any]], market: str, source: str, status: str) -> list[dict[str, Any]]:
    updated_at = now_text()
    normalized: list[dict[str, Any]] = []
    for row in rows:
        stock_id = normalize_stock_id(row.get("公司代號", ""))
        if not stock_id:
            continue
        normalized.append(
            {
                "stock_id": stock_id,
                "stock_name": str(row.get("公司名稱") or resolve_stock_name(stock_id, stock_id)).strip(),
                "market": market,
                "revenue_month": _month_text(row.get("資料年月")),
                "revenue": _num(row.get("營業收入-當月營收")),
                "mom_pct": _num(row.get("營業收入-上月比較增減(%)")),
                "yoy_pct": _num(row.get("營業收入-去年同月增減(%)")),
                "cumulative_revenue": _num(row.get("累計營業收入-當月累計營收")),
                "cumulative_yoy_pct": _num(row.get("累計營業收入-前期比較增減(%)")),
                "source": source,
                "source_status": status,
                "updated_at": updated_at,
            }
        )
    return normalized


def _normalize_finmind_revenue_rows(raw: pd.DataFrame, stock_name: str = "", market: str = "", status: str = "") -> list[dict[str, Any]]:
    if raw is None or raw.empty:
        return []
    updated_at = now_text()
    normalized: list[dict[str, Any]] = []
    data = raw.copy().fillna("")
    for _, row in data.iterrows():
        stock_id = normalize_stock_id(row.get("stock_id", ""))
        if not stock_id:
            continue
        year = pd.to_numeric(row.get("revenue_year"), errors="coerce")
        month = pd.to_numeric(row.get("revenue_month"), errors="coerce")
        if pd.notna(year) and pd.notna(month):
            revenue_month = f"{int(year):04d}-{int(month):02d}"
        else:
            parsed = pd.to_datetime(row.get("date"), errors="coerce")
            revenue_month = parsed.strftime("%Y-%m") if pd.notna(parsed) else ""
        normalized.append(
            {
                "stock_id": stock_id,
                "stock_name": str(stock_name or resolve_stock_name(stock_id, stock_id)).strip(),
                "market": market,
                "revenue_month": revenue_month,
                "revenue": _num(row.get("revenue")),
                "mom_pct": "",
                "yoy_pct": "",
                "cumulative_revenue": "",
                "cumulative_yoy_pct": "",
                "source": "FinMind TaiwanStockMonthRevenue",
                "source_status": status,
                "updated_at": updated_at,
            }
        )
    return normalized


def refresh_monthly_revenue() -> tuple[pd.DataFrame, dict[str, str]]:
    all_rows: list[dict[str, Any]] = []
    statuses: dict[str, str] = {}
    for market, source, url in REVENUE_ENDPOINTS:
        rows, status = _fetch_json(url)
        statuses[market] = status
        all_rows.extend(_normalize_revenue_rows(rows, market, source, status))

    data = pd.DataFrame(all_rows, columns=REVENUE_COLUMNS)
    if data.empty:
        cached = read_monthly_revenue(auto_refresh=False)
        return cached, statuses

    data = data.sort_values(["stock_id", "revenue_month"]).drop_duplicates("stock_id", keep="last").reset_index(drop=True)
    save_csv_safe(data, revenue_cache_path())
    return data, statuses


def refresh_monthly_revenue_for_stock(stock_id: str) -> tuple[pd.DataFrame, str]:
    clean_id = normalize_stock_id(stock_id)
    if not clean_id:
        return read_monthly_revenue(auto_refresh=False), "股票代號空白"
    try:
        from modules.finmind_client import fetch_finmind_dataset
    except Exception as exc:
        return read_monthly_revenue(auto_refresh=False), f"FinMind 模組不可用：{type(exc).__name__}"
    raw, status = fetch_finmind_dataset("TaiwanStockMonthRevenue", data_id=clean_id)
    rows = _normalize_finmind_revenue_rows(
        raw,
        stock_name=resolve_stock_name(clean_id, clean_id),
        market=str((lookup_stock(clean_id) or {}).get("market", "")),
        status=status.get("message", status.get("status", "")),
    )
    if not rows:
        return read_monthly_revenue(auto_refresh=False), status.get("message", "FinMind 月營收無資料")
    existing = read_monthly_revenue(auto_refresh=False)
    data = pd.concat([existing, pd.DataFrame(rows, columns=REVENUE_COLUMNS)], ignore_index=True)
    data = data.sort_values(["stock_id", "revenue_month"]).drop_duplicates("stock_id", keep="last").reset_index(drop=True)
    save_csv_safe(data[REVENUE_COLUMNS], revenue_cache_path())
    return data[REVENUE_COLUMNS], status.get("message", "FinMind 月營收已更新")


def read_monthly_revenue(auto_refresh: bool = True) -> pd.DataFrame:
    data = read_csv_safe(revenue_cache_path())
    for column in REVENUE_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    data = data[REVENUE_COLUMNS].fillna("")
    if data.empty and auto_refresh:
        data, _ = refresh_monthly_revenue()
    return data


def revenue_status_for_stock(stock_id: str, allow_finmind: bool = True) -> dict[str, Any]:
    clean_id = normalize_stock_id(stock_id)
    stock = lookup_stock(clean_id)
    if stock and str(stock.get("industry", "")).upper() == "ETF":
        return {"status": "ETF 不適用", "tone": "tone-muted", "message": "ETF 不適用月營收", "yoy_pct": "", "mom_pct": "", "revenue_month": ""}

    data = read_monthly_revenue(auto_refresh=True)
    if data.empty:
        return {"status": "資料不足", "tone": "tone-warn", "message": "尚無月營收快取", "yoy_pct": "", "mom_pct": "", "revenue_month": ""}
    matched = data[data["stock_id"].astype(str) == clean_id]
    if matched.empty:
        if not allow_finmind:
            return {"status": "資料不足", "tone": "tone-warn", "message": "月營收未涵蓋此股票", "yoy_pct": "", "mom_pct": "", "revenue_month": ""}
        data, fallback_status = refresh_monthly_revenue_for_stock(clean_id)
        matched = data[data["stock_id"].astype(str) == clean_id] if not data.empty else pd.DataFrame()
        if matched.empty:
            return {"status": "資料不足", "tone": "tone-warn", "message": f"月營收未涵蓋此股票；{fallback_status}", "yoy_pct": "", "mom_pct": "", "revenue_month": ""}

    row = matched.iloc[-1]
    yoy = _num(row.get("yoy_pct"))
    mom = _num(row.get("mom_pct"))
    if yoy > 10 and mom > 0:
        status = "營收轉強"
        tone = "tone-up"
    elif yoy < -10:
        status = "營收轉弱"
        tone = "tone-warn"
    else:
        status = "營收持平"
        tone = "tone-accent"
    return {
        "status": status,
        "tone": tone,
        "message": f"{row.get('revenue_month', '')} YoY {yoy:.1f}% / MoM {mom:.1f}%",
        "yoy_pct": yoy,
        "mom_pct": mom,
        "revenue_month": row.get("revenue_month", ""),
        "revenue": row.get("revenue", ""),
        "source_status": row.get("source_status", ""),
    }


def revenue_summary_for_stocks(stock_ids: list[str]) -> list[dict[str, Any]]:
    rows = []
    for stock_id in stock_ids:
        clean_id = normalize_stock_id(stock_id)
        status = revenue_status_for_stock(clean_id)
        rows.append({"stock_id": clean_id, "stock_name": resolve_stock_name(clean_id, clean_id), **status})
    return rows
