from __future__ import annotations

import os
import re
import subprocess
from typing import Callable


EXPECTED_TASKS = [
    {
        "task_name": "CodexStockPreTelegram",
        "label": "盤前 Telegram",
        "category": "Telegram",
        "schedule": "週一到週五 08:30",
        "command": "python run_analysis.py pre --telegram",
        "register_script": r"D:\CODEX\scripts\register_telegram_tasks.ps1",
    },
    {
        "task_name": "CodexStockThemeAlerts",
        "label": "主題提醒 Telegram",
        "category": "Telegram",
        "schedule": "週一到週五 08:45",
        "command": "python run_analysis.py alerts --telegram",
        "register_script": r"D:\CODEX\scripts\register_telegram_tasks.ps1",
    },
    {
        "task_name": "CodexStockFullLocalRefresh1500",
        "label": "本機完整刷新",
        "category": "資料更新",
        "schedule": "週一到週五 15:00",
        "command": r"powershell scripts\run_full_local_refresh.ps1",
        "register_script": r"D:\CODEX\scripts\register_telegram_tasks.ps1",
    },
    {
        "task_name": "CodexStockAfterTelegram",
        "label": "盤後 Telegram",
        "category": "Telegram",
        "schedule": "週一到週五 15:30",
        "command": "python run_analysis.py after --telegram",
        "register_script": r"D:\CODEX\scripts\register_telegram_tasks.ps1",
    },
    {
        "task_name": "CodexDashboardAfterSync",
        "label": "Dashboard 盤後同步",
        "category": "資料更新",
        "schedule": "週一到週五 15:45",
        "command": "python scripts/auto_refresh_pipeline.py --target local",
        "register_script": r"D:\CODEX\tw_stock_ai_dashboard_local\scripts\register_dashboard_auto_refresh.ps1",
    },
    {
        "task_name": "CodexMajorHolderFullBackfill",
        "label": "400 張大戶固定批次補齊",
        "category": "資料更新",
        "schedule": "週一到週五 18:10",
        "command": "python scripts/backfill_major_holders.py --scheduled-batch --batch-size 60 --sleep-seconds 1.5 --resume",
        "register_script": r"D:\CODEX\tw_stock_ai_dashboard_local\scripts\register_dashboard_auto_refresh.ps1",
    },
    {
        "task_name": "CodexPickerPublicDeploy",
        "label": "Netlify 公開快照部署",
        "category": "公開快照",
        "schedule": "週一到週五 20:30",
        "command": "python scripts/auto_refresh_pipeline.py --target picker --deploy",
        "register_script": r"D:\CODEX\tw_stock_ai_dashboard_local\scripts\register_dashboard_auto_refresh.ps1",
    },
    {
        "task_name": "CodexStockIntradayMonitor",
        "label": "盤中監控",
        "category": "盤中",
        "schedule": "每 5 分鐘，腳本內限制盤中時段",
        "command": r"powershell scripts\run_intraday_monitor.ps1",
        "register_script": r"D:\CODEX\scripts\register_telegram_tasks.ps1",
    },
]

SAFE_REPAIR_TIMES = {
    "CodexStockPreTelegram": "08:25",
    "CodexStockThemeAlerts": "08:55",
    "CodexStockFullLocalRefresh1500": "14:45",
    "CodexStockAfterTelegram": "15:50",
    "CodexDashboardAfterSync": "16:20",
    "CodexMajorHolderFullBackfill": "18:10",
    "CodexPickerPublicDeploy": "20:30",
}


def expected_schedule_tasks() -> list[dict[str, str]]:
    return [dict(row) for row in EXPECTED_TASKS]


def _safe_task_to_run(value: str) -> str:
    text = str(value or "")
    for marker in ["api.telegram.org/bot", "TELEGRAM_BOT_TOKEN=", "FINMIND_API_TOKEN=", "Bearer "]:
        if marker in text:
            return "已遮蔽可能含機密的指令"
    return text


def parse_schtasks_detail(raw_output: str, task_name: str) -> dict[str, str]:
    text = str(raw_output or "")
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip().lower()] = value.strip()
    task_to_run = fields.get("task to run") or fields.get("執行的工作") or fields.get("tasktorun") or ""
    row = {
        "task_name": task_name,
        "exists": "true" if text.strip() else "false",
        "status": "已註冊" if text.strip() else "未註冊",
        "next_run_time": fields.get("next run time") or fields.get("下次執行時間") or "",
        "last_run_time": fields.get("last run time") or fields.get("上次執行時間") or "",
        "last_result": fields.get("last result") or fields.get("上次結果") or "",
        "task_to_run": _safe_task_to_run(task_to_run),
    }
    return row


def query_schtasks(task_name: str) -> tuple[int, str]:
    if os.name != "nt":
        return 2, "此環境不支援 Windows schtasks。"
    completed = subprocess.run(
        ["schtasks", "/Query", "/TN", task_name, "/FO", "LIST"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )
    return completed.returncode, (completed.stdout or completed.stderr or "")


def build_schedule_center_rows(query_runner: Callable[[str], tuple[int, str]] = query_schtasks) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for task in expected_schedule_tasks():
        code, output = query_runner(task["task_name"])
        if code == 0:
            parsed = parse_schtasks_detail(output, task["task_name"])
        else:
            parsed = {
                "task_name": task["task_name"],
                "exists": "unsupported" if code == 2 else "false",
                "status": "不支援" if code == 2 else "未註冊",
                "next_run_time": "",
                "last_run_time": "",
                "last_result": "",
                "task_to_run": "",
            }
        parsed.update(
            {
                "label": task["label"],
                "category": task["category"],
                "schedule": task["schedule"],
                "expected_command": task["command"],
                "register_script": task["register_script"],
            }
        )
        rows.append(parsed)
    return rows


def _minutes_from_schedule(value: str) -> int | None:
    match = re.search(r"(\d{1,2})[:：](\d{2})", str(value or ""))
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        return None
    return hour * 60 + minute


def _estimated_window_minutes(row: dict[str, str]) -> int:
    category = str(row.get("category", ""))
    command = str(row.get("expected_command") or row.get("task_to_run") or "")
    if category == "Telegram":
        return 20
    if "backfill_major_holders" in command:
        return 90
    if category == "資料更新":
        return 60
    if category == "公開快照":
        return 30
    return 15


def _command_key(row: dict[str, str]) -> str:
    command = str(row.get("task_to_run") or row.get("expected_command") or "").strip().lower()
    command = command.replace("\\", "/").replace('"', "")
    command = re.sub(r"\s+", " ", command)
    if "run_analysis.py" in command:
        return command[command.index("run_analysis.py") :]
    if "auto_refresh_pipeline.py" in command:
        return command[command.index("auto_refresh_pipeline.py") :]
    if "backfill_major_holders.py" in command:
        return command[command.index("backfill_major_holders.py") :]
    return command


def detect_schedule_overlaps(rows: list[dict[str, str]] | None) -> list[dict[str, str]]:
    data = list(rows or [])
    warnings: list[dict[str, str]] = []

    command_groups: dict[str, list[dict[str, str]]] = {}
    for row in data:
        key = _command_key(row)
        if key:
            command_groups.setdefault(key, []).append(row)
    for key, group in command_groups.items():
        if len(group) <= 1:
            continue
        labels = " / ".join(str(row.get("label") or row.get("task_name")) for row in group)
        warnings.append(
            {
                "type": "duplicate_command",
                "risk_level": "高",
                "tasks": labels,
                "reason": "相同指令出現在多個排程，可能造成重複推播或重複更新。",
                "suggestion": "保留一個主要排程，其餘改成手動或錯開用途。",
                "command": key,
            }
        )

    timed_rows = []
    for row in data:
        start = _minutes_from_schedule(str(row.get("schedule", "")))
        if start is None:
            continue
        timed_rows.append((row, start, start + _estimated_window_minutes(row)))

    for index, (left, left_start, left_end) in enumerate(timed_rows):
        for right, right_start, right_end in timed_rows[index + 1 :]:
            overlaps = left_start < right_end and right_start < left_end
            if not overlaps:
                continue
            same_category = str(left.get("category", "")) == str(right.get("category", ""))
            telegram_related = "Telegram" in {str(left.get("category", "")), str(right.get("category", ""))}
            risk = "高" if same_category or telegram_related else "中"
            warnings.append(
                {
                    "type": "time_overlap",
                    "risk_level": risk,
                    "tasks": f"{left.get('label') or left.get('task_name')} / {right.get('label') or right.get('task_name')}",
                    "reason": "排程時間過近，推估執行窗口可能重疊。",
                    "suggestion": "若曾出現重複推播，建議錯開 20 到 60 分鐘；資料更新應先於推播完成。",
                    "command": "",
                }
            )
    return warnings


def build_schedule_repair_plan(rows: list[dict[str, str]] | None = None) -> dict[str, object]:
    data = rows if rows is not None else build_schedule_center_rows()
    overlaps = detect_schedule_overlaps(data)
    task_meta = {row["task_name"]: row for row in expected_schedule_tasks()}
    current_lookup = {row.get("task_name"): row for row in data}
    actions: list[dict[str, str]] = []
    for task_name, safe_time in SAFE_REPAIR_TIMES.items():
        meta = task_meta.get(task_name)
        if not meta:
            continue
        current = current_lookup.get(task_name, {})
        actions.append(
            {
                "task_name": task_name,
                "label": str(meta.get("label", task_name)),
                "category": str(meta.get("category", "")),
                "current_schedule": str(current.get("schedule") or meta.get("schedule") or ""),
                "recommended_time": safe_time,
                "expected_command": str(meta.get("command", "")),
                "register_script": str(meta.get("register_script", "")),
                "reason": "錯開資料更新與 Telegram 推播，降低重複觸發與並行推播風險。",
            }
        )
    status = "needs_repair" if overlaps else "ok"
    message = (
        f"偵測到 {len(overlaps)} 個可能重疊排程，可套用安全錯開方案。"
        if overlaps
        else "目前沒有明顯重疊；仍可套用安全錯開方案維持一致排程。"
    )
    return {
        "status": status,
        "message": message,
        "overlap_count": len(overlaps),
        "high_risk_overlap_count": sum(1 for row in overlaps if row.get("risk_level") == "高"),
        "actions": actions,
        "script_path": r"D:\CODEX\tw_stock_ai_dashboard_local\scripts\repair_codex_schedule_conflicts.ps1",
    }


def summarize_schedule_center(rows: list[dict[str, str]] | None = None) -> dict[str, str | int]:
    data = rows if rows is not None else build_schedule_center_rows()
    total = len(data)
    registered = sum(1 for row in data if row.get("exists") == "true")
    unsupported = sum(1 for row in data if row.get("exists") == "unsupported")
    overlaps = detect_schedule_overlaps(data)
    if unsupported == total and total:
        status = "不支援"
    elif registered == total and total:
        status = "全部已註冊"
    elif registered:
        status = "部分已註冊"
    else:
        status = "尚未註冊"
    return {
        "status": status,
        "total": total,
        "registered": registered,
        "missing": max(total - registered - unsupported, 0),
        "unsupported": unsupported,
        "overlap_count": len(overlaps),
        "high_risk_overlap_count": sum(1 for row in overlaps if row.get("risk_level") == "高"),
    }
