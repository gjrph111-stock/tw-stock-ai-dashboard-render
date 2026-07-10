from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe
from modules.finmind_client import _token, fetch_finmind_dataset


DERIVATIVE_COLUMNS = [
    "date",
    "category",
    "product_id",
    "product_name",
    "contract_date",
    "close",
    "settlement_price",
    "change_pct",
    "volume",
    "open_interest",
    "institutional_net",
    "vix",
    "trading_session",
    "source",
    "source_status",
]

PRIVATE_FIELD_KEYWORDS = {"token", "chat_id", "broker", "account", "cost", "shares", "portfolio", "pnl"}
SUPPORTED_DATASETS = [
    "TaiwanFutOptDailyInfo",
    "TaiwanFuturesDaily",
    "TaiwanOptionDaily",
    "TaiwanFuturesInstitutionalInvestors",
    "TaiwanOptionInstitutionalInvestors",
    "TaiwanOptionVix",
]


def derivatives_summary_path() -> Path:
    return get_data_path("finmind_derivatives_summary.csv")


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _text(row: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = str(row.get(key, "") or "").strip()
        if value:
            return value
    return ""


def _validate_public_columns(data: pd.DataFrame) -> None:
    columns = {str(column).lower() for column in data.columns}
    for column in columns:
        for keyword in PRIVATE_FIELD_KEYWORDS:
            if keyword in column:
                raise ValueError(f"FinMind 衍生性商品快取不得包含敏感欄位：{column}")


def _finalize(data: pd.DataFrame) -> pd.DataFrame:
    if data is None or data.empty:
        return pd.DataFrame(columns=DERIVATIVE_COLUMNS)
    work = data.copy()
    for column in DERIVATIVE_COLUMNS:
        if column not in work.columns:
            work[column] = ""
    work = work[DERIVATIVE_COLUMNS].fillna("")
    for column in ["close", "settlement_price", "change_pct", "volume", "open_interest", "institutional_net", "vix"]:
        work[column] = pd.to_numeric(work[column], errors="coerce").fillna(0)
    _validate_public_columns(work)
    return work.sort_values(["date", "category", "product_id"], ascending=[False, True, True]).reset_index(drop=True)


def normalize_derivatives_summary(raw_by_dataset: dict[str, pd.DataFrame], status_by_dataset: dict[str, dict[str, Any]] | None = None) -> pd.DataFrame:
    statuses = status_by_dataset or {}
    rows: list[dict[str, Any]] = []
    for dataset, raw in (raw_by_dataset or {}).items():
        if raw is None or raw.empty:
            continue
        source_status = str((statuses.get(dataset) or {}).get("status", "ok"))
        for item in raw.fillna("").to_dict("records"):
            if dataset == "TaiwanFutOptDailyInfo":
                rows.append(
                    {
                        "date": _text(item, "date"),
                        "category": _text(item, "type") or "商品總覽",
                        "product_id": _text(item, "code", "futures_id", "option_id"),
                        "product_name": _text(item, "name"),
                        "source": dataset,
                        "source_status": source_status,
                    }
                )
            elif dataset == "TaiwanFuturesDaily":
                rows.append(
                    {
                        "date": _text(item, "date"),
                        "category": "期貨",
                        "product_id": _text(item, "futures_id"),
                        "contract_date": _text(item, "contract_date"),
                        "close": _num(item.get("close")),
                        "settlement_price": _num(item.get("settlement_price")),
                        "change_pct": _num(item.get("spread_per", item.get("change_pct"))),
                        "volume": _num(item.get("volume")),
                        "open_interest": _num(item.get("open_interest")),
                        "trading_session": _text(item, "trading_session"),
                        "source": dataset,
                        "source_status": source_status,
                    }
                )
            elif dataset == "TaiwanOptionDaily":
                rows.append(
                    {
                        "date": _text(item, "date"),
                        "category": "選擇權",
                        "product_id": _text(item, "option_id", "contract"),
                        "contract_date": _text(item, "contract_date"),
                        "close": _num(item.get("close")),
                        "settlement_price": _num(item.get("settlement_price")),
                        "change_pct": _num(item.get("spread_per", item.get("change_pct"))),
                        "volume": _num(item.get("volume")),
                        "open_interest": _num(item.get("open_interest")),
                        "trading_session": _text(item, "trading_session"),
                        "source": dataset,
                        "source_status": source_status,
                    }
                )
            elif dataset in {"TaiwanFuturesInstitutionalInvestors", "TaiwanOptionInstitutionalInvestors"}:
                buy = _num(item.get("buy", item.get("long_dealer", 0)))
                sell = _num(item.get("sell", item.get("short_dealer", 0)))
                rows.append(
                    {
                        "date": _text(item, "date"),
                        "category": "法人期權",
                        "product_id": _text(item, "futures_id", "option_id", "name", "institutional_investors"),
                        "institutional_net": _num(item.get("net"), buy - sell),
                        "source": dataset,
                        "source_status": source_status,
                    }
                )
            elif dataset == "TaiwanOptionVix":
                rows.append(
                    {
                        "date": _text(item, "date"),
                        "category": "選擇權波動率",
                        "product_id": "VIX",
                        "product_name": "臺指選擇權波動率指數",
                        "vix": _num(item.get("index", item.get("vix", item.get("value")))),
                        "source": dataset,
                        "source_status": source_status,
                    }
                )
    return _finalize(pd.DataFrame(rows))


def read_derivatives_summary() -> pd.DataFrame:
    return _finalize(read_csv_safe(derivatives_summary_path()))


def write_derivatives_summary(data: pd.DataFrame) -> bool:
    work = _finalize(data)
    if work.empty:
        return False
    return save_csv_safe(work, derivatives_summary_path())


def summarize_derivatives(data: pd.DataFrame) -> dict[str, Any]:
    work = _finalize(data)
    if work.empty:
        return {"status": "資料不足", "row_count": 0, "latest_date": "", "futures": {}, "vix": {}, "institutional": {}}
    latest_date = str(work["date"].dropna().astype(str).max() or "")
    futures = work[work["category"] == "期貨"].sort_values("date", ascending=False)
    vix = work[work["category"] == "選擇權波動率"].sort_values("date", ascending=False)
    institutional = work[work["category"] == "法人期權"].copy()
    institutional_net = float(pd.to_numeric(institutional["institutional_net"], errors="coerce").fillna(0).sum()) if not institutional.empty else 0.0
    return {
        "status": "ok",
        "row_count": int(len(work)),
        "latest_date": latest_date,
        "futures": futures.iloc[0].to_dict() if not futures.empty else {},
        "vix": vix.iloc[0].to_dict() if not vix.empty else {},
        "institutional": {"net": institutional_net, "count": int(len(institutional))},
    }


def _default_date_range() -> tuple[str, str]:
    end = date.today()
    start = end - timedelta(days=14)
    return start.isoformat(), end.isoformat()


def build_derivatives_summary(
    write_cache: bool = True,
    fetcher: Callable[..., tuple[pd.DataFrame, dict[str, Any]]] | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    if not _token():
        cached = read_derivatives_summary()
        if not cached.empty:
            return cached, {"status": "cache", "message": "FinMind token 未設定，使用衍生性商品舊快取。", "source": "finmind_derivatives_summary.csv"}
        return pd.DataFrame(columns=DERIVATIVE_COLUMNS), {"status": "not_configured", "message": "FinMind token 未設定，衍生性商品資料不可用。", "source": "FINMIND_API_TOKEN"}

    fetch = fetcher or fetch_finmind_dataset
    start_date, end_date = _default_date_range()
    requests = [
        ("TaiwanFutOptDailyInfo", {}),
        ("TaiwanFuturesDaily", {"data_id": "TX", "start_date": start_date, "end_date": end_date}),
        ("TaiwanOptionDaily", {"data_id": "TXO", "start_date": start_date, "end_date": end_date}),
        ("TaiwanFuturesInstitutionalInvestors", {"data_id": "TX", "start_date": start_date, "end_date": end_date}),
        ("TaiwanOptionInstitutionalInvestors", {"data_id": "TXO", "start_date": start_date, "end_date": end_date}),
        ("TaiwanOptionVix", {"start_date": start_date, "end_date": end_date}),
    ]
    raw_by_dataset: dict[str, pd.DataFrame] = {}
    status_by_dataset: dict[str, dict[str, Any]] = {}
    for dataset, params in requests:
        raw, status = fetch(dataset, **params)
        raw_by_dataset[dataset] = raw
        status_by_dataset[dataset] = status
    data = normalize_derivatives_summary(raw_by_dataset, status_by_dataset)
    if data.empty:
        cached = read_derivatives_summary()
        if not cached.empty:
            return cached, {"status": "cache", "message": "FinMind 衍生性商品即時更新失敗，保留舊快取。", "source": "finmind_derivatives_summary.csv"}
        return data, {"status": "empty", "message": "FinMind 衍生性商品資料不可用。", "source": "FinMind"}
    if write_cache:
        write_derivatives_summary(data)
    ok_count = sum(1 for status in status_by_dataset.values() if status.get("status") == "ok")
    return data, {"status": "ok", "message": f"FinMind 衍生性商品摘要已更新，成功來源 {ok_count}/{len(requests)}。", "source": "FinMind"}
