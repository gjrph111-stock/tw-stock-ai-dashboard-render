from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe


ALERT_COLUMNS = ["created_at", "stock_id", "stock_name", "alert_type", "status", "message", "resolved_at", "source"]


def alert_history_path():
    return get_data_path("alert_history.csv")


def read_alert_history() -> pd.DataFrame:
    data = read_csv_safe(alert_history_path())
    for column in ALERT_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[ALERT_COLUMNS].fillna("")


def write_alert_history(data: pd.DataFrame) -> bool:
    for column in ALERT_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return save_csv_safe(data[ALERT_COLUMNS].fillna(""), alert_history_path())


def _recent_duplicate(history: pd.DataFrame, stock_id: str, alert_type: str, cooldown_minutes: int) -> bool:
    if history.empty:
        return False
    data = history.copy()
    data["created_dt"] = pd.to_datetime(data["created_at"], errors="coerce")
    cutoff = datetime.now() - timedelta(minutes=cooldown_minutes)
    matched = data[
        (data["stock_id"].astype(str) == stock_id)
        & (data["alert_type"].astype(str) == alert_type)
        & (data["created_dt"] >= cutoff)
        & (data["resolved_at"].astype(str).str.strip() == "")
    ]
    return not matched.empty


def log_alert(stock_id: str, stock_name: str, alert_type: str, status: str, message: str, source: str = "alert_history", cooldown_minutes: int = 45) -> dict[str, Any]:
    raw_id = str(stock_id or "").strip()
    clean_id = raw_id if raw_id.upper().startswith("THEME:") else normalize_stock_id(raw_id)
    if not clean_id or not alert_type:
        return {"ok": False, "message": "缺少股票代號或提醒類型。"}
    history = read_alert_history()
    if _recent_duplicate(history, clean_id, alert_type, cooldown_minutes):
        return {"ok": True, "message": "冷卻時間內已有相同提醒，略過重複紀錄。", "skipped": True}
    row = {
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "stock_id": clean_id,
        "stock_name": stock_name,
        "alert_type": alert_type,
        "status": status,
        "message": message,
        "resolved_at": "",
        "source": source,
    }
    updated = pd.concat([history, pd.DataFrame([row], columns=ALERT_COLUMNS)], ignore_index=True)
    ok = write_alert_history(updated.tail(500).reset_index(drop=True))
    return {"ok": ok, "message": "已寫入提醒紀錄。" if ok else "提醒紀錄寫入失敗。", "skipped": False}


def log_realtime_alerts(monitor: pd.DataFrame, cooldown_minutes: int = 45) -> dict[str, Any]:
    if monitor is None or monitor.empty:
        return {"created": 0, "skipped": 0}
    created = 0
    skipped = 0
    for _, row in monitor.fillna("").iterrows():
        status = str(row.get("intraday_status", ""))
        if not any(token in status for token in ["🚨", "⚠️"]):
            continue
        alert_type = "接近停損" if "接近停損" in status else "量價轉弱" if "量價轉弱" in status else "盤中風險"
        result = log_alert(
            row.get("stock_id", ""),
            row.get("stock_name", ""),
            alert_type,
            status,
            f"{status}｜現價 {row.get('current_price')}｜距停損 {row.get('stop_gap_pct')}%｜{row.get('action_note')}",
            cooldown_minutes=cooldown_minutes,
        )
        if result.get("skipped"):
            skipped += 1
        elif result.get("ok"):
            created += 1
    return {"created": created, "skipped": skipped}


def resolve_alert(stock_id: str, alert_type: str = "") -> dict[str, Any]:
    clean_id = normalize_stock_id(stock_id)
    history = read_alert_history()
    if history.empty:
        return {"ok": False, "message": "目前沒有提醒紀錄。"}
    matched = history["stock_id"].astype(str) == clean_id
    if alert_type:
        matched &= history["alert_type"].astype(str) == alert_type
    matched &= history["resolved_at"].astype(str).str.strip() == ""
    if not matched.any():
        return {"ok": False, "message": "找不到未解除的提醒。"}
    history.loc[matched, "resolved_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ok = write_alert_history(history)
    return {"ok": ok, "message": "已解除提醒。" if ok else "解除提醒失敗。"}


def alert_summary(limit: int = 8) -> dict[str, Any]:
    data = read_alert_history()
    if data.empty:
        return {"open_count": 0, "recent": []}
    open_rows = data[data["resolved_at"].astype(str).str.strip() == ""]
    recent = data.sort_values("created_at", ascending=False).head(limit).to_dict("records")
    return {"open_count": len(open_rows), "recent": recent}
