from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from modules.data_loader import get_data_path


DEFAULT_ADJUSTMENT_PAYLOAD = {
    "status": "empty",
    "generated_at": "",
    "min_evaluated": 5,
    "adjustments": {},
    "message": "尚無足夠推薦成效資料可調權。",
}


WEIGHT_TEMPLATES: dict[str, list[dict[str, Any]]] = {
    "保守風控": [
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "新聞風險未解除", "score_adjustment": -14, "reason": "保守模式排除重大新聞未解除的買進區訊號。"},
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "追價過熱", "score_adjustment": -12, "reason": "保守模式降低追價過熱訊號權重。"},
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "接近停損", "score_adjustment": -8, "reason": "保守模式降低防守空間不足訊號權重。"},
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "量價轉強", "score_adjustment": 3, "reason": "保守模式只小幅加分量價確認訊號。"},
    ],
    "波段穩健": [
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "量價轉強", "score_adjustment": 6, "reason": "穩健模式偏好量價與族群資金同步。"},
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "剛進買進區", "score_adjustment": 4, "reason": "穩健模式偏好剛進買進區且未過熱。"},
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "到價觀察", "score_adjustment": 0, "reason": "穩健模式維持中性觀察。"},
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "追價過熱", "score_adjustment": -8, "reason": "穩健模式降低追價訊號。"},
    ],
    "短線積極": [
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "量價轉強", "score_adjustment": 8, "reason": "積極模式提高量價轉強排序。"},
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "剛進買進區", "score_adjustment": 5, "reason": "積極模式提高剛到價訊號排序。"},
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "到價觀察", "score_adjustment": 2, "reason": "積極模式保留到價觀察機會。"},
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "新聞風險未解除", "score_adjustment": -8, "reason": "積極模式仍降低重大新聞未解除訊號。"},
    ],
    "題材觀察": [
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "量價轉強", "score_adjustment": 5, "reason": "題材觀察偏好資金跟進訊號。"},
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "新聞風險未解除", "score_adjustment": -10, "reason": "題材新聞未解除時先降權。"},
        {"price_bucket": "全部", "recommendation_type": "全部", "quality_label": "追價過熱", "score_adjustment": -10, "reason": "題材股過熱時先降權。"},
    ],
}


def recommendation_weight_adjustments_path() -> Path:
    return get_data_path("recommendation_weight_adjustments.json")


def _safe_float(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except Exception:
        return default


def _quality_from_row(row: pd.Series) -> str:
    for key in ["quality_label", "risk_light"]:
        value = str(row.get(key, "") or "").strip()
        if value:
            return value
    return "全部"


def _key(price_bucket: Any, recommendation_type: Any, quality_label: Any = "全部") -> str:
    return "|".join(
        [
            str(price_bucket or "未分類").strip() or "未分類",
            str(recommendation_type or "未分類").strip() or "未分類",
            str(quality_label or "全部").strip() or "全部",
        ]
    )


def _score_adjustment(win_rate: float, avg_3d: float, signal_quality: str) -> tuple[int, str]:
    if signal_quality == "雜訊偏高" or win_rate <= 40 or avg_3d < -1:
        return -8, "雜訊偏高"
    if signal_quality == "相對有效" or win_rate >= 60 or avg_3d > 1:
        return 5, "相對有效"
    return 0, signal_quality or "中性觀察"


def build_recommendation_weight_adjustments(
    effectiveness: pd.DataFrame | None = None,
    *,
    output_path: str | Path | None = None,
    write_cache: bool = True,
    min_evaluated: int = 5,
) -> dict[str, Any]:
    from modules.watchlist_recommendation_effectiveness import (
        read_recommendation_effectiveness,
        summarize_watchlist_recommendation_effectiveness,
    )

    detail = read_recommendation_effectiveness() if effectiveness is None else effectiveness.copy()
    if detail is None or detail.empty:
        payload = dict(DEFAULT_ADJUSTMENT_PAYLOAD)
        payload["min_evaluated"] = min_evaluated
    else:
        work = detail.copy().fillna("")
        if "quality_label" not in work.columns:
            work["quality_label"] = "全部"
        rows: list[dict[str, Any]] = []
        for (price_bucket, recommendation_type, quality_label), group in work.groupby(
            ["price_bucket", "recommendation_type", "quality_label"],
            dropna=False,
        ):
            evaluated = group[group["data_status"].astype(str) == "ok"].copy() if "data_status" in group.columns else group.copy()
            valid = evaluated[evaluated.get("result_3d", pd.Series(dtype=str)).astype(str).isin(["命中", "未命中"])]
            evaluated_count = int(len(valid))
            win_rate = round(float((valid["result_3d"].astype(str) == "命中").mean() * 100), 2) if evaluated_count else 0.0
            avg_3d = round(float(pd.to_numeric(evaluated.get("return_3d_pct"), errors="coerce").dropna().mean()), 4) if not evaluated.empty else 0.0
            signal_quality = "樣本不足" if evaluated_count < min_evaluated else "相對有效" if win_rate >= 60 else "雜訊偏高" if win_rate <= 40 else "中性觀察"
            rows.append(
                {
                    "price_bucket": price_bucket,
                    "recommendation_type": recommendation_type,
                    "quality_label": quality_label or "全部",
                    "evaluated_count": evaluated_count,
                    "win_rate_3d_pct": win_rate,
                    "avg_3d_pct": avg_3d,
                    "signal_quality": signal_quality,
                }
            )
        summary = pd.DataFrame(rows)
        if summary.empty:
            summary = summarize_watchlist_recommendation_effectiveness(work)
            if "quality_label" not in summary.columns:
                summary["quality_label"] = "全部"

        adjustments: dict[str, dict[str, Any]] = {}
        for _, row in summary.fillna("").iterrows():
            evaluated_count = _safe_int(row.get("evaluated_count"))
            score_delta = 0
            signal_quality = str(row.get("signal_quality", "") or "資料不足")
            if evaluated_count >= min_evaluated:
                score_delta, signal_quality = _score_adjustment(
                    _safe_float(row.get("win_rate_3d_pct")),
                    _safe_float(row.get("avg_3d_pct")),
                    signal_quality,
                )
            adjustments[_key(row.get("price_bucket"), row.get("recommendation_type"), _quality_from_row(row))] = {
                "score_adjustment": score_delta,
                "evaluated_count": evaluated_count,
                "win_rate_3d_pct": _safe_float(row.get("win_rate_3d_pct")),
                "avg_3d_pct": _safe_float(row.get("avg_3d_pct")),
                "signal_quality": signal_quality,
            }
        if {"chip_signal_light", "chip_signal_label"}.issubset(set(work.columns)):
            for (chip_light, chip_label), group in work.groupby(["chip_signal_light", "chip_signal_label"], dropna=False):
                evaluated = group[group["data_status"].astype(str) == "ok"].copy() if "data_status" in group.columns else group.copy()
                valid = evaluated[evaluated.get("result_3d", pd.Series(dtype=str)).astype(str).isin(["命中", "未命中"])]
                evaluated_count = int(len(valid))
                win_rate = round(float((valid["result_3d"].astype(str) == "命中").mean() * 100), 2) if evaluated_count else 0.0
                avg_3d = round(float(pd.to_numeric(evaluated.get("return_3d_pct"), errors="coerce").dropna().mean()), 4) if not evaluated.empty else 0.0
                signal_quality = "樣本不足" if evaluated_count < min_evaluated else "相對有效" if win_rate >= 60 else "雜訊偏高" if win_rate <= 40 else "中性觀察"
                score_delta = 0
                if evaluated_count >= min_evaluated:
                    score_delta, signal_quality = _score_adjustment(win_rate, avg_3d, signal_quality)
                chip_key = f"籌碼:{str(chip_light or '資料不足').strip() or '資料不足'}/{str(chip_label or '資料不足').strip() or '資料不足'}"
                adjustments[_key("全部", "全部", chip_key)] = {
                    "score_adjustment": score_delta,
                    "evaluated_count": evaluated_count,
                    "win_rate_3d_pct": win_rate,
                    "avg_3d_pct": avg_3d,
                    "signal_quality": signal_quality,
                }
        if "red_light_category" in work.columns:
            red_rows = work[work["red_light_category"].astype(str).str.strip() != ""].copy()
            for red_category, group in red_rows.groupby("red_light_category", dropna=False):
                evaluated = group[group["data_status"].astype(str) == "ok"].copy() if "data_status" in group.columns else group.copy()
                valid = evaluated[evaluated.get("result_3d", pd.Series(dtype=str)).astype(str).isin(["命中", "未命中"])]
                evaluated_count = int(len(valid))
                win_rate = round(float((valid["result_3d"].astype(str) == "命中").mean() * 100), 2) if evaluated_count else 0.0
                avg_3d = round(float(pd.to_numeric(evaluated.get("return_3d_pct"), errors="coerce").dropna().mean()), 4) if not evaluated.empty else 0.0
                signal_quality = "樣本不足" if evaluated_count < min_evaluated else "相對有效" if win_rate >= 60 else "雜訊偏高" if win_rate <= 40 or avg_3d < 0 else "中性觀察"
                score_delta = 0
                if evaluated_count >= min_evaluated:
                    score_delta, signal_quality = _score_adjustment(win_rate, avg_3d, signal_quality)
                red_key = f"紅燈:{str(red_category or '未分類').strip() or '未分類'}"
                adjustments[_key("全部", "全部", red_key)] = {
                    "score_adjustment": min(score_delta, 0),
                    "evaluated_count": evaluated_count,
                    "win_rate_3d_pct": win_rate,
                    "avg_3d_pct": avg_3d,
                    "signal_quality": signal_quality,
                    "reason": "紅燈分類長期表現偏弱時自動降低推薦排序權重。",
                }
        payload = {
            "status": "ok" if adjustments else "empty",
            "generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
            "min_evaluated": min_evaluated,
            "adjustments": adjustments,
            "message": "推薦調權已更新。" if adjustments else "尚無足夠推薦成效資料可調權。",
        }

    if write_cache:
        path = Path(output_path or recommendation_weight_adjustments_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def read_recommendation_weight_adjustments(path: str | Path | None = None) -> dict[str, Any]:
    file_path = Path(path or recommendation_weight_adjustments_path())
    if not file_path.exists():
        return dict(DEFAULT_ADJUSTMENT_PAYLOAD)
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception:
        return dict(DEFAULT_ADJUSTMENT_PAYLOAD)
    if not isinstance(payload, dict):
        return dict(DEFAULT_ADJUSTMENT_PAYLOAD)
    payload.setdefault("adjustments", {})
    payload.setdefault("manual_adjustments", {})
    return payload


def score_adjustment_for(
    adjustments: dict[str, Any] | None,
    *,
    price_bucket: str,
    recommendation_type: str,
    quality_label: str,
    path: str | Path | None = None,
) -> dict[str, Any]:
    payload = adjustments or read_recommendation_weight_adjustments(path)
    mapping = payload.get("adjustments", {}) if isinstance(payload, dict) else {}
    manual = payload.get("manual_adjustments", {}) if isinstance(payload, dict) else {}
    for key in [
        _key(price_bucket, recommendation_type, quality_label),
        _key("全部", "全部", quality_label),
        _key(price_bucket, recommendation_type, "全部"),
        _key("全部", "全部", "全部"),
    ]:
        if key in manual:
            item = dict(manual[key])
            item["source"] = "manual"
            return item
        if key in mapping:
            item = dict(mapping[key])
            item["source"] = "auto"
            return item
    return {
        "score_adjustment": 0,
        "evaluated_count": 0,
        "win_rate_3d_pct": 0,
        "avg_3d_pct": 0,
        "signal_quality": "尚無調權資料",
        "source": "default",
    }


def save_manual_weight_adjustment(
    price_bucket: str,
    recommendation_type: str,
    quality_label: str,
    score_adjustment: int | float,
    reason: str = "",
    *,
    path: str | Path | None = None,
) -> dict[str, Any]:
    file_path = Path(path or recommendation_weight_adjustments_path())
    payload = read_recommendation_weight_adjustments(file_path)
    manual = payload.setdefault("manual_adjustments", {})
    score = max(-20, min(20, int(float(score_adjustment))))
    manual[_key(price_bucket, recommendation_type, quality_label)] = {
        "score_adjustment": score,
        "signal_quality": "手動調整",
        "reason": str(reason or "使用者手動調整推薦權重。")[:200],
        "updated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    payload["status"] = "ok"
    payload["message"] = "推薦手動權重已儲存。"
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def apply_weight_template(
    template_name: str,
    *,
    path: str | Path | None = None,
) -> dict[str, Any]:
    template = WEIGHT_TEMPLATES.get(str(template_name or "").strip())
    file_path = Path(path or recommendation_weight_adjustments_path())
    payload = read_recommendation_weight_adjustments(file_path)
    manual = payload.setdefault("manual_adjustments", {})
    if not template:
        payload["message"] = f"找不到權重模板：{template_name}"
        return payload
    now = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
    for item in template:
        score = max(-20, min(20, int(float(item.get("score_adjustment", 0)))))
        manual[_key(item.get("price_bucket"), item.get("recommendation_type"), item.get("quality_label"))] = {
            "score_adjustment": score,
            "signal_quality": "權重模板",
            "template_name": template_name,
            "reason": str(item.get("reason", "") or f"套用 {template_name} 權重模板。")[:200],
            "updated_at": now,
        }
    payload["status"] = "ok"
    payload["message"] = f"已套用權重模板：{template_name}"
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload
