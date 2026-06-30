from __future__ import annotations

from typing import Any

import pandas as pd

from modules.chip_data import chip_bias, get_chip_summary
from modules.fundamentals import revenue_status_for_stock


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _distance_pct(price: float, target: float) -> float:
    if not price or not target:
        return 999.0
    return round((price - target) / price * 100, 2)


def _parse_first_price(zone: Any) -> float:
    text = str(zone or "")
    import re

    match = re.search(r"([0-9]+(?:\.[0-9]+)?)", text.replace(",", ""))
    return float(match.group(1)) if match else 0.0


def build_buy_price_zone(result: dict[str, Any]) -> dict[str, str]:
    aggressive = str(result.get("aggressive_zone", "") or "資料不足")
    stable = str(result.get("stable_zone", "") or "資料不足")
    low = str(result.get("low_buy_zone", "") or "資料不足")
    close = _num(result.get("close"))
    stable_target = _parse_first_price(stable)
    aggressive_target = _parse_first_price(aggressive)
    preferred = stable if stable != "資料不足" else aggressive if aggressive != "資料不足" else low
    target = stable_target or aggressive_target
    if target and close:
        distance = _distance_pct(close, target)
        if distance < 0:
            trigger = "已低於參考買進區，需確認是否跌破結構，不急著接。"
        elif distance <= 6:
            trigger = "接近買進區，等待量縮回測或突破後回測確認。"
        else:
            trigger = "離買進區偏遠，先不追價。"
    else:
        distance = 999.0
        trigger = "買進區資料不足，先更新技術分析。"
    avoid_reason = "RSI 過熱或離買進區太遠時不追價；買進後才設定防守價與部位風險。"
    return {
        "aggressive_buy_zone": aggressive,
        "stable_buy_zone": stable,
        "low_buy_zone": low,
        "preferred_buy_zone": preferred,
        "buy_price_zone": preferred,
        "buy_distance_pct": distance if distance < 999 else "",
        "entry_trigger": trigger,
        "avoid_reason": avoid_reason,
    }


def build_risk_reward_profile(result: dict[str, Any]) -> dict[str, Any]:
    zone = build_buy_price_zone(result)
    entry = _parse_first_price(zone.get("preferred_buy_zone"))
    if not entry:
        entry = _num(result.get("close"))
    target = _num(result.get("resistance"))
    defense_candidates = [
        _parse_first_price(result.get("short_stop")),
        _parse_first_price(result.get("swing_stop")),
        _parse_first_price(result.get("hard_stop")),
    ]
    defense = next((value for value in defense_candidates if value and value < entry), 0.0)
    if not entry or not target or not defense or target <= entry or defense >= entry:
        return {
            "risk_reward_ratio": "",
            "reward_risk_status": "資料不足",
            "buy_after_defense": f"買進後防守價：{result.get('short_stop') or result.get('swing_stop') or '資料不足'}",
            "risk_reward_note": "目標價或防守價不足，不能用風險報酬比做買進判斷。",
        }
    reward = target - entry
    risk = entry - defense
    ratio = round(reward / risk, 2) if risk > 0 else 0
    if ratio >= 2:
        status = "風險報酬佳"
    elif ratio >= 1.5:
        status = "風險報酬可接受"
    else:
        status = "風險報酬不足"
    return {
        "risk_reward_ratio": ratio,
        "reward_risk_status": status,
        "buy_after_defense": f"買進後防守價：{defense:g}",
        "risk_reward_note": f"參考進場 {entry:g}、壓力 {target:g}、防守 {defense:g}；R/R 約 {ratio:.2f}。",
    }


def build_buy_readiness(row: dict[str, Any], rotation_lookup: dict[str, dict] | None = None) -> dict[str, Any]:
    rotation_lookup = rotation_lookup or {}
    stock_id = str(row.get("stock_id", "") or "").strip()
    industry = str(row.get("industry", "") or "").strip()
    rotation = rotation_lookup.get(stock_id) or rotation_lookup.get(industry) or {}
    technical = _num(row.get("technical_score"))
    rank_score = _num(row.get("rank_score", row.get("total_score")))
    chip_status = str(row.get("chip_status", "") or "")
    missing_text = str(row.get("watch_missing", "") or "")
    rotation_status = str(rotation.get("rotation_status", row.get("rotation_status", "資料不足")) or "資料不足")
    zone = build_buy_price_zone(row)
    risk_reward = build_risk_reward_profile(row)
    buy_distance = _num(row.get("buy_distance_pct"), _num(zone.get("buy_distance_pct"), 999))

    passed: list[str] = []
    failed: list[str] = []
    if technical >= 55:
        passed.append("技術分達 55")
    else:
        failed.append("技術分未達 55")
    if 0 <= buy_distance <= 6:
        passed.append("接近買點")
    elif buy_distance < 999:
        failed.append("離買點偏遠")
    else:
        failed.append("買點距離不足")
    if row.get("short_stop") or row.get("swing_stop"):
        passed.append("買進後防守價可估算")
    if "偏空" in chip_status:
        failed.append("籌碼偏空")
    elif chip_status and chip_status != "資料不足":
        passed.append("法人不偏空")
    else:
        failed.append("籌碼資料不足")
    if "過熱" in missing_text:
        failed.append("RSI 過熱")
    else:
        passed.append("未見明顯過熱")
    if rotation_status in {"法人同步流入", "投信主導", "外資回補"}:
        passed.append(rotation_status)
    elif rotation_status == "資金流出":
        failed.append("產業資金流出")
    if risk_reward.get("reward_risk_status") in {"風險報酬佳", "風險報酬可接受"}:
        passed.append(str(risk_reward.get("reward_risk_status")))
    elif risk_reward.get("reward_risk_status") == "風險報酬不足":
        failed.append("風險報酬不足")

    readiness_score = rank_score
    readiness_score += 8 if rotation_status in {"法人同步流入", "投信主導", "外資回補"} else 0
    readiness_score -= 10 if rotation_status == "資金流出" else 0
    readiness_score += 5 if risk_reward.get("reward_risk_status") == "風險報酬佳" else 0
    readiness_score -= 8 if risk_reward.get("reward_risk_status") == "風險報酬不足" else 0
    readiness_score -= 8 if any("過熱" in item or "偏空" in item for item in failed) else 0
    readiness_score = round(max(0, min(100, readiness_score)), 2)

    if "籌碼偏空" in failed or "RSI 過熱" in failed:
        status = "風控不適合"
        next_step = "不要追價，等籌碼、過熱訊號或價格回到合理買進區。"
    elif readiness_score >= 72 and len(failed) <= 1:
        status = "可列入買進準備"
        next_step = f"只在 {zone['preferred_buy_zone']} 附近等確認，不用市價追。"
    elif 0 <= buy_distance <= 10 and technical >= 55:
        status = "等待回測"
        next_step = f"等待回測 {zone['preferred_buy_zone']}，確認量價後再評估。"
    else:
        status = "只觀察不追價"
        next_step = "先保留觀察，等技術、買點與籌碼同步。"

    return {
        "buy_readiness_status": status,
        "readiness_score": readiness_score,
        "passed_checks": "、".join(passed[:5]) if passed else "尚無通過條件",
        "failed_checks": "、".join(failed[:5]) if failed else "主要條件相對完整",
        "next_step": next_step,
        "risk_note": "研究參考，不構成投資建議；買進後仍需自行設定防守價與部位。",
        "rotation_status": rotation_status,
        **zone,
        **risk_reward,
    }


def build_profit_taking_advice(holding_row: dict[str, Any], analysis_result: dict[str, Any], chip: dict[str, Any] | None = None) -> dict[str, Any]:
    pnl = _num(holding_row.get("profit_loss", holding_row.get("pnl", 0)))
    pnl_pct = _num(holding_row.get("profit_loss_pct", holding_row.get("pnl_pct", 0)))
    technical = _num(analysis_result.get("technical_score"))
    rsi = _num(analysis_result.get("rsi"), 50)
    close = _num(analysis_result.get("close"))
    resistance = _num(analysis_result.get("resistance"))
    chip_text = chip_bias(chip or {}) if chip else str(holding_row.get("chip_status", "") or "")
    price_volume_status = str(analysis_result.get("price_volume_status", "") or "")
    resistance_gap = (resistance - close) / close * 100 if close and resistance else 999.0

    if pnl <= 0:
        return {
            "profit_action": "未達停利條件",
            "suggested_sell_ratio": "0%",
            "reason": "目前未實現損益未轉正，優先依停損與部位風控處理。",
            "next_step": "先確認停損價與是否需要降曝險，不做停利判斷。",
            "risk_note": "虧損部位不應用停利邏輯掩蓋風控問題。",
        }

    weakness = []
    if rsi >= 75:
        weakness.append("RSI 過熱")
    if 0 <= resistance_gap <= 3:
        weakness.append("接近壓力")
    if "轉弱" in price_volume_status or "放量下跌" in price_volume_status:
        weakness.append("量價轉弱")
    if "偏空" in chip_text:
        weakness.append("籌碼偏空")

    if pnl_pct >= 18 and len(weakness) >= 2:
        action = "全部獲利了結"
        ratio = "80%～100%"
        next_step = "可評估分批出清，避免獲利回吐；若保留尾倉需設定移動停利。"
    elif pnl_pct >= 10 and weakness:
        action = "部分停利"
        ratio = "30%～50%"
        next_step = "先收回部分獲利，剩餘部位用 MA20 或前低做移動停利。"
    elif pnl_pct >= 6 and technical < 55:
        action = "分批停利"
        ratio = "20%～40%"
        next_step = "技術分轉弱，先降部位，等重新站回均線再評估。"
    else:
        action = "續抱移動停利"
        ratio = "0%～20%"
        next_step = "保留核心部位，將移動停利拉到 MA20 或前低附近。"

    reason = f"未實現損益 {pnl_pct:+.2f}%；" + ("、".join(weakness) if weakness else "尚未出現明確轉弱訊號")
    return {
        "profit_action": action,
        "suggested_sell_ratio": ratio,
        "reason": reason,
        "next_step": next_step,
        "risk_note": "停利建議只作研究輔助，不會自動下單；需搭配個人部位與稅費成本。",
    }


def build_research_checklist(result: dict[str, Any], revenue_status: str, chip_status: str, risk_reward_status: str, next_step: str = "") -> dict[str, str]:
    technical = _num(result.get("technical_score"))
    buy_zone = build_buy_price_zone(result)
    risk_reward = build_risk_reward_profile(result)
    technical_text = "技術面：可觀察" if technical >= 55 else "技術面：未達觀察門檻"
    fundamental_text = f"基本面：{revenue_status or '資料不足'}"
    chip_text = f"籌碼：{chip_status or '資料不足'}"
    buy_text = f"買進區：{buy_zone.get('preferred_buy_zone', '資料不足')}"
    rr_text = f"風險報酬：{risk_reward_status or risk_reward.get('reward_risk_status', '資料不足')}"
    avoid_text = buy_zone.get("avoid_reason", "資料不足")
    next_step = next_step or buy_zone.get("entry_trigger", "等待資料補齊後再判斷。")
    return {
        "research_checklist": "｜".join([fundamental_text, technical_text, chip_text, buy_text, rr_text, f"下一步：{next_step}"]),
        "research_role_summary": "｜".join(
            [
                f"基本面研究員看 {revenue_status or '資料不足'}",
                f"技術研究員看 {technical:.0f} 分",
                f"籌碼研究員看 {chip_status or '資料不足'}",
                "新聞研究員只做背景，不加分",
                f"風控研究員提醒 {avoid_text}",
            ]
        ),
    }


def rank_watchlist_stock(result: dict[str, Any]) -> dict[str, Any]:
    stock_id = str(result.get("stock_id", ""))
    close = _num(result.get("close"))
    technical = _num(result.get("technical_score"))
    total = _num(result.get("total_score"))
    rsi = _num(result.get("rsi"), 50)
    revenue = revenue_status_for_stock(stock_id)
    chip = get_chip_summary(stock_id, allow_refresh=False)
    chip_text = chip_bias(chip)

    score = technical * 0.62 + total * 0.18
    reasons: list[str] = []
    missing: list[str] = []

    if technical >= 55:
        reasons.append("技術分達觀察門檻")
        score += 6
    else:
        missing.append("技術分未達 55")
        score -= 12

    if revenue.get("status") == "營收轉強":
        reasons.append("月營收轉強")
        score += 8
    elif revenue.get("status") == "營收轉弱":
        missing.append("月營收轉弱")
        score -= 8
    elif revenue.get("status") in {"資料不足", "ETF 不適用"}:
        missing.append(revenue.get("status", "月營收資料不足"))

    if "法人偏多" in chip_text:
        reasons.append(chip_text)
        score += 6
    elif chip_text == "資料不足":
        missing.append("籌碼資料不足")
    elif "偏空" in chip_text:
        missing.append(chip_text)
        score -= 6

    buy_target = _parse_first_price(result.get("stable_zone") or result.get("aggressive_zone"))
    stop_target = _parse_first_price(result.get("short_stop") or result.get("swing_stop"))
    buy_distance = _distance_pct(close, buy_target)
    stop_distance = _distance_pct(close, stop_target)
    if 0 <= buy_distance <= 6:
        reasons.append("接近可觀察買點")
        score += 5
    elif buy_distance > 10 and buy_distance < 999:
        missing.append("離買點偏遠")
        score -= 4
    if stop_distance < 999:
        reasons.append("買進後防守價可估算")
    if rsi >= 75:
        missing.append("RSI 過熱")
        score -= 8

    risk_reward = build_risk_reward_profile(result)
    rank_score = round(max(0, min(100, score)), 2)
    if rank_score >= 75 and not any("過熱" in item for item in missing):
        status = "✅ 優先觀察"
    elif rank_score >= 58:
        status = "👀 等待確認"
    else:
        status = "⚠️ 暫緩"
    checklist = build_research_checklist(
        result,
        revenue.get("status", "資料不足"),
        chip_text,
        risk_reward.get("reward_risk_status", "資料不足"),
    )
    return {
        "rank_score": rank_score,
        "watch_status": status,
        "watch_reason": "、".join(reasons[:4]) if reasons else "目前沒有明確加分條件",
        "watch_missing": "、".join(missing[:4]) if missing else "條件相對完整",
        "revenue_status": revenue.get("status", "資料不足"),
        "chip_status": chip_text,
        "buy_distance_pct": buy_distance if buy_distance < 999 else "",
        "stop_distance_pct": stop_distance if stop_distance < 999 else "",
        **checklist,
        **build_buy_price_zone(result),
        **risk_reward,
    }
