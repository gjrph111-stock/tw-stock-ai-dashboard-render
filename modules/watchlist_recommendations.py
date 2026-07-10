from __future__ import annotations

import re
from datetime import datetime
from typing import Any

import pandas as pd

from modules.buy_zone_quality import evaluate_buy_zone_quality, parse_price_zone, price_number
from modules.decision_center import read_watchlist_rank_cache
from modules.major_holder_data import get_major_holder_history, major_holder_composite_chip_signal, major_holder_recommendation_adjustment
from modules.recommendation_preferences import CROSS_GROUP_DEDUPE_MODES, normalize_recommendation_preferences, preference_summary, read_recommendation_preferences
from modules.recommendation_weighting import read_recommendation_weight_adjustments, score_adjustment_for
from modules.recommendation_component_weights import apply_component_weights, read_component_weights
from modules.ui_components import dark_plotly_layout
from modules.win_rate_gate import build_win_rate_gate


PRICE_BUCKETS = [
    ("100元以下", 0.0, 100.0),
    ("100元～1000元", 100.0, 1000.0),
    ("1000元以上", 1000.0, float("inf")),
]

BUY_ZONE_COLUMNS = ["preferred_buy_zone", "buy_price_zone", "aggressive_buy_zone", "stable_buy_zone", "low_buy_zone"]


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _price_text(value: Any) -> str:
    number = _num(value)
    return f"{number:.2f}" if number else "資料不足"


def _safe_text(value: Any, default: str = "資料不足") -> str:
    text = str(value or "").strip()
    return text if text else default


def _ai_score(row: pd.Series | dict[str, Any]) -> float:
    for key in ["readiness_score", "rank_score", "total_score", "technical_score"]:
        value = _num(row.get(key, ""))
        if value:
            return value
    return 0.0


def _take_profit_zone(row: pd.Series | dict[str, Any]) -> str:
    direct = _safe_text(row.get("target_price") or row.get("take_profit_zone") or row.get("resistance"), "")
    if direct:
        return _price_text(direct)
    note = str(row.get("risk_reward_note", "") or "")
    match = re.search(r"壓力\s*([0-9]+(?:\.[0-9]+)?)", note.replace(",", ""))
    if match:
        return _price_text(match.group(1))
    return "資料不足"


def _stop_loss_zone(row: pd.Series | dict[str, Any]) -> str:
    direct = _safe_text(row.get("stop_loss_zone") or row.get("short_stop") or row.get("swing_stop") or row.get("hard_stop"), "")
    if direct:
        return _price_text(direct)
    defense = str(row.get("buy_after_defense", "") or "")
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)", defense.replace(",", ""))
    if match:
        return _price_text(match.group(1))
    return "資料不足"


def _primary_buy_zone(row: pd.Series | dict[str, Any]) -> tuple[str, str]:
    for column in BUY_ZONE_COLUMNS:
        zone_text = str(row.get(column, "") or "").strip()
        if parse_price_zone(zone_text):
            return zone_text, column
    return "", ""


def _normalize_row(
    row: pd.Series | dict[str, Any],
    bucket_label: str,
    zone_text: str = "",
    zone_column: str = "",
    recommendation_type: str = "AI分數最高",
    weight_adjustments: dict[str, Any] | None = None,
    effectiveness: pd.DataFrame | None = None,
) -> dict[str, Any]:
    if not zone_text:
        zone_text, zone_column = _primary_buy_zone(row)
    zone_text = _safe_text(zone_text)
    current_price = _num(row.get("latest_price", row.get("close", "")))
    parsed_zone = parse_price_zone(zone_text)
    stop_loss = _stop_loss_zone(row)
    ai_score = round(_ai_score(row), 2)
    quality = (
        evaluate_buy_zone_quality(
            current_price=current_price,
            zone=parsed_zone,
            stop_loss=price_number(stop_loss),
            row=row,
        )
        if parsed_zone
        else {
            "quality_label": "資料不足",
            "quality_note": "買進區間不足，無法判斷命中品質。",
            "risk_light": "黃燈",
            "risk_light_reason": "買進區間不足，需先補齊資料。",
        }
    )
    adjustment = score_adjustment_for(
        weight_adjustments,
        price_bucket=bucket_label,
        recommendation_type=recommendation_type,
        quality_label=quality.get("quality_label", "資料不足"),
    )
    score_delta = _num(adjustment.get("score_adjustment"), 0)
    holder_adjustment = major_holder_recommendation_adjustment(str(row.get("stock_id", "") or ""))
    holder_score_delta = _num(holder_adjustment.get("score_delta"), 0)
    chip_signal = major_holder_composite_chip_signal(get_major_holder_history(str(row.get("stock_id", "") or "")), row)
    chip_score_delta = _num(chip_signal.get("score_delta"), 0)
    chip_backtest_key = f"籌碼:{chip_signal.get('risk_light', '黃燈')}/{chip_signal.get('quality_label', '籌碼資料不足')}"
    chip_backtest_adjustment = score_adjustment_for(
        weight_adjustments,
        price_bucket="全部",
        recommendation_type="全部",
        quality_label=chip_backtest_key,
    )
    chip_backtest_delta = _num(chip_backtest_adjustment.get("score_adjustment"), 0)
    red_backtest_delta = 0.0
    if quality.get("red_light_category"):
        red_adjustment = score_adjustment_for(
            weight_adjustments,
            price_bucket="全部",
            recommendation_type="全部",
            quality_label=f"紅燈:{quality.get('red_light_category')}",
        )
        red_backtest_delta = _num(red_adjustment.get("score_adjustment"), 0)
    else:
        red_adjustment = {"signal_quality": "無紅燈分類"}
    adjusted_score = max(0, min(100, round(ai_score + score_delta + holder_score_delta + chip_score_delta + chip_backtest_delta, 2)))
    if score_delta <= -5:
        quality["risk_light"] = "紅燈"
        quality["red_light_category"] = "回測雜訊"
        quality["risk_light_reason"] = "推薦成效回測顯示此條件雜訊偏高，先降權觀察。"
    if chip_backtest_delta <= -5:
        quality["risk_light"] = "紅燈"
        quality["red_light_category"] = "籌碼回測雜訊"
        quality["risk_light_reason"] = "推薦成效回測顯示此籌碼燈號雜訊偏高，先降權觀察。"
    if chip_signal.get("risk_light") == "紅燈":
        quality["risk_light"] = "紅燈"
        quality["red_light_category"] = chip_signal.get("red_light_category", "籌碼偏弱")
        quality["risk_light_reason"] = chip_signal.get("message", "大戶與籌碼燈號偏弱。")
    elif chip_signal.get("risk_light") == "綠燈" and quality.get("risk_light") != "紅燈":
        quality["risk_light"] = "綠燈"
    if red_backtest_delta <= -5:
        quality["risk_light"] = "紅燈"
        quality.setdefault("red_light_category", "回測紅燈")
        quality["risk_light_reason"] = "紅燈分類回測表現偏弱，已自動降權。"
    adjusted_score = max(0, min(100, round(adjusted_score + red_backtest_delta, 2)))
    score_breakdown = _selection_score_breakdown(
        ai_score=ai_score,
        current_price=current_price,
        zone=parsed_zone,
        quality=quality,
        chip_signal=chip_signal,
        major_holder_delta=holder_score_delta,
        backtest_delta=score_delta + chip_backtest_delta + red_backtest_delta,
    )
    score_keys = ["ai_score", "price_score", "quality_score", "chip_score", "backtest_score", "risk_score"]
    selection_score_total = round(sum(_num(score_breakdown.get(key)) for key in score_keys), 2)
    raw_adjusted_score = adjusted_score
    adjusted_score = max(0, min(100, round(raw_adjusted_score * 0.65 + selection_score_total * 0.35, 2)))
    normalized = {
        "stock_id": str(row.get("stock_id", "") or "").strip(),
        "stock_name": _safe_text(row.get("stock_name", ""), ""),
        "ai_score": ai_score,
        "adjusted_score": adjusted_score,
        "raw_adjusted_score": raw_adjusted_score,
        "score_adjustment": score_delta,
        "major_holder_score_adjustment": holder_score_delta,
        "major_holder_status": holder_adjustment.get("status", "資料不足"),
        "major_holder_note": holder_adjustment.get("message", "400 張大戶資料不足。"),
        "chip_signal_score_adjustment": chip_score_delta,
        "chip_backtest_score_adjustment": chip_backtest_delta,
        "chip_signal_light": chip_signal.get("risk_light", "黃燈"),
        "chip_signal_label": chip_signal.get("quality_label", "籌碼資料不足"),
        "chip_signal_note": chip_signal.get("message", "籌碼燈號資料不足。"),
        "adjustment_reason": f"{adjustment.get('signal_quality', '尚無調權資料')}；籌碼回測 {chip_backtest_adjustment.get('signal_quality', '尚無調權資料')}；紅燈回測 {red_adjustment.get('signal_quality', '尚無紅燈分類')}",
        "current_price": current_price,
        "buy_zone": zone_text,
        "bucket": bucket_label,
        "recommendation_type": recommendation_type,
        "buy_zone_source": zone_column,
        "take_profit_zone": _take_profit_zone(row),
        "stop_loss_zone": stop_loss,
        "status": _safe_text(row.get("buy_readiness_status") or row.get("watch_status")),
        "entry_trigger": _safe_text(row.get("entry_trigger") or row.get("next_step")),
        "reward_status": _safe_text(row.get("reward_risk_status"), ""),
        "risk_reward_ratio": _safe_text(row.get("risk_reward_ratio"), ""),
        "industry": _safe_text(row.get("industry"), ""),
        "sub_industry": _safe_text(row.get("sub_industry"), ""),
        "theme_group": _safe_text(row.get("theme_group") or row.get("theme"), ""),
        "selection_score_breakdown": score_breakdown,
        "selection_score_total": selection_score_total,
        **quality,
    }
    gate = build_win_rate_gate(normalized, effectiveness=effectiveness, major_holder_history=get_major_holder_history(str(row.get("stock_id", "") or "")))
    normalized.update(
        {
            "win_rate_grade": gate.get("win_rate_grade", "C"),
            "gate_status": gate.get("gate_status", "等待確認"),
            "pass_level": gate.get("pass_level", "watch"),
            "win_rate_gate_score": gate.get("win_rate_gate_score", 0),
            "win_rate_adjusted_score": max(0, min(100, round(_num(normalized.get("adjusted_score")) + _num(gate.get("win_rate_gate_score")), 2))),
            "gate_block_reasons": gate.get("block_reason_text", "資料不足"),
            "gate_boost_reasons": gate.get("boost_reason_text", "資料不足"),
            "effectiveness_win_rate_3d_pct": gate.get("effectiveness_win_rate_3d_pct", 0),
            "effectiveness_evaluated_count": gate.get("effectiveness_evaluated_count", 0),
        }
    )
    normalized["adjusted_score"] = normalized["win_rate_adjusted_score"]
    reasons = _selection_reasons(normalized)
    normalized["selection_reasons"] = reasons
    normalized["selection_reason_text"] = "；".join(reasons)
    return normalized


def _selection_score_breakdown(
    *,
    ai_score: float,
    current_price: float,
    zone: tuple[float, float] | None,
    quality: dict[str, Any],
    chip_signal: dict[str, Any],
    major_holder_delta: float,
    backtest_delta: float,
) -> dict[str, float]:
    """把入選理由拆成可讀分數，方便 UI 和檢討報告說明排序來源。"""

    ai_component = round(max(0, min(100, ai_score)) * 0.45, 2)
    price_score = 0.0
    if zone and current_price > 0:
        lower, upper = zone
        width = max(upper - lower, 0.01)
        position = max(0.0, min(1.0, (current_price - lower) / width))
        price_score = round(20 * (1 - position), 2)
    quality_label = str(quality.get("quality_label", "") or "")
    quality_score = {
        "量價轉強": 18.0,
        "剛進買進區": 15.0,
        "到價觀察": 10.0,
        "接近停損": 2.0,
        "追價過熱": -8.0,
        "新聞風險未解除": -12.0,
    }.get(quality_label, 0.0)
    chip_light = str(chip_signal.get("risk_light", "") or "")
    chip_score = {"綠燈": 12.0, "黃燈": 4.0, "紅燈": -12.0}.get(chip_light, 0.0)
    risk_light = str(quality.get("risk_light", "") or "")
    risk_score = {"綠燈": 8.0, "黃燈": 0.0, "紅燈": -16.0}.get(risk_light, 0.0)
    base_scores = {
        "ai_score": ai_component,
        "price_score": price_score,
        "quality_score": quality_score,
        "chip_score": round(chip_score + _num(major_holder_delta), 2),
        "backtest_score": round(_num(backtest_delta), 2),
        "risk_score": risk_score,
    }
    return apply_component_weights(base_scores, read_component_weights())


def _selection_reasons(row: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    reasons.append(f"AI 分數 {row.get('ai_score', 0):.0f}，調整後 {row.get('adjusted_score', 0):.0f}")
    if row.get("buy_zone") and row.get("buy_zone") != "資料不足":
        reasons.append(f"現價 {_price_text(row.get('current_price'))} 位於買進區 {row.get('buy_zone')}")
    if row.get("quality_label"):
        reasons.append(f"命中品質：{row.get('quality_label')}")
    reasons.append(f"籌碼燈號：{row.get('chip_signal_light', '資料不足')}/{row.get('chip_signal_label', '資料不足')}")
    if row.get("major_holder_status") and row.get("major_holder_status") != "資料不足":
        reasons.append(f"400 張大戶：{row.get('major_holder_status')}")
    if row.get("entry_trigger") and row.get("entry_trigger") != "資料不足":
        reasons.append(f"等待條件：{row.get('entry_trigger')}")
    return list(dict.fromkeys([item for item in reasons if str(item).strip()]))[:5]


def _valid_watchlist_rows(cache: pd.DataFrame) -> pd.DataFrame:
    if cache is None or cache.empty:
        return pd.DataFrame()
    data = cache.copy().fillna("")
    if "stock_id" not in data.columns:
        return pd.DataFrame()
    if "error" in data.columns:
        data = data[data["error"].astype(str).str.strip() == ""]
    data["_ai_score"] = data.apply(_ai_score, axis=1)
    data["_current_price"] = pd.to_numeric(data.get("latest_price", data.get("close", "")), errors="coerce").fillna(0)
    data["_stock_id_key"] = data["stock_id"].astype(str).str.strip()
    data = data.sort_values("_ai_score", ascending=False).drop_duplicates(subset=["_stock_id_key"], keep="first")
    return data[data["_ai_score"] > 0].copy()


def _raw_candidate_stats(cache: pd.DataFrame) -> dict[str, int]:
    if cache is None or cache.empty or "stock_id" not in cache.columns:
        return {"raw_candidate_count": 0, "duplicate_source_count": 0}
    data = cache.copy().fillna("")
    if "error" in data.columns:
        data = data[data["error"].astype(str).str.strip() == ""]
    ids = data["stock_id"].astype(str).str.strip()
    ids = ids[ids != ""]
    raw_count = int(len(ids))
    unique_count = int(ids.nunique())
    return {"raw_candidate_count": raw_count, "duplicate_source_count": max(0, raw_count - unique_count)}


def _candidate_pool_health(
    *,
    raw_count: int,
    duplicate_count: int,
    deduped_count: int,
    bucket_summaries: dict[str, dict[str, int]] | None,
) -> dict[str, Any]:
    """把推薦候選池品質濃縮成 0-100 分，讓 UI 可以直接判斷是否該重建快取。"""

    summaries = bucket_summaries or {}
    if raw_count <= 0 or deduped_count <= 0:
        return {
            "health_score": 0,
            "health_grade": "需重建",
            "health_status": "rebuild",
            "health_factors": ["沒有可用候選，請重建觀察排行與推薦快取。"],
        }

    score = 100.0
    factors: list[str] = []

    duplicate_rate = duplicate_count / max(raw_count, 1)
    duplicate_penalty = min(30.0, duplicate_rate * 60.0)
    if duplicate_count:
        score -= duplicate_penalty
        factors.append(f"候選池有 {duplicate_count} 筆同股重複快取，已扣 {duplicate_penalty:.0f} 分。")

    if deduped_count < 3:
        score -= 25
        factors.append(f"去重後只剩 {deduped_count} 檔，推薦樣本明顯不足。")
    elif deduped_count < 6:
        score -= 12
        factors.append(f"去重後候選 {deduped_count} 檔，建議補齊更多觀察股。")

    empty_buckets = [label for label, item in summaries.items() if int(item.get("available_count", 0) or 0) <= 0]
    if empty_buckets:
        bucket_penalty = min(24, len(empty_buckets) * 8)
        score -= bucket_penalty
        factors.append(f"價格區間缺資料：{'、'.join(empty_buckets)}。")

    total_reached = sum(int(item.get("reached_buy_count", 0) or 0) for item in summaries.values())
    if summaries and total_reached <= 0:
        score -= 15
        factors.append("目前沒有任何候選進入買入區。")
    elif summaries and total_reached < 3:
        score -= 8
        factors.append(f"買入區命中僅 {total_reached} 檔，盤中提醒候選偏少。")

    missing_display = [
        label
        for label, item in summaries.items()
        if int(item.get("available_count", 0) or 0) > 0
        and int(item.get("top_ai_count", 0) or 0) + int(item.get("reached_buy_display_count", 0) or 0) <= 0
    ]
    if missing_display:
        score -= min(12, len(missing_display) * 6)
        factors.append(f"部分區間被偏好或風險燈號篩掉：{'、'.join(missing_display)}。")

    final_score = max(0, min(100, int(round(score))))
    if final_score >= 80:
        grade = "良好"
        status = "ok"
    elif final_score >= 60:
        grade = "需檢查"
        status = "check"
    else:
        grade = "需重建"
        status = "rebuild"

    if not factors:
        factors.append("候選池分布正常，暫無明顯重複或缺口。")

    return {
        "health_score": final_score,
        "health_grade": grade,
        "health_status": status,
        "health_factors": factors,
    }


def _candidate_pool_quality(source: pd.DataFrame, data: pd.DataFrame, bucket_summaries: dict[str, dict[str, int]] | None = None) -> dict[str, Any]:
    stats = _raw_candidate_stats(source)
    deduped_count = int(len(data)) if data is not None else 0
    duplicate_count = int(stats.get("duplicate_source_count", 0))
    raw_count = int(stats.get("raw_candidate_count", 0))
    status = "ok"
    if deduped_count == 0:
        status = "empty"
    elif duplicate_count:
        status = "has_duplicates"
    message = (
        "候選池不足，請重建觀察排行與推薦快取。"
        if status == "empty"
        else f"候選池含 {duplicate_count} 筆重複快取，已用最高分版本去重。"
        if duplicate_count
        else "候選池正常，未發現同股重複快取。"
    )
    health = _candidate_pool_health(
        raw_count=raw_count,
        duplicate_count=duplicate_count,
        deduped_count=deduped_count,
        bucket_summaries=bucket_summaries,
    )
    if health.get("health_status") == "rebuild" and status == "ok":
        status = "needs_rebuild"
    elif health.get("health_status") == "check" and status == "ok":
        status = "needs_check"
    return {
        "status": status,
        "raw_candidate_count": raw_count,
        "duplicate_source_count": duplicate_count,
        "deduped_candidate_count": deduped_count,
        "bucket_summaries": bucket_summaries or {},
        "message": message,
        **health,
    }


def _normalize_cross_group_dedupe_mode(value: Any) -> str:
    text = str(value or "").strip()
    return text if text in CROSS_GROUP_DEDUPE_MODES else CROSS_GROUP_DEDUPE_MODES[0]


def _apply_cross_group_dedupe(top_rows: list[dict[str, Any]], reached_rows: list[dict[str, Any]], mode: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    clean_mode = _normalize_cross_group_dedupe_mode(mode)
    if clean_mode != "同一檔只出現一次":
        return top_rows, reached_rows, {"mode": clean_mode, "cross_group_removed": 0}
    reached_ids = {str(row.get("stock_id", "")).strip() for row in reached_rows if str(row.get("stock_id", "")).strip()}
    filtered_top = [row for row in top_rows if str(row.get("stock_id", "")).strip() not in reached_ids]
    return filtered_top, reached_rows, {"mode": clean_mode, "cross_group_removed": max(0, len(top_rows) - len(filtered_top))}


def _quality_allowed(row: dict[str, Any], allowed: list[str]) -> bool:
    return str(row.get("quality_label", "")).strip() in set(allowed)


def _risk_light_allowed(row: dict[str, Any], allowed: list[str]) -> bool:
    return str(row.get("risk_light", "")).strip() in set(allowed)


def _in_price_bucket(price: float, lower: float, upper: float) -> bool:
    if price <= 0:
        return False
    if upper == float("inf"):
        return price > lower
    if lower == 0:
        return price < upper
    return lower <= price <= upper


def _row_reaches_any_buy_zone(row: pd.Series | dict[str, Any]) -> tuple[bool, str, str]:
    preferred_zone, preferred_column = _primary_buy_zone(row)
    if preferred_zone:
        parsed = parse_price_zone(preferred_zone)
        price = _num(row.get("_current_price", row.get("latest_price", row.get("close", ""))))
        if parsed and parsed[0] <= price <= parsed[1]:
            return True, preferred_zone, preferred_column
    return False, preferred_zone, preferred_column


def build_daily_recommendation_buckets(
    cache: pd.DataFrame | None = None,
    limit: int = 3,
    preference: dict[str, Any] | None = None,
    weight_adjustments: dict[str, Any] | None = None,
    cross_group_dedupe_mode: str | None = None,
) -> dict[str, Any]:
    prefs = normalize_recommendation_preferences(preference or read_recommendation_preferences())
    dedupe_mode = _normalize_cross_group_dedupe_mode(cross_group_dedupe_mode or prefs.get("cross_group_dedupe_mode"))
    weights = weight_adjustments or read_recommendation_weight_adjustments()
    try:
        from modules.watchlist_recommendation_effectiveness import read_recommendation_effectiveness

        effectiveness = read_recommendation_effectiveness()
    except Exception:
        effectiveness = pd.DataFrame()
    source = read_watchlist_rank_cache() if cache is None else cache.copy()
    data = _valid_watchlist_rows(source)
    if not data.empty:
        data = data[data["_ai_score"] >= float(prefs.get("min_ai_score", 0))].copy()
    result: dict[str, Any] = {
        "status": "empty" if data.empty else "ok",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "preference": prefs,
        "cross_group_dedupe_mode": dedupe_mode,
        "candidate_pool_quality": _candidate_pool_quality(source, data),
        "buckets": {},
        "message": "觀察排行快取不足，請先到觀察名單按「補齊觀察資料」。" if data.empty else "",
    }
    if data.empty:
        return result

    bucket_summaries: dict[str, dict[str, int]] = {}
    for label, lower, upper in PRICE_BUCKETS:
        bucket_data = data[data["_current_price"].apply(lambda price: _in_price_bucket(_num(price), lower, upper))].copy()
        bucket_data = bucket_data.sort_values("_ai_score", ascending=False)

        reached_candidates: list[tuple[pd.Series, str, str]] = []
        for _, row in bucket_data.iterrows():
            reached, zone_text, zone_column = _row_reaches_any_buy_zone(row)
            if reached:
                reached_candidates.append((row, zone_text, zone_column))

        top_rows = [
            _normalize_row(row, label, recommendation_type="AI分數最高", weight_adjustments=weights, effectiveness=effectiveness)
            for _, row in bucket_data.iterrows()
        ]
        top_rows = [row for row in top_rows if _risk_light_allowed(row, prefs.get("allowed_risk_lights", []))]
        top_rows = sorted(top_rows, key=lambda item: (float(item.get("win_rate_adjusted_score", item.get("adjusted_score", 0)) or 0), float(item.get("ai_score", 0) or 0)), reverse=True)
        reached_rows = [
            _normalize_row(row, label, zone_text, zone_column, recommendation_type="進入買入區", weight_adjustments=weights, effectiveness=effectiveness)
            for row, zone_text, zone_column in reached_candidates
        ]
        reached_rows = [row for row in reached_rows if _quality_allowed(row, prefs.get("allowed_quality_labels", []))]
        reached_rows = [row for row in reached_rows if _risk_light_allowed(row, prefs.get("allowed_risk_lights", []))]
        reached_rows = sorted(reached_rows, key=lambda item: (float(item.get("win_rate_adjusted_score", item.get("adjusted_score", 0)) or 0), float(item.get("ai_score", 0) or 0)), reverse=True)
        reached_limited = reached_rows[:limit]
        top_limited = top_rows[:limit]
        top_limited, reached_limited, dedupe_summary = _apply_cross_group_dedupe(top_limited, reached_limited, dedupe_mode)
        bucket_summaries[label] = {
            "available_count": int(len(bucket_data)),
            "reached_buy_count": int(len(reached_candidates)),
            "top_ai_count": int(len(top_limited)),
            "reached_buy_display_count": int(len(reached_limited)),
            "cross_group_removed": int(dedupe_summary.get("cross_group_removed", 0)),
        }
        result["buckets"][label] = {"top_ai": top_limited, "reached_buy": reached_limited, "dedupe_summary": dedupe_summary}
    result["candidate_pool_quality"] = _candidate_pool_quality(source, data, bucket_summaries)
    return result


def _format_item(row: dict[str, Any]) -> str:
    name = f"{row.get('stock_id')} {row.get('stock_name')}".strip()
    return (
        f"• {name}｜AI {row.get('ai_score', 0):.0f}｜現價 {_price_text(row.get('current_price'))}｜"
        f"調整後 {row.get('adjusted_score', row.get('ai_score', 0)):.0f}｜守門 {row.get('gate_status', '資料不足')}/{row.get('win_rate_grade', 'C')}｜"
        f"燈號 {row.get('risk_light', '資料不足')}｜"
        f"籌碼 {row.get('chip_signal_light', '資料不足')}/{row.get('chip_signal_label', '資料不足')}｜"
        f"買進區 {row.get('buy_zone', '資料不足')}｜停利 {row.get('take_profit_zone', '資料不足')}｜"
        f"停損 {row.get('stop_loss_zone', '資料不足')}｜等待：{row.get('entry_trigger', '資料不足')}"
        f"｜命中品質：{row.get('quality_label', '資料不足')}"
        f"｜守門原因：{row.get('gate_block_reasons') or row.get('gate_boost_reasons') or '資料不足'}"
        f"｜入選理由：{row.get('selection_reason_text', '資料不足')}"
    )


def format_daily_recommendation_reply(result: dict[str, Any] | None = None, limit: int = 3) -> str:
    payload = result or build_daily_recommendation_buckets(limit=limit)
    lines = [
        "【每日推薦名單】",
        f"資料時間：{payload.get('generated_at', '資料不足')}",
        "規則：依現價分成 100元以下、100元～1000元、1000元以上；每區列出 AI分數最高 3 檔，以及進入買入區 3 檔。",
        f"推薦偏好：{preference_summary(payload.get('preference') or {})}",
        f"跨群組去重：{payload.get('cross_group_dedupe_mode', CROSS_GROUP_DEDUPE_MODES[0])}",
    ]
    quality = payload.get("candidate_pool_quality") or {}
    if quality:
        lines.append(
            f"候選池：原始 {quality.get('raw_candidate_count', 0)}｜去重後 {quality.get('deduped_candidate_count', 0)}｜"
            f"重複 {quality.get('duplicate_source_count', 0)}｜{quality.get('message', '')}"
        )
        factors = quality.get("health_factors") or []
        factor_text = f"｜{factors[0]}" if factors else ""
        lines.append(f"候選池健康：{quality.get('health_score', 0)} 分（{quality.get('health_grade', '資料不足')}）{factor_text}")
    if payload.get("status") != "ok":
        lines.append(payload.get("message") or "觀察排行快取不足，請先補齊觀察資料。")
        lines.append("提醒：以上是研究輔助，不構成投資建議。")
        return "\n".join(lines)

    for label, _, _ in PRICE_BUCKETS:
        bucket = (payload.get("buckets") or {}).get(label, {})
        lines.append("")
        lines.append(f"{label}")
        lines.append("AI分數最高：")
        top_ai = bucket.get("top_ai") or []
        if top_ai:
            lines.extend(_format_item(row) for row in top_ai[:limit])
        else:
            lines.append("• 資料不足，暫無可排序候選。")
        lines.append("進入買入區：")
        reached = bucket.get("reached_buy") or []
        if reached:
            lines.extend(_format_item(row) for row in reached[:limit])
        else:
            lines.append("• 目前沒有股票落在此買進區間。")
    lines.append("")
    lines.append("提醒：以上是研究輔助，不構成投資建議；到價仍需確認量價、新聞與風控。")
    return "\n".join(lines)


def recommendation_rows_for_ui(cache: pd.DataFrame | None = None, limit: int = 3) -> list[dict[str, Any]]:
    payload = build_daily_recommendation_buckets(cache=cache, limit=limit)
    rows: list[dict[str, Any]] = []
    for label, bucket in (payload.get("buckets") or {}).items():
        for group_label, group_key in [("AI分數最高", "top_ai"), ("進入買入區", "reached_buy")]:
            for item in bucket.get(group_key, [])[:limit]:
                rows.append({"price_bucket": label, "recommendation_type": group_label, **item})
    return rows


def build_selection_score_breakdown_chart(breakdown: dict[str, Any] | None):
    import plotly.graph_objects as go

    source = breakdown or {}
    labels = {
        "ai_score": "AI",
        "price_score": "價格",
        "quality_score": "品質",
        "chip_score": "籌碼",
        "backtest_score": "回測",
        "risk_score": "風險",
    }
    rows = [(label, _num(source.get(key))) for key, label in labels.items()]
    colors = ["#ef4444" if value < 0 else "#22c55e" if value > 0 else "#94a3b8" for _, value in rows]
    fig = go.Figure(
        go.Bar(
            x=[label for label, _ in rows],
            y=[value for _, value in rows],
            marker_color=colors,
            text=[f"{value:+.1f}" for _, value in rows],
            textposition="outside",
        )
    )
    fig.update_layout(title="推薦入選分數拆解", xaxis_title="", yaxis_title="分數")
    return dark_plotly_layout(fig, height=260)


def build_recommendation_data_repair_hint(result: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = result or {}
    if payload.get("status") == "ok":
        return {"status": "ok", "primary_action": "資料可用", "actions": [], "message": "每日推薦資料可用。"}
    message = str(payload.get("message", "") or "")
    actions = [
        "按「補齊觀察資料」重建 watchlist_rank_cache.csv。",
        "確認 watchlist.csv 至少有一檔操作型觀察股。",
        "若仍不足，執行一鍵重建推薦並檢查 400 張大戶與籌碼快取。",
    ]
    if "AI" in message or "門檻" in message:
        actions.append("檢查推薦偏好，必要時暫時降低 AI 分數門檻。")
    return {
        "status": "needs_rebuild",
        "primary_action": "補齊觀察資料",
        "actions": actions,
        "message": message or "推薦資料不足，需先重建觀察排行快取。",
    }
