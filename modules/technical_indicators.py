import pandas as pd


def _safe_divide(numerator, denominator):
    result = numerator / denominator.replace(0, pd.NA)
    return pd.to_numeric(result, errors="coerce")


def add_technical_indicators(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()

    data = df.copy()
    for col in ["open", "high", "low", "close", "volume"]:
        data[col] = pd.to_numeric(data.get(col), errors="coerce")

    data["ma5"] = data["close"].rolling(window=5, min_periods=1).mean()
    data["ma10"] = data["close"].rolling(window=10, min_periods=1).mean()
    data["ma20"] = data["close"].rolling(window=20, min_periods=1).mean()
    data["ma60"] = data["close"].rolling(window=60, min_periods=1).mean()
    data["ma120"] = data["close"].rolling(window=120, min_periods=1).mean()
    data["ma240"] = data["close"].rolling(window=240, min_periods=1).mean()
    data["volume_ma5"] = data["volume"].rolling(window=5, min_periods=1).mean()
    data["volume_ma20"] = data["volume"].rolling(window=20, min_periods=1).mean()

    data["ema12"] = data["close"].ewm(span=12, adjust=False, min_periods=1).mean()
    data["ema26"] = data["close"].ewm(span=26, adjust=False, min_periods=1).mean()
    data["ema50"] = data["close"].ewm(span=50, adjust=False, min_periods=1).mean()
    data["ema200"] = data["close"].ewm(span=200, adjust=False, min_periods=1).mean()

    typical_price = (data["high"] + data["low"] + data["close"]) / 3
    volume_sum = data["volume"].replace(0, pd.NA).cumsum()
    data["vwap"] = (typical_price * data["volume"]).cumsum() / volume_sum

    delta = data["close"].diff()
    gain = delta.clip(lower=0).rolling(window=14, min_periods=1).mean()
    loss = (-delta.clip(upper=0)).rolling(window=14, min_periods=1).mean()
    rs = gain / loss.replace(0, pd.NA)
    data["rsi"] = (100 - (100 / (1 + rs))).fillna(50)

    data["macd"] = data["ema12"] - data["ema26"]
    data["macd_signal"] = data["macd"].ewm(span=9, adjust=False, min_periods=1).mean()
    data["macd_hist"] = data["macd"] - data["macd_signal"]

    rolling_std = data["close"].rolling(window=20, min_periods=1).std().fillna(0)
    data["std20"] = rolling_std
    data["bb_mid"] = data["ma20"]
    data["bb_high"] = data["bb_mid"] + rolling_std * 2
    data["bb_low"] = data["bb_mid"] - rolling_std * 2
    data["bb_width"] = _safe_divide(data["bb_high"] - data["bb_low"], data["bb_mid"]).fillna(0) * 100
    data["bb_position"] = _safe_divide(data["close"] - data["bb_low"], data["bb_high"] - data["bb_low"]).fillna(0.5) * 100

    low_min = data["low"].rolling(window=9, min_periods=1).min()
    high_max = data["high"].rolling(window=9, min_periods=1).max()
    rsv = ((data["close"] - low_min) / (high_max - low_min).replace(0, pd.NA) * 100).fillna(50)
    data["stoch_k"] = rsv
    data["stoch_d"] = data["stoch_k"].rolling(window=3, min_periods=1).mean()
    data["kdj_k"] = rsv.ewm(alpha=1 / 3, adjust=False, min_periods=1).mean()
    data["kdj_d"] = data["kdj_k"].ewm(alpha=1 / 3, adjust=False, min_periods=1).mean()
    data["kdj_j"] = 3 * data["kdj_k"] - 2 * data["kdj_d"]

    data["recent_high"] = data["high"].rolling(window=20, min_periods=1).max()
    data["recent_low"] = data["low"].rolling(window=20, min_periods=1).min()
    data["support"] = data["recent_low"]
    data["resistance"] = data["recent_high"]

    fib_high = data["high"].rolling(window=60, min_periods=1).max()
    fib_low = data["low"].rolling(window=60, min_periods=1).min()
    fib_range = fib_high - fib_low
    data["fib_23_6"] = fib_high - fib_range * 0.236
    data["fib_38_2"] = fib_high - fib_range * 0.382
    data["fib_50_0"] = fib_high - fib_range * 0.5
    data["fib_61_8"] = fib_high - fib_range * 0.618
    data["fib_78_6"] = fib_high - fib_range * 0.786

    previous_close = data["close"].shift(1)
    true_range = pd.concat(
        [
            data["high"] - data["low"],
            (data["high"] - previous_close).abs(),
            (data["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    up_move = data["high"].diff()
    down_move = -data["low"].diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0)
    atr14 = true_range.rolling(window=14, min_periods=1).mean()
    data["atr14"] = atr14
    data["atr_pct"] = _safe_divide(atr14, data["close"]).fillna(0) * 100
    data["atr_stop"] = data["close"] - atr14 * 2
    data["plus_di"] = (_safe_divide(plus_dm.rolling(window=14, min_periods=1).mean(), atr14) * 100).fillna(0)
    data["minus_di"] = (_safe_divide(minus_dm.rolling(window=14, min_periods=1).mean(), atr14) * 100).fillna(0)
    dx = _safe_divide((data["plus_di"] - data["minus_di"]).abs(), data["plus_di"] + data["minus_di"]) * 100
    data["adx"] = dx.rolling(window=14, min_periods=1).mean().fillna(0)

    tenkan_high = data["high"].rolling(window=9, min_periods=1).max()
    tenkan_low = data["low"].rolling(window=9, min_periods=1).min()
    kijun_high = data["high"].rolling(window=26, min_periods=1).max()
    kijun_low = data["low"].rolling(window=26, min_periods=1).min()
    span_b_high = data["high"].rolling(window=52, min_periods=1).max()
    span_b_low = data["low"].rolling(window=52, min_periods=1).min()
    data["ichimoku_tenkan"] = (tenkan_high + tenkan_low) / 2
    data["ichimoku_kijun"] = (kijun_high + kijun_low) / 2
    data["ichimoku_span_a"] = (data["ichimoku_tenkan"] + data["ichimoku_kijun"]) / 2
    data["ichimoku_span_b"] = (span_b_high + span_b_low) / 2

    candle_range = (data["high"] - data["low"]).replace(0, pd.NA)
    candle_body = data["close"] - data["open"]
    body_ratio = (candle_body.abs() / candle_range).fillna(0)
    upper_shadow_ratio = ((data["high"] - data[["open", "close"]].max(axis=1)) / candle_range).fillna(0)
    lower_shadow_ratio = ((data[["open", "close"]].min(axis=1) - data["low"]) / candle_range).fillna(0)
    data["candle_body_pct"] = body_ratio * 100
    data["upper_shadow_pct"] = upper_shadow_ratio * 100
    data["lower_shadow_pct"] = lower_shadow_ratio * 100
    data["candle_type"] = "十字整理"
    data.loc[(candle_body > 0) & (body_ratio >= 0.55), "candle_type"] = "長紅K"
    data.loc[(candle_body < 0) & (body_ratio >= 0.55), "candle_type"] = "長黑K"
    data.loc[(lower_shadow_ratio >= 0.45) & (body_ratio < 0.45), "candle_type"] = "下影支撐"
    data.loc[(upper_shadow_ratio >= 0.45) & (body_ratio < 0.45), "candle_type"] = "上影壓力"
    data.loc[(body_ratio < 0.18), "candle_type"] = "十字整理"
    data.loc[(lower_shadow_ratio >= 0.55) & (upper_shadow_ratio <= 0.2), "candle_type"] = "T字支撐"
    data.loc[(upper_shadow_ratio >= 0.55) & (lower_shadow_ratio <= 0.2), "candle_type"] = "倒T壓力"

    data["volume_status"] = "量能普通"
    volume_ratio = _safe_divide(data["volume"], data["volume_ma20"]).fillna(0)
    data["volume_ratio20"] = volume_ratio
    data["volume_percentile"] = data["volume"].rolling(window=60, min_periods=5).rank(pct=True).fillna(0.5) * 100
    data.loc[volume_ratio >= 1.5, "volume_status"] = "放量"
    data.loc[volume_ratio <= 0.65, "volume_status"] = "量縮"

    data["price_volume_status"] = "量價中性"
    data.loc[(data["close"] > data["open"]) & (volume_ratio >= 1.5), "price_volume_status"] = "放量上漲"
    data.loc[(data["close"] < data["open"]) & (volume_ratio >= 1.5), "price_volume_status"] = "放量下跌"
    data.loc[(data["close"] > data["close"].shift(1)) & (volume_ratio <= 0.65), "price_volume_status"] = "量縮反彈"
    data.loc[(data["close"] < data["close"].shift(1)) & (volume_ratio <= 0.65), "price_volume_status"] = "量縮整理"

    data["ma_alignment"] = "均線糾結"
    data.loc[(data["close"] > data["ma10"]) & (data["ma10"] > data["ma20"]) & (data["ma20"] > data["ma60"]), "ma_alignment"] = "多頭排列"
    data.loc[(data["close"] < data["ma10"]) & (data["ma10"] < data["ma20"]) & (data["ma20"] < data["ma60"]), "ma_alignment"] = "空頭排列"
    data["ma20_slope"] = data["ma20"].diff(5)
    data["ma60_slope"] = data["ma60"].diff(10)
    data["ma120_slope"] = data["ma120"].diff(20)
    data["bias20"] = _safe_divide(data["close"] - data["ma20"], data["ma20"]).fillna(0) * 100
    data["bias60"] = _safe_divide(data["close"] - data["ma60"], data["ma60"]).fillna(0) * 100

    previous_20_high = data["high"].shift(20).rolling(window=20, min_periods=1).max()
    previous_20_low = data["low"].shift(20).rolling(window=20, min_periods=1).min()
    data["dow_trend"] = "區間震盪"
    data.loc[(data["recent_high"] > previous_20_high) & (data["recent_low"] > previous_20_low), "dow_trend"] = "高低點墊高"
    data.loc[(data["recent_high"] < previous_20_high) & (data["recent_low"] < previous_20_low), "dow_trend"] = "高低點下移"

    data.attrs.update(df.attrs)
    return data
