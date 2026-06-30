from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe

try:
    import requests
except Exception:  # pragma: no cover
    requests = None


MASTER_COLUMNS = ["stock_id", "stock_name", "market", "industry", "source", "updated_at"]
INDUSTRY_MAP = {
    "01": "水泥",
    "02": "食品",
    "03": "塑膠",
    "04": "紡織",
    "05": "電機機械",
    "06": "電器電纜",
    "08": "玻璃陶瓷",
    "10": "鋼鐵",
    "11": "橡膠",
    "12": "汽車",
    "14": "建材營造",
    "15": "航運",
    "16": "觀光",
    "17": "金融保險",
    "18": "貿易百貨",
    "20": "其他",
    "21": "化學",
    "22": "生技醫療",
    "23": "油電燃氣",
    "24": "半導體",
    "25": "電腦及週邊",
    "26": "光電",
    "27": "通信網路",
    "28": "電子零組件",
    "29": "電子通路",
    "30": "資訊服務",
    "31": "其他電子",
    "32": "文化創意",
    "33": "農業科技",
    "34": "電子商務",
}

COMMON_STOCKS: list[dict[str, str]] = [
    {"stock_id": "0050", "stock_name": "元大台灣50", "market": "ETF", "industry": "ETF"},
    {"stock_id": "0056", "stock_name": "元大高股息", "market": "ETF", "industry": "ETF"},
    {"stock_id": "00631L", "stock_name": "元大台灣50正2", "market": "ETF", "industry": "ETF"},
    {"stock_id": "006208", "stock_name": "富邦台50", "market": "ETF", "industry": "ETF"},
    {"stock_id": "00878", "stock_name": "國泰永續高股息", "market": "ETF", "industry": "ETF"},
    {"stock_id": "00919", "stock_name": "群益台灣精選高息", "market": "ETF", "industry": "ETF"},
    {"stock_id": "00929", "stock_name": "復華台灣科技優息", "market": "ETF", "industry": "ETF"},
    {"stock_id": "2330", "stock_name": "台積電", "market": "上市", "industry": "半導體"},
    {"stock_id": "2317", "stock_name": "鴻海", "market": "上市", "industry": "其他電子"},
    {"stock_id": "2382", "stock_name": "廣達", "market": "上市", "industry": "電腦及週邊"},
    {"stock_id": "2454", "stock_name": "聯發科", "market": "上市", "industry": "半導體"},
    {"stock_id": "2303", "stock_name": "聯電", "market": "上市", "industry": "半導體"},
    {"stock_id": "2408", "stock_name": "南亞科", "market": "上市", "industry": "半導體"},
    {"stock_id": "2344", "stock_name": "華邦電", "market": "上市", "industry": "半導體"},
    {"stock_id": "2327", "stock_name": "國巨", "market": "上市", "industry": "電子零組件"},
    {"stock_id": "3105", "stock_name": "穩懋", "market": "上櫃", "industry": "半導體"},
    {"stock_id": "3481", "stock_name": "群創", "market": "上市", "industry": "光電"},
]


def stock_master_path():
    return get_data_path("stock_master.csv")


def now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def request_json(url: str, timeout: int = 18) -> tuple[list[dict[str, Any]], str]:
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
        return [], "API 回傳不是 list"
    except Exception as exc:
        return [], f"抓取失敗：{exc}"


def normalize_master_rows(rows: list[dict[str, Any]], market: str, source: str, code_key: str, name_key: str, short_key: str, industry_key: str) -> list[dict[str, str]]:
    updated = now_text()
    normalized: list[dict[str, str]] = []
    for row in rows:
        stock_id = normalize_stock_id(row.get(code_key, ""))
        stock_name = str(row.get(short_key) or row.get(name_key) or "").strip()
        if not stock_id or not stock_name:
            continue
        industry = str(row.get(industry_key, "")).strip()
        normalized.append(
            {
                "stock_id": stock_id,
                "stock_name": stock_name,
                "market": market,
                "industry": INDUSTRY_MAP.get(industry, industry),
                "source": source,
                "updated_at": updated,
            }
        )
    return normalized


def fetch_twse_listed_master() -> tuple[list[dict[str, str]], str]:
    rows, status = request_json("https://openapi.twse.com.tw/v1/opendata/t187ap03_L")
    if status != "ok":
        return [], status
    return normalize_master_rows(rows, "上市", "TWSE OpenAPI", "公司代號", "公司名稱", "公司簡稱", "產業別"), "ok"


def fetch_tpex_otc_master() -> tuple[list[dict[str, str]], str]:
    rows, status = request_json("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O")
    if status != "ok":
        return [], status
    return normalize_master_rows(rows, "上櫃", "TPEx OpenAPI", "SecuritiesCompanyCode", "CompanyName", "CompanyAbbreviation", "SecuritiesIndustryCode"), "ok"


def local_rows_from_csv_files() -> list[dict[str, str]]:
    updated = now_text()
    output: dict[str, dict[str, str]] = {}
    for filename in ["holdings.csv", "watchlist.csv", "trades.csv", "analyst_mentions.csv"]:
        data = read_csv_safe(get_data_path(filename))
        if data.empty or "stock_id" not in data.columns or "stock_name" not in data.columns:
            continue
        for _, row in data.fillna("").iterrows():
            stock_id = normalize_stock_id(row.get("stock_id", ""))
            stock_name = str(row.get("stock_name", "")).strip()
            if stock_id and stock_name:
                output[stock_id] = {
                    "stock_id": stock_id,
                    "stock_name": stock_name,
                    "market": "",
                    "industry": "",
                    "source": filename,
                    "updated_at": updated,
                }
    return list(output.values())


def fallback_master_rows() -> list[dict[str, str]]:
    updated = now_text()
    rows = []
    for item in COMMON_STOCKS:
        rows.append({**item, "source": "內建常用字典", "updated_at": updated})
    return rows


def combine_master_rows(*row_groups: list[dict[str, str]]) -> pd.DataFrame:
    combined: dict[str, dict[str, str]] = {}
    for rows in row_groups:
        for row in rows:
            stock_id = normalize_stock_id(row.get("stock_id", ""))
            if not stock_id:
                continue
            existing = combined.get(stock_id, {})
            candidate_name = str(row.get("stock_name") or "").strip()
            if not candidate_name or candidate_name == stock_id:
                candidate_name = existing.get("stock_name", stock_id)
            combined[stock_id] = {
                "stock_id": stock_id,
                "stock_name": candidate_name,
                "market": row.get("market") or existing.get("market", ""),
                "industry": row.get("industry") or existing.get("industry", ""),
                "source": row.get("source") or existing.get("source", ""),
                "updated_at": row.get("updated_at") or existing.get("updated_at", ""),
            }
    data = pd.DataFrame(combined.values(), columns=MASTER_COLUMNS)
    if data.empty:
        return pd.DataFrame(columns=MASTER_COLUMNS)
    return data.sort_values("stock_id").reset_index(drop=True)


def refresh_stock_master() -> tuple[pd.DataFrame, dict[str, str]]:
    twse_rows, twse_status = fetch_twse_listed_master()
    tpex_rows, tpex_status = fetch_tpex_otc_master()
    local_rows = local_rows_from_csv_files()
    fallback_rows = fallback_master_rows()
    cached = read_stock_master(auto_refresh=False)
    cached_rows = cached.to_dict("records") if not cached.empty else []

    fresh_rows = twse_rows + tpex_rows
    if fresh_rows:
        data = combine_master_rows(cached_rows, fallback_rows, local_rows, fresh_rows)
        save_csv_safe(data, stock_master_path())
    else:
        data = combine_master_rows(cached_rows, fallback_rows, local_rows)
        if not cached_rows:
            save_csv_safe(data, stock_master_path())

    return data, {"twse": twse_status, "tpex": tpex_status}


def read_stock_master(auto_refresh: bool = True) -> pd.DataFrame:
    data = read_csv_safe(stock_master_path())
    for column in MASTER_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    data = data[MASTER_COLUMNS].fillna("")
    fallback = pd.DataFrame(fallback_master_rows(), columns=MASTER_COLUMNS)
    if not fallback.empty:
        data = combine_master_rows(fallback.to_dict("records"), data.to_dict("records"))
    if data.empty and auto_refresh:
        data, _ = refresh_stock_master()
    return data


def lookup_stock(query: str) -> dict[str, str] | None:
    text = str(query or "").strip()
    if not text:
        return None
    normalized = normalize_stock_id(text)
    data = read_stock_master(auto_refresh=True)
    if data.empty:
        return None
    exact_code = data[data["stock_id"].astype(str) == normalized]
    if not exact_code.empty:
        return exact_code.iloc[0].to_dict()
    exact_name = data[data["stock_name"].astype(str) == text]
    if not exact_name.empty:
        return exact_name.iloc[0].to_dict()
    contains = data[data["stock_name"].astype(str).str.contains(text, case=False, na=False)]
    if not contains.empty:
        return contains.iloc[0].to_dict()
    return None


def resolve_stock_name(stock_id: str, fallback: str = "") -> str:
    found = lookup_stock(stock_id)
    if found:
        return found.get("stock_name", "") or fallback or str(stock_id)
    return fallback or str(stock_id)


def search_stocks(keyword: str = "", limit: int = 80) -> list[dict[str, str]]:
    data = read_stock_master(auto_refresh=True)
    if data.empty:
        return []
    text = str(keyword or "").strip()
    if text:
        normalized = normalize_stock_id(text)
        matched = data[
            data["stock_id"].astype(str).str.contains(normalized, case=False, na=False)
            | data["stock_name"].astype(str).str.contains(text, case=False, na=False)
        ]
    else:
        matched = data
    return matched.head(limit).to_dict("records")


def format_stock_option(row: dict[str, Any]) -> str:
    stock_id = row.get("stock_id", "")
    stock_name = row.get("stock_name", "")
    market = row.get("market", "")
    industry = row.get("industry", "")
    meta = " / ".join(part for part in [market, industry] if part)
    return f"{stock_id} {stock_name}" + (f"｜{meta}" if meta else "")


def parse_stock_option(option: str) -> dict[str, str] | None:
    stock_id = normalize_stock_id(str(option or "").split(" ", 1)[0])
    return lookup_stock(stock_id)
