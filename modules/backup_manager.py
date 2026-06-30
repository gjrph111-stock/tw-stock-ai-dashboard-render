from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from modules.data_loader import get_data_path, read_csv_safe


BACKUP_COLUMNS = ["backup_name", "source_file", "created_at", "reason", "size_bytes"]


def backup_root() -> Path:
    path = get_data_path("backups")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def backup_data_file(filename: str, reason: str = "手動備份") -> dict[str, Any]:
    source = get_data_path(filename)
    if not source.exists():
        return {"ok": False, "message": f"{filename} 不存在，略過備份。", "backup_name": ""}
    backup_name = f"{_stamp()}__{filename}"
    target = backup_root() / backup_name
    try:
        shutil.copy2(source, target)
        return {
            "ok": True,
            "message": f"已備份 {filename}",
            "backup_name": backup_name,
            "source_file": filename,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "reason": reason,
            "size_bytes": target.stat().st_size,
        }
    except Exception as exc:
        return {"ok": False, "message": f"備份 {filename} 失敗：{type(exc).__name__}: {exc}", "backup_name": ""}


def backup_data_files(filenames: list[str], reason: str = "批次備份") -> list[dict[str, Any]]:
    return [backup_data_file(filename, reason=reason) for filename in filenames]


def list_backups() -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    root = backup_root()
    for path in root.glob("*__*.csv"):
        try:
            stamp, source_file = path.name.split("__", 1)
            created_at = datetime.strptime(stamp, "%Y%m%d_%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            source_file = path.name
            created_at = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        rows.append(
            {
                "backup_name": path.name,
                "source_file": source_file,
                "created_at": created_at,
                "reason": "",
                "size_bytes": path.stat().st_size,
            }
        )
    data = pd.DataFrame(rows, columns=BACKUP_COLUMNS)
    if data.empty:
        return data
    return data.sort_values("created_at", ascending=False).reset_index(drop=True)


def restore_backup(backup_name: str) -> dict[str, Any]:
    clean_name = Path(str(backup_name or "")).name
    backup_path = backup_root() / clean_name
    if not backup_path.exists():
        return {"ok": False, "message": "找不到指定備份檔。"}
    if "__" not in clean_name:
        return {"ok": False, "message": "備份檔名稱格式不正確，無法判斷原始檔案。"}
    source_file = clean_name.split("__", 1)[1]
    target_path = get_data_path(source_file)
    current_backup = backup_data_file(source_file, reason="復原前自動備份") if target_path.exists() else {"ok": True}
    if not current_backup.get("ok"):
        return {"ok": False, "message": f"復原前備份失敗：{current_backup.get('message')}"}
    try:
        shutil.copy2(backup_path, target_path)
        restored = read_csv_safe(target_path)
        return {"ok": True, "message": f"已復原 {source_file}，目前 {len(restored)} 筆。"}
    except Exception as exc:
        return {"ok": False, "message": f"復原失敗：{type(exc).__name__}: {exc}"}
