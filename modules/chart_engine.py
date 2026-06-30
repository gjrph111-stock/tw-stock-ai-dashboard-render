from __future__ import annotations

from typing import Iterable

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from modules.ui_components import dark_plotly_layout


UP_COLOR = "#e11d48"
DOWN_COLOR = "#059669"
ACCENT = "#2563eb"
YELLOW = "#f59e0b"
BLUE = "#38bdf8"
PURPLE = "#f472b6"
WHITE_MA = "#0f172a"
MUTED = "rgba(100, 116, 139, 0.58)"


def _num(value, default=None):
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _parse_range_text(value: str) -> tuple[float | None, float | None]:
    text = str(value or "").replace("～", "~").replace("-", "~")
    if "~" not in text:
        number = _num(text)
        return number, number
    parts = [part.strip() for part in text.split("~") if part.strip()]
    if len(parts) < 2:
        return None, None
    low = _num(parts[0])
    high = _num(parts[1])
    if low is None or high is None:
        return None, None
    return min(low, high), max(low, high)


def _adjust_level_positions(levels: list[dict], df: pd.DataFrame) -> list[dict]:
    if not levels or df.empty:
        return levels
    price_range = _num(df["high"].max(), 0) - _num(df["low"].min(), 0)
    min_gap = max(price_range * 0.045, 0.01)
    sorted_levels = sorted(levels, key=lambda item: item["value"])
    previous_y = None
    for item in sorted_levels:
        y = item["value"]
        if previous_y is not None and y - previous_y < min_gap:
            y = previous_y + min_gap
        item["label_y"] = y
        previous_y = y
    return levels


def _add_level_annotation(fig, level: dict) -> None:
    fig.add_annotation(
        x=0.985,
        xref="x domain",
        y=level["label_y"],
        yref="y",
        text=f"{level['label']} {level['value']:.2f}",
        showarrow=False,
        xanchor="right",
        yanchor="middle",
        align="right",
        font=dict(color="#0f172a", size=12),
        bgcolor=level["bgcolor"],
        bordercolor=level["color"],
        borderwidth=1,
        borderpad=4,
    )


def _fmt(value, digits: int = 2) -> str:
    number = _num(value)
    if number is None:
        return "--"
    return f"{number:,.{digits}f}"


def _line(fig, df: pd.DataFrame, column: str, name: str, color: str, width: float = 1.25, row: int = 1) -> None:
    if column not in df.columns:
        return
    fig.add_trace(
        go.Scatter(
            x=df["date"],
            y=df[column],
            mode="lines",
            name=name,
            line=dict(color=color, width=width),
            hovertemplate=f"{name}: %{{y:.2f}}<extra></extra>",
        ),
        row=row,
        col=1,
    )


def _add_price_levels(fig, result: dict, df: pd.DataFrame) -> None:
    if df.empty:
        return
    levels = []
    for key, label, color in [
        ("support", "支撐", "rgba(52, 211, 153, 0.72)"),
        ("resistance", "壓力", "rgba(248, 113, 113, 0.72)"),
    ]:
        value = _num(result.get(key))
        if value is None:
            continue
        fig.add_hline(
            y=value,
            line_width=1,
            line_dash="dot",
            line_color=color,
            row=1,
            col=1,
        )
        levels.append(
            {
                "label": label,
                "value": value,
                "color": color,
                "bgcolor": "rgba(255, 250, 243, 0.92)",
            }
        )

    for key, label, color in [
        ("stable_zone", "穩健觀察", "rgba(251, 191, 36, 0.12)"),
        ("low_buy_zone", "低接觀察", "rgba(251, 146, 60, 0.10)"),
    ]:
        low, high = _parse_range_text(result.get(key, ""))
        if low is None or high is None:
            continue
        fig.add_hrect(y0=low, y1=high, fillcolor=color, line_width=0, row=1, col=1)

    stop = _num(result.get("short_stop"))
    if stop is not None:
        fig.add_hline(
            y=stop,
            line_width=1,
            line_dash="dash",
            line_color="rgba(251, 146, 60, 0.86)",
            row=1,
            col=1,
        )
        levels.append(
            {
                "label": "短線停損",
                "value": stop,
                "color": "rgba(251, 146, 60, 0.86)",
                "bgcolor": "rgba(255, 250, 243, 0.92)",
            }
        )
    atr_stop = _num(result.get("atr_stop"))
    if atr_stop is not None:
        fig.add_hline(
            y=atr_stop,
            line_width=1,
            line_dash="dashdot",
            line_color="rgba(192, 132, 252, 0.88)",
            row=1,
            col=1,
        )
        levels.append(
            {
                "label": "ATR停損",
                "value": atr_stop,
                "color": "rgba(192, 132, 252, 0.88)",
                "bgcolor": "rgba(255, 250, 243, 0.92)",
            }
        )
    for level in _adjust_level_positions(levels, df):
        _add_level_annotation(fig, level)


def _add_mitake_header(fig, df: pd.DataFrame) -> None:
    if df.empty:
        return
    latest = df.iloc[-1]
    date_text = pd.to_datetime(latest.get("date"), errors="coerce")
    date_label = date_text.strftime("%y/%m/%d") if not pd.isna(date_text) else "--"
    header = (
        f"日線　開:<span style='color:#ff6b6b'>{_fmt(latest.get('open'))}</span>　"
        f"高:<span style='color:#ff6b6b'>{_fmt(latest.get('high'))}</span>　"
        f"低:<span style='color:#4ade80'>{_fmt(latest.get('low'))}</span>　"
        f"收:<span style='color:#4ade80'>{_fmt(latest.get('close'))}</span>　"
        f"量:<span style='color:#475569'>{_fmt(latest.get('volume'), 0)}</span>　{date_label}"
    )
    ma_header = (
        f"均線:<span style='color:{YELLOW}'>SMA(5) {_fmt(latest.get('ma5'))}</span>　"
        f"<span style='color:{ACCENT}'>SMA(10) {_fmt(latest.get('ma10'))}</span>　"
        f"<span style='color:{PURPLE}'>SMA(20) {_fmt(latest.get('ma20'))}</span>　"
        f"<span style='color:{WHITE_MA}'>SMA(60) {_fmt(latest.get('ma60'))}</span>"
    )
    for y, text in [(1.075, header), (1.035, ma_header)]:
        fig.add_annotation(
            x=0,
            y=y,
            xref="paper",
            yref="paper",
            text=text,
            showarrow=False,
            xanchor="left",
            yanchor="bottom",
            align="left",
            font=dict(color="#0f172a", size=14),
            bgcolor="rgba(0,0,0,0)",
        )


def _add_high_low_labels(fig, df: pd.DataFrame) -> None:
    if df.empty or "high" not in df.columns or "low" not in df.columns:
        return
    high_idx = df["high"].astype(float).idxmax()
    low_idx = df["low"].astype(float).idxmin()
    high_row = df.loc[high_idx]
    low_row = df.loc[low_idx]
    fig.add_annotation(
        x=high_row["date"],
        y=high_row["high"],
        text=f"最高: {_fmt(high_row['high'])}",
        showarrow=True,
        arrowhead=2,
        ax=0,
        ay=-28,
        font=dict(color="#ff6b6b", size=13),
        arrowcolor="#ff6b6b",
        bgcolor="rgba(255,255,255,0.92)",
        bordercolor="#ff6b6b",
        borderwidth=1,
        row=1,
        col=1,
    )
    fig.add_annotation(
        x=low_row["date"],
        y=low_row["low"],
        text=f"最低: {_fmt(low_row['low'])}",
        showarrow=True,
        arrowhead=2,
        ax=0,
        ay=28,
        font=dict(color="#4ade80", size=13),
        arrowcolor="#4ade80",
        bgcolor="rgba(255,255,255,0.92)",
        bordercolor="#4ade80",
        borderwidth=1,
        row=1,
        col=1,
    )


def _volume_colors(df: pd.DataFrame) -> list[str]:
    colors = []
    for _, row in df.iterrows():
        colors.append(UP_COLOR if _num(row.get("close"), 0) >= _num(row.get("open"), 0) else DOWN_COLOR)
    return colors


def build_trading_chart(
    indicator_df: pd.DataFrame,
    result: dict | None = None,
    overlays: Iterable[str] | None = None,
    sub_indicator: str = "MACD",
    height: int = 820,
    chart_mode: str = "三竹看盤",
) -> go.Figure:
    result = result or {}
    overlays = set(overlays or [])
    df = indicator_df.copy() if indicator_df is not None else pd.DataFrame()
    if df.empty:
        return dark_plotly_layout(go.Figure(), height=height)
    if "date" not in df.columns:
        df = df.reset_index().rename(columns={"index": "date"})
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    if df.empty:
        return dark_plotly_layout(go.Figure(), height=height)
    x_min = df["date"].min()
    x_max = df["date"].max()

    mitake_mode = chart_mode == "三竹看盤"
    stockintelli_mode = chart_mode == "StockIntelli 風格"
    show_third_row = sub_indicator not in {"成交量", ""}
    rows = 4 if mitake_mode else 3 if show_third_row else 2
    row_heights = [0.50, 0.17, 0.18, 0.15] if mitake_mode else [0.66, 0.16, 0.18] if show_third_row else [0.74, 0.26]
    fig = make_subplots(
        rows=rows,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.025,
        row_heights=row_heights,
        specs=[[{"secondary_y": False}]] * rows,
    )

    fig.add_trace(
        go.Candlestick(
            x=df["date"],
            open=df["open"],
            high=df["high"],
            low=df["low"],
            close=df["close"],
            name="K線",
            increasing_line_color=UP_COLOR,
            increasing_fillcolor=UP_COLOR,
            decreasing_line_color=DOWN_COLOR,
            decreasing_fillcolor=DOWN_COLOR,
            hovertemplate="開 %{open:.2f}<br>高 %{high:.2f}<br>低 %{low:.2f}<br>收 %{close:.2f}<extra></extra>",
        ),
        row=1,
        col=1,
    )

    ma_styles = {
        "MA5": ("ma5", "MA5", YELLOW),
        "MA10": ("ma10", "MA10", ACCENT),
        "MA20": ("ma20", "MA20", PURPLE),
        "MA60": ("ma60", "MA60", WHITE_MA),
        "MA120": ("ma120", "MA120", "#f472b6"),
        "MA240": ("ma240", "MA240", "#94a3b8"),
    }
    for overlay, (column, name, color) in ma_styles.items():
        if overlay in overlays:
            _line(fig, df, column, name, color, row=1)

    if "VWAP" in overlays:
        _line(fig, df, "vwap", "VWAP", "#0f766e", 1.6, row=1)

    if "Bollinger" in overlays:
        _line(fig, df, "bb_high", "BB上緣", "rgba(251, 146, 60, 0.70)", 1.0, row=1)
        _line(fig, df, "bb_mid", "BB中線", "rgba(100, 116, 139, 0.42)", 1.0, row=1)
        _line(fig, df, "bb_low", "BB下緣", "rgba(251, 146, 60, 0.70)", 1.0, row=1)

    if "支撐壓力" in overlays or "買點停損" in overlays:
        _add_price_levels(fig, result, df)

    volume_row = 3 if mitake_mode else 2
    fig.add_trace(
        go.Bar(
            x=df["date"],
            y=df["volume"],
            name="成交量",
            marker_color=_volume_colors(df),
            opacity=0.72,
            hovertemplate="量 %{y:,.0f}<extra></extra>",
        ),
        row=volume_row,
        col=1,
    )
    _line(fig, df, "volume_ma20", "量MA20", YELLOW, 1.1, row=volume_row)

    if mitake_mode:
        hist_colors = [UP_COLOR if _num(value, 0) >= 0 else DOWN_COLOR for value in df.get("macd_hist", [])]
        fig.add_trace(go.Bar(x=df["date"], y=df["macd_hist"], name="DIF柱", marker_color=hist_colors, opacity=0.9), row=2, col=1)
        _line(fig, df, "macd", "DIF(12-26)", YELLOW, 1.25, row=2)
        _line(fig, df, "macd_signal", "MACD(9)", ACCENT, 1.25, row=2)
        _line(fig, df, "kdj_k", "%KS(9,3)", YELLOW, 1.2, row=4)
        _line(fig, df, "kdj_d", "%DS(9,3)", ACCENT, 1.2, row=4)
        fig.add_hline(y=80, line_width=1, line_dash="dot", line_color=MUTED, row=4, col=1)
        fig.add_hline(y=50, line_width=1, line_dash="dot", line_color="rgba(100,116,139,0.26)", row=4, col=1)
        fig.add_hline(y=20, line_width=1, line_dash="dot", line_color=MUTED, row=4, col=1)
    elif show_third_row:
        row = 3
        if sub_indicator == "KDJ":
            _line(fig, df, "kdj_k", "K", ACCENT, row=row)
            _line(fig, df, "kdj_d", "D", YELLOW, row=row)
            _line(fig, df, "kdj_j", "J", PURPLE, row=row)
            fig.add_hline(y=80, line_width=1, line_dash="dot", line_color=MUTED, row=row, col=1)
            fig.add_hline(y=20, line_width=1, line_dash="dot", line_color=MUTED, row=row, col=1)
        elif sub_indicator == "RSI":
            _line(fig, df, "rsi", "RSI", ACCENT, 1.4, row=row)
            fig.add_hline(y=70, line_width=1, line_dash="dot", line_color="rgba(248,113,113,0.65)", row=row, col=1)
            fig.add_hline(y=50, line_width=1, line_dash="dot", line_color=MUTED, row=row, col=1)
            fig.add_hline(y=30, line_width=1, line_dash="dot", line_color="rgba(52,211,153,0.65)", row=row, col=1)
        elif sub_indicator == "ADX":
            _line(fig, df, "adx", "ADX", YELLOW, 1.35, row=row)
            _line(fig, df, "plus_di", "+DI", UP_COLOR, 1.15, row=row)
            _line(fig, df, "minus_di", "-DI", DOWN_COLOR, 1.15, row=row)
            fig.add_hline(y=20, line_width=1, line_dash="dot", line_color=MUTED, row=row, col=1)
        else:
            hist_colors = [UP_COLOR if _num(value, 0) >= 0 else DOWN_COLOR for value in df.get("macd_hist", [])]
            fig.add_trace(go.Bar(x=df["date"], y=df["macd_hist"], name="MACD柱", marker_color=hist_colors, opacity=0.72), row=row, col=1)
            _line(fig, df, "macd", "MACD", ACCENT, 1.25, row=row)
            _line(fig, df, "macd_signal", "Signal", YELLOW, 1.25, row=row)

    fig = dark_plotly_layout(fig, height=height)
    fig.update_layout(
        hovermode="x unified",
        dragmode="pan",
        bargap=0.08 if mitake_mode else 0.14,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(255,255,255,0.98)" if mitake_mode else "rgba(255,255,255,0.96)" if stockintelli_mode else "rgba(255,255,255,0.96)",
        margin=dict(l=38, r=82, t=118 if mitake_mode else 104, b=38),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.09,
            xanchor="right",
            x=1,
            font=dict(color="#0f172a", size=12),
            bgcolor="rgba(255, 255, 255, 0.90)",
            bordercolor="rgba(148, 163, 184, 0.24)",
            borderwidth=1,
        ),
    )
    if not mitake_mode:
        fig.update_layout(
            xaxis=dict(
                rangeselector=dict(
                    buttons=[
                        dict(count=1, label="1M", step="month", stepmode="backward"),
                        dict(count=3, label="3M", step="month", stepmode="backward"),
                        dict(count=6, label="6M", step="month", stepmode="backward"),
                        dict(count=1, label="1Y", step="year", stepmode="backward"),
                    ],
                    bgcolor="rgba(255, 255, 255, 0.92)",
                    activecolor="#dbeafe",
                    font=dict(color="#0f172a"),
                )
            )
        )
    fig.update_xaxes(
        type="date",
        range=[x_min, x_max],
        autorange=False,
        rangeslider_visible=False,
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikecolor="rgba(100,116,139,0.32)",
        gridcolor="rgba(148,163,184,0.18)" if mitake_mode else "rgba(148,163,184,0.14)",
        tickfont=dict(color="#475569"),
        title_text="",
    )
    fig.update_yaxes(
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikecolor="rgba(100,116,139,0.32)",
        gridcolor="rgba(148,163,184,0.18)" if mitake_mode else "rgba(148,163,184,0.14)",
        tickfont=dict(color="#475569"),
    )
    if mitake_mode:
        fig.update_yaxes(side="right")
    fig.update_yaxes(title_text="價格", row=1, col=1)
    if mitake_mode:
        fig.update_yaxes(title_text="MACD", row=2, col=1)
        fig.update_yaxes(title_text="成交量", row=3, col=1)
        fig.update_yaxes(title_text="KD", row=4, col=1)
        _add_mitake_header(fig, df)
        _add_high_low_labels(fig, df)
    else:
        fig.update_yaxes(title_text="成交量", row=2, col=1)
        if stockintelli_mode:
            fig.update_layout(
                legend=dict(
                    orientation="h",
                    yanchor="bottom",
                    y=1.06,
                    xanchor="right",
                    x=1,
                    font=dict(color="#0f172a", size=12),
                    bgcolor="rgba(255, 255, 255, 0.90)",
                    bordercolor="rgba(148, 163, 184, 0.26)",
                    borderwidth=1,
                )
            )
    if show_third_row and not mitake_mode:
        fig.update_yaxes(title_text=sub_indicator, row=3, col=1)
    for annotation in fig.layout.annotations or []:
        if str(getattr(annotation, "text", "")).strip().lower() == "undefined":
            annotation.text = ""
    return fig
