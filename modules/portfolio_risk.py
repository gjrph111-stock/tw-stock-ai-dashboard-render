from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

from modules.asset_classifier import classify_asset
from modules.broker_account import build_unified_holdings, read_broker_positions_cache
from modules.csv_manager import normalize_stock_id
from modules.data_loader import fetch_stock_price
from modules.portfolio_ledger import build_holdings_from_trades, read_trades
from modules.risk_manager import calculate_stop_loss
from modules.stock_master import lookup_stock, resolve_stock_name


CODEX_ROOT = Path(__file__).resolve().parents[2]
PORTFOLIO_JSON_PATH = CODEX_ROOT / "portfolio.json"


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _industry(stock_id: str) -> str:
    info = lookup_stock(stock_id) or {}
    return str(info.get("industry") or info.get("market") or "未分類")


def _latest_close(stock_id: str, fallback: float) -> float:
    try:
        data = fetch_stock_price(stock_id, period="1mo", source="auto")
    except Exception:
        return fallback
    if data.empty:
        return fallback
    return _num(data.iloc[-1].get("close"), fallback)


def _portfolio_synced_at() -> str:
    try:
        payload = json.loads(PORTFOLIO_JSON_PATH.read_text(encoding="utf-8"))
    except Exception:
        return ""
    return str(payload.get("synced_at", "") or "")


def _load_portfolio_json_holdings() -> pd.DataFrame:
    try:
        payload = json.loads(PORTFOLIO_JSON_PATH.read_text(encoding="utf-8"))
    except Exception:
        return pd.DataFrame()
    rows: list[dict[str, Any]] = []
    for item in payload.get("holdings", []) if isinstance(payload, dict) else []:
        stock_id = normalize_stock_id(item.get("symbol") or item.get("stock_id") or item.get("code") or "")
        shares = _num(item.get("shares"))
        if not stock_id or shares <= 0:
            continue
        cost_price = _num(item.get("average_cost") or item.get("avg_cost") or item.get("cost"))
        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": item.get("name") or item.get("stock_name") or resolve_stock_name(stock_id, stock_id),
                "shares": shares,
                "cost_price": cost_price,
                "source": str(payload.get("source", "") or "portfolio.json"),
                "portfolio_synced_at": str(payload.get("synced_at", "") or ""),
                "note": "portfolio.json 同步",
            }
        )
    return pd.DataFrame(rows)


def load_current_holdings_with_source() -> tuple[pd.DataFrame, dict[str, Any]]:
    trades = read_trades(init_from_holdings=False)
    local = build_holdings_from_trades(trades)
    broker = read_broker_positions_cache()
    portfolio = _load_portfolio_json_holdings()
    source = "資料不足"
    synced_at = ""

    if broker is not None and not broker.empty:
        holdings = build_unified_holdings(local, broker)
        source = "永豐庫存快取"
        synced_at = str(broker.get("fetched_at", pd.Series(dtype=str)).max() or "")
    elif not portfolio.empty:
        holdings = portfolio
        source = "portfolio.json"
        synced_at = _portfolio_synced_at()
    else:
        holdings = local
        source = "本機交易紀錄"
    if holdings.empty:
        return pd.DataFrame(), {"source": "資料不足", "synced_at": "", "active_count": 0}
    holdings = holdings.copy()
    holdings["stock_id"] = holdings.get("stock_id", "").map(normalize_stock_id)
    holdings["shares"] = pd.to_numeric(holdings.get("shares", 0), errors="coerce").fillna(0)
    holdings["cost_price"] = pd.to_numeric(holdings.get("cost_price", 0), errors="coerce").fillna(0)
    holdings["holding_source"] = source
    holdings["holding_synced_at"] = synced_at
    active = holdings[holdings["shares"] > 0].reset_index(drop=True)
    return active, {"source": source, "synced_at": synced_at, "active_count": len(active)}


def load_current_holdings() -> pd.DataFrame:
    holdings, _ = load_current_holdings_with_source()
    return holdings


def _risk_status(value_ratio: float, stop_gap_pct: float, pnl_pct: float, cost_price: float, current_price: float) -> tuple[str, str]:
    if current_price and cost_price and current_price < cost_price * 0.92:
        return "風控優先", "低於成本 8% 以上，先檢查停損紀律與部位大小。"
    if stop_gap_pct <= 2:
        return "風控優先", "距離停損 2% 內，避免加碼並檢查是否需要減碼。"
    if value_ratio >= 35:
        return "減碼觀察", "單檔曝險超過 35%，需要控制集中度。"
    if pnl_pct >= 8 and stop_gap_pct > 4:
        return "續抱", "已有成本優勢，使用移動停利保護獲利。"
    return "觀察", "等待技術、量價與籌碼同步確認。"


def build_portfolio_risk_report(holdings: pd.DataFrame | None = None) -> dict[str, Any]:
    if holdings is None:
        data, source_meta = load_current_holdings_with_source()
    else:
        data = holdings.copy()
        source_meta = {
            "source": str(data.get("holding_source", pd.Series(["手動傳入"])).iloc[0] if not data.empty and "holding_source" in data.columns else "手動傳入"),
            "synced_at": str(data.get("holding_synced_at", pd.Series([""])).iloc[0] if not data.empty and "holding_synced_at" in data.columns else ""),
            "active_count": len(data),
        }
    if data is None or data.empty:
        return {
            "status": "資料不足",
            "summary": {"total_value": 0, "risk_count": 0, "top_ratio": 0, "max_loss_at_stop": 0},
            "rows": [],
            "industry_rows": [],
            "savings_summary": {"count": 0, "market_value": 0, "hidden": True},
            "source": source_meta,
        }

    base_rows: list[dict[str, Any]] = []
    savings_count = 0
    savings_value = 0.0
    for _, row in data.fillna("").iterrows():
        stock_id = normalize_stock_id(row.get("stock_id", ""))
        stock_name = str(row.get("stock_name", "") or resolve_stock_name(stock_id, stock_id))
        shares = _num(row.get("shares"))
        cost_price = _num(row.get("cost_price"))
        last_price = _num(row.get("broker_last_price"))
        current_price = _latest_close(stock_id, last_price or cost_price)
        value = shares * current_price
        asset = classify_asset(stock_id, stock_name)
        if asset.get("is_savings"):
            savings_count += 1
            savings_value += value
            continue
        cost_value = shares * cost_price
        pnl = value - cost_value if cost_price else 0.0
        pnl_pct = pnl / cost_value * 100 if cost_value else 0.0
        stop_price = 0.0
        if current_price:
            stop_loss = calculate_stop_loss({"close": current_price, "recent_low": current_price * 0.95, "ma20": current_price * 0.96, "ma60": current_price * 0.92})
            stop_price = _num(stop_loss.get("short_stop")) or current_price * 0.95
        max_loss_at_stop = max(0.0, (current_price - stop_price) * shares) if stop_price else 0.0
        stop_gap_pct = (current_price - stop_price) / current_price * 100 if current_price and stop_price else 0.0
        base_rows.append(
            {
                "stock_id": stock_id,
                "stock_name": stock_name,
                "asset_type": asset.get("asset_type", "active"),
                "asset_label": "金融股" if asset.get("is_financial") else "一般股票",
                "industry": _industry(stock_id),
                "shares": shares,
                "cost_price": cost_price,
                "current_price": current_price,
                "market_value": value,
                "pnl": pnl,
                "pnl_pct": pnl_pct,
                "stop_price": stop_price,
                "stop_gap_pct": stop_gap_pct,
                "max_loss_at_stop": max_loss_at_stop,
            }
        )

    if not base_rows:
        return {
            "status": "無主動操作持股",
            "summary": {"total_value": 0, "risk_count": 0, "top_ratio": 0, "max_loss_at_stop": 0, "industry_count": 0},
            "rows": [],
            "industry_rows": [],
            "savings_summary": {"count": savings_count, "market_value": round(savings_value, 2), "hidden": True},
            "source": source_meta,
        }

    total_value = sum(row["market_value"] for row in base_rows)
    industry_counter: Counter[str] = Counter()
    for row in base_rows:
        value_ratio = row["market_value"] / total_value * 100 if total_value else 0.0
        status, action = _risk_status(value_ratio, row["stop_gap_pct"], row["pnl_pct"], row["cost_price"], row["current_price"])
        row["value_ratio"] = round(value_ratio, 2)
        row["risk_status"] = status
        row["action"] = action
        industry_counter[row["industry"]] += row["market_value"]

    industry_rows = [
        {"industry": industry, "market_value": value, "ratio": round(value / total_value * 100, 2) if total_value else 0.0}
        for industry, value in industry_counter.most_common()
    ]
    risk_count = sum(1 for row in base_rows if row["risk_status"] in {"風控優先", "減碼觀察"})
    top_ratio = max((row["value_ratio"] for row in base_rows), default=0.0)
    max_loss_at_stop = sum(row["max_loss_at_stop"] for row in base_rows)
    status = "風控優先" if any(row["risk_status"] == "風控優先" for row in base_rows) else "留意集中" if top_ratio >= 35 else "正常"
    return {
        "status": status,
        "summary": {
            "total_value": round(total_value, 2),
            "risk_count": risk_count,
            "top_ratio": round(top_ratio, 2),
            "max_loss_at_stop": round(max_loss_at_stop, 2),
            "industry_count": len(industry_rows),
        },
        "rows": sorted(base_rows, key=lambda row: row["market_value"], reverse=True),
        "industry_rows": industry_rows,
        "savings_summary": {"count": savings_count, "market_value": round(savings_value, 2), "hidden": True},
        "source": source_meta,
    }
