from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from modules.data_loader import get_data_path, read_csv_safe
from modules.personal_assistant import generate_telegram_reply


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CODEX_ROOT = PROJECT_ROOT.parent
RUN_ANALYSIS = CODEX_ROOT / "run_analysis.py"
REGISTER_TASKS = CODEX_ROOT / "scripts" / "register_telegram_tasks.ps1"
TASK_NAMES = [
    "CodexStockPreTelegram",
    "CodexStockAfterTelegram",
    "CodexStockIntradayMonitor",
]
PUSH_LOG_COLUMNS = [
    "created_at",
    "command",
    "delivery",
    "status",
    "summary",
    "message_count",
    "sent_count",
    "skipped_section_count",
    "duplicate_group_count",
]


def _safe_output(text: Any) -> str:
    clean = str(text or "")
    for key in ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "SJ_API_KEY", "SJ_SEC_KEY", "SJ_CA_PASSWD"]:
        value = os.getenv(key, "")
        if value:
            clean = clean.replace(value, "***")
    return clean.strip()


def telegram_workflow_available() -> dict[str, Any]:
    schedule = telegram_schedule_status()
    return {
        "ok": RUN_ANALYSIS.exists(),
        "codex_root": str(CODEX_ROOT),
        "run_analysis": str(RUN_ANALYSIS),
        "schedule": schedule,
        "message": "既有 Telegram 股票助理可用。" if RUN_ANALYSIS.exists() else "找不到 D:\\CODEX\\run_analysis.py。",
    }


def telegram_schedule_status() -> dict[str, Any]:
    existing: list[str] = []
    missing: list[str] = []
    for task in TASK_NAMES:
        try:
            completed = subprocess.run(
                ["schtasks", "/Query", "/TN", task],
                cwd=str(CODEX_ROOT),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
                encoding="utf-8",
                errors="replace",
            )
            if completed.returncode == 0:
                existing.append(task)
            else:
                missing.append(task)
        except Exception:
            missing.append(task)
    return {"ok": not missing, "existing": existing, "missing": missing}


def register_telegram_schedule() -> dict[str, Any]:
    if not REGISTER_TASKS.exists():
        return {"ok": False, "message": "找不到排程註冊腳本。", "output": []}
    try:
        completed = subprocess.run(
            ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(REGISTER_TASKS)],
            cwd=str(CODEX_ROOT),
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
            encoding="utf-8",
            errors="replace",
        )
        output = _safe_output((completed.stdout or "") + "\n" + (completed.stderr or ""))
        ok = completed.returncode == 0
        return {
            "ok": ok,
            "message": "Telegram 排程已建立或更新。" if ok else "Telegram 排程建立失敗，請看摘要。",
            "output": output.splitlines()[-12:] if output else [],
        }
    except Exception as exc:
        return {"ok": False, "message": f"Telegram 排程建立失敗：{type(exc).__name__}: {exc}", "output": []}


def telegram_push_log_path() -> Path:
    return get_data_path("telegram_push_log.csv")


def read_telegram_push_log() -> list[dict[str, Any]]:
    data = read_csv_safe(telegram_push_log_path())
    for column in PUSH_LOG_COLUMNS:
        if column not in data.columns:
            data[column] = "0" if column in {"sent_count", "skipped_section_count", "duplicate_group_count"} else ""
    if data.empty:
        return []
    return data[PUSH_LOG_COLUMNS].fillna("").sort_values("created_at", ascending=False).head(12).to_dict("records")


def read_telegram_push_daily_stats(days: int = 7) -> list[dict[str, Any]]:
    try:
        from stock_bot.push_log import summarize_push_log_by_day

        return summarize_push_log_by_day(days=days)
    except Exception:
        return []


def run_existing_telegram_command(command: str, timeout: int = 240, send: bool = True) -> dict[str, Any]:
    if command not in {"telegram-test", "pre", "after", "intraday"}:
        return {"ok": False, "message": "不支援的 Telegram 指令。", "output": ""}
    if not RUN_ANALYSIS.exists():
        return {"ok": False, "message": "找不到既有 Telegram 股票助理 run_analysis.py。", "output": ""}

    args = [sys.executable, str(RUN_ANALYSIS), command]
    if command in {"pre", "after", "intraday"} and send:
        args.append("--telegram")

    try:
        completed = subprocess.run(
            args,
            cwd=str(CODEX_ROOT),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            encoding="utf-8",
            errors="replace",
        )
        output = _safe_output((completed.stdout or "") + "\n" + (completed.stderr or ""))
        ok = completed.returncode == 0 and "Telegram：發送失敗" not in output
        return {
            "ok": ok,
            "message": ("Telegram 指令已完成。" if send else "推播預覽已產生。") if ok else "Telegram 指令完成但可能發送失敗，請看摘要。",
            "output": output.splitlines()[-12:] if output else [],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "message": "Telegram 指令逾時。", "output": []}
    except Exception as exc:
        return {"ok": False, "message": f"Telegram 指令失敗：{type(exc).__name__}: {exc}", "output": []}


def run_personal_assistant_reply(command: str) -> dict[str, Any]:
    clean = str(command or "").strip().lower().lstrip("/")
    allowed = {"status", "today", "todo", "risk", "watch", "recommend", "recommendexport", "recommendreview", "discipline", "coverage", "syncstatus", "market", "radar", "heatmap", "finmind", "backtest", "alertreview", "cleanup"}
    allowed_prefixes = ("buyzone ", "why ", "stock ")
    if clean not in allowed and not clean.startswith(allowed_prefixes):
        return {"ok": False, "message": "不支援的個人助理指令。", "output": []}
    try:
        reply = generate_telegram_reply(clean, fast=True)
        return {"ok": True, "message": f"/{clean} 助理回覆已產生。", "output": reply.splitlines()}
    except Exception as exc:
        return {"ok": False, "message": f"個人助理回覆失敗：{type(exc).__name__}: {exc}", "output": []}
