import pandas as pd


def _format_price(value) -> str:
    if value is None or pd.isna(value):
        return "資料不足"
    return f"{float(value):.2f}"


def calculate_stop_loss(row) -> dict:
    return {
        "short_stop": _format_price(row.get("ma10")),
        "swing_stop": _format_price(row.get("ma20")),
        "hard_stop": _format_price(row.get("recent_low")),
    }


def generate_risk_notes(row) -> str:
    notes = []
    close = row.get("close")
    open_price = row.get("open")
    ma10 = row.get("ma10")
    ma20 = row.get("ma20")
    recent_low = row.get("recent_low")
    rsi = row.get("rsi")
    volume = row.get("volume")
    volume_ma5 = row.get("volume_ma5")

    if close is not None and ma10 is not None and not pd.isna(close) and not pd.isna(ma10) and close < ma10:
        notes.append("短線轉弱")
    if close is not None and ma20 is not None and not pd.isna(close) and not pd.isna(ma20) and close < ma20:
        notes.append("波段轉弱")
    if close is not None and recent_low is not None and not pd.isna(close) and not pd.isna(recent_low) and close < recent_low:
        notes.append("跌破前低，停損風險")
    if rsi is not None and not pd.isna(rsi) and rsi > 75:
        notes.append("RSI 過熱")
    if (
        volume is not None
        and volume_ma5 is not None
        and close is not None
        and open_price is not None
        and not pd.isna(volume)
        and not pd.isna(volume_ma5)
        and not pd.isna(close)
        and not pd.isna(open_price)
        and volume_ma5 > 0
        and volume > volume_ma5 * 2
        and close < open_price
    ):
        notes.append("爆量黑 K 風險")
    return "、".join(notes) if notes else "無"
