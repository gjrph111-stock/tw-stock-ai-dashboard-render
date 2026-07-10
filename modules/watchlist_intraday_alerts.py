from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from modules.alert_history import log_alert
from modules.buy_zone_quality import evaluate_buy_zone_quality, parse_price_zone, price_number
from modules.decision_center import read_watchlist_rank_cache
from modules.major_holder_data import get_major_holder_history, major_holder_composite_chip_signal
from modules.recommendation_preferences import normalize_recommendation_preferences, read_recommendation_preferences, red_light_policy_for_category
from modules.win_rate_gate import build_win_rate_gate


ALERT_TYPE = "觀察名單達買進區"


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _price_text(value: Any) -> str:
    number = _num(value)
    return f"{number:.2f}" if number else "資料不足"


def _current_price_text(value: Any) -> str:
    number = _num(value)
    if not number:
        return "資料不足"
    return f"{number:.0f}" if abs(number - round(number)) < 0.005 else f"{number:.2f}"


def _safe_text(value: Any, default: str = "資料不足") -> str:
    text = str(value or "").strip()
    return text if text else default


def _take_profit(row: pd.Series | dict[str, Any]) -> str:
    for key in ["target_price", "take_profit_zone", "resistance"]:
        value = row.get(key, "")
        if str(value or "").strip():
            return _price_text(value)
    note = str(row.get("risk_reward_note", "") or "").replace(",", "")
    import re

    match = re.search(r"壓力\s*([0-9]+(?:\.[0-9]+)?)", note)
    return _price_text(match.group(1)) if match else "資料不足"


def _stop_loss(row: pd.Series | dict[str, Any]) -> str:
    for key in ["stop_loss_zone", "short_stop", "swing_stop", "hard_stop"]:
        value = row.get(key, "")
        if str(value or "").strip():
            return _price_text(value)
    defense = str(row.get("buy_after_defense", "") or "").replace(",", "")
    import re

    match = re.search(r"([0-9]+(?:\.[0-9]+)?)", defense)
    return _price_text(match.group(1)) if match else "資料不足"


def _latest_price(row: pd.Series, use_realtime: bool) -> tuple[float, str]:
    if use_realtime:
        try:
            from modules.shioaji_client import get_snapshot

            quote = get_snapshot(str(row.get("stock_id", "")).strip())
            price = _num(quote.get("close"))
            if quote.get("status") == "ok" and price > 0:
                return price, "Shioaji Snapshot"
        except Exception:
            pass
    price = _num(row.get("latest_price", row.get("close", "")))
    return price, "觀察排行快取" if price > 0 else "資料不足"


def format_buy_zone_alert_message(alert: dict[str, Any]) -> str:
    message = (
        f"📊{alert.get('stock_id', '')}/{alert.get('stock_name', '')}📈   現價：{_current_price_text(alert.get('current_price'))}\n\n"
        f"➕買入區間：{alert.get('buy_zone', '資料不足')}\n\n"
        f"✔️停利區間：{alert.get('take_profit_zone', '資料不足')}\n\n"
        f"🚫停損區間：{alert.get('stop_loss_zone', '資料不足')}"
    )
    quality_label = _safe_text(alert.get("quality_label"), "")
    quality_note = _safe_text(alert.get("quality_note"), "")
    if quality_label:
        message += f"\n\n⭐️命中品質：{quality_label}"
    risk_light = _safe_text(alert.get("risk_light"), "")
    if risk_light:
        message += f"\n\n🚦風險燈號：{risk_light}"
    chip_light = _safe_text(alert.get("chip_signal_light"), "")
    chip_label = _safe_text(alert.get("chip_signal_label"), "")
    if chip_light or chip_label:
        message += f"\n\n🧭籌碼燈號：{chip_light or '資料不足'}｜{chip_label or '資料不足'}"
    notification_policy = _safe_text(alert.get("notification_policy"), "")
    if notification_policy:
        message += f"\n\n📣提醒分級：{notification_policy}"
    red_category = _safe_text(alert.get("red_light_category"), "")
    if red_category:
        message += f"\n\n🔎紅燈原因：{red_category}"
    quality_summary = _safe_text(alert.get("quality_summary"), "")
    if quality_summary:
        message += f"\n\n📝品質判讀：{quality_summary}"
    if quality_note:
        message += f"\n\n⚠️注意事項：{quality_note}"
    return message


def _alert_group(row: pd.Series | dict[str, Any]) -> str:
    for key in ["sub_industry", "theme_group", "industry", "theme"]:
        value = str(row.get(key, "") or "").strip()
        if value:
            return value
    return "未分類"


def format_grouped_buy_zone_alert_message(group_name: str, alerts: list[dict[str, Any]]) -> str:
    lines = [
        f"📊{group_name}族群買進區提醒📈",
        "",
        f"命中檔數：{len(alerts)}",
        "",
    ]
    for alert in alerts:
        lines.append(
            f"• {alert.get('stock_id')}/{alert.get('stock_name')}｜現價：{_current_price_text(alert.get('current_price'))}｜"
            f"買入：{alert.get('buy_zone', '資料不足')}｜停利：{alert.get('take_profit_zone', '資料不足')}｜"
            f"停損：{alert.get('stop_loss_zone', '資料不足')}｜品質：{alert.get('quality_label', '資料不足')}"
        )
    notes = []
    for alert in alerts:
        note = str(alert.get("quality_note", "") or "").strip()
        if note and note not in notes:
            notes.append(note)
    if notes:
        lines.extend(["", "⚠️注意事項："])
        lines.extend(f"- {note}" for note in notes[:3])
    lines.extend(["", "提醒：同族群多檔同時到價，請先確認是否族群過熱，不要逐檔追價。"])
    return "\n".join(lines)


def format_alert_messages(alerts: list[dict[str, Any]], group_threshold: int = 2) -> list[str]:
    if not alerts:
        return []
    grouped: dict[str, list[dict[str, Any]]] = {}
    for alert in alerts:
        group = _safe_text(alert.get("alert_group"), "未分類")
        grouped.setdefault(group, []).append(alert)
    messages: list[str] = []
    emitted_ids: set[str] = set()
    for group_name, group_alerts in grouped.items():
        if len(group_alerts) >= group_threshold:
            messages.append(format_grouped_buy_zone_alert_message(group_name, group_alerts))
            emitted_ids.update(str(item.get("stock_id", "")) for item in group_alerts)
    for alert in alerts:
        if str(alert.get("stock_id", "")) not in emitted_ids:
            messages.append(alert["message"])
    return messages


def _ai_score(row: pd.Series | dict[str, Any]) -> float:
    for key in ["readiness_score", "rank_score", "total_score", "technical_score"]:
        value = _num(row.get(key, ""))
        if value:
            return value
    return 0.0


def _build_alert_from_row(row: pd.Series, use_realtime: bool, preference: dict[str, Any], effectiveness: pd.DataFrame | None = None) -> dict[str, Any] | None:
    stock_id = str(row.get("stock_id", "") or "").strip()
    if not stock_id:
        return None
    ai_score = _ai_score(row)
    if ai_score < float(preference.get("min_ai_score", 0)):
        return None
    buy_zone = _safe_text(row.get("preferred_buy_zone") or row.get("buy_price_zone"))
    parsed = parse_price_zone(buy_zone)
    if not parsed:
        return None
    price, source = _latest_price(row, use_realtime=use_realtime)
    if price <= 0 or not (parsed[0] <= price <= parsed[1]):
        return None
    stop_loss_zone = _stop_loss(row)
    quality = evaluate_buy_zone_quality(
        current_price=price,
        zone=parsed,
        stop_loss=price_number(stop_loss_zone),
        row=row,
    )
    chip_signal = major_holder_composite_chip_signal(get_major_holder_history(stock_id), row)
    if chip_signal.get("risk_light") == "紅燈":
        quality["risk_light"] = "紅燈"
        quality["red_light_category"] = "籌碼紅燈"
        quality["quality_note"] = chip_signal.get("message", "大戶與籌碼燈號偏弱，主動提醒降級。")
    elif chip_signal.get("risk_light") == "綠燈" and quality.get("risk_light") != "紅燈":
        quality["risk_light"] = "綠燈"
        if quality.get("quality_label") in {"剛進買進區", "到價觀察", "資料不足"}:
            quality["quality_label"] = "量價轉強"
            quality["quality_note"] = chip_signal.get("message", quality.get("quality_note", "籌碼同步轉強。"))
    is_chase_overheated = quality.get("chase_heat") == "追價過熱"
    is_red_candidate = quality.get("risk_light") == "紅燈" or bool(quality.get("red_light_category"))
    if not is_chase_overheated:
        allowed_quality = set(preference.get("intraday_allowed_quality_labels", []))
        allowed_risk = set(preference.get("intraday_allowed_risk_lights", []))
        quality_allowed = quality.get("quality_label") in allowed_quality
        risk_allowed = quality.get("risk_light") in allowed_risk
        if not quality_allowed and not (is_red_candidate and risk_allowed):
            return None
        if not risk_allowed:
            return None
    chip_light = str(chip_signal.get("risk_light", "黃燈") or "黃燈")
    if quality.get("risk_light") == "紅燈" or chip_light == "紅燈":
        notification_policy = "只進報告"
    elif quality.get("risk_light") == "綠燈" and chip_light == "綠燈":
        notification_policy = "可推播"
    else:
        notification_policy = "保守提醒"
    alert = {
        "stock_id": stock_id,
        "stock_name": _safe_text(row.get("stock_name", ""), stock_id),
        "ai_score": ai_score,
        "current_price": price,
        "buy_zone": buy_zone,
        "take_profit_zone": _take_profit(row),
        "stop_loss_zone": stop_loss_zone,
        "source": source,
        "alert_group": _alert_group(row),
        "chip_signal_light": chip_light,
        "chip_signal_label": chip_signal.get("quality_label", "籌碼資料不足"),
        "chip_signal_note": chip_signal.get("message", "籌碼燈號資料不足。"),
        "notification_policy": notification_policy,
        **quality,
    }
    red_category = str(alert.get("red_light_category", "") or "")
    if alert.get("risk_light") == "紅燈" and red_light_policy_for_category(preference, red_category) == "push":
        alert["notification_policy"] = "分類允許推播"
    quality_parts = [
        f"到價：{alert.get('quality_label', '資料不足')}",
        f"追價熱度：{alert.get('chase_heat', '資料不足')}",
        f"燈號：{alert.get('risk_light', '資料不足')}",
        f"籌碼：{alert.get('chip_signal_light', '資料不足')} / {alert.get('chip_signal_label', '資料不足')}",
    ]
    if red_category:
        quality_parts.append(f"紅燈：{red_category}")
    alert["quality_summary"] = "；".join(quality_parts)
    gate = build_win_rate_gate(alert, effectiveness=effectiveness, major_holder_history=get_major_holder_history(stock_id))
    alert.update(
        {
            "win_rate_grade": gate.get("win_rate_grade", "C"),
            "gate_status": gate.get("gate_status", "等待確認"),
            "pass_level": gate.get("pass_level", "watch"),
            "win_rate_gate_score": gate.get("win_rate_gate_score", 0),
            "gate_block_reasons": gate.get("block_reason_text", "資料不足"),
            "gate_boost_reasons": gate.get("boost_reason_text", "資料不足"),
        }
    )
    gate_policy = red_light_policy_for_category(preference, str(alert.get("red_light_category", "") or ""))
    if alert.get("pass_level") == "blocked" and gate_policy != "push":
        alert["notification_policy"] = "只進報告"
        alert["quality_summary"] = f"{alert['quality_summary']}；勝率守門：{alert.get('gate_status')}"
    elif alert.get("pass_level") == "report":
        alert["quality_summary"] = f"{alert['quality_summary']}；勝率守門：{alert.get('gate_status')}"
    alert["message"] = format_buy_zone_alert_message(alert)
    return alert


def build_watchlist_buy_zone_alerts(
    cache: pd.DataFrame | None = None,
    record_alerts: bool = True,
    cooldown_minutes: int = 45,
    use_realtime: bool | None = None,
    preference: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data = read_watchlist_rank_cache() if cache is None else cache.copy()
    prefs = normalize_recommendation_preferences(preference or read_recommendation_preferences())
    explicit_intraday_red_allowance = isinstance(preference, dict) and (
        "intraday_allowed_quality_labels" in preference or "intraday_allowed_risk_lights" in preference
    )
    realtime_enabled = cache is None if use_realtime is None else use_realtime
    if data is None or data.empty:
        return {
            "status": "empty",
            "checked": 0,
            "created": 0,
            "skipped": 0,
            "chase_suppressed": 0,
            "red_suppressed": 0,
            "win_rate_suppressed": 0,
            "record_alerts": record_alerts,
            "preference": prefs,
            "alerts": [],
            "suppressed_alerts": [],
            "messages": [],
            "message": "觀察排行快取不足，請先補齊觀察資料。",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    data = data.copy().fillna("")
    if "error" in data.columns:
        data = data[data["error"].astype(str).str.strip() == ""]

    checked = 0
    created = 0
    skipped = 0
    chase_suppressed = 0
    red_suppressed = 0
    win_rate_suppressed = 0
    alerts: list[dict[str, Any]] = []
    suppressed_alerts: list[dict[str, Any]] = []
    try:
        from modules.watchlist_recommendation_effectiveness import read_recommendation_effectiveness

        effectiveness = read_recommendation_effectiveness()
    except Exception:
        effectiveness = pd.DataFrame()
    for _, row in data.iterrows():
        checked += 1
        alert = _build_alert_from_row(row, use_realtime=realtime_enabled, preference=prefs, effectiveness=effectiveness)
        if not alert:
            continue
        red_category = str(alert.get("red_light_category", "") or "")
        category_policy = red_light_policy_for_category(prefs, red_category)
        if alert.get("chase_heat") == "追價過熱":
            chase_suppressed += 1
            suppressed_alerts.append({**alert, "suppression_reason": "追價過熱"})
            continue
        if record_alerts and explicit_intraday_red_allowance and alert.get("risk_light") == "紅燈" and category_policy != "push":
            red_suppressed += 1
            suppressed_alerts.append({**alert, "suppression_reason": "紅燈風險"})
            continue
        if record_alerts and alert.get("pass_level") == "blocked" and category_policy != "push":
            win_rate_suppressed += 1
            suppressed_alerts.append({**alert, "suppression_reason": f"勝率守門：{alert.get('gate_status', '只進報告')}"})
            continue
        if record_alerts and alert.get("risk_light") == "紅燈" and category_policy != "push":
            red_suppressed += 1
            suppressed_alerts.append({**alert, "suppression_reason": "紅燈風險"})
            continue
        if record_alerts and alert.get("notification_policy") == "只進報告" and category_policy != "push":
            red_suppressed += 1
            suppressed_alerts.append({**alert, "suppression_reason": "只進報告"})
            continue
        if record_alerts:
            logged = log_alert(
                alert["stock_id"],
                alert["stock_name"],
                ALERT_TYPE,
                "到達買進區",
                alert["message"],
                source="watchlist_intraday",
                cooldown_minutes=cooldown_minutes,
            )
            if logged.get("skipped"):
                skipped += 1
                continue
            if not logged.get("ok"):
                continue
        created += 1
        alerts.append(alert)

    messages = format_alert_messages(alerts)
    status = "triggered" if alerts else "skipped_duplicate" if skipped else "no_event"
    return {
        "status": status,
        "checked": checked,
        "created": created,
        "skipped": skipped,
        "chase_suppressed": chase_suppressed,
        "red_suppressed": red_suppressed,
        "win_rate_suppressed": win_rate_suppressed,
        "message_count": len(messages),
        "record_alerts": record_alerts,
        "preference": prefs,
        "alerts": alerts,
        "suppressed_alerts": suppressed_alerts,
        "messages": messages,
        "message": (
            f"觀察名單買進區提醒完成；勝率守門已抑制 {win_rate_suppressed} 則。"
            if win_rate_suppressed
            else "觀察名單買進區提醒完成。" if not chase_suppressed else f"觀察名單買進區提醒完成；追價過熱已抑制 {chase_suppressed} 則。"
        ),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def format_watchlist_buy_zone_alert_summary(result: dict[str, Any]) -> str:
    if result.get("status") == "empty":
        return "觀察名單買進區提醒：資料不足"
    if result.get("created", 0):
        message_count = result.get("message_count", result.get("created", 0))
        if not result.get("record_alerts", True):
            return f"觀察名單買進區提醒：本機預覽命中 {result.get('created', 0)} 檔，合併 {message_count} 則，未推播"
        return f"觀察名單買進區提醒：已送出 {message_count} 則，涵蓋 {result.get('created', 0)} 檔"
    if result.get("skipped", 0):
        return f"觀察名單買進區提醒：已跳過重複推播 {result.get('skipped', 0)} 則"
    if result.get("win_rate_suppressed", 0):
        return f"觀察名單買進區提醒：勝率守門已抑制 {result.get('win_rate_suppressed', 0)} 則，只保留在報告檢討"
    if result.get("red_suppressed", 0):
        return f"觀察名單買進區提醒：紅燈風險已抑制 {result.get('red_suppressed', 0)} 則，只保留在報告檢討"
    if result.get("chase_suppressed", 0):
        return f"觀察名單買進區提醒：追價過熱已抑制 {result.get('chase_suppressed', 0)} 則，只保留在報告檢討"
    return "觀察名單買進區提醒：無命中"


def build_chase_suppression_review(result: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = result or {}
    suppressed = [
        item for item in payload.get("suppressed_alerts", []) or []
        if str(item.get("suppression_reason", "")) == "追價過熱"
    ]
    if not suppressed:
        return {"status": "empty", "suppressed_count": 0, "rows": [], "text": "目前沒有追價過熱被抑制的盤中提醒。"}
    rows = []
    lines = [f"追價過熱檢討：共抑制 {len(suppressed)} 則"]
    for item in suppressed:
        row = {
            "stock_id": item.get("stock_id", ""),
            "stock_name": item.get("stock_name", ""),
            "current_price": item.get("current_price", ""),
            "buy_zone": item.get("buy_zone", ""),
            "quality_label": item.get("quality_label", ""),
            "chase_heat": item.get("chase_heat", ""),
            "chase_heat_note": item.get("chase_heat_note", ""),
            "next_action": "只進報告，等量縮或價格回到買進區中下緣再評估。",
        }
        rows.append(row)
        lines.append(f"- {row['stock_id']} {row['stock_name']}｜現價 {row['current_price']}｜{row['next_action']}")
    return {"status": "ok", "suppressed_count": len(rows), "rows": rows, "text": "\n".join(lines)}
