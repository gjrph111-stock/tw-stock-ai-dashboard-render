from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from modules.data_loader import get_data_path


def major_holder_log_dir() -> Path:
    return get_data_path("logs")


def _is_full_backfill_process(row: dict[str, Any]) -> bool:
    command = str(row.get("command_line") or row.get("CommandLine") or "").lower()
    name = str(row.get("name") or row.get("Name") or "").lower()
    if "python" not in name and "python" not in command:
        return False
    required = ["backfill_major_holders.py", "--tdcc-history-only", "--all"]
    return all(item in command for item in required)


def _normalize_process(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "pid": row.get("pid") or row.get("ProcessId") or "",
        "name": row.get("name") or row.get("Name") or "",
        "command_line": row.get("command_line") or row.get("CommandLine") or "",
    }


def _query_windows_processes() -> list[dict[str, Any]]:
    command = [
        "powershell",
        "-NoProfile",
        "-Command",
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*backfill_major_holders.py*' } | "
        "Select-Object ProcessId,Name,CommandLine | ConvertTo-Json -Depth 3",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=12, check=False)
    except Exception:
        return []
    text = (result.stdout or "").strip()
    if not text:
        return []
    try:
        payload = json.loads(text)
    except Exception:
        return []
    if isinstance(payload, dict):
        return [_normalize_process(payload)]
    if isinstance(payload, list):
        return [_normalize_process(item) for item in payload if isinstance(item, dict)]
    return []


def _latest_log(log_dir: Path, suffix: str) -> dict[str, Any]:
    try:
        files = sorted(log_dir.glob(f"major_holder_full_backfill_*{suffix}"), key=lambda item: item.stat().st_mtime, reverse=True)
    except Exception:
        files = []
    if not files:
        return {"path": "", "size": 0, "updated_at": ""}
    file_path = files[0]
    try:
        stat = file_path.stat()
    except Exception:
        return {"path": str(file_path), "size": 0, "updated_at": ""}
    from datetime import datetime

    return {
        "path": str(file_path),
        "size": int(stat.st_size),
        "updated_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
    }


def build_major_holder_backfill_monitor(
    *,
    processes: list[dict[str, Any]] | None = None,
    log_dir: str | Path | None = None,
) -> dict[str, Any]:
    rows = [_normalize_process(row) for row in (processes if processes is not None else _query_windows_processes())]
    running = next((row for row in rows if _is_full_backfill_process(row)), None)
    logs = Path(log_dir) if log_dir is not None else major_holder_log_dir()
    stdout_log = _latest_log(logs, ".out.log")
    stderr_log = _latest_log(logs, ".err.log")
    return {
        "status": "running" if running else "idle",
        "status_label": "執行中" if running else "未執行",
        "pid": running.get("pid", "") if running else "",
        "command_line": running.get("command_line", "") if running else "",
        "latest_stdout_log": stdout_log["path"],
        "latest_stdout_size": stdout_log["size"],
        "latest_stdout_updated_at": stdout_log["updated_at"],
        "latest_stderr_log": stderr_log["path"],
        "latest_stderr_size": stderr_log["size"],
        "latest_stderr_updated_at": stderr_log["updated_at"],
    }
