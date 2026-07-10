from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from modules.data_loader import get_data_path


REPORT_IMAGE_STYLES = ["手帳版", "簡潔版", "深色版"]
DEFAULT_HIGHLIGHT_COLOR = "#ffd2cc"
USER_FONT_DIR = Path("C:/Users/raphe/AppData/Local/Microsoft/Windows/Fonts")
SYSTEM_FONT_DIR = Path("C:/Windows/Fonts")
DEFAULT_FONT_DIRS = [USER_FONT_DIR, SYSTEM_FONT_DIR]
DEFAULT_REPORT_IMAGE_SETTINGS: dict[str, Any] = {
    "style": "手帳版",
    "font_name": "kaiu.ttf",
    "highlight_color": DEFAULT_HIGHLIGHT_COLOR,
    "pre_section_order": ["風險", "重大新聞", "持股", "市場", "觀察", "任務"],
    "after_section_order": ["持股", "風險", "重大新聞", "資金", "交易", "觀察"],
}


def report_image_settings_path() -> Path:
    return get_data_path("report_image_settings.json")


def list_report_image_font_candidates(
    font_dir: Path | None = None,
    *,
    font_dirs: list[Path] | None = None,
    include_sources: bool = False,
) -> list[str] | list[dict[str, str]]:
    roots = [font_dir] if font_dir is not None else list(font_dirs or DEFAULT_FONT_DIRS)
    seen: set[str] = set()
    rows: list[dict[str, str]] = []
    for root in roots:
        if root is None:
            continue
        try:
            paths = sorted(Path(root).glob("*"), key=lambda item: item.name.lower())
        except Exception:
            continue
        for path in paths:
            if path.suffix.lower() not in {".ttf", ".ttc", ".otf"}:
                continue
            key = path.name.lower()
            if key in seen:
                continue
            seen.add(key)
            rows.append({"name": path.name, "path": str(path), "source_dir": str(path.parent)})
    if include_sources:
        return rows
    return [row["name"] for row in rows]


def _as_list(value: Any, fallback: list[str]) -> list[str]:
    if isinstance(value, str):
        items = [item.strip() for item in re.split(r"[,，\n]", value) if item.strip()]
    elif isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
    else:
        items = []
    return items or list(fallback)


def normalize_report_image_settings(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    base = deepcopy(DEFAULT_REPORT_IMAGE_SETTINGS)
    raw = dict(settings or {})
    style = str(raw.get("style") or base["style"]).strip()
    base["style"] = style if style in REPORT_IMAGE_STYLES else "手帳版"

    font_name = Path(str(raw.get("font_name") or base["font_name"]).strip()).name
    base["font_name"] = font_name or "kaiu.ttf"

    color = str(raw.get("highlight_color") or base["highlight_color"]).strip()
    base["highlight_color"] = color if re.fullmatch(r"#[0-9A-Fa-f]{6}", color) else DEFAULT_HIGHLIGHT_COLOR

    base["pre_section_order"] = _as_list(raw.get("pre_section_order"), DEFAULT_REPORT_IMAGE_SETTINGS["pre_section_order"])
    base["after_section_order"] = _as_list(raw.get("after_section_order"), DEFAULT_REPORT_IMAGE_SETTINGS["after_section_order"])
    return base


def read_report_image_settings(path: Path | None = None) -> dict[str, Any]:
    target = path or report_image_settings_path()
    if not target.exists():
        return normalize_report_image_settings()
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return normalize_report_image_settings()
    return normalize_report_image_settings(payload if isinstance(payload, dict) else {})


def save_report_image_settings(settings: dict[str, Any], path: Path | None = None) -> tuple[bool, str]:
    target = path or report_image_settings_path()
    normalized = normalize_report_image_settings(settings)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        return False, f"筆記圖設定儲存失敗：{exc}"
    return True, "筆記圖設定已儲存。"


def ordered_report_sections(kind: str, sections: list[str], settings: dict[str, Any] | None = None) -> list[str]:
    normalized = normalize_report_image_settings(settings)
    order = normalized["after_section_order"] if str(kind).lower() == "after" else normalized["pre_section_order"]
    original = list(sections)

    def rank(item: tuple[int, str]) -> tuple[int, int]:
        index, text = item
        for order_index, keyword in enumerate(order):
            if str(keyword) and str(keyword) in str(text):
                return order_index, index
        return len(order), index

    return [text for _, text in sorted(enumerate(original), key=rank)]
