from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _clamp(value: float, low: float = 0, high: float = 100) -> float:
    return max(low, min(high, value))


def _bool_score(condition: bool, points: float) -> float:
    return points if condition else 0


def _quality_score(data_quality: dict[str, Any]) -> float:
    status = str(data_quality.get("quality_status") or "")
    if status == "資料可用":
        return 5
    if status == "備援資料":
        return 3
    if status in {"資料偏少", "資料過期"}:
        return 1.5
    return 0


def _score_text(score: float, cap: float) -> str:
    return f"{round(score, 1)} / {int(cap)}"


def _latest_date_text(value: Any) -> str:
    try:
        return pd.to_datetime(value).strftime("%Y-%m-%d")
    except Exception:
        return ""


def build_price_data_quality(price_df: pd.DataFrame) -> dict[str, Any]:
    if price_df is None or price_df.empty:
        return {
            "source": "none",
            "source_status": "無價格資料",
            "latest_date": "",
            "bar_count": 0,
            "stale_days": "",
            "quality_status": "資料不足",
            "quality_tone": "tone-warn",
        }

    latest_date = pd.to_datetime(price_df.iloc[-1].get("date"), errors="coerce")
    today = pd.Timestamp.now().normalize()
    stale_days = ""
    if not pd.isna(latest_date):
        latest_day = latest_date.tz_localize(None).normalize() if getattr(latest_date, "tzinfo", None) else latest_date.normalize()
        stale_days = max((today - latest_day).days, 0)
    source = price_df.attrs.get("source", "unknown")
    source_status = price_df.attrs.get("source_status", "")
    quality_warning = price_df.attrs.get("quality_warning", "")
    bar_count = len(price_df)

    if quality_warning:
        quality_status = "資料已修正"
        quality_tone = "tone-warn"
    elif bar_count < 60:
        quality_status = "資料偏少"
        quality_tone = "tone-warn"
    elif isinstance(stale_days, int) and stale_days >= 7:
        quality_status = "資料過期"
        quality_tone = "tone-warn"
    elif source in {"shioaji", "cache"}:
        quality_status = "資料可用"
        quality_tone = "tone-accent"
    else:
        quality_status = "備援資料"
        quality_tone = "tone-warn"

    return {
        "source": source,
        "source_status": source_status,
        "latest_date": _latest_date_text(latest_date),
        "bar_count": bar_count,
        "stale_days": stale_days,
        "quality_status": quality_status,
        "quality_tone": quality_tone,
        "quality_warning": quality_warning,
    }


def evaluate_precision_analysis(indicator_df: pd.DataFrame, result: dict[str, Any] | None = None) -> dict[str, Any]:
    result = result or {}
    if indicator_df is None or indicator_df.empty:
        return {
            "technical_score": 0,
            "total_score": 0,
            "precision_status": "資料不足",
            "action_gate": "資料不足",
            "score_breakdown": {},
            "score_reasons": ["價格與技術指標資料不足。"],
            "risk_deductions": ["資料不足"],
            "score_caps": {},
        }

    latest = indicator_df.iloc[-1]
    close = _num(latest.get("close"))
    ma5 = _num(latest.get("ma5"))
    ma10 = _num(latest.get("ma10"))
    ma20 = _num(latest.get("ma20"))
    ma60 = _num(latest.get("ma60"))
    ma120 = _num(latest.get("ma120"))
    ma240 = _num(latest.get("ma240"))
    ma20_slope = _num(latest.get("ma20_slope"))
    ma60_slope = _num(latest.get("ma60_slope"))
    ma120_slope = _num(latest.get("ma120_slope"))
    rsi = _num(latest.get("rsi"), 50)
    macd = _num(latest.get("macd"))
    macd_signal = _num(latest.get("macd_signal"))
    kdj_k = _num(latest.get("kdj_k"), 50)
    kdj_d = _num(latest.get("kdj_d"), 50)
    adx = _num(latest.get("adx"))
    plus_di = _num(latest.get("plus_di"))
    minus_di = _num(latest.get("minus_di"))
    volume_ratio = _num(latest.get("volume_ratio20"))
    volume_percentile = _num(latest.get("volume_percentile"), 50)
    bb_position = _num(latest.get("bb_position"), 50)
    atr_pct = _num(latest.get("atr_pct"))
    bias20 = _num(latest.get("bias20"))
    recent_low = _num(latest.get("recent_low"))
    support = _num(latest.get("support"))
    resistance = _num(latest.get("resistance"))
    short_stop = _num(result.get("short_stop"))
    data_quality = result.get("data_quality", {}) or {}
    quality_score = _quality_score(data_quality)

    trend_score = 0
    trend_score += _bool_score(close > ma20, 5)
    trend_score += _bool_score(ma20 > ma60, 5)
    trend_score += _bool_score(ma60 > ma120, 4)
    trend_score += _bool_score(ma120 > ma240, 3)
    trend_score += _bool_score(ma20_slope > 0, 4)
    trend_score += _bool_score(ma60_slope > 0, 3)
    trend_score += _bool_score(ma120_slope >= 0, 1)

    momentum_score = 0
    momentum_score += _bool_score(50 <= rsi <= 70, 6)
    momentum_score += _bool_score(macd > macd_signal, 5)
    momentum_score += _bool_score(kdj_k > kdj_d and 35 <= kdj_k <= 85, 4)
    momentum_score += _bool_score(adx >= 18 and plus_di > minus_di, 5)

    volume_score = 0
    volume_score += _bool_score(volume_ratio >= 1.05, 4)
    volume_score += _bool_score(volume_percentile >= 55, 3)
    volume_score += _bool_score(close > ma20 and volume_ratio >= 1.2, 4)
    volume_score += _bool_score(close >= resistance * 0.98 and volume_ratio >= 1.2, 4)

    volatility_score = 0
    volatility_score += _bool_score(20 <= bb_position <= 88, 4)
    volatility_score += _bool_score(abs(bias20) <= 8, 4)
    volatility_score += _bool_score(atr_pct <= 4.5, 4)
    volatility_score += _bool_score(close > support, 3)

    chip_score = _clamp(_num(result.get("chip_score"), 5), 0, 10)
    fundamental_score = _clamp(_num(result.get("fundamental_score"), 5), 0, 10)

    risk_penalty = 0
    risk_deductions: list[str] = []
    stop_broken = short_stop > 0 and close < short_stop
    if stop_broken:
        risk_penalty += 12
        risk_deductions.append("跌破短線停損")
    if close < ma20:
        risk_penalty += 8
        risk_deductions.append("收盤跌破 MA20")
    if close < recent_low:
        risk_penalty += 18
        risk_deductions.append("跌破近期低點")
    if close < ma60:
        risk_penalty += 8
        risk_deductions.append("跌破 MA60")
    if rsi >= 78:
        risk_penalty += 6
        risk_deductions.append("RSI 過熱")
    if bias20 > 10:
        risk_penalty += 5
        risk_deductions.append("乖離過大")
    if str(latest.get("price_volume_status", "")) == "放量下跌":
        risk_penalty += 8
        risk_deductions.append("放量下跌")
    if volume_ratio >= 2 and close < _num(latest.get("open")):
        risk_penalty += 6
        risk_deductions.append("爆量黑 K")
    if data_quality.get("quality_status") == "資料過期":
        risk_penalty += 6
        risk_deductions.append("價格資料過期")
    if close >= resistance * 0.98 and rsi >= 72:
        risk_penalty += 5
        risk_deductions.append("接近壓力且動能偏熱")

    technical_raw = trend_score + momentum_score + volume_score + volatility_score + quality_score
    technical_score = _clamp((technical_raw / 80) * 100)
    positive_score = technical_raw + chip_score + fundamental_score
    total_score = _clamp(positive_score - risk_penalty)

    if stop_broken or close < recent_low:
        action_gate = "風控優先"
        precision_status = "跌破風控線"
    elif technical_score < 55:
        action_gate = "等待確認"
        precision_status = "技術未達標"
    elif risk_penalty >= 14:
        action_gate = "風控優先"
        precision_status = "風險偏高"
    elif total_score >= 75 and risk_penalty < 10:
        action_gate = "優先觀察"
        precision_status = "條件轉強"
    elif total_score >= 58:
        action_gate = "等待確認"
        precision_status = "等待確認"
    else:
        action_gate = "暫緩"
        precision_status = "條件不足"

    score_reasons = [
        f"趨勢 {round(trend_score, 1)}/25：MA20 {'向上' if ma20_slope > 0 else '未轉強'}，均線排列 {latest.get('ma_alignment', '資料不足')}",
        f"動能 {round(momentum_score, 1)}/20：RSI {round(rsi, 1)}，MACD {'多方' if macd > macd_signal else '未確認'}",
        f"量價 {round(volume_score, 1)}/15：量比 {round(volume_ratio, 2)}，量能百分位 {round(volume_percentile, 1)}",
        f"波動 {round(volatility_score, 1)}/15：ATR {round(atr_pct, 2)}%，BIAS20 {round(bias20, 2)}%",
        f"資料品質 {round(quality_score, 1)}/5：{data_quality.get('quality_status', '資料不足')}",
    ]

    return {
        "technical_score": round(technical_score, 0),
        "total_score": round(total_score, 2),
        "trend_score": round(trend_score, 1),
        "momentum_score": round(momentum_score, 1),
        "volume_score": round(volume_score, 1),
        "volatility_score": round(volatility_score, 1),
        "chip_score": round(chip_score, 1),
        "fundamental_score": round(fundamental_score, 1),
        "data_quality_score": round(quality_score, 1),
        "positive_score": round(positive_score, 1),
        "risk_penalty": round(risk_penalty, 1),
        "precision_status": precision_status,
        "action_gate": action_gate,
        "score_breakdown": {
            "趨勢": _score_text(trend_score, 25),
            "動能": _score_text(momentum_score, 20),
            "量價": _score_text(volume_score, 15),
            "波動": _score_text(volatility_score, 15),
            "籌碼": _score_text(chip_score, 10),
            "基本面": _score_text(fundamental_score, 10),
            "資料品質": _score_text(quality_score, 5),
            "風控扣分": f"-{round(risk_penalty, 1)}",
        },
        "score_caps": {
            "趨勢": 25,
            "動能": 20,
            "量價": 15,
            "波動": 15,
            "籌碼": 10,
            "基本面": 10,
            "資料品質": 5,
        },
        "score_reasons": score_reasons,
        "risk_deductions": risk_deductions or ["目前沒有主要風控扣分。"],
        "analysis_updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def status_from_precision(total_score: float, technical_score: float, action_gate: str) -> str:
    if "風控" in str(action_gate):
        return "風控優先"
    if technical_score < 55:
        return "等待確認"
    if total_score >= 75:
        return "優先觀察"
    if total_score >= 58:
        return "等待確認"
    return "暫緩"
