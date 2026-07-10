from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Callable

import pandas as pd
import plotly.graph_objects as go

from modules.csv_manager import normalize_stock_id
from modules.data_loader import fetch_stock_price, get_data_path, read_csv_safe, save_csv_safe
from modules.asset_classifier import classify_asset
from modules.portfolio_ledger import read_trades
from modules.trade_performance import build_closed_trade_results
from modules.ui_components import dark_plotly_layout


PNL_START_DATE = "2026-04-01"
DAILY_PNL_COLUMNS = [
    "as_of_date",
    "start_date",
    "realized_pnl",
    "unrealized_pnl",
    "total_pnl",
    "capital_base",
    "total_pnl_pct",
    "trade_count",
    "source_status",
    "updated_at",
]


def portfolio_daily_pnl_path() -> Path:
    return get_data_path("portfolio_daily_pnl.csv")


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _month_range(start_date: str, end_date: str) -> list[str]:
    start = pd.to_datetime(start_date, errors="coerce")
    end = pd.to_datetime(end_date, errors="coerce")
    if pd.isna(start) or pd.isna(end):
        return []
    return pd.period_range(start=start, end=end, freq="M").astype(str).tolist()


def _latest_price_for_summary(stock_id: str, fallback: float = 0.0) -> float:
    try:
        price_df = fetch_stock_price(stock_id, period="1mo")
        if not price_df.empty:
            latest = pd.to_numeric(price_df.iloc[-1].get("close"), errors="coerce")
            if not pd.isna(latest):
                return float(latest)
    except Exception:
        pass
    return float(fallback or 0)


def _default_end_date() -> str:
    return date.today().isoformat()


def build_period_pnl_summary(
    trades: pd.DataFrame | None,
    holdings: pd.DataFrame | None,
    start_date: str = PNL_START_DATE,
    end_date: str | None = None,
    price_provider: Callable[[str, float], float] | None = None,
) -> pd.DataFrame:
    """建立 4 月起月損益摘要，結束日預設使用今日。

    已實現損益沿用交易檢討的配對結果；未實現損益用剩餘買進 lot 與最新價估算。
    """
    clean_end = end_date or _default_end_date()
    months = _month_range(start_date, clean_end)
    rows = {
        month: {
            "month": month,
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
            "total_pnl": 0.0,
            "capital_base": 0.0,
            "total_pnl_pct": 0.0,
            "trade_count": 0,
        }
        for month in months
    }
    if trades is None or trades.empty:
        return pd.DataFrame(list(rows.values()))

    data = trades.copy()
    data["date_dt"] = pd.to_datetime(data.get("date"), errors="coerce")
    data = data.dropna(subset=["date_dt"]).sort_values(["date_dt"]).copy()
    start_ts = pd.to_datetime(start_date)
    end_ts = pd.to_datetime(clean_end)
    period_data = data[(data["date_dt"] >= start_ts) & (data["date_dt"] <= end_ts)].copy()
    if not period_data.empty:
        period_data["month"] = period_data["date_dt"].dt.strftime("%Y-%m")
        for month, count in period_data.groupby("month").size().items():
            if month in rows:
                rows[month]["trade_count"] = int(count)

    closed = build_closed_trade_results(data, start_date=start_date)
    if not closed.empty:
        closed["date_dt"] = pd.to_datetime(closed.get("date"), errors="coerce")
        closed = closed[(closed["date_dt"] >= start_ts) & (closed["date_dt"] <= end_ts)].copy()
        closed["month"] = closed["date_dt"].dt.strftime("%Y-%m")
        for month, group in closed.groupby("month"):
            if month not in rows:
                continue
            rows[month]["realized_pnl"] = float(pd.to_numeric(group.get("pnl", 0), errors="coerce").fillna(0).sum())
            rows[month]["capital_base"] += float(pd.to_numeric(group.get("cost", 0), errors="coerce").fillna(0).sum())

    holding_lookup: dict[str, pd.Series] = {}
    if holdings is not None and not holdings.empty:
        for _, row in holdings.fillna("").iterrows():
            stock_id = normalize_stock_id(row.get("stock_id", ""))
            if stock_id:
                holding_lookup[stock_id] = row

    lots: dict[str, list[dict[str, Any]]] = {}
    for _, row in data.iterrows():
        stock_id = normalize_stock_id(row.get("stock_id", ""))
        if not stock_id:
            continue
        side = str(row.get("side", "")).strip()
        shares = int(pd.to_numeric(row.get("shares", 0), errors="coerce") or 0)
        price = _num(row.get("price"))
        fee = _num(row.get("fee"))
        tax = _num(row.get("tax"))
        if shares <= 0 or price <= 0:
            continue
        book = lots.setdefault(stock_id, [])
        if side == "買進":
            month = row["date_dt"].strftime("%Y-%m")
            book.append({"shares": shares, "cost": shares * price + fee + tax, "month": month})
        elif side == "賣出":
            remaining = shares
            while remaining > 0 and book:
                lot = book[0]
                take = min(int(lot["shares"]), remaining)
                ratio = take / float(lot["shares"]) if lot["shares"] else 0
                lot["cost"] -= lot["cost"] * ratio
                lot["shares"] -= take
                remaining -= take
                if lot["shares"] <= 0:
                    book.pop(0)

    price_lookup = price_provider or _latest_price_for_summary
    for stock_id, book in lots.items():
        if not book:
            continue
        fallback_row = holding_lookup.get(stock_id)
        fallback_price = 0.0
        if fallback_row is not None:
            fallback_price = _num(fallback_row.get("broker_last_price") or fallback_row.get("last_price") or fallback_row.get("cost_price"))
        current_price = float(price_lookup(stock_id, fallback_price) or 0)
        for lot in book:
            month = str(lot.get("month", ""))
            if month not in rows:
                continue
            shares = float(lot.get("shares", 0) or 0)
            cost = float(lot.get("cost", 0) or 0)
            market_value = shares * current_price
            rows[month]["unrealized_pnl"] += market_value - cost
            rows[month]["capital_base"] += cost

    for row in rows.values():
        row["realized_pnl"] = round(row["realized_pnl"], 2)
        row["unrealized_pnl"] = round(row["unrealized_pnl"], 2)
        row["total_pnl"] = round(row["realized_pnl"] + row["unrealized_pnl"], 2)
        row["capital_base"] = round(row["capital_base"], 2)
        row["total_pnl_pct"] = round(row["total_pnl"] / row["capital_base"] * 100, 2) if row["capital_base"] else 0.0

    total = {
        "month": "合計",
        "realized_pnl": round(sum(row["realized_pnl"] for row in rows.values()), 2),
        "unrealized_pnl": round(sum(row["unrealized_pnl"] for row in rows.values()), 2),
        "total_pnl": round(sum(row["total_pnl"] for row in rows.values()), 2),
        "capital_base": round(sum(row["capital_base"] for row in rows.values()), 2),
        "trade_count": int(sum(row["trade_count"] for row in rows.values())),
    }
    total["total_pnl_pct"] = round(total["total_pnl"] / total["capital_base"] * 100, 2) if total["capital_base"] else 0.0
    return pd.DataFrame([*rows.values(), total])


def build_portfolio_pnl_snapshot(
    trades: pd.DataFrame | None,
    holdings: pd.DataFrame | None,
    start_date: str = PNL_START_DATE,
    as_of_date: str | None = None,
    price_provider: Callable[[str, float], float] | None = None,
) -> dict[str, Any]:
    clean_as_of = as_of_date or _default_end_date()
    summary = build_period_pnl_summary(trades, holdings, start_date=start_date, end_date=clean_as_of, price_provider=price_provider)
    if summary.empty:
        return {
            "as_of_date": clean_as_of,
            "start_date": start_date,
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
            "total_pnl": 0.0,
            "capital_base": 0.0,
            "total_pnl_pct": 0.0,
            "trade_count": 0,
            "source_status": "資料不足",
        }
    total = summary[summary["month"].astype(str) == "合計"]
    row = total.iloc[0] if not total.empty else summary.iloc[-1]
    return {
        "as_of_date": clean_as_of,
        "start_date": start_date,
        "realized_pnl": round(_num(row.get("realized_pnl")), 2),
        "unrealized_pnl": round(_num(row.get("unrealized_pnl")), 2),
        "total_pnl": round(_num(row.get("total_pnl")), 2),
        "capital_base": round(_num(row.get("capital_base")), 2),
        "total_pnl_pct": round(_num(row.get("total_pnl_pct")), 2),
        "trade_count": int(_num(row.get("trade_count"), 0)),
        "source_status": "trades.csv + 最新持股價格",
    }


def refresh_portfolio_daily_pnl(
    trades: pd.DataFrame | None = None,
    holdings: pd.DataFrame | None = None,
    start_date: str = PNL_START_DATE,
    as_of_date: str | None = None,
    output_path: Path | None = None,
    price_provider: Callable[[str, float], float] | None = None,
    write_cache: bool = True,
) -> dict[str, Any]:
    if trades is None:
        trades = read_trades(init_from_holdings=False)
    if holdings is None:
        try:
            from modules.portfolio_risk import load_current_holdings

            holdings = load_current_holdings()
        except Exception:
            holdings = pd.DataFrame()

    snapshot = build_portfolio_pnl_snapshot(
        trades,
        holdings,
        start_date=start_date,
        as_of_date=as_of_date,
        price_provider=price_provider,
    )
    snapshot["updated_at"] = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
    if not write_cache:
        return {"status": "ok", "message": "綜合損益已計算但未寫入快取。", "snapshot": snapshot}

    path = output_path or portfolio_daily_pnl_path()
    existing = read_csv_safe(path)
    for column in DAILY_PNL_COLUMNS:
        if column not in existing.columns:
            existing[column] = ""
    data = existing[DAILY_PNL_COLUMNS].copy()
    data = data[data["as_of_date"].astype(str) != str(snapshot["as_of_date"])]
    updated = pd.concat([data, pd.DataFrame([snapshot], columns=DAILY_PNL_COLUMNS)], ignore_index=True)
    updated = updated.sort_values("as_of_date").tail(500)
    if save_csv_safe(updated[DAILY_PNL_COLUMNS], path):
        return {"status": "ok", "message": f"4 月起綜合損益已更新：{snapshot['as_of_date']}，總損益 {snapshot['total_pnl']:.0f}。", "snapshot": snapshot}
    return {"status": "warning", "message": "綜合損益快取寫入失敗，請確認檔案未被鎖定。", "snapshot": snapshot}


def read_portfolio_daily_pnl(limit: int = 30) -> pd.DataFrame:
    data = read_csv_safe(portfolio_daily_pnl_path())
    if data.empty:
        return pd.DataFrame(columns=DAILY_PNL_COLUMNS)
    for column in DAILY_PNL_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[DAILY_PNL_COLUMNS].tail(limit).reset_index(drop=True)


def build_portfolio_pnl_trend_chart(data: pd.DataFrame | None = None) -> tuple[Any | None, dict[str, Any]]:
    source = read_portfolio_daily_pnl(limit=500) if data is None else data.copy()
    if source is None or source.empty:
        return None, {"status": "empty", "message": "尚無 4 月起每日損益快取。"}
    work = source.copy()
    if "as_of_date" not in work.columns:
        return None, {"status": "empty", "message": "每日損益快取缺少日期欄位。"}
    work["as_of_date"] = pd.to_datetime(work["as_of_date"], errors="coerce")
    work = work.dropna(subset=["as_of_date"]).sort_values("as_of_date")
    for column in ["realized_pnl", "unrealized_pnl", "total_pnl", "total_pnl_pct"]:
        if column not in work.columns:
            work[column] = 0
        work[column] = pd.to_numeric(work[column], errors="coerce").fillna(0)
    if len(work) < 2:
        return None, {"status": "insufficient", "message": "每日損益資料點不足，至少需要 2 天才能畫趨勢圖。"}
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=work["as_of_date"], y=work["total_pnl"], mode="lines+markers", name="總損益", line=dict(color="#f59e0b", width=3)))
    fig.add_trace(go.Scatter(x=work["as_of_date"], y=work["realized_pnl"], mode="lines", name="已實現", line=dict(color="#22c55e", width=2)))
    fig.add_trace(go.Scatter(x=work["as_of_date"], y=work["unrealized_pnl"], mode="lines", name="未實現", line=dict(color="#60a5fa", width=2)))
    fig.update_layout(
        title="4 月起每日綜合損益趨勢",
        xaxis_title="日期",
        yaxis_title="損益",
        hovermode="x unified",
    )
    fig = dark_plotly_layout(fig, height=360)
    return fig, {
        "status": "ok",
        "row_count": int(len(work)),
        "latest_date": work.iloc[-1]["as_of_date"].strftime("%Y-%m-%d"),
        "latest_total_pnl": float(work.iloc[-1]["total_pnl"]),
        "message": f"已載入 {len(work)} 筆每日損益快取。",
    }


def build_portfolio_pnl_attribution(
    trades: pd.DataFrame | None,
    holdings: pd.DataFrame | None,
    start_date: str = PNL_START_DATE,
    end_date: str | None = None,
    price_provider: Callable[[str, float], float] | None = None,
) -> dict[str, Any]:
    clean_end = end_date or _default_end_date()
    rows: dict[str, dict[str, Any]] = {}

    def ensure_group(stock_id: str, stock_name: str) -> dict[str, Any]:
        asset = classify_asset(stock_id, stock_name)
        category = str(asset.get("analysis_category", "一般股票"))
        row = rows.setdefault(
            category,
            {
                "analysis_category": category,
                "category_group": asset.get("category_group", category),
                "realized_pnl": 0.0,
                "unrealized_pnl": 0.0,
                "fee_total": 0.0,
                "tax_total": 0.0,
                "trade_count": 0,
                "stock_count": 0,
            },
        )
        return row

    data = trades.copy() if trades is not None else pd.DataFrame()
    if not data.empty:
        data["date_dt"] = pd.to_datetime(data.get("date"), errors="coerce")
        start_ts = pd.to_datetime(start_date)
        end_ts = pd.to_datetime(clean_end)
        data = data[data["date_dt"].notna() & (data["date_dt"] >= start_ts) & (data["date_dt"] <= end_ts)].copy()
        for _, item in data.fillna("").iterrows():
            stock_id = normalize_stock_id(item.get("stock_id", ""))
            stock_name = str(item.get("stock_name", "") or stock_id)
            row = ensure_group(stock_id, stock_name)
            row["fee_total"] += _num(item.get("fee"))
            row["tax_total"] += _num(item.get("tax"))
            row["trade_count"] += 1
        closed = build_closed_trade_results(data, start_date=start_date)
        if not closed.empty:
            for _, item in closed.fillna("").iterrows():
                stock_id = normalize_stock_id(item.get("stock_id", ""))
                stock_name = str(item.get("stock_name", "") or stock_id)
                ensure_group(stock_id, stock_name)["realized_pnl"] += _num(item.get("pnl"))

    holding_data = holdings.copy() if holdings is not None else pd.DataFrame()
    price_lookup = price_provider or _latest_price_for_summary
    seen_holdings: set[tuple[str, str]] = set()
    if not holding_data.empty:
        for _, item in holding_data.fillna("").iterrows():
            stock_id = normalize_stock_id(item.get("stock_id", ""))
            stock_name = str(item.get("stock_name", "") or stock_id)
            if not stock_id:
                continue
            shares = _num(item.get("shares"))
            if shares <= 0:
                continue
            cost_price = _num(item.get("cost_price") or item.get("avg_price") or item.get("broker_avg_price"))
            fallback_price = _num(item.get("last_price") or item.get("broker_last_price") or cost_price)
            latest_price = price_lookup(stock_id, fallback_price)
            row = ensure_group(stock_id, stock_name)
            row["unrealized_pnl"] += (latest_price - cost_price) * shares if cost_price else 0.0
            key = (row["analysis_category"], stock_id)
            if key not in seen_holdings:
                row["stock_count"] += 1
                seen_holdings.add(key)

    output = pd.DataFrame(rows.values())
    if output.empty:
        output = pd.DataFrame(columns=["analysis_category", "category_group", "realized_pnl", "unrealized_pnl", "fee_total", "tax_total", "trade_count", "stock_count", "total_pnl"])
    else:
        for column in ["realized_pnl", "unrealized_pnl", "fee_total", "tax_total"]:
            output[column] = pd.to_numeric(output[column], errors="coerce").fillna(0).round(2)
        output["total_pnl"] = (output["realized_pnl"] + output["unrealized_pnl"]).round(2)
        output = output.sort_values("total_pnl", ascending=False).reset_index(drop=True)
    summary = {
        "start_date": start_date,
        "end_date": clean_end,
        "realized_pnl": round(float(output["realized_pnl"].sum()), 2) if "realized_pnl" in output.columns else 0.0,
        "unrealized_pnl": round(float(output["unrealized_pnl"].sum()), 2) if "unrealized_pnl" in output.columns else 0.0,
        "fee_total": round(float(output["fee_total"].sum()), 2) if "fee_total" in output.columns else 0.0,
        "tax_total": round(float(output["tax_total"].sum()), 2) if "tax_total" in output.columns else 0.0,
    }
    summary["total_pnl"] = round(summary["realized_pnl"] + summary["unrealized_pnl"], 2)
    return {"status": "ok" if not output.empty else "empty", "summary": summary, "rows": output, "message": "4 月起損益歸因已建立。" if not output.empty else "損益歸因資料不足。"}
