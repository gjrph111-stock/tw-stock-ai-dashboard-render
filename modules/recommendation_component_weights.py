from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from modules.data_loader import get_data_path


DEFAULT_COMPONENT_WEIGHTS: dict[str, float] = {
    "ai_score": 45.0,
    "price_score": 20.0,
    "quality_score": 15.0,
    "chip_score": 12.0,
    "risk_score": 8.0,
}

COMPONENT_LABELS: dict[str, str] = {
    "ai_score": "AI",
    "price_score": "價格",
    "quality_score": "品質",
    "chip_score": "籌碼",
    "risk_score": "風險",
}

COMPONENT_WEIGHT_TEMPLATES: dict[str, dict[str, float]] = {
    "保守": {"ai_score": 35, "price_score": 15, "quality_score": 25, "chip_score": 15, "risk_score": 10},
    "穩健": {"ai_score": 45, "price_score": 20, "quality_score": 15, "chip_score": 12, "risk_score": 8},
    "積極": {"ai_score": 55, "price_score": 20, "quality_score": 10, "chip_score": 10, "risk_score": 5},
    "金融股": {"ai_score": 30, "price_score": 15, "quality_score": 30, "chip_score": 10, "risk_score": 15},
    "AI 供應鏈": {"ai_score": 45, "price_score": 15, "quality_score": 15, "chip_score": 20, "risk_score": 5},
}


def recommendation_component_weights_path() -> Path:
    return get_data_path("recommendation_component_weights.json")


def _safe_float(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def normalize_component_weights(weights: dict[str, Any] | None = None) -> dict[str, float]:
    source = weights or {}
    normalized: dict[str, float] = {}
    for key, default in DEFAULT_COMPONENT_WEIGHTS.items():
        value = _safe_float(source.get(key), default)
        normalized[key] = max(0.0, min(100.0, value))
    total = sum(normalized.values())
    if total <= 0:
        return dict(DEFAULT_COMPONENT_WEIGHTS)
    scale = 100.0 / total
    return {key: round(value * scale, 4) for key, value in normalized.items()}


def read_component_weights(path: str | Path | None = None) -> dict[str, Any]:
    file_path = Path(path or recommendation_component_weights_path())
    if not file_path.exists():
        weights = normalize_component_weights(DEFAULT_COMPONENT_WEIGHTS)
        return {"status": "default", "weights": weights, "updated_at": "", "message": "使用預設推薦分數權重。"}
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception:
        weights = normalize_component_weights(DEFAULT_COMPONENT_WEIGHTS)
        return {"status": "default", "weights": weights, "updated_at": "", "message": "權重設定讀取失敗，使用預設值。"}
    weights = normalize_component_weights(payload.get("weights") if isinstance(payload, dict) else {})
    return {
        "status": str(payload.get("status", "ok") if isinstance(payload, dict) else "ok"),
        "weights": weights,
        "updated_at": str(payload.get("updated_at", "") if isinstance(payload, dict) else ""),
        "message": str(payload.get("message", "推薦分數權重已讀取。") if isinstance(payload, dict) else "推薦分數權重已讀取。"),
    }


def save_component_weights(weights: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    normalized = normalize_component_weights(weights)
    payload = {
        "status": "ok",
        "weights": normalized,
        "updated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "message": "推薦分數拆解權重已儲存。",
    }
    file_path = Path(path or recommendation_component_weights_path())
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def apply_component_weight_template(template_name: str, path: str | Path | None = None) -> dict[str, Any]:
    name = str(template_name or "").strip()
    weights = COMPONENT_WEIGHT_TEMPLATES.get(name)
    if not weights:
        payload = read_component_weights(path)
        payload["status"] = "warning"
        payload["message"] = f"找不到推薦分數拆解權重模板：{template_name}"
        return payload
    payload = save_component_weights(weights, path=path)
    payload["template_name"] = name
    payload["message"] = f"已套用推薦分數拆解權重模板：{name}"
    return payload


def apply_component_weights(
    base_scores: dict[str, Any],
    weight_payload: dict[str, Any] | None = None,
) -> dict[str, float]:
    """套用使用者權重到分數拆解。

    base_scores 的各項已是原本推薦引擎的基準分。權重以預設權重為 1 倍，
    使用者提高某項權重時只影響排序拆解，不會改寫原始 AI 分數。
    """

    payload = weight_payload or read_component_weights()
    weights = normalize_component_weights((payload or {}).get("weights") if isinstance(payload, dict) else {})
    result: dict[str, float] = {}
    for key, default_weight in DEFAULT_COMPONENT_WEIGHTS.items():
        base = _safe_float(base_scores.get(key))
        ratio = weights.get(key, default_weight) / default_weight if default_weight else 1.0
        result[key] = round(base * ratio, 2)
        result[f"component_weight_{key}"] = round(weights.get(key, default_weight), 2)
    result["backtest_score"] = round(_safe_float(base_scores.get("backtest_score")), 2)
    return result
