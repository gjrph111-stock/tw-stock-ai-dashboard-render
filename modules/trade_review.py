from __future__ import annotations

from typing import Any

import pandas as pd

from modules.portfolio_ledger import read_trades
from modules.trade_performance import (
    build_integrated_trade_diagnosis,
    build_trade_logic_cards,
    build_trade_period_stats,
    calculate_trade_win_rate,
)


def build_trade_review_summary(trades: pd.DataFrame | None = None, start_date: str = "2026-04-01") -> dict[str, Any]:
    data = read_trades(init_from_holdings=False) if trades is None else trades.copy()
    if data is None or data.empty:
        return {
            "trade_count": 0,
            "勝率": "資料不足",
            "win_rate": 0,
            "status": "尚無交易紀錄",
            "cards": [],
            "next_actions": ["先匯入或新增交易紀錄，再建立檢討摘要。"],
        }
    data = _normalize_trade_columns(data)

    win = calculate_trade_win_rate(data, start_date=start_date)
    diagnosis = build_integrated_trade_diagnosis(data, start_date=start_date)
    logic_cards = build_trade_logic_cards(data, start_date=start_date)
    period_cards = build_trade_period_stats(data, start_date=start_date)
    win_rate = float(win.get("win_rate", 0) or 0)
    status = "紀律穩定" if win_rate >= 55 else "需檢討" if win.get("valid_count", 0) else "樣本不足"

    cards: list[dict[str, Any]] = []
    cards.extend(diagnosis[:3])
    cards.extend(logic_cards[:2])
    cards.extend(period_cards[:2])

    next_actions = _build_next_actions(status, win, cards)
    return {
        "trade_count": int(len(data)),
        "勝率": f"{win_rate:.1f}%",
        "win_rate": win_rate,
        "valid_count": int(win.get("valid_count", 0) or 0),
        "profit_loss_ratio": win.get("profit_loss_ratio", 0),
        "status": status,
        "cards": cards,
        "next_actions": next_actions,
    }


def _build_next_actions(status: str, win: dict[str, Any], cards: list[dict[str, Any]]) -> list[str]:
    actions: list[str] = []
    if status == "需檢討":
        actions.append("先檢查最近虧損交易是否有追高、沒停損或部位過大。")
    if float(win.get("profit_loss_ratio", 0) or 0) < 1:
        actions.append("盈虧比低於 1 時，下一筆交易需先寫出停損與目標價。")
    if cards:
        first = cards[0]
        suggestion = first.get("suggestion") or first.get("next_step") or first.get("detail")
        if suggestion:
            actions.append(str(suggestion))
    if not actions:
        actions.append("維持每筆交易記錄買進理由、停損、目標價與事後結果。")
    return actions[:4]


def _normalize_trade_columns(data: pd.DataFrame) -> pd.DataFrame:
    work = data.copy()
    defaults = {
        "trade_id": "",
        "date": "",
        "stock_id": "",
        "stock_name": "",
        "side": "",
        "shares": 0,
        "price": 0,
        "fee": 0,
        "tax": 0,
        "note": "",
    }
    for column, default in defaults.items():
        if column not in work.columns:
            work[column] = default
    return work
