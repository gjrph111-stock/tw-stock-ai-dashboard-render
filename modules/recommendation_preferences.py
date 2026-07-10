from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from modules.data_loader import get_data_path


QUALITY_LABELS = [
    "量價轉強",
    "剛進買進區",
    "到價觀察",
    "接近停損",
    "追價過熱",
    "新聞風險未解除",
    "尚未到價",
    "超出買進區",
    "資料不足",
]

RED_LIGHT_CATEGORIES = ["新聞紅燈", "籌碼紅燈", "追價紅燈", "停損紅燈", "回測紅燈"]
CROSS_GROUP_DEDUPE_MODES = ["允許同股跨組出現", "同一檔只出現一次"]

MODE_PROFILES: dict[str, dict[str, Any]] = {
    "保守": {
        "mode": "保守",
        "min_ai_score": 55,
        "allowed_quality_labels": ["量價轉強", "剛進買進區"],
        "intraday_allowed_quality_labels": ["量價轉強", "剛進買進區"],
        "allowed_risk_lights": ["綠燈", "黃燈"],
        "intraday_allowed_risk_lights": ["綠燈"],
        "red_light_intraday_policy": "report_only",
        "description": "只保留高分且品質較好的到價候選，降低雜訊。",
    },
    "穩健": {
        "mode": "穩健",
        "min_ai_score": 45,
        "allowed_quality_labels": ["量價轉強", "剛進買進區", "到價觀察"],
        "intraday_allowed_quality_labels": ["量價轉強", "剛進買進區", "到價觀察"],
        "allowed_risk_lights": ["綠燈", "黃燈"],
        "intraday_allowed_risk_lights": ["綠燈", "黃燈"],
        "red_light_intraday_policy": "report_only",
        "description": "平衡候選數與風險，適合作為預設模式。",
    },
    "積極": {
        "mode": "積極",
        "min_ai_score": 25,
        "allowed_quality_labels": ["量價轉強", "剛進買進區", "到價觀察", "接近停損"],
        "intraday_allowed_quality_labels": ["量價轉強", "剛進買進區", "到價觀察", "接近停損"],
        "allowed_risk_lights": ["綠燈", "黃燈", "紅燈"],
        "intraday_allowed_risk_lights": ["綠燈", "黃燈", "紅燈"],
        "red_light_intraday_policy": "report_only",
        "description": "保留更多低分或早期訊號，但需要自行加強風控。",
    },
}


def recommendation_preferences_path() -> Path:
    return get_data_path("recommendation_preferences.json")


def default_recommendation_preferences() -> dict[str, Any]:
    return dict(MODE_PROFILES["穩健"])


def profile_for_mode(mode: str) -> dict[str, Any]:
    return dict(MODE_PROFILES.get(str(mode or "").strip(), MODE_PROFILES["穩健"]))


def _safe_number(value: Any, default: float) -> float:
    try:
        return float(value)
    except Exception:
        return default


def _normalize_quality_list(value: Any, fallback: list[str]) -> list[str]:
    raw = value if isinstance(value, list) else fallback
    result = [str(item).strip() for item in raw if str(item).strip() in QUALITY_LABELS]
    return result or list(fallback)


def _normalize_risk_light_list(value: Any, fallback: list[str]) -> list[str]:
    allowed = {"綠燈", "黃燈", "紅燈"}
    raw = value if isinstance(value, list) else fallback
    result = [str(item).strip() for item in raw if str(item).strip() in allowed]
    return result or list(fallback)


def _normalize_red_light_policy(value: Any, fallback: str = "report_only") -> str:
    policy = str(value or "").strip()
    return policy if policy in {"report_only", "push"} else fallback


def _normalize_red_light_category_policies(value: Any, fallback_policy: str) -> dict[str, str]:
    source = value if isinstance(value, dict) else {}
    return {
        category: _normalize_red_light_policy(source.get(category), fallback_policy)
        for category in RED_LIGHT_CATEGORIES
    }


def _normalize_cross_group_dedupe_mode(value: Any) -> str:
    mode = str(value or "").strip()
    return mode if mode in CROSS_GROUP_DEDUPE_MODES else CROSS_GROUP_DEDUPE_MODES[0]


def normalize_recommendation_preferences(settings: dict[str, Any] | None) -> dict[str, Any]:
    source = settings or {}
    mode = str(source.get("mode") or "").strip()
    base = profile_for_mode(mode)
    min_score = _safe_number(source.get("min_ai_score", base["min_ai_score"]), base["min_ai_score"])
    base["min_ai_score"] = max(0, min(100, round(min_score, 2)))
    base["allowed_quality_labels"] = _normalize_quality_list(source.get("allowed_quality_labels"), base["allowed_quality_labels"])
    base["intraday_allowed_quality_labels"] = _normalize_quality_list(
        source.get("intraday_allowed_quality_labels"),
        base["intraday_allowed_quality_labels"],
    )
    base["allowed_risk_lights"] = _normalize_risk_light_list(source.get("allowed_risk_lights"), base["allowed_risk_lights"])
    base["intraday_allowed_risk_lights"] = _normalize_risk_light_list(
        source.get("intraday_allowed_risk_lights"),
        base["intraday_allowed_risk_lights"],
    )
    base["red_light_intraday_policy"] = _normalize_red_light_policy(
        source.get("red_light_intraday_policy"),
        base.get("red_light_intraday_policy", "report_only"),
    )
    base["red_light_category_policies"] = _normalize_red_light_category_policies(
        source.get("red_light_category_policies"),
        base["red_light_intraday_policy"],
    )
    base["cross_group_dedupe_mode"] = _normalize_cross_group_dedupe_mode(source.get("cross_group_dedupe_mode"))
    return base


def red_light_policy_for_category(settings: dict[str, Any] | None, category: str) -> str:
    prefs = normalize_recommendation_preferences(settings or {})
    policies = prefs.get("red_light_category_policies", {})
    return _normalize_red_light_policy(policies.get(str(category or "").strip()), prefs.get("red_light_intraday_policy", "report_only"))


def read_recommendation_preferences(path: str | Path | None = None) -> dict[str, Any]:
    file_path = Path(path or recommendation_preferences_path())
    if not file_path.exists():
        return default_recommendation_preferences()
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception:
        return default_recommendation_preferences()
    return normalize_recommendation_preferences(payload if isinstance(payload, dict) else {})


def save_recommendation_preferences(settings: dict[str, Any], path: str | Path | None = None) -> tuple[bool, str]:
    normalized = normalize_recommendation_preferences(settings)
    file_path = Path(path or recommendation_preferences_path())
    try:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
        return True, "推薦偏好設定已儲存。"
    except Exception as exc:
        return False, f"推薦偏好設定儲存失敗：{type(exc).__name__}"


def preference_summary(settings: dict[str, Any] | None = None) -> str:
    prefs = normalize_recommendation_preferences(settings or read_recommendation_preferences())
    return (
        f"{prefs['mode']}｜AI門檻 {prefs['min_ai_score']:.0f}｜"
        f"推薦品質：{'、'.join(prefs['allowed_quality_labels'])}｜"
        f"推薦燈號：{'、'.join(prefs['allowed_risk_lights'])}｜"
        f"盤中推播：{'、'.join(prefs['intraday_allowed_quality_labels'])} / {'、'.join(prefs['intraday_allowed_risk_lights'])}｜"
        f"紅燈：{'只進報告' if prefs.get('red_light_intraday_policy') == 'report_only' else '允許推播'}｜"
        f"去重：{prefs.get('cross_group_dedupe_mode', CROSS_GROUP_DEDUPE_MODES[0])}"
    )
