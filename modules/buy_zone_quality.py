from __future__ import annotations

import re
from typing import Any

import pandas as pd


def num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def price_number(value: Any) -> float:
    text = str(value or "").replace(",", "")
    match = re.search(r"[0-9]+(?:\.[0-9]+)?", text)
    return num(match.group(0)) if match else 0.0


def parse_price_zone(value: Any) -> tuple[float, float] | None:
    text = str(value or "").replace(",", "")
    numbers = [float(item) for item in re.findall(r"[0-9]+(?:\.[0-9]+)?", text)]
    if len(numbers) < 2:
        return None
    return min(numbers[0], numbers[1]), max(numbers[0], numbers[1])


def _text_has_any(value: Any, tokens: list[str]) -> bool:
    text = str(value or "")
    return any(token in text for token in tokens)


def row_has_news_risk(row: pd.Series | dict[str, Any]) -> bool:
    risk_tokens = ["重大新聞", "新聞風險", "風險未解除", "利空", "澄清", "風險提示", "跌停", "重挫"]
    for key in ["news_risk_status", "news_status", "news_summary", "event_status", "risk_note", "avoid_reason", "failed_checks"]:
        if _text_has_any(row.get(key, ""), risk_tokens):
            return True
    return False


def classify_red_light_category(quality_label: str, row: pd.Series | dict[str, Any] | None = None) -> str:
    """細分紅燈原因，供推薦、報告與盤中提醒使用同一套文字。"""

    label = str(quality_label or "").strip()
    payload = {} if row is None else row
    adjustment = num(payload.get("score_adjustment", 0))
    chip_light = str(payload.get("chip_signal_light", "") or "")
    chip_label = str(payload.get("chip_signal_label", "") or "")
    stop_gap = num(payload.get("stop_gap_pct", 999), 999)
    force_stop_red = bool(payload.get("force_stop_red", False))

    if chip_light == "紅燈" or "籌碼" in chip_label and any(token in chip_label for token in ["偏弱", "流出", "減少"]):
        return "籌碼紅燈"
    if label == "新聞風險未解除" or row_has_news_risk(payload):
        return "新聞紅燈"
    if label in {"追價過熱", "超出買進區"}:
        return "追價紅燈"
    if label == "接近停損" and (force_stop_red or stop_gap <= 1.5):
        return "停損紅燈"
    if adjustment <= -5:
        return "回測紅燈"
    return ""


def risk_light_for_quality(quality_label: str, row: pd.Series | dict[str, Any] | None = None) -> dict[str, str]:
    label = str(quality_label or "").strip()
    adjustment = num(row.get("score_adjustment", 0)) if row is not None else 0
    red_category = classify_red_light_category(label, row)
    if red_category:
        return {
            "risk_light": "紅燈",
            "red_light_category": red_category,
            "risk_light_reason": "買進區訊號帶有新聞、籌碼、追價、停損或回測雜訊風險，不適合主動提醒。",
        }
    if label in {"追價過熱", "新聞風險未解除", "超出買進區"}:
        return {
            "risk_light": "紅燈",
            "red_light_category": classify_red_light_category(label, row) or "追價紅燈",
            "risk_light_reason": "買進區訊號帶有追價或新聞風險，不適合主動提醒。",
        }
    if label in {"接近停損", "到價觀察", "資料不足", "尚未到價"}:
        return {
            "risk_light": "黃燈",
            "red_light_category": "",
            "risk_light_reason": "訊號仍需確認量價、停損空間或資料完整度。",
        }
    if label in {"量價轉強", "剛進買進區"}:
        return {
            "risk_light": "綠燈",
            "red_light_category": "",
            "risk_light_reason": "價格位於買進區且未偵測到明確追價或新聞風險。",
        }
    return {
        "risk_light": "黃燈",
        "red_light_category": "",
        "risk_light_reason": "訊號可觀察，但條件尚未達低風險確認。",
    }


def classify_chase_heat(*, current_price: float, zone: tuple[float, float], row: pd.Series | dict[str, Any]) -> dict[str, str]:
    lower, upper = zone
    zone_width = max(upper - lower, 0.01)
    position_pct = (current_price - lower) / zone_width if current_price > 0 else 999
    volume_ratio = num(row.get("volume_ratio", row.get("volume_multiple", 0)))
    rsi = num(row.get("rsi", row.get("rsi_14", row.get("rsi14", 0))))
    if position_pct >= 0.8 and (volume_ratio >= 2.0 or rsi >= 75):
        return {
            "chase_heat": "追價過熱",
            "chase_heat_note": "價格接近買進區上緣，且量比或 RSI 偏熱，需避免追價。",
        }
    if position_pct >= 0.65 or volume_ratio >= 1.5 or rsi >= 70:
        return {
            "chase_heat": "需觀察",
            "chase_heat_note": "價格或量能偏熱，先確認族群與新聞風險。",
        }
    return {
        "chase_heat": "低風險到價",
        "chase_heat_note": "價格位於買進區較低位置，未偵測到明顯追價熱度。",
    }


def evaluate_buy_zone_quality(
    *,
    current_price: float,
    zone: tuple[float, float],
    stop_loss: float,
    row: pd.Series | dict[str, Any],
) -> dict[str, str]:
    lower, upper = zone
    zone_width = max(upper - lower, 0.01)
    stop_gap_pct = (current_price - stop_loss) / current_price * 100 if current_price > 0 and stop_loss > 0 else 999
    volume_ratio = num(row.get("volume_ratio", row.get("volume_multiple", 0)))
    rsi = num(row.get("rsi", row.get("rsi_14", row.get("rsi14", 0))))
    rotation_status = str(row.get("rotation_status", "") or "")
    position_pct = (current_price - lower) / zone_width if current_price > 0 else 999
    heat = classify_chase_heat(current_price=current_price, zone=zone, row=row)

    if current_price > 0 and current_price < lower:
        result = {
            "quality_label": "尚未到價",
            "quality_note": "價格尚未進入買進區，先等待，不提前追價。",
        }
        return {**result, **heat, **risk_light_for_quality(result["quality_label"], row)}
    if current_price > upper:
        result = {
            "quality_label": "超出買進區",
            "quality_note": "價格已高於買進區，需等待回測，不因高分追價。",
        }
        return {**result, **heat, **risk_light_for_quality(result["quality_label"], row)}
    if row_has_news_risk(row):
        result = {
            "quality_label": "新聞風險未解除",
            "quality_note": "有重大新聞或風險字樣，先不要只因到價就行動，需確認事件是否解除。",
        }
        return {**result, **heat, **risk_light_for_quality(result["quality_label"], row)}
    if stop_gap_pct <= 3:
        result = {
            "quality_label": "接近停損",
            "quality_note": f"離停損太近，約 {stop_gap_pct:.2f}%，需先確認防守空間是否足夠。",
        }
        return {**result, **heat, **risk_light_for_quality(result["quality_label"], row)}
    if position_pct >= 0.8 and (volume_ratio >= 2.0 or rsi >= 75):
        result = {
            "quality_label": "追價過熱",
            "quality_note": "價格接近買進區上緣且量能或 RSI 偏熱，避免把到價誤判成低風險買點。",
        }
        return {**result, **heat, **risk_light_for_quality(result["quality_label"], row)}
    if volume_ratio >= 1.3 or rotation_status in {"法人同步流入", "投信主導", "外資回補"}:
        result = {
            "quality_label": "量價轉強",
            "quality_note": "量能或族群資金轉強，但仍需確認是否追價過熱。",
        }
        return {**result, **heat, **risk_light_for_quality(result["quality_label"], row)}
    if position_pct <= 0.25:
        result = {
            "quality_label": "剛進買進區",
            "quality_note": "價格剛進入買進區，先確認量價與新聞風險。",
        }
        return {**result, **heat, **risk_light_for_quality(result["quality_label"], row)}
    result = {
        "quality_label": "到價觀察",
        "quality_note": "價格位於買進區內，仍需確認量價、族群資金與停損距離。",
    }
    return {**result, **heat, **risk_light_for_quality(result["quality_label"], row)}
