import pandas as pd


def _value(row, field):
    value = row.get(field)
    if value is None or pd.isna(value):
        return None
    return float(value)


def calculate_technical_score(row) -> int:
    score = 0
    close = _value(row, "close")
    ma5 = _value(row, "ma5")
    ma10 = _value(row, "ma10")
    ma20 = _value(row, "ma20")
    macd = _value(row, "macd")
    macd_signal = _value(row, "macd_signal")
    rsi = _value(row, "rsi")
    volume = _value(row, "volume")
    volume_ma5 = _value(row, "volume_ma5")
    recent_high = _value(row, "recent_high")
    support = _value(row, "support")

    if close is not None and ma5 is not None and close > ma5:
        score += 5
    if close is not None and ma10 is not None and close > ma10:
        score += 5
    if close is not None and ma20 is not None and close > ma20:
        score += 8
    if ma5 is not None and ma10 is not None and ma20 is not None and ma5 > ma10 > ma20:
        score += 10
    if macd is not None and macd_signal is not None and macd > macd_signal:
        score += 8
    if rsi is not None and 50 <= rsi <= 70:
        score += 8
    if volume is not None and volume_ma5 is not None and volume > volume_ma5:
        score += 8
    if close is not None and recent_high is not None and close > recent_high:
        score += 10
    if close is not None and support is not None and close > support:
        score += 8
    return int(score)


def get_stock_status(total_score, technical_score) -> str:
    if technical_score < 55:
        return "👀 技術未達標，只能觀察"
    if total_score >= 85:
        return "🔥 強烈觀察"
    if total_score >= 70:
        return "✅ 買進觀察"
    if total_score >= 55:
        return "👀 觀察"
    if total_score >= 40:
        return "⚠️ 偏弱"
    return "❌ 排除"
