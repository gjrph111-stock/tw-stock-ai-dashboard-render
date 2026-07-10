from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
import uuid

import pandas as pd

from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe


ALERT_RULE_COLUMNS = [
    "rule_id",
    "enabled",
    "stock_id",
    "stock_name",
    "rule_type",
    "rule_key",
    "target_value",
    "note",
    "created_at",
    "updated_at",
]

RULE_KEY_MAP = {
    "價格高於": "price_above",
    "價格低於": "price_below",
    "接近買進區": "near_buy_zone",
    "跌破停損": "break_stop_loss",
    "成交量放大": "volume_spike",
    "資料過期": "data_stale",
    "主題重大新聞": "theme_major_news",
    "族群資金轉強": "theme_capital_strong",
    "族群資金轉弱": "theme_capital_weak",
    "族群籌碼轉強": "theme_chip_green",
    "族群籌碼轉弱": "theme_chip_red",
}

TARGET_OPTIONAL_RULE_TYPES = {"資料過期", "主題重大新聞", "族群資金轉強", "族群資金轉弱", "族群籌碼轉強", "族群籌碼轉弱"}


def alert_rules_path() -> Path:
    return get_data_path("alert_rules.csv")


def read_alert_rules(path: Path | None = None) -> pd.DataFrame:
    data = read_csv_safe(path or alert_rules_path())
    for column in ALERT_RULE_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    if data.empty:
        return pd.DataFrame(columns=ALERT_RULE_COLUMNS)
    return data[ALERT_RULE_COLUMNS].fillna("")


def save_alert_rules(data: pd.DataFrame, path: Path | None = None) -> bool:
    work = data.copy() if data is not None else pd.DataFrame(columns=ALERT_RULE_COLUMNS)
    for column in ALERT_RULE_COLUMNS:
        if column not in work.columns:
            work[column] = ""
    return save_csv_safe(work[ALERT_RULE_COLUMNS].fillna(""), path or alert_rules_path())


def add_alert_rule(rule: dict[str, Any], path: Path | None = None) -> tuple[bool, str]:
    stock_id = str(rule.get("stock_id", "") or "").strip()
    rule_type = str(rule.get("rule_type", "") or "").strip()
    target_value = str(rule.get("target_value", "") or "").strip()
    if not stock_id:
        return False, "請輸入股票代號。"
    if rule_type not in RULE_KEY_MAP:
        return False, "請選擇有效的提醒類型。"
    if rule_type not in TARGET_OPTIONAL_RULE_TYPES and not target_value:
        return False, "請輸入提醒門檻。"

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    data = read_alert_rules(path=path)
    row = {
        "rule_id": uuid.uuid4().hex[:12],
        "enabled": "Y",
        "stock_id": stock_id,
        "stock_name": str(rule.get("stock_name", "") or "").strip(),
        "rule_type": rule_type,
        "rule_key": RULE_KEY_MAP[rule_type],
        "target_value": target_value,
        "note": str(rule.get("note", "") or "").strip(),
        "created_at": now,
        "updated_at": now,
    }
    updated = pd.concat([data, pd.DataFrame([row])], ignore_index=True)
    if save_alert_rules(updated, path=path):
        return True, "提醒規則已新增。"
    return False, "提醒規則儲存失敗，請確認 CSV 沒有被鎖住。"


def update_alert_rule_enabled(rule_id: str, enabled: bool, path: Path | None = None) -> tuple[bool, str]:
    data = read_alert_rules(path=path)
    if data.empty or "rule_id" not in data.columns:
        return False, "找不到提醒規則。"
    matched = data["rule_id"].astype(str) == str(rule_id)
    if not matched.any():
        return False, "找不到指定提醒規則。"
    data.loc[matched, "enabled"] = "Y" if enabled else "N"
    data.loc[matched, "updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return (True, "提醒規則已更新。") if save_alert_rules(data, path=path) else (False, "提醒規則更新失敗。")


def delete_alert_rule(rule_id: str, path: Path | None = None) -> tuple[bool, str]:
    data = read_alert_rules(path=path)
    if data.empty:
        return False, "目前沒有提醒規則。"
    updated = data[data["rule_id"].astype(str) != str(rule_id)].reset_index(drop=True)
    if len(updated) == len(data):
        return False, "找不到指定提醒規則。"
    return (True, "提醒規則已刪除。") if save_alert_rules(updated, path=path) else (False, "提醒規則刪除失敗。")


def build_alert_rule_summary(data: pd.DataFrame | None = None) -> dict[str, Any]:
    rules = read_alert_rules() if data is None else data.copy()
    if rules.empty:
        return {"total": 0, "enabled": 0, "disabled": 0, "by_type": [], "status": "尚未設定"}
    enabled_mask = rules["enabled"].astype(str).str.upper().eq("Y")
    by_type = (
        rules.assign(count=1)
        .groupby("rule_type", dropna=False)["count"]
        .sum()
        .reset_index()
        .rename(columns={"rule_type": "提醒類型", "count": "數量"})
        .to_dict("records")
    )
    return {
        "total": int(len(rules)),
        "enabled": int(enabled_mask.sum()),
        "disabled": int((~enabled_mask).sum()),
        "by_type": by_type,
        "status": "已設定" if int(enabled_mask.sum()) else "全部停用",
    }
