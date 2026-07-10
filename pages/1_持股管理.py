from datetime import date
import subprocess

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from modules.asset_classifier import is_savings_asset
from modules.csv_manager import normalize_stock_id
from modules.broker_account import (
    build_unified_holdings,
    compare_local_and_broker_positions,
    fetch_broker_account_snapshot,
    read_broker_account_cache,
    read_broker_positions_cache,
    sync_holdings_cache_from_broker,
)
from modules.alert_rules import (
    RULE_KEY_MAP,
    add_alert_rule,
    build_alert_rule_summary,
    delete_alert_rule,
    read_alert_rules,
    update_alert_rule_enabled,
)
from modules.alert_effectiveness import build_alert_effectiveness, read_alert_effectiveness, summarize_alert_effectiveness
from modules.data_loader import fetch_stock_price
from modules.decision_center import build_holding_action_rows, build_position_health_matrix
from modules.portfolio_ledger import (
    append_trade,
    analyze_trade_quality,
    build_holdings_from_trades,
    delete_trade,
    read_trades,
    sync_holdings_cache,
    update_trade,
)
from modules.portfolio_pnl import build_period_pnl_summary as build_portfolio_period_pnl_summary, build_portfolio_pnl_attribution, build_portfolio_pnl_trend_chart, read_portfolio_daily_pnl
from modules.portfolio_risk import build_portfolio_risk_report
from modules.report_image_settings import list_report_image_font_candidates, read_report_image_settings, save_report_image_settings
from modules.schedule_center import build_schedule_center_rows, build_schedule_repair_plan, detect_schedule_overlaps, summarize_schedule_center
from modules.stock_analyzer import analyze_single_stock, build_operation_suggestion
from modules.stock_master import format_stock_option, lookup_stock, parse_stock_option, refresh_stock_master, resolve_stock_name, search_stocks
from modules.technical_indicators import add_technical_indicators
from modules.today_task_settings import (
    TODAY_TASK_SECTIONS,
    available_today_task_presets,
    read_today_task_settings,
    save_today_task_settings,
)
from modules.trade_importer import import_trades_from_upload
from modules.trade_performance import build_closed_trade_results, build_integrated_trade_diagnosis, build_trade_logic_cards, build_trade_period_stats, calculate_trade_win_rate, enrich_trade_cards
from modules.trade_review import build_trade_review_summary
from modules.telegram_bridge import read_telegram_push_daily_stats, read_telegram_push_log
from modules.ui_components import (
    action_card,
    apply_theme,
    bullet_card,
    dark_plotly_layout,
    empty_state,
    fmt_number,
    go_to_stock_analysis_button,
    metric_card,
    rank_card,
    render_hero,
    render_record_card,
    render_stock_signal_card,
    render_top_nav,
    section_header,
    tone_for_number,
)
from modules.win_rate_filter import analyze_win_rate_filters
from modules.fundamentals import revenue_status_for_stock
from modules.watchlist_ranker import build_profit_taking_advice


st.set_page_config(page_title="持股管理", layout="wide")
apply_theme()
render_top_nav("持股管理")
render_hero("持股管理", "整合永豐庫存與本機交易紀錄，重點看持股風險、交易勝率與整體買賣邏輯。", "Portfolio ledger")

neutral_scores = pd.DataFrame()
trades = read_trades()
holdings = sync_holdings_cache(trades)


def stock_picker(prefix: str, label: str, default_query: str = "") -> dict:
    col_a, col_b = st.columns([1, 2])
    with col_a:
        keyword = st.text_input(label, value=default_query, placeholder="輸入代號或名稱，例如 2382 / 廣達", key=f"{prefix}_stock_keyword")
    candidates = search_stocks(keyword, limit=80)
    if not candidates and keyword:
        found = lookup_stock(keyword)
        candidates = [found] if found else []
    options = [format_stock_option(row) for row in candidates]
    with col_b:
        selected = st.selectbox("選擇股票", options or ["找不到符合股票，請手動輸入"], key=f"{prefix}_stock_select")
    selected_stock = parse_stock_option(selected) if options else {}
    if selected_stock and st.session_state.get(f"{prefix}_last_stock_option") != selected:
        st.session_state[f"{prefix}_stock_id"] = selected_stock.get("stock_id", "")
        st.session_state[f"{prefix}_stock_name"] = selected_stock.get("stock_name", "")
        st.session_state[f"{prefix}_last_stock_option"] = selected
    return selected_stock


def trade_label(row) -> str:
    return f"{row.date}｜{row.stock_id} {row.stock_name}｜{row.side} {int(row.shares)} 股 @ {float(row.price):.2f}｜{row.trade_id}"


def render_trade_card(row: dict) -> None:
    fields = {
        "股數": f"{int(row.get('shares', 0)):,}",
        "成交價": fmt_number(row.get("price"), 2),
        "手續費": fmt_number(row.get("fee"), 0),
        "交易稅": fmt_number(row.get("tax"), 0),
    }
    if "quality_score" in row:
        fields.update(
            {
                "交易結果": row.get("trade_result", ""),
                "報酬率": f"{row.get('return_rate')}%" if str(row.get("return_rate", "")).strip() else "--",
                "已實現損益": fmt_number(row.get("realized_pnl"), 0) if str(row.get("realized_pnl", "")).strip() else "--",
                "勝率分數": row.get("quality_score", ""),
                "勝率判讀": row.get("quality_status", ""),
                "扣分 / 加分原因": row.get("quality_reason", ""),
                "改善規則": row.get("quality_action", ""),
            }
        )
    render_record_card(
        f"{row.get('stock_name')} {row.get('stock_id')}",
        f"{row.get('date')}｜{row.get('side')}｜ID {row.get('trade_id')}",
        fields,
        badges=[row.get("side", ""), row.get("trade_result", ""), row.get("quality_status", "")],
        score=str(row.get("quality_score")) if "quality_score" in row else fmt_number(float(row.get("shares", 0)) * float(row.get("price", 0)), 0),
        score_tone="tone-accent" if float(row.get("quality_score", 0) or 0) >= 70 else "tone-warn" if "quality_score" in row else "tone-up" if row.get("side") == "買進" else "tone-down",
    )


def metric_value(metrics: pd.DataFrame, name: str, default: str = "尚未讀取") -> str:
    if metrics is None or metrics.empty or "metric" not in metrics.columns:
        return default
    matched = metrics[metrics["metric"].astype(str) == name]
    if matched.empty:
        return default
    value = matched.iloc[-1].get("value", default)
    return str(value) if str(value).strip() else default


def metric_note(metrics: pd.DataFrame, name: str, default: str = "") -> str:
    if metrics is None or metrics.empty or "metric" not in metrics.columns:
        return default
    matched = metrics[metrics["metric"].astype(str) == name]
    if matched.empty:
        return default
    note = matched.iloc[-1].get("note", default)
    return str(note) if str(note).strip() else default


def safe_int(value) -> int:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return 0
    return int(number)


def _chart_rows_from_risk(portfolio_risk: dict) -> pd.DataFrame:
    rows = pd.DataFrame(portfolio_risk.get("rows", []))
    if rows.empty:
        return rows
    for column in ["market_value", "value_ratio", "stop_gap_pct", "max_loss_at_stop", "pnl", "pnl_pct"]:
        if column in rows.columns:
            rows[column] = pd.to_numeric(rows[column], errors="coerce").fillna(0)
    rows["label"] = rows.apply(lambda row: f"{row.get('stock_name', '')} {row.get('stock_id', '')}".strip(), axis=1)
    return rows


def _render_pie_chart(title: str, labels: list, values: list, height: int = 360) -> None:
    fig = go.Figure(
        data=[
            go.Pie(
                labels=labels,
                values=values,
                hole=0.48,
                marker=dict(colors=["#2563eb", "#0f766e", "#e11d48", "#059669", "#38bdf8", "#f9a8d4", "#94a3b8"]),
                textinfo="label+percent",
                hovertemplate="%{label}<br>%{value:,.0f}<br>%{percent}<extra></extra>",
            )
        ]
    )
    fig.update_layout(title=title, showlegend=False)
    st.plotly_chart(dark_plotly_layout(fig, height=height), width="stretch")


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


def build_period_pnl_summary(
    trades: pd.DataFrame,
    holdings: pd.DataFrame,
    start_date: str = "2026-04-01",
    end_date: str = "2026-06-30",
) -> pd.DataFrame:
    months = _month_range(start_date, end_date)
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
    end_ts = pd.to_datetime(end_date)
    period_data = data[(data["date_dt"] >= start_ts) & (data["date_dt"] <= end_ts)].copy()
    if not period_data.empty:
        period_data["month"] = period_data["date_dt"].dt.strftime("%Y-%m")
        trade_counts = period_data.groupby("month").size()
        for month, count in trade_counts.items():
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

    holding_lookup = {}
    if holdings is not None and not holdings.empty:
        for _, row in holdings.fillna("").iterrows():
            stock_id = normalize_stock_id(row.get("stock_id", ""))
            if stock_id:
                holding_lookup[stock_id] = row

    lots: dict[str, list[dict]] = {}
    for _, row in data.iterrows():
        stock_id = normalize_stock_id(row.get("stock_id", ""))
        if not stock_id:
            continue
        side = str(row.get("side", "")).strip()
        shares = int(pd.to_numeric(row.get("shares", 0), errors="coerce") or 0)
        price = float(pd.to_numeric(row.get("price", 0), errors="coerce") or 0)
        fee = float(pd.to_numeric(row.get("fee", 0), errors="coerce") or 0)
        tax = float(pd.to_numeric(row.get("tax", 0), errors="coerce") or 0)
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

    for stock_id, book in lots.items():
        if not book:
            continue
        fallback_row = holding_lookup.get(stock_id)
        fallback_price = 0.0
        if fallback_row is not None:
            fallback_price = float(pd.to_numeric(fallback_row.get("broker_last_price") or fallback_row.get("last_price") or fallback_row.get("cost_price"), errors="coerce") or 0)
        current_price = _latest_price_for_summary(stock_id, fallback_price)
        for lot in book:
            month = lot.get("month", "")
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


def render_period_pnl_summary(trades_df: pd.DataFrame, holdings_df: pd.DataFrame) -> None:
    section_header("4 月起綜合損益", "已實現依賣出成交計算；未實現依目前剩餘持股市價估算，結束日使用最新可用日期。")
    summary = build_portfolio_period_pnl_summary(trades_df, holdings_df)
    if summary.empty:
        empty_state("目前沒有 2026-04 起的交易資料。")
        return
    card_cols = st.columns(4)
    for index, row in enumerate(summary.to_dict("records")):
        with card_cols[index % 4]:
            month = str(row.get("month", ""))
            metric_card(
                f"{month} 綜合損益",
                fmt_number(row.get("total_pnl"), 0),
                f"已實現 {fmt_number(row.get('realized_pnl'), 0)}｜未實現 {fmt_number(row.get('unrealized_pnl'), 0)}｜{row.get('trade_count', 0)} 筆",
                tone_for_number(row.get("total_pnl")),
            )
            metric_card(
                f"{month} 報酬率",
                f"{float(row.get('total_pnl_pct', 0) or 0):+.2f}%",
                f"分母 {fmt_number(row.get('capital_base'), 0)}",
                tone_for_number(row.get("total_pnl_pct")),
            )

    display = summary.rename(
        columns={
            "month": "月份",
            "realized_pnl": "已實現損益",
            "unrealized_pnl": "未實現損益",
            "total_pnl": "綜合損益",
            "capital_base": "投入/持股成本",
            "total_pnl_pct": "綜合損益%",
            "trade_count": "交易筆數",
        }
    )
    st.dataframe(display, width="stretch", hide_index=True)
    trend_fig, trend_status = build_portfolio_pnl_trend_chart(read_portfolio_daily_pnl(limit=500))
    st.markdown("**每日損益趨勢圖**")
    if trend_fig is None:
        empty_state(trend_status.get("message", "每日損益快取不足，盤後同步後會持續累積。"))
    else:
        st.plotly_chart(trend_fig, width="stretch", config={"displayModeBar": False, "responsive": True})
        st.caption(f"{trend_status.get('message', '')} 最新日期：{trend_status.get('latest_date', '資料不足')}。")
    attribution = build_portfolio_pnl_attribution(trades_df, holdings_df)
    st.markdown("**損益歸因分析**")
    if attribution.get("status") != "ok":
        empty_state(attribution.get("message", "損益歸因資料不足。"))
    else:
        summary = attribution.get("summary", {})
        attr_cols = st.columns(4)
        with attr_cols[0]:
            metric_card("總損益", fmt_number(summary.get("total_pnl"), 0), "已實現 + 未實現", tone_for_number(summary.get("total_pnl")))
        with attr_cols[1]:
            metric_card("已實現", fmt_number(summary.get("realized_pnl"), 0), "已賣出貢獻", tone_for_number(summary.get("realized_pnl")))
        with attr_cols[2]:
            metric_card("未實現", fmt_number(summary.get("unrealized_pnl"), 0), "目前持股貢獻", tone_for_number(summary.get("unrealized_pnl")))
        with attr_cols[3]:
            fee_tax = float(summary.get("fee_total", 0) or 0) + float(summary.get("tax_total", 0) or 0)
            metric_card("費稅", fmt_number(fee_tax, 0), "手續費 + 交易稅", "tone-warn")
        rows = attribution.get("rows")
        if isinstance(rows, pd.DataFrame) and not rows.empty:
            st.dataframe(
                rows.rename(
                    columns={
                        "analysis_category": "類別",
                        "category_group": "分類",
                        "realized_pnl": "已實現",
                        "unrealized_pnl": "未實現",
                        "total_pnl": "總損益",
                        "fee_total": "手續費",
                        "tax_total": "交易稅",
                        "trade_count": "交易筆數",
                        "stock_count": "持股檔數",
                    }
                ),
                width="stretch",
                hide_index=True,
            )


def _render_monthly_capital_pnl_ratio(trades_df: pd.DataFrame) -> None:
    enriched = enrich_trade_cards(trades_df, start_date="2026-04-01")
    if enriched.empty or "date" not in enriched.columns:
        empty_state("月資金效率資料不足，請先累積完整交易紀錄。")
        return

    data = enriched.copy()
    data["date_dt"] = pd.to_datetime(data["date"], errors="coerce")
    data = data.dropna(subset=["date_dt"])
    if data.empty:
        empty_state("交易日期資料不足，暫時無法產生資金趨勢圖。")
        return
    data["month"] = data["date_dt"].dt.strftime("%Y-%m")
    for column in ["shares", "price", "fee", "tax"]:
        data[column] = pd.to_numeric(data.get(column, 0), errors="coerce").fillna(0)
    data["realized_pnl"] = pd.to_numeric(data.get("realized_pnl", 0), errors="coerce").fillna(0)
    data["capital_amount"] = (data["shares"].abs() * data["price"]) + data["fee"] + data["tax"]
    trend = data.groupby("month", as_index=False).agg(資金總額月=("capital_amount", "sum"), 已實現損益=("realized_pnl", "sum"))
    trend["損益比"] = trend.apply(lambda row: (row["已實現損益"] / row["資金總額月"] * 100) if row["資金總額月"] else 0, axis=1)
    latest = trend.iloc[-1]
    kpi_cols = st.columns(3)
    with kpi_cols[0]:
        metric_card("本月投入資金", fmt_number(latest.get("資金總額月"), 0), str(latest.get("month", "")), "tone-accent")
    with kpi_cols[1]:
        metric_card("本月已實現損益", fmt_number(latest.get("已實現損益"), 0), "依交易紀錄計算", tone_for_number(latest.get("已實現損益")))
    with kpi_cols[2]:
        ratio = float(latest.get("損益比", 0) or 0)
        metric_card("本月損益比", f"{ratio:+.2f}%", "已實現損益 / 投入資金", tone_for_number(ratio))

    if len(trend) < 2:
        empty_state("目前只有一個月份的交易資料，先顯示本月 KPI；累積兩個月份後會產生月資金效率趨勢圖。")
        return

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=trend["month"],
            y=trend["資金總額月"],
            name="資金總額(月)",
            marker_color="#93c5fd",
            opacity=0.58,
            customdata=trend[["已實現損益", "損益比"]],
            hovertemplate="月份 %{x}<br>資金總額 %{y:,.0f}<br>已實現損益 %{customdata[0]:,.0f}<br>損益比 %{customdata[1]:.2f}%<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=trend["month"],
            y=trend["損益比"],
            mode="lines+markers",
            name="損益比",
            line=dict(color="#0f766e", width=3),
            marker=dict(size=8),
            yaxis="y2",
            hovertemplate="月份 %{x}<br>損益比 %{y:.2f}%<extra></extra>",
        )
    )
    fig.update_layout(
        title="月資金效率",
        xaxis=dict(title="", type="category", categoryorder="array", categoryarray=trend["month"].tolist()),
        yaxis=dict(title="投入資金", tickprefix="NT$"),
        yaxis2=dict(title="損益比", overlaying="y", side="right", showgrid=False, ticksuffix="%"),
        barmode="overlay",
        legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="right", x=1),
    )
    st.plotly_chart(dark_plotly_layout(fig, height=360), width="stretch")


def _risk_next_step(row: pd.Series) -> str:
    status = str(row.get("risk_status", ""))
    stop_gap = float(row.get("stop_gap_pct", 0) or 0)
    value_ratio = float(row.get("value_ratio", 0) or 0)
    if "風控" in status or stop_gap <= 2:
        return "先檢查停損"
    if value_ratio >= 35:
        return "降低集中度"
    if "減碼" in status:
        return "分批處理"
    return "持續追蹤"


def _render_risk_priority(rows: pd.DataFrame) -> None:
    risk_data = rows.copy()
    risk_data["risk_amount_abs"] = pd.to_numeric(risk_data.get("max_loss_at_stop", 0), errors="coerce").fillna(0).abs()
    if risk_data["stop_gap_pct"].round(2).nunique() <= 1:
        risk_data = risk_data.sort_values(["risk_amount_abs", "value_ratio"], ascending=[False, False])
        sort_note = "距停損相近，改用停損可能損失與部位占比排序。"
    else:
        risk_data = risk_data.sort_values(["stop_gap_pct", "risk_amount_abs"], ascending=[True, False])
        sort_note = "距停損越近越優先；同距離時看停損可能損失。"
    risk_data = risk_data.head(12).copy()
    risk_data["next_step"] = risk_data.apply(_risk_next_step, axis=1)
    risk_data["risk_score"] = risk_data["risk_amount_abs"] + risk_data["value_ratio"] * 1000
    bar_colors = ["#f59e0b" if status in {"風控優先", "減碼觀察"} else "#2563eb" for status in risk_data.get("risk_status", [])]
    chart_cols = st.columns([1.45, 1])
    with chart_cols[0]:
        fig = go.Figure()
        fig.add_trace(
            go.Bar(
                x=risk_data["stop_gap_pct"],
                y=risk_data["label"],
                orientation="h",
                name="距停損 %",
                marker_color=bar_colors,
                customdata=risk_data[["value_ratio", "risk_amount_abs", "risk_status", "next_step"]],
                hovertemplate="%{y}<br>距停損 %{x:.2f}%<br>部位占比 %{customdata[0]:.2f}%<br>停損可能損失 %{customdata[1]:,.0f}<br>%{customdata[2]}｜%{customdata[3]}<extra></extra>",
            )
        )
        fig.update_layout(title="舊版距停損檢查圖", xaxis_title="距停損 %", yaxis_title="")
        st.plotly_chart(dark_plotly_layout(fig, height=430), width="stretch")
    with chart_cols[1]:
        section_header("舊版風控明細", sort_note)
        display = risk_data[["label", "stop_gap_pct", "value_ratio", "risk_amount_abs", "risk_status", "next_step"]].rename(
            columns={
                "label": "股票",
                "stop_gap_pct": "距停損%",
                "value_ratio": "部位占比%",
                "risk_amount_abs": "停損可能損失",
                "risk_status": "風控狀態",
                "next_step": "下一步",
            }
        )
        for column in ["距停損%", "部位占比%", "停損可能損失"]:
            display[column] = pd.to_numeric(display[column], errors="coerce").round(2)
        st.dataframe(display, width="stretch", hide_index=True)


def render_portfolio_dashboard(portfolio_risk: dict, trades_df: pd.DataFrame) -> None:
    section_header("舊版圖表與資金效率", "保留集中度、產業曝險與月資金效率，日常決策請優先看行動清單。")
    rows = _chart_rows_from_risk(portfolio_risk)
    industry_rows = pd.DataFrame(portfolio_risk.get("industry_rows", []))
    if rows.empty:
        empty_state("目前沒有主動操作普通股持股可產生儀表板；ETF / 金融股已視為儲蓄資產排除。")
        return

    chart_cols = st.columns(2)
    with chart_cols[0]:
        _render_pie_chart("個股市值占比", rows["label"].tolist(), rows["market_value"].tolist())
    with chart_cols[1]:
        if not industry_rows.empty:
            industry_rows["market_value"] = pd.to_numeric(industry_rows.get("market_value", 0), errors="coerce").fillna(0)
            _render_pie_chart("產業曝險占比", industry_rows["industry"].astype(str).tolist(), industry_rows["market_value"].tolist())
        else:
            empty_state("產業資料不足，暫時無法產生產業占比圖。")

    _render_monthly_capital_pnl_ratio(trades_df)


def render_holding_action_list(portfolio_risk: dict, holdings_df: pd.DataFrame) -> None:
    section_header("持股行動清單", "每張卡只看三件事：為什麼、主要風險、下一步。")
    action_rows = build_holding_action_rows(portfolio_risk, holdings_df)
    if not action_rows:
        empty_state("目前沒有可產生行動清單的主動持股。")
        return
    card_cols = st.columns(2)
    for index, item in enumerate(action_rows[:8], start=1):
        with card_cols[(index - 1) % 2]:
            action_card(
                item.get("stock_id", ""),
                item.get("stock_name", ""),
                item.get("status", ""),
                item.get("reasons", []),
                item.get("next_steps", []),
                item.get("score", ""),
                item.get("tone", "tone-accent"),
            )
            go_to_stock_analysis_button(item.get("stock_id"), item.get("stock_name"), key=f"action_go_{item.get('stock_id')}_{index}")


def render_position_health_matrix(portfolio_risk: dict) -> None:
    section_header("部位健康矩陣", "用占比與停損距離切成 2x2，快速判斷今天優先看哪一群。")
    matrix = build_position_health_matrix(portfolio_risk)
    if not matrix:
        empty_state("目前沒有可產生部位矩陣的持股資料。")
        return
    cols = st.columns(2)
    for index, cell in enumerate(matrix):
        items = list(cell.get("items", []))
        bullets = {
            "狀態": cell.get("summary", ""),
            "清單": "；".join(items[:3]) if items else "這一區目前沒有持股。",
            "下一步": "先檢查停損與減碼計畫。" if cell.get("tone") == "tone-warn" else "照既定部位紀律追蹤。",
        }
        with cols[index % 2]:
            bullet_card(
                cell.get("title", ""),
                cell.get("subtitle", ""),
                bullets,
                badges=[f"{cell.get('count', 0)} 檔"],
                score=cell.get("count", 0),
                tone=cell.get("tone", "tone-muted"),
            )


def render_broker_account_section(local_holdings: pd.DataFrame) -> None:
    section_header("帳務同步", "更新永豐庫存後，持股畫面以券商庫存為主；交易紀錄只用於檢討勝率。")
    action_cols = st.columns([1, 3])
    with action_cols[0]:
        refresh_broker = st.button("一鍵更新永豐帳務並同步本機", type="primary")
    with action_cols[1]:
        st.caption("按下後會呼叫 Shioaji 帳務 API，成功後用永豐庫存更新 holdings.csv；交易檢討仍保留 trades.csv。")

    snapshot = None
    if refresh_broker:
        snapshot = fetch_broker_account_snapshot(write_cache=True)
        if snapshot.get("status") == "ok":
            sync_holdings_cache_from_broker(local_holdings, snapshot.get("positions"))
            st.success(snapshot.get("message", "永豐帳務讀取完成。"))
        elif snapshot.get("status") == "partial":
            sync_holdings_cache_from_broker(local_holdings, snapshot.get("positions"))
            st.warning(snapshot.get("message", "永豐帳務部分資料不可讀。"))
        else:
            st.error(snapshot.get("message", "永豐帳務讀取失敗。"))

    broker_positions = snapshot["positions"] if snapshot else read_broker_positions_cache()
    broker_metrics = snapshot["account_metrics"] if snapshot else read_broker_account_cache()
    gaps = snapshot.get("gaps", []) if snapshot else []

    if broker_metrics.empty:
        empty_state("尚未讀取永豐帳務。請按「更新永豐帳務」建立本機快取。")
    else:
        env_value = metric_value(broker_metrics, "環境")
        ca_value = metric_value(broker_metrics, "CA 狀態")
        summary_cols = st.columns(4)
        with summary_cols[0]:
            metric_card("API 狀態", metric_value(broker_metrics, "API 狀態"), "永豐帳務", "tone-accent")
        with summary_cols[1]:
            metric_card("CA 狀態", ca_value, "憑證啟用", "tone-accent" if "成功" in ca_value else "tone-warn")
        with summary_cols[2]:
            metric_card("帳戶環境", env_value, "正式 / 模擬", "tone-warn" if "模擬" in env_value else "tone-accent")
        with summary_cols[3]:
            metric_card("券商庫存", str(len(broker_positions)), "目前庫存檔數", "tone-accent" if len(broker_positions) else "tone-warn")

    if gaps:
        section_header("帳務資料缺口", "部分帳務項目目前不可讀，系統已保留可用資料。")
        gap_cols = st.columns(2)
        for index, gap in enumerate(gaps, start=1):
            with gap_cols[(index - 1) % 2]:
                render_record_card(
                    f"缺口 #{index}",
                    "Shioaji 帳務 API",
                    {"原因": gap, "處理方式": "確認權限、模擬/正式環境，或稍後重試。"},
                    badges=["⚠️ 資料不足"],
                    score="待確認",
                    score_tone="tone-warn",
                )

def render_trade_maintenance(current_trades: pd.DataFrame) -> None:
    section_header("資料維護與匯入", "交易資料維護集中在這裡，避免干擾日常看盤總覽。")
    refresh_cols = st.columns([1, 4])
    with refresh_cols[0]:
        if st.button("更新股票主檔"):
            _, statuses = refresh_stock_master()
            st.success(f"股票主檔已更新。TWSE：{statuses.get('twse')}；TPEx：{statuses.get('tpex')}")

    section_header("匯入永豐成交明細", "支援 CSV / XLSX，預設只匯入 2026-04-01 之後資料，重複匯入不會重複新增。")
    upload_cols = st.columns([1.2, 1, 2])
    with upload_cols[0]:
        uploaded_trades = st.file_uploader("永豐成交明細檔", type=["csv", "xlsx", "xls"], key="sinopac_trade_upload")
    with upload_cols[1]:
        import_start_date = st.date_input("匯入起始日", value=date(2026, 4, 1), key="trade_import_start")
    with upload_cols[2]:
        st.caption("若欄位名稱不同，系統會顯示缺少欄位，不會直接寫入錯誤資料。")
    if uploaded_trades is not None and st.button("匯入成交明細並更新本機交易", type="primary"):
        import_result = import_trades_from_upload(uploaded_trades, start_date=import_start_date.isoformat())
        if import_result.get("ok"):
            st.success(import_result.get("message", "匯入完成。"))
            for issue in import_result.get("issues", [])[:5]:
                st.warning(issue)
            st.rerun()
        else:
            st.error(import_result.get("message", "匯入失敗。"))
            for issue in import_result.get("issues", [])[:5]:
                st.warning(issue)

    tab_add, tab_edit, tab_delete = st.tabs(["新增交易", "修改交易", "刪除交易"])

    with tab_add:
        stock_picker("add", "股票搜尋")
        with st.form("add_trade_form"):
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                trade_date = st.date_input("交易日期", value=date.today(), key="add_trade_date")
                side = st.selectbox("買 / 賣", ["買進", "賣出"], key="add_side")
            with col2:
                stock_id_input = st.text_input("股票代號", placeholder="例如：2382", key="add_stock_id")
                stock_name_input = st.text_input("股票名稱", placeholder="例如：廣達", key="add_stock_name")
            with col3:
                shares_input = st.number_input("股數", min_value=1, step=1, value=100, key="add_shares")
                price_input = st.number_input("成交價", min_value=0.01, step=0.1, value=1.0, key="add_price")
            with col4:
                fee_input = st.number_input("手續費", min_value=0.0, step=1.0, value=0.0, key="add_fee")
                tax_input = st.number_input("交易稅", min_value=0.0, step=1.0, value=0.0, key="add_tax")
            submitted = st.form_submit_button("新增交易")

        if submitted:
            master_stock = lookup_stock(stock_id_input) or lookup_stock(stock_name_input)
            final_stock_id = normalize_stock_id(master_stock.get("stock_id", stock_id_input) if master_stock else stock_id_input)
            final_stock_name = (master_stock.get("stock_name", "") if master_stock else "") or stock_name_input.strip()
            ok, message = append_trade(
                {
                    "date": trade_date.isoformat(),
                    "stock_id": final_stock_id,
                    "stock_name": final_stock_name,
                    "side": side,
                    "shares": int(shares_input),
                    "price": float(price_input),
                    "fee": float(fee_input),
                    "tax": float(tax_input),
                    "note": "",
                }
            )
            if ok:
                st.success(message)
                st.rerun()
            else:
                st.error(message)

    with tab_edit:
        if current_trades.empty:
            empty_state("目前沒有可修改的交易紀錄。")
        else:
            options = [trade_label(row) for row in current_trades.itertuples()]
            selected = st.selectbox("選擇要修改的交易", options, key="edit_trade_select")
            selected_id = selected.rsplit("｜", 1)[-1]
            current = current_trades.loc[current_trades["trade_id"].astype(str) == selected_id].iloc[0]
            current_date = pd.to_datetime(current.get("date"), errors="coerce")
            if st.session_state.get("edit_trade_loaded") != selected_id:
                st.session_state["edit_stock_id"] = str(current.get("stock_id", ""))
                st.session_state["edit_stock_name"] = str(current.get("stock_name", ""))
                st.session_state["edit_trade_loaded"] = selected_id
            stock_picker("edit", "改成其他股票", str(current.get("stock_id", "")))
            with st.form("edit_trade_form"):
                col1, col2, col3, col4 = st.columns(4)
                with col1:
                    edit_date = st.date_input("交易日期", value=current_date.date() if not pd.isna(current_date) else date.today(), key="edit_date")
                    edit_side = st.selectbox("買 / 賣", ["買進", "賣出"], index=0 if current.get("side") == "買進" else 1, key="edit_side")
                with col2:
                    edit_stock_id = st.text_input("股票代號", key="edit_stock_id")
                    edit_stock_name = st.text_input("股票名稱", key="edit_stock_name")
                with col3:
                    edit_shares = st.number_input("股數", min_value=1, step=1, value=int(current.get("shares", 1)), key="edit_shares")
                    edit_price_value = max(float(current.get("price", 1) or 0), 0.01)
                    edit_price = st.number_input("成交價", min_value=0.01, step=0.1, value=edit_price_value, key="edit_price")
                with col4:
                    edit_fee = st.number_input("手續費", min_value=0.0, step=1.0, value=float(current.get("fee", 0)), key="edit_fee")
                    edit_tax = st.number_input("交易稅", min_value=0.0, step=1.0, value=float(current.get("tax", 0)), key="edit_tax")
                edit_submitted = st.form_submit_button("儲存修改")

            if edit_submitted:
                master_stock = lookup_stock(edit_stock_id) or lookup_stock(edit_stock_name)
                final_stock_id = normalize_stock_id(master_stock.get("stock_id", edit_stock_id) if master_stock else edit_stock_id)
                final_stock_name = (master_stock.get("stock_name", "") if master_stock else "") or edit_stock_name.strip()
                ok, message = update_trade(
                    selected_id,
                    {
                        "date": edit_date.isoformat(),
                        "stock_id": final_stock_id,
                        "stock_name": final_stock_name,
                        "side": edit_side,
                        "shares": int(edit_shares),
                        "price": float(edit_price),
                        "fee": float(edit_fee),
                        "tax": float(edit_tax),
                        "note": str(current.get("note", "")),
                    },
                )
                if ok:
                    st.success(message)
                    st.rerun()
                else:
                    st.error(message)

    with tab_delete:
        if current_trades.empty:
            empty_state("目前沒有可刪除的交易紀錄。")
        else:
            options = [trade_label(row) for row in current_trades.itertuples()]
            selected = st.selectbox("選擇要刪除的交易", options, key="delete_trade_select")
            selected_id = selected.rsplit("｜", 1)[-1]
            confirm = st.checkbox(f"我確認要刪除這筆交易：{selected}", key="delete_trade_confirm")
            if st.button("刪除交易", disabled=not confirm, type="primary"):
                ok, message = delete_trade(selected_id)
                if ok:
                    st.success(message)
                    st.rerun()
                else:
                    st.error(message)


def render_alert_rule_center() -> None:
    section_header("提醒規則中心", "設定價格、買進區、停損、成交量、資料過期與主題族群提醒；集中在持股管理，方便和風控一起看。")
    rules = read_alert_rules()
    summary = build_alert_rule_summary(rules)
    metric_cols = st.columns(4)
    with metric_cols[0]:
        metric_card("規則總數", str(summary.get("total", 0)), "alert_rules.csv", "tone-accent")
    with metric_cols[1]:
        metric_card("啟用", str(summary.get("enabled", 0)), "會納入後續提醒檢查", "tone-accent")
    with metric_cols[2]:
        metric_card("停用", str(summary.get("disabled", 0)), "保留但不檢查", "tone-muted")
    with metric_cols[3]:
        metric_card("狀態", summary.get("status", "尚未設定"), "本機提醒規則", "tone-warn" if summary.get("enabled", 0) == 0 else "tone-accent")

    with st.form("portfolio_add_alert_rule_form"):
        cols = st.columns([1, 1, 1, 1])
        with cols[0]:
            stock_id = st.text_input("股票代號 / 主題", placeholder="例如 2330 或 THEME:記憶體", key="portfolio_alert_stock_id")
        with cols[1]:
            stock_name = st.text_input("股票名稱", value=resolve_stock_name(stock_id, "") if stock_id else "", key="portfolio_alert_stock_name")
        with cols[2]:
            rule_type = st.selectbox("提醒類型", list(RULE_KEY_MAP.keys()), key="portfolio_alert_rule_type")
        with cols[3]:
            target_value = st.text_input("門檻", placeholder="價格、量比、天數；主題提醒可留空", key="portfolio_alert_target")
        note = st.text_input("備註", placeholder="例如 THEME:記憶體 可搭配 主題重大新聞 / 族群資金轉弱", key="portfolio_alert_note")
        submitted = st.form_submit_button("新增提醒規則", type="primary")
        if submitted:
            ok, message = add_alert_rule(
                {
                    "stock_id": stock_id,
                    "stock_name": stock_name or resolve_stock_name(stock_id, stock_id),
                    "rule_type": rule_type,
                    "target_value": target_value,
                    "note": note,
                }
            )
            (st.success if ok else st.warning)(message)
            if ok:
                st.rerun()

    if rules.empty:
        empty_state("尚未建立提醒規則。")
    else:
        display = rules.rename(
            columns={
                "enabled": "啟用",
                "stock_id": "代號",
                "stock_name": "名稱",
                "rule_type": "類型",
                "target_value": "門檻",
                "note": "備註",
                "updated_at": "更新時間",
            }
        )
        st.dataframe(display[["啟用", "代號", "名稱", "類型", "門檻", "備註", "更新時間"]], width="stretch", hide_index=True)
        options = [f"{row.rule_id}｜{row.stock_id} {row.stock_name}｜{row.rule_type} {row.target_value}" for row in rules.itertuples()]
        selected = st.selectbox("選擇要管理的規則", options, key="portfolio_alert_manage_select")
        selected_id = selected.split("｜", 1)[0] if selected else ""
        manage_cols = st.columns(3)
        with manage_cols[0]:
            if st.button("啟用", width="stretch", key="portfolio_alert_enable"):
                ok, message = update_alert_rule_enabled(selected_id, True)
                (st.success if ok else st.warning)(message)
                if ok:
                    st.rerun()
        with manage_cols[1]:
            if st.button("停用", width="stretch", key="portfolio_alert_disable"):
                ok, message = update_alert_rule_enabled(selected_id, False)
                (st.success if ok else st.warning)(message)
                if ok:
                    st.rerun()
        with manage_cols[2]:
            if st.button("刪除", width="stretch", key="portfolio_alert_delete"):
                ok, message = delete_alert_rule(selected_id)
                (st.success if ok else st.warning)(message)
                if ok:
                    st.rerun()
        if summary.get("by_type"):
            st.caption("提醒類型分布")
            st.dataframe(pd.DataFrame(summary["by_type"]), width="stretch", hide_index=True)


def render_alert_effectiveness_center() -> None:
    section_header("提醒成效檢討", "統計提醒觸發後 1 / 3 / 5 日股價反應；樣本不足時只作檢討參考。")
    action_cols = st.columns([1, 2])
    with action_cols[0]:
        if st.button("重建提醒成效", key="alert_effectiveness_rebuild", width="stretch"):
            detail, status = build_alert_effectiveness(write_cache=True)
            (st.success if status.get("status") in {"ok", "partial"} else st.warning)(
                f"提醒成效已重建：{status.get('status')}｜{status.get('evaluated_count', 0)}/{status.get('row_count', 0)}"
            )
    with action_cols[1]:
        st.caption("主題提醒會標示需搭配族群回測；有股票代號的提醒才會計算個股 1 / 3 / 5 日反應。")

    detail = read_alert_effectiveness()
    if detail.empty:
        detail, _ = build_alert_effectiveness(write_cache=False)
    summary = summarize_alert_effectiveness(detail)
    if summary.empty:
        empty_state("目前沒有足夠提醒紀錄可檢討。")
        return

    evaluated_total = int(pd.to_numeric(summary.get("evaluated_count", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
    event_total = int(pd.to_numeric(summary.get("event_count", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
    best = summary.iloc[0].to_dict()
    win_rate = pd.to_numeric(best.get("win_rate_3d_pct"), errors="coerce")
    avg_3d = pd.to_numeric(best.get("avg_3d_pct"), errors="coerce")
    metric_cols = st.columns(4)
    with metric_cols[0]:
        metric_card("提醒樣本", f"{evaluated_total}/{event_total}", "可評估 / 全部提醒", "tone-accent" if evaluated_total else "tone-warn")
    with metric_cols[1]:
        metric_card("主要類型", str(best.get("alert_type", "資料不足")), str(best.get("signal_quality", "資料不足")), "tone-accent")
    with metric_cols[2]:
        metric_card("3日命中率", "--" if pd.isna(win_rate) else f"{float(win_rate):.1f}%", "以提醒方向判斷", "tone-accent")
    with metric_cols[3]:
        metric_card("3日平均", "--" if pd.isna(avg_3d) else f"{float(avg_3d):+.2f}%", "觸發後股價反應", tone_for_number(avg_3d if not pd.isna(avg_3d) else 0))

    display = summary.rename(
        columns={
            "alert_type": "提醒類型",
            "event_count": "提醒數",
            "evaluated_count": "可評估",
            "avg_1d_pct": "1日平均%",
            "avg_3d_pct": "3日平均%",
            "avg_5d_pct": "5日平均%",
            "win_rate_3d_pct": "3日命中率%",
            "signal_quality": "訊號品質",
        }
    )
    st.dataframe(display, width="stretch", hide_index=True)

    preview_columns = [
        "created_at",
        "stock_id",
        "stock_name",
        "alert_type",
        "return_1d_pct",
        "return_3d_pct",
        "return_5d_pct",
        "result_3d",
        "data_status",
    ]
    preview_columns = [column for column in preview_columns if column in detail.columns]
    if preview_columns:
        st.caption("最近提醒明細")
        st.dataframe(detail[preview_columns].tail(30).sort_values("created_at", ascending=False), width="stretch", hide_index=True)


def render_report_image_settings_center() -> None:
    section_header("舊版筆記圖設定（已停用）", "盤前 / 盤後 Telegram 主流程已改回純文字；此區只保留未來手動預覽或重新啟用時使用。")
    st.info("目前每日推播不再產生或傳送筆記圖，會直接送純文字分段報告。這裡的字體與版型設定不會影響今日推播。")
    settings = read_report_image_settings()
    font_rows = list_report_image_font_candidates(include_sources=True)
    fonts = [row["name"] for row in font_rows]
    user_font_count = sum(1 for row in font_rows if "AppData" in str(row.get("source_dir", "")))
    system_font_count = sum(1 for row in font_rows if "Windows\\Fonts" in str(row.get("source_dir", "")) or "Windows/Fonts" in str(row.get("source_dir", "")))
    preferred = ["kaiu.ttf", "LHANDW.TTF", "comic.ttf", "msjh.ttc", "mingliu.ttc", "NotoSansTC-VF.ttf"]
    options = []
    for item in [settings.get("font_name", "kaiu.ttf"), *preferred, *fonts[:80]]:
        if item and item not in options:
            options.append(item)

    cols = st.columns(4)
    with cols[0]:
        metric_card("目前樣式", settings.get("style", "手帳版"), "圖片主題", "tone-accent")
    with cols[1]:
        metric_card("字體", settings.get("font_name", "kaiu.ttf"), "只存檔名，不存私人憑證", "tone-accent")
    with cols[2]:
        metric_card("重點色", settings.get("highlight_color", "#ffd2cc"), "critical 標記底色", "tone-accent")
    with cols[3]:
        metric_card("候選字體", str(len(fonts)), f"使用者 {user_font_count}｜系統 {system_font_count}", "tone-muted")

    with st.form("report_image_settings_form"):
        col_a, col_b, col_c = st.columns([1, 1, 1])
        with col_a:
            style = st.selectbox("圖片風格", ["手帳版", "簡潔版", "深色版"], index=["手帳版", "簡潔版", "深色版"].index(settings.get("style", "手帳版")), key="report_image_style")
        with col_b:
            font_name = st.selectbox("手寫 / 顯示字體", options, index=options.index(settings.get("font_name", "kaiu.ttf")) if settings.get("font_name", "kaiu.ttf") in options else 0, key="report_image_font_name")
        with col_c:
            highlight_color = st.color_picker("重點標記色", settings.get("highlight_color", "#ffd2cc"), key="report_image_highlight_color")
        pre_order = st.text_area("盤前區塊排序", value="、".join(settings.get("pre_section_order", [])), help="用逗號、頓號或換行分隔；例如：風險、重大新聞、持股、市場、觀察、任務。")
        after_order = st.text_area("盤後區塊排序", value="、".join(settings.get("after_section_order", [])), help="舊版圖片功能停用中；此設定不改原始文字報告。")
        submitted = st.form_submit_button("儲存舊版筆記圖設定", type="primary")
        if submitted:
            ok, message = save_report_image_settings(
                {
                    "style": style,
                    "font_name": font_name,
                    "highlight_color": highlight_color,
                    "pre_section_order": pre_order,
                    "after_section_order": after_order,
                }
            )
            (st.success if ok else st.warning)(message)
            if ok:
                st.rerun()


def _run_powershell_script(script_path: str) -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_path],
            capture_output=True,
            text=True,
            timeout=120,
            encoding="utf-8",
            errors="replace",
        )
    except Exception as exc:
        return False, f"排程註冊執行失敗：{type(exc).__name__}"
    output = (completed.stdout or completed.stderr or "").strip()
    safe_output = "\n".join(line for line in output.splitlines() if "api.telegram.org/bot" not in line and "TOKEN" not in line.upper())
    return completed.returncode == 0, safe_output[-1200:] if safe_output else f"exit={completed.returncode}"


def render_schedule_center() -> None:
    section_header("提醒排程中心", "集中查看盤前、盤後、主題提醒、盤中監控、本機同步與公開快照部署排程。")
    rows = build_schedule_center_rows()
    summary = summarize_schedule_center(rows)
    cols = st.columns(4)
    with cols[0]:
        metric_card("狀態", str(summary.get("status", "資料不足")), "Windows 工作排程", "tone-accent" if summary.get("status") == "全部已註冊" else "tone-warn")
    with cols[1]:
        metric_card("已註冊", f"{summary.get('registered', 0)}/{summary.get('total', 0)}", "Codex 指定任務", "tone-accent")
    with cols[2]:
        metric_card("未註冊", str(summary.get("missing", 0)), "可用下方按鈕註冊", "tone-warn" if summary.get("missing", 0) else "tone-muted")
    with cols[3]:
        metric_card("重疊風險", str(summary.get("overlap_count", 0)), f"高風險 {summary.get('high_risk_overlap_count', 0)}", "tone-warn" if summary.get("overlap_count", 0) else "tone-muted")

    action_cols = st.columns(3)
    with action_cols[0]:
        if st.button("檢查排程狀態", key="schedule_center_refresh", width="stretch"):
            st.rerun()
    with action_cols[1]:
        if st.button("註冊 / 更新本機資料排程", key="schedule_center_register_dashboard", width="stretch"):
            ok, output = _run_powershell_script(r"D:\CODEX\tw_stock_ai_dashboard_local\scripts\register_dashboard_auto_refresh.ps1")
            (st.success if ok else st.warning)(output)
    with action_cols[2]:
        if st.button("註冊 / 更新 Telegram 與主題提醒排程", key="schedule_center_register_telegram", width="stretch"):
            ok, output = _run_powershell_script(r"D:\CODEX\scripts\register_telegram_tasks.ps1")
            (st.success if ok else st.warning)(output)

    display = pd.DataFrame(rows)
    if display.empty:
        empty_state("目前無法讀取排程狀態。")
        return
    st.dataframe(
        display.rename(
            columns={
                "label": "項目",
                "category": "類型",
                "task_name": "工作名稱",
                "status": "狀態",
                "schedule": "預期時間",
                "next_run_time": "下次執行",
                "last_run_time": "上次執行",
                "last_result": "上次結果",
                "expected_command": "預期指令",
                "task_to_run": "實際指令",
            }
        )[["項目", "類型", "工作名稱", "狀態", "預期時間", "下次執行", "上次執行", "上次結果", "預期指令", "實際指令"]],
        width="stretch",
        hide_index=True,
    )

    overlaps = detect_schedule_overlaps(rows)
    st.markdown("**重複觸發偵測**")
    if overlaps:
        st.warning("偵測到可能互相重疊的 Windows 工作排程；系統只提示，不會自動修改排程。")
        st.dataframe(
            pd.DataFrame(overlaps).rename(
                columns={
                    "risk_level": "風險",
                    "tasks": "涉及任務",
                    "reason": "原因",
                    "suggestion": "建議",
                    "type": "類型",
                    "command": "指令",
                }
            )[["風險", "涉及任務", "類型", "原因", "建議", "指令"]],
            width="stretch",
            hide_index=True,
        )
    else:
        empty_state("目前沒有偵測到明顯重複觸發風險。")

    repair_plan = build_schedule_repair_plan(rows)
    with st.expander("排程衝突一鍵修復", expanded=bool(overlaps)):
        st.caption(repair_plan.get("message", "排程修復方案資料不足。"))
        actions = repair_plan.get("actions", [])
        if actions:
            st.dataframe(
                pd.DataFrame(actions).rename(
                    columns={
                        "label": "項目",
                        "task_name": "工作名稱",
                        "current_schedule": "目前/預期時間",
                        "recommended_time": "建議時間",
                        "expected_command": "指令",
                        "reason": "原因",
                    }
                )[["項目", "工作名稱", "目前/預期時間", "建議時間", "指令", "原因"]],
                width="stretch",
                hide_index=True,
            )
        st.warning("按下後會重建指定 Codex Windows 工作排程並套用建議時間；不會刪除其他非 Codex 排程。")
        if st.button("套用安全錯開排程", key="schedule_center_repair_conflicts", width="stretch"):
            ok, output = _run_powershell_script(str(repair_plan.get("script_path") or r"D:\CODEX\tw_stock_ai_dashboard_local\scripts\repair_codex_schedule_conflicts.ps1"))
            (st.success if ok else st.warning)(output)
            if ok:
                st.rerun()

    st.markdown("**推播歷史統計**")
    stats = read_telegram_push_daily_stats(days=7)
    if stats:
        st.dataframe(
            pd.DataFrame(stats).rename(
                columns={
                    "date": "日期",
                    "sent": "已送出",
                    "skipped_duplicate": "已跳過重複",
                    "skipped_concurrent": "並行跳過",
                    "failed": "失敗",
                    "preview": "預覽",
                    "no_event": "無事件",
                    "sent_sections": "實際送出段落",
                    "skipped_sections": "略過重複段落",
                    "duplicate_groups": "重複群組",
                }
            ),
            width="stretch",
            hide_index=True,
        )
    else:
        empty_state("目前沒有可統計的 Telegram 推播歷史。")

    recent = read_telegram_push_log()
    if recent:
        with st.expander("最近推播明細", expanded=False):
            st.dataframe(pd.DataFrame(recent), width="stretch", hide_index=True)


def render_today_task_settings_center() -> None:
    section_header("今日任務排序設定", "調整首頁今日任務、/today 與每日助理摘要的區塊順序。")
    settings = read_today_task_settings()
    presets = available_today_task_presets()
    current_order = [item for item in settings.get("custom_order", []) if item in TODAY_TASK_SECTIONS]
    for item in TODAY_TASK_SECTIONS:
        if item not in current_order:
            current_order.append(item)

    cols = st.columns(3)
    with cols[0]:
        metric_card("目前排序", settings.get("preset", "持股優先"), "影響首頁與 /today", "tone-accent")
    with cols[1]:
        metric_card("區塊數", str(len(current_order)), "可自訂順序", "tone-accent")
    with cols[2]:
        metric_card("空區塊", "顯示" if settings.get("show_empty_sections") else "隱藏", "資料不足時的顯示方式", "tone-muted")

    with st.form("today_task_settings_form"):
        preset = st.selectbox(
            "排序預設",
            presets,
            index=presets.index(settings.get("preset", "持股優先")) if settings.get("preset", "持股優先") in presets else 0,
            help="持股優先、新聞優先、資金輪動優先、觀察名單優先，或自訂。",
            key="today_task_preset",
        )
        order_text = st.text_area(
            "自訂區塊順序",
            value="、".join(current_order),
            help="用逗號、頓號或換行分隔。可用區塊：持股風控、重大新聞、市場背景、族群回測、觀察名單、資料健康、交易紀律、今日不要做。",
            key="today_task_order_text",
        )
        show_empty = st.checkbox("資料不足時也顯示空區塊", value=bool(settings.get("show_empty_sections", False)), key="today_task_show_empty")
        submitted = st.form_submit_button("儲存今日任務排序", type="primary")
        if submitted:
            ok, message = save_today_task_settings(
                {
                    "preset": preset,
                    "custom_order": order_text,
                    "show_empty_sections": show_empty,
                }
            )
            (st.success if ok else st.warning)(message)
            if ok:
                st.rerun()

    st.caption("目前順序：" + " → ".join(current_order))


def render_trade_review_center(current_trades: pd.DataFrame) -> None:
    section_header("交易檢討中心", "勝率、盈虧比、常見錯誤與下一步集中在持股管理，不再獨立分散。")
    summary = build_trade_review_summary(current_trades)
    metric_cols = st.columns(4)
    with metric_cols[0]:
        metric_card("交易筆數", str(summary.get("trade_count", 0)), "2026-04-01 起", "tone-accent")
    with metric_cols[1]:
        metric_card("勝率", summary.get("勝率", "資料不足"), f"有效交易 {summary.get('valid_count', 0)} 筆", "tone-accent" if summary.get("win_rate", 0) >= 55 else "tone-warn")
    with metric_cols[2]:
        metric_card("盈虧比", str(summary.get("profit_loss_ratio", 0)), "低於 1 需檢討停利停損", "tone-warn" if float(summary.get("profit_loss_ratio", 0) or 0) < 1 else "tone-accent")
    with metric_cols[3]:
        metric_card("狀態", summary.get("status", "資料不足"), "交易紀律摘要", "tone-warn" if summary.get("status") == "需檢討" else "tone-accent")

    for index, action in enumerate(summary.get("next_actions", []), start=1):
        rank_card(index, action, "待辦", "下次交易前先確認", "交易檢討", "tone-warn")

    cards = summary.get("cards", [])
    if not cards:
        empty_state("目前沒有足夠交易紀錄可產生檢討卡片。")
    else:
        cols = st.columns(2)
        for index, card in enumerate(cards[:8], start=1):
            with cols[(index - 1) % 2]:
                title = card.get("title") or card.get("name") or f"檢討 {index}"
                status = card.get("status") or card.get("score") or card.get("result") or "觀察"
                detail = card.get("detail") or card.get("summary") or card.get("reason") or ""
                rank_card(index, title, status, detail, card.get("suggestion", ""), "tone-warn" if "需" in str(status) or "虧" in str(detail) else "tone-accent")

    if current_trades.empty:
        empty_state("尚無交易紀錄。")
    else:
        preview_columns = [column for column in ["date", "stock_id", "stock_name", "side", "shares", "price", "note"] if column in current_trades.columns]
        st.dataframe(current_trades[preview_columns].tail(30).sort_values("date", ascending=False), width="stretch", hide_index=True)

trades = read_trades()
local_holdings = build_holdings_from_trades(trades)
broker_positions_cache = read_broker_positions_cache()
holdings = build_unified_holdings(local_holdings, broker_positions_cache)
if holdings.empty:
    holdings = local_holdings

with st.expander("後台管理：帳務同步", expanded=False):
    render_broker_account_section(local_holdings)

with st.expander("後台管理：舊版筆記圖設定（停用）", expanded=False):
    render_report_image_settings_center()

with st.expander("後台管理：提醒排程中心", expanded=False):
    render_schedule_center()

with st.expander("後台管理：今日任務排序", expanded=False):
    render_today_task_settings_center()

with st.expander("後台管理：提醒規則", expanded=False):
    render_alert_rule_center()

with st.expander("後台管理：提醒成效檢討", expanded=False):
    render_alert_effectiveness_center()

with st.expander("後台管理：交易檢討", expanded=False):
    render_trade_review_center(trades)

if trades.empty:
    section_header("交易紀錄", "目前還沒有交易資料。")
    empty_state("請先新增第一筆買進交易。")
    st.stop()

realized_total = 0.0
if not holdings.empty and "realized_pl" in holdings.columns:
    realized_total = float(pd.to_numeric(holdings["realized_pl"], errors="coerce").fillna(0).sum())

rows = []
for _, item in holdings.iterrows():
    stock_id = normalize_stock_id(item.get("stock_id", ""))
    stock_name = item.get("stock_name", stock_id)
    if is_savings_asset(stock_id, stock_name):
        continue
    result = analyze_single_stock(stock_id, stock_name, neutral_scores)
    shares = pd.to_numeric(item.get("shares", 0), errors="coerce")
    cost_price = pd.to_numeric(item.get("cost_price", 0), errors="coerce")
    realized_pl = pd.to_numeric(item.get("realized_pl", 0), errors="coerce")
    result["shares"] = 0 if pd.isna(shares) else shares
    result["cost_price"] = 0 if pd.isna(cost_price) else cost_price
    result["realized_pl"] = 0 if pd.isna(realized_pl) else realized_pl
    result["note"] = item.get("note", "")
    if "error" in result:
        result["profit_loss"] = None
        result["operation"] = f"資料錯誤：{result['error']}"
        result["win_rate_status"] = "資料不足"
        result["win_rate_risk_count"] = 0
    else:
        result["profit_loss"] = round((float(result["close"]) - float(result["cost_price"])) * float(result["shares"]), 2)
        result["profit_loss_pct"] = round((float(result["close"]) - float(result["cost_price"])) / float(result["cost_price"]) * 100, 2) if float(result["cost_price"] or 0) else 0
        result["operation"] = build_operation_suggestion(result)
        result["revenue_status"] = revenue_status_for_stock(stock_id)
        result["profit_advice"] = build_profit_taking_advice(result, result)
        price_df = fetch_stock_price(stock_id, period="6mo")
        indicators = add_technical_indicators(price_df)
        win_rate = analyze_win_rate_filters(stock_id, stock_name, indicators, result)
        result["win_rate_status"] = win_rate.get("summary_status", "👀 等待確認")
        result["win_rate_risk_count"] = win_rate.get("risk_count", 0)
    rows.append(result)

valid_rows = [row for row in rows if "error" not in row]
portfolio_risk = build_portfolio_risk_report(holdings)
portfolio_value = sum(float(row.get("close", 0) or 0) * float(row.get("shares", 0) or 0) for row in valid_rows)
portfolio_pl = sum(float(row.get("profit_loss", 0) or 0) for row in valid_rows)
risk_count = sum(1 for row in rows if "停損" in str(row.get("risk_notes", "")) or "跌破" in str(row.get("risk_notes", "")))
win_rate_risk_count = sum(1 for row in valid_rows if any(word in str(row.get("win_rate_status", "")) for word in ["風控", "風險"]))
trade_count = len(trades)
sell_count = int((trades["side"].astype(str) == "賣出").sum()) if "side" in trades.columns else 0

section_header("持股決策中心", "只看目前實際持股、部位集中度、停損距離與帳務同步狀態。")
decision_summary = portfolio_risk.get("summary", {})
source_meta = portfolio_risk.get("source", {}) or {}
decision_cols = st.columns(4)
with decision_cols[0]:
    metric_card("持股狀態", portfolio_risk.get("status", "資料不足"), "依目前實際持股風控摘要", "tone-warn" if portfolio_risk.get("status") in {"風控優先", "留意集中"} else "tone-accent")
with decision_cols[1]:
    metric_card("風控持股", str(decision_summary.get("risk_count", 0)), "先處理持股風險", "tone-warn" if decision_summary.get("risk_count", 0) else "tone-accent")
with decision_cols[2]:
    metric_card("最大單檔占比", f"{decision_summary.get('top_ratio', 0)}%", "超過 35% 留意集中", "tone-warn" if float(decision_summary.get("top_ratio", 0) or 0) >= 35 else "tone-accent")
with decision_cols[3]:
    metric_card("持股來源", source_meta.get("source", "資料不足"), str(source_meta.get("synced_at", "") or "時間不明")[:16], "tone-accent")

priority_actions = []
for risk_row in portfolio_risk.get("rows", []):
    if risk_row.get("risk_status") in {"風控優先", "減碼觀察"}:
        priority_actions.append(
            {
                "stock_id": risk_row.get("stock_id", ""),
                "stock_name": risk_row.get("stock_name", ""),
                "status": risk_row.get("risk_status", "風控"),
                "reason": f"占比 {risk_row.get('value_ratio', 0)}%，距停損 {fmt_number(risk_row.get('stop_gap_pct'), 2)}%。",
                "next_step": risk_row.get("action", "先檢查停損與部位。"),
                "priority": risk_row.get("max_loss_at_stop", risk_row.get("market_value", 0)),
            }
        )
if not priority_actions:
    priority_actions = [
        {
            "stock_id": row.get("stock_id", ""),
            "stock_name": row.get("stock_name", ""),
            "status": row.get("risk_status", "追蹤"),
            "reason": f"占比 {row.get('value_ratio', 0)}%，未實現損益 {fmt_number(row.get('pnl'), 0)}。",
            "next_step": row.get("action", "照既定停損與部位紀律追蹤。"),
            "priority": row.get("market_value", 0),
        }
        for row in portfolio_risk.get("rows", [])[:4]
    ]

if priority_actions:
    priority_cols = st.columns(2)
    for index, item in enumerate(priority_actions, start=1):
        with priority_cols[(index - 1) % 2]:
            bullet_card(
                f"#{index} {item.get('stock_name')} {item.get('stock_id')}",
                item.get("status", ""),
                {"來源": "實際持股風控", "原因": item.get("reason", ""), "下一步": item.get("next_step", "")},
                badges=["實際持股", item.get("status", "")],
                score=fmt_number(item.get("priority"), 0),
                tone="tone-warn" if item.get("status") in {"風控優先", "減碼觀察"} else "tone-accent",
            )
            go_to_stock_analysis_button(item.get("stock_id"), item.get("stock_name"), key=f"decision_go_{item.get('stock_id')}_{index}")
else:
    empty_state("目前沒有需要優先處理的決策卡。")

section_header("持股快覽", "目前持股優先採永豐庫存，本機交易紀錄用來檢討買賣邏輯。")
cols = st.columns(6)
with cols[0]:
    metric_card("持股總市值", fmt_number(portfolio_value, 0), "依最新收盤價估算", "tone-accent")
with cols[1]:
    metric_card("未實現損益", fmt_number(portfolio_pl, 0), "現價 - 平均成本", tone_for_number(portfolio_pl))
with cols[2]:
    metric_card("已實現損益", fmt_number(realized_total, 0), "賣出交易推算", tone_for_number(realized_total))
with cols[3]:
    metric_card("交易筆數", str(trade_count), f"賣出 {sell_count} 筆", "tone-accent")
with cols[4]:
    metric_card("風險持股", str(risk_count), "停損與跌破優先", "tone-warn" if risk_count else "tone-accent")
with cols[5]:
    metric_card("勝率風險持股", str(win_rate_risk_count), "假訊號與風控優先", "tone-warn" if win_rate_risk_count else "tone-accent")

render_period_pnl_summary(trades, holdings)
render_holding_action_list(portfolio_risk, holdings)
render_position_health_matrix(portfolio_risk)

section_header("獲利處理中心", "只列出未實現損益為正的持股，優先判斷續抱、部分停利或分批獲利了結。")
profit_rows = [row for row in valid_rows if float(row.get("profit_loss", 0) or 0) > 0]
if profit_rows:
    profit_cols = st.columns(3)
    sorted_profit_rows = sorted(profit_rows, key=lambda item: item.get("profit_loss_pct", 0), reverse=True)
    for index, row in enumerate(sorted_profit_rows, start=1):
        with profit_cols[(index - 1) % 3]:
            advice = row.get("profit_advice", {}) or build_profit_taking_advice(row, row)
            action = advice.get("profit_action", "續抱移動停利")
            action_tone = "tone-warn" if action in {"部分停利", "分批停利", "全部獲利了結"} else "tone-accent"
            render_record_card(
                f"{row.get('stock_name')} {row.get('stock_id')}",
                action,
                {
                    "未實現損益": fmt_number(row.get("profit_loss"), 0),
                    "損益率": f"{row.get('profit_loss_pct', 0):+.2f}%",
                    "建議處理": f"{action}，{advice.get('suggested_sell_ratio', '0%')}",
                    "原因": advice.get("reason", "目前未觸發明確停利訊號"),
                    "下一步": advice.get("next_step", "續看量價、壓力與籌碼變化"),
                    "風險提示": advice.get("risk_note", "研究參考，不構成投資建議"),
                },
                badges=[action, advice.get("suggested_sell_ratio", ""), row.get("status", "")],
                score=fmt_number(row.get("profit_loss"), 0),
                score_tone=action_tone,
            )
            go_to_stock_analysis_button(row.get("stock_id"), row.get("stock_name"), key=f"profit_go_{row.get('stock_id')}_{index}")
else:
    empty_state("目前沒有未實現損益為正的持股。先維持風控檢查，不強行產生停利建議。")

section_header("我的持股", "精簡顯示目前持股重點；詳細技術、籌碼與圖表請點進個股分析。")
if valid_rows:
    card_cols = st.columns(3)
    for index, row in enumerate(sorted(valid_rows, key=lambda item: item.get("profit_loss", 0), reverse=True), start=1):
        with card_cols[(index - 1) % 3]:
            revenue = row.get("revenue_status", {}) or {}
            advice = row.get("profit_advice", {}) or build_profit_taking_advice(row, row)
            is_profitable = float(row.get("profit_loss", 0) or 0) > 0
            card_subtitle = advice.get("profit_action", "") if is_profitable else row.get("operation", "")
            render_record_card(
                f"{row.get('stock_name')} {row.get('stock_id')}",
                card_subtitle,
                {
                    "持股": f"{safe_int(row.get('shares', 0)):,} 股",
                    "平均成本": fmt_number(row.get("cost_price"), 2),
                    "現價": fmt_number(row.get("close"), 2),
                    "未實現損益": fmt_number(row.get("profit_loss"), 0),
                    "損益率": f"{row.get('profit_loss_pct', 0):+.2f}%",
                    "停利建議": advice.get("profit_action", "未達停利條件"),
                    "處理比例": advice.get("suggested_sell_ratio", "0%"),
                    "技術": row.get("status", ""),
                    "風險": row.get("risk_notes", "") or "無明確警示",
                },
                badges=[revenue.get("status", ""), row.get("status", ""), advice.get("profit_action", "")],
                score=fmt_number(row.get("profit_loss"), 0),
                score_tone=tone_for_number(row.get("profit_loss")),
            )
            go_to_stock_analysis_button(row.get("stock_id"), row.get("stock_name"), key=f"holding_go_{row.get('stock_id')}_{index}")
else:
    empty_state("目前沒有可顯示的持股。若你已全部賣出，請查看下方交易紀錄與已實現損益。")

with st.expander("後台管理：完整診斷與舊版圖表", expanded=False):
    section_header("持股檢查完成", "完整診斷保留在後台，日常先看上方行動清單與健康矩陣。")
    risk_summary = portfolio_risk.get("summary", {})
    risk_cols = st.columns(5)
    with risk_cols[0]:
        metric_card("總曝險", fmt_number(risk_summary.get("total_value", 0), 0), "目前持股估算", "tone-accent")
    with risk_cols[1]:
        metric_card("風控持股", str(risk_summary.get("risk_count", 0)), portfolio_risk.get("status", ""), "tone-warn" if risk_summary.get("risk_count", 0) else "tone-accent")
    with risk_cols[2]:
        metric_card("最大單檔占比", f"{risk_summary.get('top_ratio', 0)}%", "超過 35% 留意集中", "tone-warn" if float(risk_summary.get("top_ratio", 0) or 0) >= 35 else "tone-accent")
    with risk_cols[3]:
        metric_card("停損曝險", fmt_number(risk_summary.get("max_loss_at_stop", 0), 0), "跌到短線停損估算", "tone-warn")
    with risk_cols[4]:
        metric_card("產業數", str(risk_summary.get("industry_count", 0)), "產業分散度", "tone-accent")

    render_portfolio_dashboard(portfolio_risk, trades)
    legacy_rows = _chart_rows_from_risk(portfolio_risk)
    if not legacy_rows.empty:
        _render_risk_priority(legacy_rows)

    section_header("綜合交易診斷", "這裡看整體交易習慣，不再逐筆列出每一檔的優缺點。")
    diagnosis_cards = build_integrated_trade_diagnosis(trades, start_date="2026-04-01")
    diagnosis_cols = st.columns(2)
    for index, card in enumerate(diagnosis_cards, start=1):
        with diagnosis_cols[(index - 1) % 2]:
            render_record_card(card.get("title", ""), card.get("status", ""), card.get("fields", {}), badges=[card.get("status", "")])

    section_header("7 大交易邏輯", "統計 2026/04 起交易頻率、買賣結構、集中度、追高、出場與停損紀律。")
    logic_cards = build_trade_logic_cards(trades, start_date="2026-04-01")
    logic_cols = st.columns(3)
    for index, card in enumerate(logic_cards, start=1):
        with logic_cols[(index - 1) % 3]:
            render_record_card(card.get("title", ""), card.get("status", ""), card.get("fields", {}), badges=[card.get("status", "")])

    section_header("交易紀律週/月統計", "檢查交易節奏、追高比例、停損執行率與最常犯錯。")
    period_cards = build_trade_period_stats(trades, start_date="2026-04-01")
    period_cols = st.columns(3)
    for index, card in enumerate(period_cards, start=1):
        with period_cols[(index - 1) % 3]:
            render_record_card(card.get("title", ""), card.get("status", ""), card.get("fields", {}), badges=[card.get("status", "")])

    section_header("交易勝率總覽", "已實現勝率只計入能配對成本的賣出交易；未平倉交易用交易品質分檢討。")
    win_rate_summary = calculate_trade_win_rate(trades, start_date="2026-04-01")
    enriched_trades = enrich_trade_cards(trades, start_date="2026-04-01")
    quality_avg = pd.to_numeric(enriched_trades.get("quality_score", pd.Series(dtype=float)), errors="coerce").mean() if not enriched_trades.empty else 0
    win_cols = st.columns(7)
    with win_cols[0]:
        metric_card("已實現勝率", f"{win_rate_summary.get('win_rate', 0):.1f}%", f"有效 {win_rate_summary.get('valid_count', 0)} 筆", "tone-accent" if float(win_rate_summary.get("win_rate", 0) or 0) >= 50 else "tone-warn")
    with win_cols[1]:
        metric_card("勝筆 / 敗筆", f"{win_rate_summary.get('win_count', 0)} / {win_rate_summary.get('loss_count', 0)}", "已平倉結果", "tone-accent")
    with win_cols[2]:
        metric_card("平均獲利", fmt_number(win_rate_summary.get("avg_win", 0), 0), "獲利交易平均", "tone-up")
    with win_cols[3]:
        metric_card("平均虧損", fmt_number(win_rate_summary.get("avg_loss", 0), 0), "虧損交易平均", "tone-warn")
    with win_cols[4]:
        metric_card("盈虧比", fmt_number(win_rate_summary.get("profit_loss_ratio", 0), 2), "平均獲利 / 平均虧損", "tone-accent")
    with win_cols[5]:
        metric_card("交易品質分", fmt_number(quality_avg if not pd.isna(quality_avg) else 0, 0), "未平倉也納入", "tone-accent" if quality_avg >= 70 else "tone-warn")
    with win_cols[6]:
        metric_card("成本不足", str(win_rate_summary.get("missing_cost_count", 0)), "不列入勝率分母", "tone-warn" if win_rate_summary.get("missing_cost_count", 0) else "tone-accent")

with st.expander("後台管理：交易資料維護與匯入", expanded=False):
    render_trade_maintenance(trades)
