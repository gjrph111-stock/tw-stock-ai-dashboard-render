from __future__ import annotations

from typing import Any

import pandas as pd


GROUP_PROFILES: dict[str, dict[str, Any]] = {
    "記憶體": {"group": "記憶體", "min_sample": 6, "push_score": 14, "positive_win_rate": 60, "positive_avg_3d": 1.0, "weak_win_rate": 40, "weak_avg_3d": -1.0},
    "AI 伺服器": {"group": "AI 伺服器", "min_sample": 6, "push_score": 15, "positive_win_rate": 62, "positive_avg_3d": 1.2, "weak_win_rate": 38, "weak_avg_3d": -1.2},
    "PCB / 載板": {"group": "PCB / 載板", "min_sample": 6, "push_score": 16, "positive_win_rate": 62, "positive_avg_3d": 1.2, "weak_win_rate": 42, "weak_avg_3d": -1.0},
    "光通訊": {"group": "光通訊", "min_sample": 5, "push_score": 15, "positive_win_rate": 60, "positive_avg_3d": 1.0, "weak_win_rate": 40, "weak_avg_3d": -1.0},
    "晶圓代工": {"group": "晶圓代工", "min_sample": 5, "push_score": 13, "positive_win_rate": 58, "positive_avg_3d": 0.8, "weak_win_rate": 40, "weak_avg_3d": -0.8},
    "IC 設計": {"group": "IC 設計", "min_sample": 6, "push_score": 15, "positive_win_rate": 60, "positive_avg_3d": 1.0, "weak_win_rate": 40, "weak_avg_3d": -1.0},
    "金融": {"group": "金融", "min_sample": 3, "push_score": 10, "positive_win_rate": 52, "positive_avg_3d": 0.3, "weak_win_rate": 35, "weak_avg_3d": -0.8},
    "ETF": {"group": "ETF", "min_sample": 4, "push_score": 12, "positive_win_rate": 55, "positive_avg_3d": 0.4, "weak_win_rate": 35, "weak_avg_3d": -0.8},
    "一般": {"group": "一般", "min_sample": 5, "push_score": 12, "positive_win_rate": 58, "positive_avg_3d": 0.8, "weak_win_rate": 40, "weak_avg_3d": -1.0},
}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def resolve_group_win_rate_profile(row: pd.Series | dict[str, Any]) -> dict[str, Any]:
    payload = row.to_dict() if isinstance(row, pd.Series) else dict(row or {})
    fields = [
        _text(payload.get("sub_industry")),
        _text(payload.get("theme_group")),
        _text(payload.get("industry")),
        _text(payload.get("theme")),
        _text(payload.get("stock_name")),
    ]
    joined = " ".join(fields)
    for group in ["記憶體", "AI 伺服器", "PCB / 載板", "光通訊", "晶圓代工", "IC 設計", "ETF"]:
        aliases = [group]
        if group == "PCB / 載板":
            aliases.extend(["PCB", "載板"])
        if group == "AI 伺服器":
            aliases.extend(["AI伺服器"])
        if any(alias and alias in joined for alias in aliases):
            return dict(GROUP_PROFILES[group])
    stock_id = _text(payload.get("stock_id"))
    if "金融" in joined or "銀行" in joined or "金控" in joined or stock_id.startswith("28"):
        return dict(GROUP_PROFILES["金融"])
    return dict(GROUP_PROFILES["一般"])


def _effectiveness_for_group(profile: dict[str, Any], effectiveness: pd.DataFrame | None) -> dict[str, Any]:
    if effectiveness is None or effectiveness.empty:
        return {"evaluated_count": 0, "win_rate_3d_pct": 0.0, "avg_3d_pct": 0.0, "status": "資料不足"}
    work = effectiveness.copy().fillna("")
    group = _text(profile.get("group"))
    masks = []
    for column in ["sub_industry", "theme_group", "topic", "industry"]:
        if column in work.columns:
            masks.append(work[column].astype(str).str.contains(group, na=False))
    if masks:
        mask = masks[0]
        for item in masks[1:]:
            mask = mask | item
        matched = work[mask].copy()
        if not matched.empty:
            work = matched
    for column in ["evaluated_count", "win_rate_3d_pct", "avg_3d_pct"]:
        if column not in work.columns:
            work[column] = 0
        work[column] = pd.to_numeric(work[column], errors="coerce").fillna(0)
    if work.empty:
        return {"evaluated_count": 0, "win_rate_3d_pct": 0.0, "avg_3d_pct": 0.0, "status": "資料不足"}
    evaluated = int(work["evaluated_count"].sum())
    if evaluated <= 0:
        return {"evaluated_count": 0, "win_rate_3d_pct": 0.0, "avg_3d_pct": 0.0, "status": "資料不足"}
    win_rate = float((work["win_rate_3d_pct"] * work["evaluated_count"]).sum() / evaluated)
    avg_3d = float((work["avg_3d_pct"] * work["evaluated_count"]).sum() / evaluated)
    return {
        "evaluated_count": evaluated,
        "win_rate_3d_pct": round(win_rate, 2),
        "avg_3d_pct": round(avg_3d, 4),
        "status": "ok" if evaluated >= int(profile.get("min_sample", 5)) else "樣本不足",
    }


def _group_decision(row: pd.Series, profile: dict[str, Any], effect: dict[str, Any]) -> dict[str, Any]:
    base_pass = _text(row.get("pass_level")) or "watch"
    base_status = _text(row.get("gate_status")) or "等待確認"
    gate_score = _num(row.get("win_rate_gate_score"))
    evaluated = int(_num(effect.get("evaluated_count")))
    win_rate = _num(effect.get("win_rate_3d_pct"))
    avg_3d = _num(effect.get("avg_3d_pct"))
    risk_light = _text(row.get("risk_light"))
    red_category = _text(row.get("red_light_category"))

    adjustment = 0.0
    notes: list[str] = []
    group_pass = base_pass
    group_status = base_status

    if evaluated < int(profile.get("min_sample", 5)):
        notes.append(f"分族群樣本不足：{evaluated} 筆")
    elif win_rate >= _num(profile.get("positive_win_rate")) or avg_3d >= _num(profile.get("positive_avg_3d")):
        adjustment += 8
        notes.append(f"族群回測偏正：3日勝率 {win_rate:.1f}%")
        if base_pass in {"watch", ""} and gate_score + adjustment >= _num(profile.get("push_score")) and risk_light != "紅燈":
            group_pass = "push"
            group_status = "可提醒"
    elif win_rate <= _num(profile.get("weak_win_rate")) or avg_3d <= _num(profile.get("weak_avg_3d")):
        adjustment -= 10
        notes.append(f"族群回測偏弱：3日勝率 {win_rate:.1f}%")
        if base_pass in {"report", "blocked"} or risk_light == "紅燈" or red_category:
            group_pass = "blocked"
            group_status = "排除"
        elif base_pass == "push":
            group_pass = "report"
            group_status = "只進報告"
    else:
        notes.append(f"族群回測中性：3日勝率 {win_rate:.1f}%")

    return {
        "group_win_rate_profile": profile.get("group", "一般"),
        "group_min_sample": int(profile.get("min_sample", 5)),
        "group_evaluated_count": evaluated,
        "group_win_rate_3d_pct": round(win_rate, 2),
        "group_avg_3d_pct": round(avg_3d, 4),
        "group_gate_score_adjustment": round(adjustment, 2),
        "group_pass_level": group_pass,
        "group_gate_status": group_status,
        "group_gate_note": "；".join(notes) if notes else "分族群模型無明確調整",
    }


def apply_group_win_rate_model(rows: pd.DataFrame | list[dict[str, Any]] | None, effectiveness: pd.DataFrame | None = None) -> pd.DataFrame:
    data = pd.DataFrame(rows or []) if not isinstance(rows, pd.DataFrame) else rows.copy()
    if data.empty:
        return pd.DataFrame()
    output: list[dict[str, Any]] = []
    for _, row in data.fillna("").iterrows():
        profile = resolve_group_win_rate_profile(row)
        effect = _effectiveness_for_group(profile, effectiveness)
        merged = row.to_dict()
        merged.update(_group_decision(row, profile, effect))
        output.append(merged)
    return pd.DataFrame(output).fillna("")
