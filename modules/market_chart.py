from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.graph_objects as go

from modules.ui_components import dark_plotly_layout


MARKET_COLORS = {
    "加權指數": "#2563eb",
    "櫃買指數": "#0f766e",
    "台指期貨（日盤）": "#f97316",
    "台指電子盤（夜盤）": "#fb923c",
    "費城半導體": "#7c3aed",
    "那斯達克": "#db2777",
    "標普500": "#0891b2",
    "道瓊": "#64748b",
}


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def build_market_trend_frame(items: list[dict], mode: str = "近 60 日漲跌幅 %") -> pd.DataFrame:
    rows = []
    value_field = "pct_change" if mode == "近 60 日漲跌幅 %" else "close"
    for item in items:
        history = item.get("history")
        if history is None or history.empty:
            continue
        work = history.tail(60).copy()
        first_close = _num(work.iloc[0].get("close"), 0)
        for _, row in work.iterrows():
            close = _num(row.get("close"), 0)
            pct_change = (close / first_close - 1) * 100 if first_close else 0
            rows.append(
                {
                    "date": row.get("date"),
                    "name": item.get("name", ""),
                    "close": close,
                    "pct_change": pct_change,
                    "value": pct_change if value_field == "pct_change" else close,
                }
            )
    return pd.DataFrame(rows)


def _item_change_pct(item: dict[str, Any], history: Any) -> float | None:
    direct = pd.to_numeric(item.get("change_pct"), errors="coerce")
    if not pd.isna(direct):
        return float(direct)
    if history is None or getattr(history, "empty", True) or len(history) < 2:
        return None
    latest = _num(history.iloc[-1].get("close"), 0)
    previous = _num(history.iloc[-2].get("close"), 0)
    if not previous:
        return None
    return (latest / previous - 1) * 100


def _summarize_us_tech(items: list[dict]) -> dict[str, str]:
    lookup = {str(item.get("name", "")): item for item in items}
    sox = lookup.get("費城半導體", {})
    nasdaq = lookup.get("那斯達克", {})
    sox_change = _item_change_pct(sox, sox.get("history")) if sox else None
    nasdaq_change = _item_change_pct(nasdaq, nasdaq.get("history")) if nasdaq else None
    if sox_change is None and nasdaq_change is None:
        return {"us_tech_status": "美股科技資料不足", "us_tech_detail": "費半 --｜那斯達克 --"}
    available = [value for value in [sox_change, nasdaq_change] if value is not None]
    avg_change = sum(available) / len(available)
    if avg_change > 0.4:
        status = "美股半導體偏強"
    elif avg_change < -0.4:
        status = "美股半導體偏弱"
    else:
        status = "美股科技震盪"
    sox_text = "--" if sox_change is None else f"{sox_change:+.2f}%"
    nasdaq_text = "--" if nasdaq_change is None else f"{nasdaq_change:+.2f}%"
    return {"us_tech_status": status, "us_tech_detail": f"費半 {sox_text}｜那斯達克 {nasdaq_text}"}


def summarize_market_trend(items: list[dict]) -> dict[str, Any]:
    summary = {}
    risk_count = 0
    taiwan_index_names = {"加權指數", "櫃買指數"}
    for item in items:
        name = item.get("name", "")
        history = item.get("history")
        if history is None or history.empty or len(history) < 25:
            summary[name] = {"status": "資料不足", "change20": "--", "ma20": "--"}
            if name in taiwan_index_names:
                risk_count += 1
            continue
        work = history.copy()
        work["ma20"] = pd.to_numeric(work["close"], errors="coerce").rolling(window=20, min_periods=5).mean()
        latest = work.iloc[-1]
        past = work.iloc[-21] if len(work) >= 21 else work.iloc[0]
        close = _num(latest.get("close"), 0)
        ma20 = _num(latest.get("ma20"), 0)
        past_close = _num(past.get("close"), close)
        change20 = (close / past_close - 1) * 100 if past_close else 0
        if close > ma20 and change20 > 0:
            status = "趨勢偏多"
        elif close < ma20 and change20 < 0:
            status = "轉弱留意"
            if name in taiwan_index_names:
                risk_count += 1
        else:
            status = "區間震盪"
        summary[name] = {
            "status": status,
            "change20": f"{change20:+.2f}%",
            "ma20": f"{ma20:,.2f}",
            "close": f"{close:,.2f}",
        }

    if risk_count >= 2:
        market_status = "風控優先"
        chase_advice = "大盤與櫃買同步轉弱，不適合追價。"
    elif risk_count == 1:
        market_status = "保守觀察"
        chase_advice = "至少一個指數轉弱，個股要等量價確認。"
    else:
        market_status = "正常觀察"
        chase_advice = "可觀察強勢股，但仍避免乖離過大追價。"
    output = {"items": summary, "market_status": market_status, "chase_advice": chase_advice}
    output.update(_summarize_us_tech(items))
    return output


def build_market_trend_chart(items: list[dict], mode: str = "近 60 日漲跌幅 %", height: int = 430) -> go.Figure:
    chart_df = build_market_trend_frame(items, mode=mode)
    fig = go.Figure()
    if chart_df.empty:
        return dark_plotly_layout(fig, height=height)

    for name, group in chart_df.groupby("name", sort=False):
        color = MARKET_COLORS.get(name, "#f472b6")
        suffix = "%" if mode == "近 60 日漲跌幅 %" else ""
        fig.add_trace(
            go.Scatter(
                x=group["date"],
                y=group["value"],
                mode="lines",
                name=name,
                line=dict(color=color, width=2.8),
                hovertemplate=f"{name}<br>%{{x|%Y-%m-%d}}<br>%{{y:.2f}}{suffix}<extra></extra>",
            )
        )
        latest = group.iloc[-1]
        label_value = f"{latest['value']:+.2f}%" if mode == "近 60 日漲跌幅 %" else f"{latest['value']:,.2f}"
        fig.add_annotation(
            x=latest["date"],
            y=latest["value"],
            text=f"{name} {label_value}",
            showarrow=False,
            xanchor="left",
            yanchor="middle",
            xshift=8,
            font=dict(color="#0f172a", size=13),
            bgcolor="rgba(255, 255, 255, 0.92)",
            bordercolor=color,
            borderwidth=1,
            borderpad=4,
        )

    if mode == "近 60 日漲跌幅 %":
        fig.add_hline(y=0, line_color="rgba(100, 116, 139, 0.34)", line_width=1, line_dash="dot")
        y_title = "近 60 日漲跌幅 %"
    else:
        y_title = "指數"
    fig = dark_plotly_layout(fig, height=height)
    fig.update_layout(
        margin=dict(l=58, r=145, t=52, b=42),
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="right", x=1, font=dict(color="#0f172a")),
        font=dict(color="#0f172a"),
    )
    fig.update_xaxes(title_text="", tickfont=dict(color="#475569"), gridcolor="rgba(148,163,184,0.14)")
    fig.update_yaxes(title_text=y_title, tickfont=dict(color="#475569"), title_font=dict(color="#0f172a"), gridcolor="rgba(148,163,184,0.14)")
    return fig
