from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

from modules.data_loader import get_data_path


TODAY_TASK_SECTIONS = [
    "持股風控",
    "重大新聞",
    "市場背景",
    "族群回測",
    "觀察名單",
    "資料健康",
    "交易紀律",
    "今日不要做",
]

TODAY_TASK_PRESETS: dict[str, list[str]] = {
    "持股優先": ["持股風控", "資料健康", "重大新聞", "市場背景", "族群回測", "觀察名單", "交易紀律", "今日不要做"],
    "新聞優先": ["重大新聞", "族群回測", "市場背景", "持股風控", "觀察名單", "資料健康", "交易紀律", "今日不要做"],
    "資金輪動優先": ["市場背景", "族群回測", "重大新聞", "持股風控", "觀察名單", "資料健康", "交易紀律", "今日不要做"],
    "觀察名單優先": ["觀察名單", "市場背景", "重大新聞", "族群回測", "持股風控", "資料健康", "交易紀律", "今日不要做"],
    "自訂": TODAY_TASK_SECTIONS,
}

DEFAULT_TODAY_TASK_SETTINGS: dict[str, Any] = {
    "preset": "持股優先",
    "custom_order": TODAY_TASK_PRESETS["持股優先"],
    "show_empty_sections": False,
}


def today_task_settings_path() -> Path:
    override = os.getenv("TODAY_TASK_SETTINGS_PATH")
    if override:
        return Path(override)
    return get_data_path("today_task_settings.json")


def available_today_task_presets() -> list[str]:
    return list(TODAY_TASK_PRESETS.keys())


def _normalize_order(value: Any, fallback: list[str]) -> list[str]:
    if isinstance(value, str):
        raw_items = [item.strip() for item in value.replace("，", ",").replace("、", ",").split(",")]
    elif isinstance(value, list):
        raw_items = [str(item).strip() for item in value]
    else:
        raw_items = []
    order: list[str] = []
    for item in raw_items:
        if item in TODAY_TASK_SECTIONS and item not in order:
            order.append(item)
    for item in fallback:
        if item in TODAY_TASK_SECTIONS and item not in order:
            order.append(item)
    return order or list(TODAY_TASK_SECTIONS)


def normalize_today_task_settings(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    base = deepcopy(DEFAULT_TODAY_TASK_SETTINGS)
    raw = dict(settings or {})
    preset = str(raw.get("preset") or base["preset"]).strip()
    if preset not in TODAY_TASK_PRESETS:
        preset = "持股優先"
    preset_order = TODAY_TASK_PRESETS[preset]
    raw_order = raw.get("custom_order")
    base["preset"] = preset
    base["custom_order"] = _normalize_order(raw_order if raw_order is not None else preset_order, preset_order)
    base["show_empty_sections"] = bool(raw.get("show_empty_sections", base["show_empty_sections"]))
    return base


def read_today_task_settings(path: Path | None = None) -> dict[str, Any]:
    target = path or today_task_settings_path()
    if not target.exists():
        return normalize_today_task_settings()
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return normalize_today_task_settings()
    return normalize_today_task_settings(payload if isinstance(payload, dict) else {})


def save_today_task_settings(settings: dict[str, Any], path: Path | None = None) -> tuple[bool, str]:
    target = path or today_task_settings_path()
    normalized = normalize_today_task_settings(settings)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        return False, f"今日任務排序儲存失敗：{exc}"
    return True, "今日任務排序已儲存。"


def ordered_today_sections(
    sections: dict[str, list[str]],
    settings: dict[str, Any] | None = None,
) -> list[str]:
    normalized = normalize_today_task_settings(settings or read_today_task_settings())
    show_empty = bool(normalized.get("show_empty_sections"))
    output: list[str] = []
    used: set[str] = set()
    for section_name in normalized.get("custom_order", TODAY_TASK_SECTIONS):
        lines = [str(line) for line in sections.get(section_name, []) if str(line).strip()]
        if lines or show_empty:
            output.extend(lines or [f"{section_name}：", "- 目前沒有需要顯示的項目。"])
            output.append("")
        used.add(section_name)
    for section_name, lines in sections.items():
        if section_name in used:
            continue
        clean_lines = [str(line) for line in lines if str(line).strip()]
        if clean_lines:
            output.extend(clean_lines)
            output.append("")
    while output and output[-1] == "":
        output.pop()
    return output
