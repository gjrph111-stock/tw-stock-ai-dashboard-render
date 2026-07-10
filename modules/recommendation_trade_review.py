from __future__ import annotations

from typing import Any

import pandas as pd

from modules.portfolio_ledger import read_trades
from modules.watchlist_recommendation_effectiveness import read_recommendation_history


REVIEW_COLUMNS = [
    "generated_date",
    "stock_id",
    "stock_name",
    "price_bucket",
    "recommendation_type",
    "ai_score",
    "first_trade_date",
    "first_trade_price",
    "trade_status",
    "days_to_trade",
    "latest_close",
    "followup_status",
    "followup_note",
]


def _normalize_date(value: Any) -> pd.Timestamp | None:
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.normalize()


def _price_number(value: Any) -> float:
    import re

    text = str(value or "").replace(",", "")
    match = re.search(r"[0-9]+(?:\.[0-9]+)?", text)
    if not match:
        return 0.0
    number = pd.to_numeric(match.group(0), errors="coerce")
    return 0.0 if pd.isna(number) else float(number)


def _latest_close_after(stock_id: str, entry_date: pd.Timestamp, price_data_map: dict[str, pd.DataFrame] | None) -> float:
    if not price_data_map or stock_id not in price_data_map:
        return 0.0
    prices = price_data_map.get(stock_id)
    if prices is None or prices.empty:
        return 0.0
    work = prices.copy()
    work["date_dt"] = pd.to_datetime(work.get("date"), errors="coerce")
    close_col = "close" if "close" in work.columns else "Close" if "Close" in work.columns else ""
    if not close_col:
        return 0.0
    work[close_col] = pd.to_numeric(work[close_col], errors="coerce")
    work = work[(work["date_dt"].dt.normalize() >= entry_date.normalize()) & work[close_col].notna()].sort_values("date_dt")
    if work.empty:
        return 0.0
    return float(work.iloc[-1][close_col])


def _followup_status(rec: pd.Series, latest_close: float) -> tuple[str, str]:
    if latest_close <= 0:
        return "待追蹤", "尚無推薦後價格資料。"
    take_profit = _price_number(rec.get("take_profit_zone") or rec.get("take_profit") or rec.get("resistance"))
    stop_loss = _price_number(rec.get("stop_loss_zone") or rec.get("stop_loss") or rec.get("short_stop"))
    if take_profit > 0 and latest_close >= take_profit:
        return "達停利", f"最新收盤 {latest_close:g} 已達停利參考 {take_profit:g}。"
    if stop_loss > 0 and latest_close <= stop_loss:
        return "跌破停損", f"最新收盤 {latest_close:g} 已低於停損參考 {stop_loss:g}。"
    return "進場後追蹤中", f"最新收盤 {latest_close:g}，尚未觸及停利或停損。"


def build_recommendation_trade_review(
    history: pd.DataFrame | None = None,
    trades: pd.DataFrame | None = None,
    *,
    price_data_map: dict[str, pd.DataFrame] | None = None,
) -> dict[str, Any]:
    recommendations = read_recommendation_history() if history is None else history.copy()
    trade_data = read_trades(init_from_holdings=False) if trades is None else trades.copy()
    if recommendations is None or recommendations.empty:
        return {"status": "empty", "matched_count": 0, "rows": pd.DataFrame(columns=REVIEW_COLUMNS), "message": "尚無推薦快照可檢討。"}
    if trade_data is None or trade_data.empty:
        rows = _base_rows(recommendations)
        rows["trade_status"] = "推薦後未進場"
        return {"status": "no_trade", "matched_count": 0, "rows": rows, "message": "尚無交易紀錄可串接。"}

    trades_work = trade_data.copy().fillna("")
    trades_work["stock_id"] = trades_work["stock_id"].astype(str).str.strip()
    trades_work["date_dt"] = pd.to_datetime(trades_work.get("date"), errors="coerce")
    trades_work["price"] = pd.to_numeric(trades_work.get("price"), errors="coerce")
    trades_work = trades_work[trades_work.get("side", "").astype(str).str.contains("買", na=False)].dropna(subset=["date_dt"])

    rows: list[dict[str, Any]] = []
    for _, rec in recommendations.fillna("").iterrows():
        stock_id = str(rec.get("stock_id", "")).strip()
        generated = _normalize_date(rec.get("generated_date") or rec.get("generated_at"))
        base = {
            "generated_date": str(rec.get("generated_date") or "")[:10],
            "stock_id": stock_id,
            "stock_name": str(rec.get("stock_name", "") or ""),
            "price_bucket": str(rec.get("price_bucket", "") or ""),
            "recommendation_type": str(rec.get("recommendation_type", "") or ""),
            "ai_score": rec.get("ai_score", ""),
            "first_trade_date": "",
            "first_trade_price": "",
            "trade_status": "推薦後未進場",
            "days_to_trade": "",
            "latest_close": "",
            "followup_status": "",
            "followup_note": "",
        }
        if generated is None or not stock_id:
            rows.append(base)
            continue
        matched = trades_work[(trades_work["stock_id"] == stock_id) & (trades_work["date_dt"].dt.normalize() >= generated)].sort_values("date_dt")
        if not matched.empty:
            first = matched.iloc[0]
            days = int((first["date_dt"].normalize() - generated).days)
            latest_close = _latest_close_after(stock_id, first["date_dt"], price_data_map)
            followup_status, followup_note = _followup_status(rec, latest_close)
            base.update(
                {
                    "first_trade_date": first["date_dt"].strftime("%Y-%m-%d"),
                    "first_trade_price": first.get("price", ""),
                    "trade_status": "推薦後有進場",
                    "days_to_trade": days,
                    "latest_close": latest_close if latest_close > 0 else "",
                    "followup_status": followup_status,
                    "followup_note": followup_note,
                }
            )
        rows.append(base)
    result = pd.DataFrame(rows, columns=REVIEW_COLUMNS).fillna("")
    matched_count = int((result["trade_status"] == "推薦後有進場").sum()) if not result.empty else 0
    return {
        "status": "ok" if matched_count else "no_match",
        "matched_count": matched_count,
        "rows": result,
        "message": f"推薦與交易紀錄已串接，推薦後進場 {matched_count}/{len(result)} 筆。",
    }


def summarize_red_light_recommendations(history: pd.DataFrame | None = None) -> dict[str, Any]:
    recommendations = read_recommendation_history() if history is None else history.copy()
    if recommendations is None or recommendations.empty:
        return {
            "status": "empty",
            "total_count": 0,
            "red_count": 0,
            "top_reasons": [],
            "top_chip_labels": [],
            "message": "尚無推薦快照可檢討紅燈來源。",
        }

    data = recommendations.copy().fillna("")
    total_count = len(data)
    if "risk_light" not in data.columns:
        data["risk_light"] = ""
    red_rows = data[data["risk_light"].astype(str).str.contains("紅燈", na=False)].copy()
    if red_rows.empty:
        return {
            "status": "empty",
            "total_count": total_count,
            "red_count": 0,
            "top_reasons": [],
            "top_chip_labels": [],
            "message": "目前推薦快照沒有紅燈候選。",
        }

    reason_col = red_rows.get("red_light_category", pd.Series([""] * len(red_rows), index=red_rows.index))
    chip_col = red_rows.get("chip_signal_label", pd.Series([""] * len(red_rows), index=red_rows.index))
    reasons = reason_col.astype(str).str.strip().replace("", "未分類").value_counts().head(5)
    chip_labels = chip_col.astype(str).str.strip().replace("", "未分類").value_counts().head(5)
    return {
        "status": "ok",
        "total_count": total_count,
        "red_count": int(len(red_rows)),
        "top_reasons": [{"reason": str(reason), "count": int(count)} for reason, count in reasons.items()],
        "top_chip_labels": [{"label": str(label), "count": int(count)} for label, count in chip_labels.items()],
        "message": f"紅燈推薦 {len(red_rows)}/{total_count} 筆；優先檢討紅燈原因與籌碼燈號。",
    }


def _base_rows(recommendations: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for _, rec in recommendations.fillna("").iterrows():
        rows.append(
            {
                "generated_date": str(rec.get("generated_date") or "")[:10],
                "stock_id": str(rec.get("stock_id", "") or ""),
                "stock_name": str(rec.get("stock_name", "") or ""),
                "price_bucket": str(rec.get("price_bucket", "") or ""),
                "recommendation_type": str(rec.get("recommendation_type", "") or ""),
                "ai_score": rec.get("ai_score", ""),
                "first_trade_date": "",
                "first_trade_price": "",
                "trade_status": "",
                "days_to_trade": "",
                "latest_close": "",
                "followup_status": "",
                "followup_note": "",
            }
        )
    return pd.DataFrame(rows, columns=REVIEW_COLUMNS).fillna("")
