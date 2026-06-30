import pandas as pd


def _format_range(low, high) -> str:
    if low is None or high is None or pd.isna(low) or pd.isna(high):
        return "資料不足"
    lower = min(float(low), float(high))
    upper = max(float(low), float(high))
    return f"{lower:.2f} ～ {upper:.2f}"


def calculate_buy_zones(row) -> dict:
    ma5 = row.get("ma5")
    ma10 = row.get("ma10")
    ma20 = row.get("ma20")
    ma60 = row.get("ma60")
    recent_low = row.get("recent_low")

    if pd.isna(ma5) or pd.isna(ma10) or pd.isna(ma20):
        return {
            "aggressive_zone": "資料不足",
            "stable_zone": "資料不足",
            "low_buy_zone": "資料不足",
            "note": "資料不足，暫時不要用價格區間決策。",
        }

    low_candidates = [value for value in [ma20, ma60, recent_low] if value is not None and not pd.isna(value)]
    low_buy_zone = _format_range(min(low_candidates), max(low_candidates)) if low_candidates else "資料不足"

    return {
        "aggressive_zone": _format_range(ma5, ma10),
        "stable_zone": _format_range(ma10, ma20),
        "low_buy_zone": low_buy_zone,
        "note": "積極買點看 5MA～10MA，穩健買點看 10MA～20MA，低接買點看 20MA、60MA、前低附近。",
    }
