import pandas as pd

from modules.alerts import generate_alert
from modules.analysis_engine import build_price_data_quality, evaluate_precision_analysis, status_from_precision
from modules.buy_zone import calculate_buy_zones
from modules.data_loader import fetch_stock_price
from modules.risk_manager import calculate_stop_loss, generate_risk_notes
from modules.technical_indicators import add_technical_indicators
from modules.technical_score import calculate_technical_score, get_stock_status


def _signal_defaults() -> dict:
    return {
        "analyst_score": 0,
        "event_score": 0,
        "mentioned_analysts": "",
        "event_sources": "",
        "themes": "",
        "bullish_count": 0,
        "neutral_count": 0,
        "bearish_count": 0,
        "analyst_risk_notes": "無",
    }


def _find_signal_row(stock_id, signal_score_df: pd.DataFrame) -> dict:
    # 新聞目前只做中性快訊，不再參與分數、風險或操作建議。
    return _signal_defaults()


def _merge_risk_notes(*notes) -> str:
    merged = []
    for note in notes:
        for item in str(note or "").split("、"):
            clean = item.strip()
            if clean and clean != "無":
                merged.append(clean)
    return "、".join(dict.fromkeys(merged)) if merged else "無"


def analyze_single_stock(stock_id, stock_name=None, analyst_score_df=None, period: str = "6mo", price_data: pd.DataFrame | None = None) -> dict:
    clean_id = str(stock_id).strip()
    display_name = stock_name or clean_id
    if not clean_id:
        return {"stock_id": clean_id, "stock_name": display_name, "error": "請輸入股票代號"}

    price_df = price_data.copy() if price_data is not None and not price_data.empty else fetch_stock_price(clean_id, period=period)
    if price_df.empty:
        return {"stock_id": clean_id, "stock_name": display_name, "error": "抓不到股價資料，請確認代號或稍後再試"}
    price_source = price_df.attrs.get("source", "unknown")
    price_source_status = price_df.attrs.get("source_status", "")
    data_quality = build_price_data_quality(price_df)

    indicator_df = add_technical_indicators(price_df)
    if indicator_df.empty:
        return {"stock_id": clean_id, "stock_name": display_name, "error": "技術指標資料不足"}

    latest = indicator_df.iloc[-1].copy()
    base_technical_score = calculate_technical_score(latest)
    signal_data = _find_signal_row(clean_id, analyst_score_df)
    event_score = signal_data["event_score"]
    total_score = min(float(base_technical_score), 100)

    latest["technical_score"] = base_technical_score
    latest["analyst_score"] = event_score
    latest["event_score"] = event_score
    latest["bullish_count"] = signal_data["bullish_count"]
    latest["bearish_count"] = signal_data["bearish_count"]
    technical_risk_notes = generate_risk_notes(latest)
    risk_notes = _merge_risk_notes(technical_risk_notes)
    latest["risk_notes"] = risk_notes
    alert = generate_alert(latest)
    buy_zones = calculate_buy_zones(latest)
    stop_loss = calculate_stop_loss(latest)

    result = {
        "stock_id": clean_id,
        "stock_name": display_name,
        "price_source": price_source,
        "price_source_status": price_source_status,
        "close": latest.get("close"),
        "open": latest.get("open"),
        "high": latest.get("high"),
        "low": latest.get("low"),
        "volume": latest.get("volume"),
        "ma5": latest.get("ma5"),
        "ma10": latest.get("ma10"),
        "ma20": latest.get("ma20"),
        "ma60": latest.get("ma60"),
        "volume_ma5": latest.get("volume_ma5"),
        "volume_ma20": latest.get("volume_ma20"),
        "rsi": latest.get("rsi"),
        "macd": latest.get("macd"),
        "macd_signal": latest.get("macd_signal"),
        "macd_hist": latest.get("macd_hist"),
        "ma120": latest.get("ma120"),
        "ma240": latest.get("ma240"),
        "atr14": latest.get("atr14"),
        "atr_pct": latest.get("atr_pct"),
        "atr_stop": latest.get("atr_stop"),
        "volume_ratio20": latest.get("volume_ratio20"),
        "volume_percentile": latest.get("volume_percentile"),
        "bb_position": latest.get("bb_position"),
        "bb_width": latest.get("bb_width"),
        "bias20": latest.get("bias20"),
        "bias60": latest.get("bias60"),
        "adx": latest.get("adx"),
        "plus_di": latest.get("plus_di"),
        "minus_di": latest.get("minus_di"),
        "candle_type": latest.get("candle_type"),
        "price_volume_status": latest.get("price_volume_status"),
        "ma_alignment": latest.get("ma_alignment"),
        "dow_trend": latest.get("dow_trend"),
        "recent_high": latest.get("recent_high"),
        "recent_low": latest.get("recent_low"),
        "support": latest.get("support"),
        "resistance": latest.get("resistance"),
        "technical_score": base_technical_score,
        "analyst_score": event_score,
        "event_score": event_score,
        "total_score": round(total_score, 2),
        "status": get_stock_status(total_score, base_technical_score),
        "mentioned_analysts": signal_data["mentioned_analysts"],
        "event_sources": signal_data["event_sources"],
        "themes": signal_data["themes"],
        "bullish_count": signal_data["bullish_count"],
        "bearish_count": signal_data["bearish_count"],
        "risk_notes": risk_notes,
        "alert": alert,
        "aggressive_zone": buy_zones["aggressive_zone"],
        "stable_zone": buy_zones["stable_zone"],
        "low_buy_zone": buy_zones["low_buy_zone"],
        "short_stop": stop_loss["short_stop"],
        "swing_stop": stop_loss["swing_stop"],
        "hard_stop": stop_loss["hard_stop"],
        "data_quality": data_quality,
    }
    precision = evaluate_precision_analysis(indicator_df, result)
    result.update(precision)
    result["status"] = status_from_precision(result.get("total_score", 0), result.get("technical_score", 0), result.get("action_gate", ""))
    return result


def build_operation_suggestion(row) -> str:
    gate = str(row.get("action_gate") or "").strip()
    if gate == "風控優先":
        return "風控優先：先檢查停損與部位，不加碼。"
    if gate == "優先觀察":
        return "優先觀察：等量價站穩與買點確認，不追價。"
    if gate == "等待確認":
        return "等待確認：技術或量價尚未完整，先觀察。"
    return "暫緩：條件不足，暫不列入操作。"
