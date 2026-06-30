from __future__ import annotations

from typing import Any

import pandas as pd


FILTER_NAMES = ["趨勢確認", "動能確認", "K線確認", "量價確認", "假訊號風險", "停損距離", "追高風險"]


def _num(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or pd.isna(value):
            return default
        return float(value)
    except Exception:
        return default


def _fmt(value: Any, digits: int = 2, default: str = "資料不足") -> str:
    try:
        if value is None or pd.isna(value):
            return default
        return f"{float(value):,.{digits}f}"
    except Exception:
        text = str(value or "").strip()
        return text if text else default


def _text(value: Any, default: str = "資料不足") -> str:
    text = str(value or "").strip()
    return text if text else default


def _row(signal_name: str, status: str, score_delta: int, evidence: str, risk: str, action_filter: str) -> dict[str, Any]:
    return {
        "signal_name": signal_name,
        "status": status,
        "score_delta": score_delta,
        "evidence": evidence,
        "risk": risk,
        "action_filter": action_filter,
        "tone": "tone-warn" if score_delta < 0 or any(word in status for word in ["風險", "不足", "轉弱", "保守"]) else "tone-accent" if score_delta > 0 else "tone-muted",
    }


def _recent_divergence(indicator_df: pd.DataFrame) -> str:
    if indicator_df is None or len(indicator_df) < 25:
        return "資料不足"
    data = indicator_df.tail(25)
    first = data.iloc[0]
    latest = data.iloc[-1]
    close_change = _num(latest.get("close")) - _num(first.get("close"))
    rsi_change = _num(latest.get("rsi")) - _num(first.get("rsi"))
    kd_change = _num(latest.get("kdj_k")) - _num(first.get("kdj_k"))
    if close_change > 0 and (rsi_change < 0 or kd_change < 0):
        return "價漲指標未跟上"
    if close_change < 0 and (rsi_change > 0 or kd_change > 0):
        return "價跌指標未破底"
    return "未偵測背離"


def analyze_win_rate_filters(
    stock_id: str,
    stock_name: str,
    indicator_df: pd.DataFrame,
    result: dict[str, Any],
    news_radar: pd.DataFrame | None = None,
) -> dict[str, Any]:
    if indicator_df is None or indicator_df.empty:
        filters = [_row(name, "資料不足", 0, "缺少 OHLCV 資料。", "資料不足不可判斷勝率。", "先確認股價資料來源。") for name in FILTER_NAMES]
        return {"summary_status": "👀 等待確認", "score": 0, "risk_count": 0, "filters": filters}

    latest = indicator_df.iloc[-1]
    previous = indicator_df.iloc[-2] if len(indicator_df) > 1 else latest
    close = _num(latest.get("close"))
    ma10 = _num(latest.get("ma10"))
    ma20 = _num(latest.get("ma20"))
    ma60 = _num(latest.get("ma60"))
    ma20_slope = _num(latest.get("ma20_slope"))
    ma60_slope = _num(latest.get("ma60_slope"))
    ma_alignment = _text(latest.get("ma_alignment"), "均線糾結")
    dow_trend = _text(latest.get("dow_trend"), "區間震盪")

    rsi = _num(latest.get("rsi"), 50)
    macd = _num(latest.get("macd"))
    macd_signal = _num(latest.get("macd_signal"))
    prev_macd = _num(previous.get("macd"))
    prev_signal = _num(previous.get("macd_signal"))
    kd_k = _num(latest.get("kdj_k"))
    kd_d = _num(latest.get("kdj_d"))
    stoch_k = _num(latest.get("stoch_k"))

    candle_type = _text(latest.get("candle_type"), "資料不足")
    volume_status = _text(latest.get("volume_status"), "資料不足")
    price_volume_status = _text(latest.get("price_volume_status"), "資料不足")
    volume_ratio = _num(latest.get("volume_ratio20"))
    support = _num(latest.get("support"))
    resistance = _num(latest.get("resistance"))
    technical_score = _num(result.get("technical_score"))
    risk_notes = _text(result.get("risk_notes"), "無")
    alert = _text(result.get("alert"), "無")
    short_stop = _num(result.get("short_stop"))
    stable_zone = _text(result.get("stable_zone"), "資料不足")
    divergence = _recent_divergence(indicator_df)

    filters: list[dict[str, Any]] = []

    trend_ok = ma_alignment == "多頭排列" and ma20_slope >= 0 and dow_trend == "高低點墊高"
    trend_bad = ma_alignment == "空頭排列" or ma20_slope < 0 or dow_trend == "高低點下移"
    filters.append(
        _row(
            "趨勢確認",
            "條件較完整" if trend_ok else "趨勢轉弱" if trend_bad else "等待確認",
            2 if trend_ok else -2 if trend_bad else 0,
            f"均線：{ma_alignment}；道氏趨勢：{dow_trend}；MA10 {_fmt(ma10)}、MA20 {_fmt(ma20)}、MA60 {_fmt(ma60)}。",
            "趨勢未確認時，黃金交叉也可能是假訊號。",
            "只在 MA20 上彎、價格站穩 MA20 且高低點墊高時提高觀察優先度。",
        )
    )

    macd_golden = prev_macd <= prev_signal and macd > macd_signal
    macd_dead = prev_macd >= prev_signal and macd < macd_signal
    momentum_ok = rsi >= 50 and macd >= macd_signal and kd_k >= kd_d
    momentum_risk = rsi >= 70 or stoch_k >= 80 or macd_dead or divergence == "價漲指標未跟上"
    filters.append(
        _row(
            "動能確認",
            "動能同步" if momentum_ok and not momentum_risk else "假訊號風險" if momentum_risk else "等待確認",
            2 if momentum_ok and not momentum_risk else -2 if momentum_risk else 0,
            f"RSI {_fmt(rsi)}；MACD {_fmt(macd)} / Signal {_fmt(macd_signal)}；KD K {_fmt(kd_k)}、D {_fmt(kd_d)}；背離：{divergence}。",
            "RSI/KD 過熱可能鈍化；背離代表原方向可能減弱。",
            "RSI 過熱時等 MACD 死亡交叉或量價轉弱再減碼；RSI 超賣時等 MACD 黃金交叉或 K 線止跌再觀察。",
        )
    )

    candle_ok = candle_type in {"長紅K", "下影支撐", "T字支撐"}
    candle_bad = candle_type in {"長黑K", "上影壓力", "倒T壓力"}
    filters.append(
        _row(
            "K線確認",
            "K線支持" if candle_ok else "K線壓力" if candle_bad else "等待確認",
            1 if candle_ok else -1 if candle_bad else 0,
            f"K 線型態：{candle_type}；支撐 {_fmt(support)}；壓力 {_fmt(resistance)}。",
            "單日 K 線必須搭配位置與成交量，不能單獨當進出場依據。",
            "支撐附近看到下影或 T 字才提高觀察；壓力附近上影或倒 T 先保守。",
        )
    )

    volume_ok = price_volume_status == "放量上漲" or (close > ma20 and volume_status in {"量能普通", "放量"})
    volume_bad = price_volume_status == "放量下跌" or (close < ma20 and volume_status == "放量")
    filters.append(
        _row(
            "量價確認",
            "量價配合" if volume_ok else "量價轉弱" if volume_bad else "等待確認",
            1 if volume_ok else -2 if volume_bad else 0,
            f"量能：{volume_status}；量價：{price_volume_status}；20 日量比 {_fmt(volume_ratio)}。",
            "高檔爆量或放量下跌容易代表籌碼鬆動。",
            "突破時要有量，拉回時要量縮；高檔爆量後不要直接追價。",
        )
    )

    fake_risk = rsi >= 70 or stoch_k >= 80 or divergence == "價漲指標未跟上" or (close >= resistance * 0.98 and volume_status == "放量")
    filters.append(
        _row(
            "假訊號風險",
            "假訊號風險" if fake_risk else "風險可控",
            -2 if fake_risk else 1,
            f"RSI {_fmt(rsi)}；Stochastic K {_fmt(stoch_k)}；壓力 {_fmt(resistance)}；成交量：{volume_status}；背離：{divergence}。",
            "技術分析沒有 100% 勝率，交叉、突破與超買超賣都可能失敗。",
            "至少等待趨勢、動能、量價三者中的兩項同向，再提高觀察優先度。",
        )
    )

    stop_gap = (close - short_stop) / close * 100 if close and short_stop else 0
    stop_risk = stop_gap <= 0 or stop_gap > 9 or technical_score < 55 or any(word in f"{risk_notes} {alert}" for word in ["停損", "跌破", "轉弱"])
    filters.append(
        _row(
            "停損距離",
            "風控優先" if stop_risk else "停損可規劃",
            -3 if stop_risk else 1,
            f"現價 {_fmt(close)}；短線停損 {_fmt(short_stop)}；距離 {_fmt(stop_gap)}%；技術分 {_fmt(technical_score, 0)}；風險：{risk_notes}。",
            "停損距離過遠會讓單筆風險失控；跌破停損時勝率條件失效。",
            "停損距離過大就縮小部位；跌破停損不因題材或短線消息加碼。",
        )
    )

    chase_gap = (close - ma20) / ma20 * 100 if ma20 else 0
    chase_risk = chase_gap > 8 or close >= resistance * 0.98 or (volume_status == "放量" and close > ma20)
    filters.append(
        _row(
            "追高風險",
            "追高風險" if chase_risk else "風報比較佳" if close <= ma20 * 1.03 else "等待拉回",
            -2 if chase_risk else 1 if close <= ma20 * 1.03 else 0,
            f"現價距 MA20 {_fmt(chase_gap)}%；穩健買點：{stable_zone}；近期壓力 {_fmt(resistance)}。",
            "乖離過大或壓力附近追價，容易買在短線高點。",
            "優先等待回測 MA10/MA20、支撐不破或突破後回測確認。",
        )
    )

    score = sum(int(item["score_delta"]) for item in filters)
    risk_count = sum(1 for item in filters if int(item["score_delta"]) < 0)
    if technical_score < 55 or stop_risk:
        summary_status = "🚨 風控優先"
    elif fake_risk or risk_count >= 3:
        summary_status = "⚠️ 假訊號風險"
    elif score >= 4 and risk_count <= 1:
        summary_status = "✅ 條件較完整"
    else:
        summary_status = "👀 等待確認"

    return {
        "stock_id": stock_id,
        "stock_name": stock_name,
        "summary_status": summary_status,
        "score": score,
        "risk_count": risk_count,
        "filters": filters,
    }


def summarize_trade_win_rate(trade: dict[str, Any], indicator_df: pd.DataFrame) -> dict[str, str]:
    if indicator_df is None or indicator_df.empty:
        return {"deduction": "股價資料不足", "improvement": "先補足股價資料，再檢討交易品質。"}
    latest = indicator_df.iloc[-1]
    side = str(trade.get("side", "")).strip()
    trade_price = _num(trade.get("price"))
    close = _num(latest.get("close"))
    ma20 = _num(latest.get("ma20"))
    ma60 = _num(latest.get("ma60"))
    support = _num(latest.get("support"))
    resistance = _num(latest.get("resistance"))
    rsi = _num(latest.get("rsi"), 50)
    candle_type = _text(latest.get("candle_type"))
    volume_status = _text(latest.get("volume_status"))

    deductions: list[str] = []
    improvements: list[str] = []
    if side == "買進":
        if ma20 and trade_price > ma20 * 1.08:
            deductions.append("買進價高於 MA20 8% 以上，追高風險偏高")
            improvements.append("下次等回測 MA10/MA20 或突破後回測再進場")
        if ma20 and close < ma20:
            deductions.append("目前價格低於 MA20，買進後趨勢未站穩")
            improvements.append("買進前加入 MA20 上彎與收盤站穩條件")
        if rsi >= 70 and trade_price >= close * 0.98:
            deductions.append("RSI 過熱區仍接近現價，容易遇到假突破")
            improvements.append("RSI 過熱時等量價確認或拉回再處理")
        if candle_type in {"上影壓力", "倒T壓力", "長黑K"}:
            deductions.append(f"K 線為 {candle_type}，短線壓力較重")
            improvements.append("避開上影或長黑後立即追買")
    elif side == "賣出":
        if support and trade_price <= support * 1.03:
            deductions.append("賣在支撐附近，可能賣在短線低點")
            improvements.append("支撐附近先看是否跌破且放量，再決定停損")
        if close > trade_price * 1.05:
            deductions.append("賣出後股價反彈超過 5%，可能出場太早")
            improvements.append("賣出前檢查 MA20、量縮整理與續抱條件")
        if ma20 and ma60 and close > ma20 > ma60:
            deductions.append("目前仍在多頭均線上方，賣出後可檢討續抱規則")
            improvements.append("多頭排列時可用移動停利，而不是一次全出")
    if side == "買進" and resistance and trade_price >= resistance * 0.98 and volume_status == "放量":
        deductions.append("壓力附近放量買進，容易買到高檔爆量")
        improvements.append("壓力附近放量時等隔日站穩再追蹤")

    return {
        "deduction": "；".join(deductions) if deductions else "未偵測明顯勝率扣分原因",
        "improvement": "；".join(dict.fromkeys(improvements)) if improvements else "保留交易紀錄，持續用同一套規則累積樣本",
    }
