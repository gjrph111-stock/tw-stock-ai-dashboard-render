from __future__ import annotations

from typing import Any

import pandas as pd

from modules.alert_history import log_alert
from modules.alert_rules import read_alert_rules
from modules.news_rotation_crosscheck import build_news_rotation_crosscheck


THEME_RULE_KEYS = {"theme_major_news", "theme_capital_strong", "theme_capital_weak", "theme_chip_green", "theme_chip_red"}
ALERT_COLUMNS = ["rule_id", "topic", "alert_type", "status", "message", "affected_stocks", "next_check", "source_updated_at"]


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=ALERT_COLUMNS)


def _topic_from_rule(row: pd.Series) -> str:
    stock_id = str(row.get("stock_id", "") or "").strip()
    if stock_id.upper().startswith("THEME:"):
        return stock_id.split(":", 1)[1].strip()
    return str(row.get("stock_name", "") or row.get("note", "") or "").strip()


def _matches_rule(rule_key: str, cross_row: pd.Series) -> bool:
    capital_status = str(cross_row.get("capital_status", "") or "")
    rotation_status = str(cross_row.get("rotation_status", "") or "")
    news_status = str(cross_row.get("news_status", "") or "")
    if rule_key == "theme_major_news":
        return news_status == "重大新聞" or capital_status in {"新聞熱但資金未跟", "新聞與資金同步轉強", "風險新聞且資金流出"}
    if rule_key == "theme_capital_strong":
        return capital_status == "新聞與資金同步轉強" or rotation_status == "族群轉強"
    if rule_key == "theme_capital_weak":
        return capital_status == "風險新聞且資金流出" or rotation_status == "族群轉弱"
    return False


def _chip_signals_default() -> pd.DataFrame:
    try:
        from modules.major_holder_data import build_major_holder_theme_signal_rankings

        return build_major_holder_theme_signal_rankings()
    except Exception:
        return pd.DataFrame()


def _match_chip_topic(chip_data: pd.DataFrame, topic: str) -> pd.DataFrame:
    if chip_data is None or chip_data.empty or not topic:
        return pd.DataFrame()
    work = chip_data.fillna("").copy()
    masks = []
    for column in ["sub_industry", "theme_group", "industry", "topic"]:
        if column in work.columns:
            masks.append(work[column].astype(str).str.contains(topic, case=False, na=False))
    if not masks:
        return pd.DataFrame()
    mask = masks[0]
    for item in masks[1:]:
        mask = mask | item
    return work[mask]


def _chip_rule_matches(rule_key: str, chip_row: pd.Series) -> bool:
    green_count = pd.to_numeric(chip_row.get("green_count", 0), errors="coerce")
    red_count = pd.to_numeric(chip_row.get("red_count", 0), errors="coerce")
    green = 0 if pd.isna(green_count) else float(green_count)
    red = 0 if pd.isna(red_count) else float(red_count)
    if rule_key == "theme_chip_green":
        return green > 0 and green >= red
    if rule_key == "theme_chip_red":
        return red > 0 and red >= green
    return False


def _chip_alert_item(rule: pd.Series, topic: str, chip_row: pd.Series) -> dict[str, str]:
    rule_key = str(rule.get("rule_key", ""))
    status = "族群籌碼轉強" if rule_key == "theme_chip_green" else "族群籌碼轉弱"
    affected = str(
        chip_row.get("representative_green")
        or chip_row.get("representative_red")
        or chip_row.get("representative_stocks")
        or ""
    )
    latest_date = str(chip_row.get("latest_date") or chip_row.get("date") or chip_row.get("updated_at") or "")
    next_check = "確認是否同時到買進區與量價轉強" if rule_key == "theme_chip_green" else "紅燈只進報告，避免主動追價推播"
    return {
        "rule_id": str(rule.get("rule_id", "")),
        "topic": topic,
        "alert_type": str(rule.get("rule_type") or "族群籌碼提醒"),
        "status": status,
        "message": f"{topic}：{status}｜關聯 {affected or '資料不足'}｜{next_check}",
        "affected_stocks": affected,
        "next_check": next_check,
        "source_updated_at": latest_date,
    }


def evaluate_theme_alerts(
    rules: pd.DataFrame | None = None,
    crosscheck: pd.DataFrame | None = None,
    chip_signals: pd.DataFrame | None = None,
    *,
    write_history: bool = True,
) -> pd.DataFrame:
    rule_data = read_alert_rules() if rules is None else rules.copy()
    cross_data = build_news_rotation_crosscheck() if crosscheck is None else crosscheck.copy()
    if rule_data is None or rule_data.empty:
        return _empty()

    work_rules = rule_data.fillna("")
    enabled = work_rules["enabled"].astype(str).str.upper().eq("Y") if "enabled" in work_rules.columns else pd.Series(True, index=work_rules.index)
    work_rules = work_rules[enabled & work_rules["rule_key"].astype(str).isin(THEME_RULE_KEYS)]
    if work_rules.empty:
        return _empty()
    needs_chip_signals = work_rules["rule_key"].astype(str).isin({"theme_chip_green", "theme_chip_red"}).any()
    chip_data = _chip_signals_default() if chip_signals is None and needs_chip_signals else (chip_signals.copy() if chip_signals is not None else pd.DataFrame())

    rows: list[dict[str, Any]] = []
    for _, rule in work_rules.iterrows():
        topic = _topic_from_rule(rule)
        if not topic:
            continue
        rule_key = str(rule.get("rule_key", ""))
        if rule_key in {"theme_major_news", "theme_capital_strong", "theme_capital_weak"} and cross_data is not None and not cross_data.empty:
            matched = cross_data[cross_data["topic"].astype(str).str.contains(topic, case=False, na=False)]
            for _, cross_row in matched.iterrows():
                if not _matches_rule(rule_key, cross_row):
                    continue
                alert_type = str(rule.get("rule_type") or "主題提醒")
                status = str(cross_row.get("capital_status") or cross_row.get("news_status") or "需要確認")
                message = (
                    f"{topic}：{status}｜新聞 {cross_row.get('news_status', '資料不足')}｜"
                    f"資金 {cross_row.get('rotation_status', '資料不足')}｜{cross_row.get('next_check', '')}"
                )
                item = {
                    "rule_id": str(rule.get("rule_id", "")),
                    "topic": topic,
                    "alert_type": alert_type,
                    "status": status,
                    "message": message,
                    "affected_stocks": str(cross_row.get("affected_stocks", "")),
                    "next_check": str(cross_row.get("next_check", "")),
                    "source_updated_at": str(cross_row.get("source_updated_at", "")),
                }
                rows.append(item)
                if write_history:
                    log_alert(f"THEME:{topic}", topic, alert_type, status, message, source="theme_alerts", cooldown_minutes=45)
        if rule_key not in {"theme_chip_green", "theme_chip_red"}:
            continue
        for _, chip_row in _match_chip_topic(chip_data, topic).iterrows():
            if not _chip_rule_matches(rule_key, chip_row):
                continue
            item = _chip_alert_item(rule, topic, chip_row)
            rows.append(item)
            if write_history:
                log_alert(
                    f"THEME:{topic}",
                    topic,
                    item["alert_type"],
                    item["status"],
                    item["message"],
                    source="theme_alerts",
                    cooldown_minutes=45,
                )
    if not rows:
        return _empty()
    return pd.DataFrame(rows, columns=ALERT_COLUMNS).fillna("")


def format_theme_alert_reply(rows: pd.DataFrame | list[dict[str, Any]] | None) -> str:
    data = pd.DataFrame(rows or []) if not isinstance(rows, pd.DataFrame) else rows.copy()
    lines = ["【主題提醒摘要】"]
    if data.empty:
        lines.append("目前沒有命中主題提醒。")
        lines.append("提醒：以上是研究輔助，不構成投資建議。")
        return "\n".join(lines)
    for _, row in data.fillna("").head(8).iterrows():
        affected = f"｜關聯 {row.get('affected_stocks')}" if str(row.get("affected_stocks", "")).strip() else ""
        lines.append(f"- {row.get('topic')}：{row.get('status')}｜{row.get('next_check')}{affected}")
    lines.append("提醒：以上是研究輔助，不構成投資建議。")
    return "\n".join(lines)
