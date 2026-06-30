from __future__ import annotations

from datetime import date
from uuid import uuid4
from pathlib import Path
from typing import Any

import pandas as pd

from modules.backup_manager import backup_data_file
from modules.csv_manager import normalize_stock_id
from modules.data_loader import fetch_stock_price, get_data_path, read_csv_safe, save_csv_safe
from modules.technical_indicators import add_technical_indicators
from modules.win_rate_filter import summarize_trade_win_rate


TRADE_COLUMNS = ["trade_id", "date", "stock_id", "stock_name", "side", "shares", "price", "fee", "tax", "note"]


def trades_path() -> Path:
    return get_data_path("trades.csv")


def read_trades(init_from_holdings: bool = True) -> pd.DataFrame:
    path = trades_path()
    trades = read_csv_safe(path)
    if (trades.empty or not path.exists()) and init_from_holdings:
        trades = initialize_trades_from_holdings()

    needs_save = "trade_id" not in trades.columns and not trades.empty
    for column in TRADE_COLUMNS:
        if column not in trades.columns:
            trades[column] = ""
    trades = trades[TRADE_COLUMNS].fillna("")
    missing_id = trades["trade_id"].astype(str).str.strip() == ""
    if missing_id.any():
        for idx in trades.index[missing_id]:
            trades.at[idx, "trade_id"] = make_trade_id()
        needs_save = True
    trades["stock_id"] = trades["stock_id"].map(normalize_stock_id)
    trades["shares"] = pd.to_numeric(trades["shares"], errors="coerce").fillna(0).astype(int)
    for column in ["price", "fee", "tax"]:
        trades[column] = pd.to_numeric(trades[column], errors="coerce").fillna(0.0)
    trades["date"] = pd.to_datetime(trades["date"], errors="coerce").dt.date.astype(str)
    if needs_save:
        save_csv_safe(trades, path)
    return trades


def make_trade_id() -> str:
    return f"T{uuid4().hex[:12]}"


def initialize_trades_from_holdings() -> pd.DataFrame:
    holdings = read_csv_safe(get_data_path("holdings.csv"))
    rows: list[dict[str, Any]] = []
    if holdings is not None and not holdings.empty:
        for _, row in holdings.fillna("").iterrows():
            stock_id = normalize_stock_id(row.get("stock_id", ""))
            shares = int(pd.to_numeric(row.get("shares", 0), errors="coerce") or 0)
            price = float(pd.to_numeric(row.get("cost_price", 0), errors="coerce") or 0)
            if stock_id and shares > 0:
                rows.append(
                    {
                        "trade_id": make_trade_id(),
                        "date": date.today().isoformat(),
                        "stock_id": stock_id,
                        "stock_name": str(row.get("stock_name", stock_id)).strip() or stock_id,
                        "side": "買進",
                        "shares": shares,
                        "price": price,
                        "fee": 0,
                        "tax": 0,
                        "note": "初始持股匯入",
                    }
                )
    trades = pd.DataFrame(rows, columns=TRADE_COLUMNS)
    save_csv_safe(trades, trades_path())
    return trades


def append_trade(row: dict[str, Any]) -> tuple[bool, str]:
    trades = read_trades()
    payload = {column: row.get(column, "") for column in TRADE_COLUMNS}
    payload["trade_id"] = payload["trade_id"] or make_trade_id()
    payload["stock_id"] = normalize_stock_id(payload["stock_id"])
    payload["shares"] = int(pd.to_numeric(payload["shares"], errors="coerce") or 0)
    payload["price"] = float(pd.to_numeric(payload["price"], errors="coerce") or 0)
    payload["fee"] = float(pd.to_numeric(payload["fee"], errors="coerce") or 0)
    payload["tax"] = float(pd.to_numeric(payload["tax"], errors="coerce") or 0)

    if not payload["stock_id"] or not payload["stock_name"]:
        return False, "股票代號與名稱不可空白。"
    if payload["side"] not in ["買進", "賣出"]:
        return False, "交易方向必須是買進或賣出。"
    if payload["shares"] <= 0 or payload["price"] <= 0:
        return False, "股數與價格必須大於 0。"

    ok, message = validate_trade_sequence(pd.concat([trades, pd.DataFrame([payload], columns=TRADE_COLUMNS)], ignore_index=True))
    if not ok:
        return False, message

    updated = pd.concat([trades, pd.DataFrame([payload], columns=TRADE_COLUMNS)], ignore_index=True)
    backup_data_file("trades.csv", reason="新增交易前自動備份")
    if save_csv_safe(updated, trades_path()):
        sync_holdings_cache(updated)
        return True, "已新增交易紀錄。"
    return False, "儲存失敗，請確認 trades.csv 沒有被其他程式鎖住。"


def normalize_trade_payload(row: dict[str, Any], existing_trade_id: str | None = None) -> dict[str, Any]:
    payload = {column: row.get(column, "") for column in TRADE_COLUMNS}
    payload["trade_id"] = str(existing_trade_id or payload.get("trade_id") or make_trade_id()).strip()
    payload["stock_id"] = normalize_stock_id(payload["stock_id"])
    payload["stock_name"] = str(payload.get("stock_name", "")).strip()
    payload["side"] = str(payload.get("side", "")).strip()
    payload["date"] = str(payload.get("date", "")).strip()
    payload["shares"] = int(pd.to_numeric(payload["shares"], errors="coerce") or 0)
    payload["price"] = float(pd.to_numeric(payload["price"], errors="coerce") or 0)
    payload["fee"] = float(pd.to_numeric(payload["fee"], errors="coerce") or 0)
    payload["tax"] = float(pd.to_numeric(payload["tax"], errors="coerce") or 0)
    payload["note"] = str(payload.get("note", "")).strip()
    return payload


def validate_trade_payload(payload: dict[str, Any]) -> tuple[bool, str]:
    if not payload["stock_id"] or not payload["stock_name"]:
        return False, "股票代號與名稱不可空白。"
    if payload["side"] not in ["買進", "賣出"]:
        return False, "交易方向必須是買進或賣出。"
    if payload["shares"] <= 0 or payload["price"] <= 0:
        return False, "股數與價格必須大於 0。"
    if pd.isna(pd.to_datetime(payload["date"], errors="coerce")):
        return False, "交易日期格式不正確。"
    return True, ""


def validate_trade_sequence(trades: pd.DataFrame) -> tuple[bool, str]:
    if trades is None or trades.empty:
        return True, ""
    data = trades.copy()
    data["_order"] = range(len(data))
    data["date_dt"] = pd.to_datetime(data["date"], errors="coerce")
    data = data.sort_values(["date_dt", "_order"]).fillna("")
    shares_by_stock: dict[str, int] = {}
    for _, row in data.iterrows():
        stock_id = normalize_stock_id(row.get("stock_id", ""))
        if not stock_id:
            continue
        side = str(row.get("side", "")).strip()
        shares = int(pd.to_numeric(row.get("shares", 0), errors="coerce") or 0)
        current = shares_by_stock.get(stock_id, 0)
        if side == "買進":
            shares_by_stock[stock_id] = current + shares
        elif side == "賣出":
            if shares > current:
                name = str(row.get("stock_name", stock_id)).strip() or stock_id
                return False, f"{name} {stock_id} 的賣出股數超過當時持股，目前排序後只有 {current} 股。"
            shares_by_stock[stock_id] = current - shares
    return True, ""


def update_trade(trade_id: str, payload: dict[str, Any]) -> tuple[bool, str]:
    trades = read_trades()
    trade_id = str(trade_id or "").strip()
    if trades.empty or "trade_id" not in trades.columns:
        return False, "目前沒有可修改的交易紀錄。"
    matched = trades["trade_id"].astype(str) == trade_id
    if not matched.any():
        return False, "找不到指定交易紀錄。"

    normalized = normalize_trade_payload(payload, existing_trade_id=trade_id)
    ok, message = validate_trade_payload(normalized)
    if not ok:
        return False, message

    updated = trades.copy()
    for column, value in normalized.items():
        updated.loc[matched, column] = value
    ok, message = validate_trade_sequence(updated)
    if not ok:
        return False, message
    backup_data_file("trades.csv", reason="修改交易前自動備份")
    if save_csv_safe(updated[TRADE_COLUMNS], trades_path()):
        sync_holdings_cache(updated)
        return True, "已更新交易紀錄。"
    return False, "儲存失敗，請確認 trades.csv 沒有被其他程式鎖住。"


def delete_trade(trade_id: str) -> tuple[bool, str]:
    trades = read_trades()
    trade_id = str(trade_id or "").strip()
    if trades.empty or "trade_id" not in trades.columns:
        return False, "目前沒有可刪除的交易紀錄。"
    matched = trades["trade_id"].astype(str) == trade_id
    if not matched.any():
        return False, "找不到指定交易紀錄。"

    updated = trades.loc[~matched].copy()
    ok, message = validate_trade_sequence(updated)
    if not ok:
        return False, f"刪除後交易順序會不合理：{message}"
    backup_data_file("trades.csv", reason="刪除交易前自動備份")
    if save_csv_safe(updated[TRADE_COLUMNS], trades_path()):
        sync_holdings_cache(updated)
        return True, "已刪除交易紀錄。"
    return False, "刪除失敗，請確認 trades.csv 沒有被其他程式鎖住。"


def build_holdings_from_trades(trades: pd.DataFrame) -> pd.DataFrame:
    state: dict[str, dict[str, Any]] = {}
    realized: dict[str, float] = {}
    if trades is None or trades.empty:
        return pd.DataFrame(columns=["stock_id", "stock_name", "shares", "cost_price", "realized_pl", "note"])

    data = trades.copy()
    data["_order"] = range(len(data))
    data["date_dt"] = pd.to_datetime(data["date"], errors="coerce")
    data = data.sort_values(["date_dt", "_order"]).fillna("")

    for _, row in data.iterrows():
        stock_id = normalize_stock_id(row.get("stock_id", ""))
        if not stock_id:
            continue
        stock_name = str(row.get("stock_name", stock_id)).strip() or stock_id
        side = str(row.get("side", "")).strip()
        shares = int(pd.to_numeric(row.get("shares", 0), errors="coerce") or 0)
        price = float(pd.to_numeric(row.get("price", 0), errors="coerce") or 0)
        fee = float(pd.to_numeric(row.get("fee", 0), errors="coerce") or 0)
        tax = float(pd.to_numeric(row.get("tax", 0), errors="coerce") or 0)
        item = state.setdefault(stock_id, {"stock_id": stock_id, "stock_name": stock_name, "shares": 0, "cost_basis": 0.0})
        item["stock_name"] = stock_name
        realized.setdefault(stock_id, 0.0)
        if side == "買進":
            item["shares"] += shares
            item["cost_basis"] += shares * price + fee + tax
        elif side == "賣出" and item["shares"] > 0:
            sell_shares = min(shares, item["shares"])
            avg_cost = item["cost_basis"] / item["shares"] if item["shares"] else 0
            removed_cost = avg_cost * sell_shares
            realized[stock_id] += sell_shares * price - fee - tax - removed_cost
            item["shares"] -= sell_shares
            item["cost_basis"] -= removed_cost

    rows = []
    for stock_id, item in state.items():
        shares = int(item["shares"])
        if shares <= 0:
            continue
        avg_cost = item["cost_basis"] / shares if shares else 0
        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": item["stock_name"],
                "shares": shares,
                "cost_price": round(avg_cost, 2),
                "realized_pl": round(realized.get(stock_id, 0.0), 2),
                "note": "由 trades.csv 自動計算",
            }
        )
    return pd.DataFrame(rows, columns=["stock_id", "stock_name", "shares", "cost_price", "realized_pl", "note"])


def sync_holdings_cache(trades: pd.DataFrame | None = None) -> pd.DataFrame:
    holdings = build_holdings_from_trades(trades if trades is not None else read_trades())
    save_csv_safe(holdings[["stock_id", "stock_name", "shares", "cost_price", "note"]], get_data_path("holdings.csv"))
    return holdings


def analyze_trade_quality(trades: pd.DataFrame) -> pd.DataFrame:
    if trades is None or trades.empty:
        return pd.DataFrame(columns=["date", "stock_id", "stock_name", "side", "shares", "price", "analysis"])

    rows = []
    for _, trade in trades.tail(30).iterrows():
        stock_id = normalize_stock_id(trade.get("stock_id", ""))
        price = float(pd.to_numeric(trade.get("price", 0), errors="coerce") or 0)
        side = str(trade.get("side", "")).strip()
        notes = []
        if price <= 0:
            rows.append(
                {
                    "date": trade.get("date", ""),
                    "stock_id": stock_id,
                    "stock_name": trade.get("stock_name", stock_id),
                    "side": side,
                    "shares": trade.get("shares", 0),
                    "price": price,
                    "analysis": "成本價為 0，視為初始匯入或資料不足，暫不評估買賣優缺點",
                    "win_rate_deduction": "成本價為 0，無法檢查追高、停損與續抱條件",
                    "win_rate_improvement": "請補正成交價，或標記為初始匯入資料",
                }
            )
            continue
        price_df = fetch_stock_price(stock_id, period="6mo")
        win_rate_review = {"deduction": "股價資料不足", "improvement": "先補足股價資料，再檢討交易品質。"}
        if not price_df.empty:
            indicators = add_technical_indicators(price_df)
            latest = indicators.iloc[-1]
            win_rate_review = summarize_trade_win_rate(trade.to_dict(), indicators)
            ma20 = float(latest.get("ma20", 0) or 0)
            recent_low = float(latest.get("recent_low", 0) or 0)
            latest_close = float(latest.get("close", 0) or 0)
            if side == "買進":
                if ma20 and price > ma20 * 1.08:
                    notes.append("可能追高：買進價明顯高於 MA20")
                if ma20 and price < ma20 and latest_close < ma20:
                    notes.append("買在均線下彎區：需要更嚴格停損")
                if recent_low and price <= recent_low * 1.05:
                    notes.append("低接成功：接近 20 日低點")
            elif side == "賣出":
                if latest_close > price * 1.05:
                    notes.append("賣後反彈：可檢討賣出是否太早")
                if ma20 and price < ma20:
                    notes.append("紀律停損：賣在 MA20 下方")
                if latest_close < price:
                    notes.append("賣出後續跌：風控有效")
        else:
            notes.append("股價資料不足，暫無法評估")

        rows.append(
            {
                "date": trade.get("date", ""),
                "stock_id": stock_id,
                "stock_name": trade.get("stock_name", stock_id),
                "side": side,
                "shares": trade.get("shares", 0),
                "price": price,
                "analysis": "；".join(notes) if notes else "暫無明顯優缺點，持續累積紀錄",
                "win_rate_deduction": win_rate_review.get("deduction", ""),
                "win_rate_improvement": win_rate_review.get("improvement", ""),
            }
        )
    return pd.DataFrame(rows)
