from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from modules.data_loader import get_data_path
from modules.group_win_rate_model import apply_group_win_rate_model
from modules.win_rate_gate import apply_win_rate_gate_to_recommendations


SIMULATION_CACHE = "win_rate_strategy_simulation.csv"
MODE_ORDER = ["保守", "穩健", "積極"]
MODE_NOTES = {
    "保守": "只保留高分、綠燈、族群樣本足夠的候選。",
    "穩健": "沿用目前勝率守門員與分族群模型結果。",
    "積極": "放寬黃燈與等待確認候選，但紅燈與重大新聞仍不主動提醒。",
}


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text if text else default


def _source_rows(rows: pd.DataFrame | list[dict[str, Any]] | None, limit: int) -> pd.DataFrame:
    if isinstance(rows, pd.DataFrame):
        return rows.copy()
    if rows is not None:
        return pd.DataFrame(rows)
    try:
        from modules.watchlist_recommendations import recommendation_rows_for_ui

        return pd.DataFrame(recommendation_rows_for_ui(limit=limit))
    except Exception:
        return pd.DataFrame()


def _simulation_label(row: pd.Series) -> str:
    pass_level = _text(row.get("effective_pass_level") or row.get("group_pass_level") or row.get("pass_level"))
    return_3d = _num(row.get("return_3d_pct"))
    if pass_level == "push":
        return "守門員保留"
    if pass_level in {"report", "blocked"} and return_3d >= 3:
        return "可能錯殺"
    if pass_level == "blocked":
        return "守門員排除"
    if pass_level == "report":
        return "只進報告"
    return "等待確認"


def _policy_action(row: pd.Series) -> str:
    label = _text(row.get("simulation_label"))
    group = _text(row.get("group_win_rate_profile"), "一般")
    if label == "守門員保留":
        return f"分族群模型通過，可進入盤中提醒候選（{group}）"
    if label == "可能錯殺":
        return f"先保留在報告，後續檢查 {group} 濾網是否過嚴"
    if label == "守門員排除":
        return f"排除主動提醒，列入 {group} 週檢討"
    if label == "只進報告":
        return f"只進每日報告，不主動推播（{group}）"
    return f"分族群模型等待更多 {group} 樣本或量價確認"


def _has_hard_risk(row: pd.Series) -> bool:
    risk_light = _text(row.get("risk_light"))
    red_category = _text(row.get("red_light_category"))
    reasons = " ".join(
        [
            _text(row.get("block_reasons")),
            _text(row.get("gate_block_reasons")),
            _text(row.get("block_reason_text")),
            _text(row.get("news_summary")),
            _text(row.get("quality_label")),
        ]
    )
    if risk_light == "紅燈" or red_category:
        return True
    return any(keyword in reasons for keyword in ["重大新聞", "新聞風險", "追價過熱", "停損距離過近"])


def _mode_decision(row: pd.Series, mode: str) -> str:
    """回傳指定策略模式下的候選處理結果。"""

    pass_level = _text(row.get("effective_pass_level") or row.get("group_pass_level") or row.get("pass_level"), "watch")
    score = _num(row.get("strategy_score") or row.get("adjusted_score") or row.get("ai_score"))
    risk_light = _text(row.get("risk_light"), "黃燈")
    group_count = _num(row.get("group_evaluated_count"))
    group_min_sample = _num(row.get("group_min_sample"), 5)
    hard_risk = _has_hard_risk(row)

    if mode == "保守":
        if pass_level == "blocked" or hard_risk:
            return "blocked"
        if pass_level == "push" and score >= 70 and risk_light == "綠燈" and group_count >= group_min_sample:
            return "push"
        if pass_level == "watch":
            return "watch"
        return "review"

    if mode == "積極":
        if pass_level == "blocked":
            return "blocked"
        if hard_risk:
            return "review"
        if pass_level == "push":
            return "push"
        if pass_level == "watch" and score >= 50:
            return "push"
        if pass_level == "report" and score >= 65 and risk_light != "紅燈":
            return "push"
        if pass_level == "watch":
            return "watch"
        return "review"

    if pass_level == "push":
        return "push"
    if pass_level == "blocked":
        return "blocked"
    if pass_level == "watch":
        return "watch"
    return "review"


def _mode_push_set(row: pd.Series) -> str:
    modes = [mode for mode in MODE_ORDER if _mode_decision(row, mode) == "push"]
    return "、".join(modes) if modes else "無"


def _mode_policy_note(row: pd.Series) -> str:
    labels = {
        "push": "可提醒",
        "review": "只進報告",
        "watch": "等待確認",
        "blocked": "排除",
    }
    parts = [f"{mode}={labels.get(_mode_decision(row, mode), '等待確認')}" for mode in MODE_ORDER]
    return "模式：" + "、".join(parts)


def _build_mode_comparison(rows: pd.DataFrame) -> pd.DataFrame:
    records: list[dict[str, Any]] = []
    for mode in MODE_ORDER:
        decisions = rows.apply(lambda row: _mode_decision(row, mode), axis=1) if not rows.empty else pd.Series(dtype=str)
        records.append(
            {
                "mode": mode,
                "push_count": int(decisions.eq("push").sum()),
                "review_count": int(decisions.eq("review").sum()),
                "watch_count": int(decisions.eq("watch").sum()),
                "blocked_count": int(decisions.eq("blocked").sum()),
                "note": MODE_NOTES.get(mode, ""),
            }
        )
    return pd.DataFrame(records)


def build_win_rate_strategy_simulation(
    rows: pd.DataFrame | list[dict[str, Any]] | None = None,
    *,
    effectiveness: pd.DataFrame | None = None,
    trade_review: pd.DataFrame | None = None,
    limit: int = 3,
    write_cache: bool = True,
) -> dict[str, Any]:
    """比較原始推薦與勝率守門員後的推薦結果。

    這個模擬器不改推薦分數，只產生檢討用資料，讓 UI / CLI 能看出
    守門員保留、降級或排除哪些候選。
    """

    source = _source_rows(rows, limit=limit)
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if source.empty:
        empty = pd.DataFrame()
        empty_mode_comparison = _build_mode_comparison(empty)
        summary = {
            "status": "empty",
            "generated_at": generated_at,
            "original_count": 0,
            "push_count": 0,
            "report_count": 0,
            "watch_count": 0,
            "blocked_count": 0,
            "possible_missed_count": 0,
            "message": "推薦資料不足，無法建立勝率策略模擬。",
        }
        return {
            "status": "empty",
            "summary": summary,
            "simulation_rows": empty,
            "push_candidates": empty,
            "blocked_candidates": empty,
            "possible_missed": empty,
            "mode_comparison": empty_mode_comparison,
            "message": summary["message"],
        }

    gated = apply_win_rate_gate_to_recommendations(source, effectiveness=effectiveness, trade_review=trade_review, write_cache=False)
    if gated.empty:
        return build_win_rate_strategy_simulation(pd.DataFrame(), effectiveness=effectiveness, trade_review=trade_review, limit=limit, write_cache=False)

    result = apply_group_win_rate_model(gated, effectiveness=effectiveness).fillna("")
    result["original_rank"] = range(1, len(result) + 1)
    if "adjusted_score" not in result.columns:
        result["adjusted_score"] = result.get("ai_score", 0)
    result["original_score"] = pd.to_numeric(result["adjusted_score"], errors="coerce").fillna(0)
    result["strategy_score"] = pd.to_numeric(result.get("win_rate_adjusted_score", result["original_score"]), errors="coerce").fillna(0)
    if "group_gate_score_adjustment" in result.columns:
        result["strategy_score"] = (result["strategy_score"] + pd.to_numeric(result["group_gate_score_adjustment"], errors="coerce").fillna(0)).clip(0, 100)
    result = result.sort_values(["strategy_score", "original_score"], ascending=[False, False]).reset_index(drop=True)
    result["strategy_rank"] = range(1, len(result) + 1)
    result["effective_pass_level"] = result.get("group_pass_level", result.get("pass_level", "watch"))
    result["effective_gate_status"] = result.get("group_gate_status", result.get("gate_status", "等待確認"))
    result["simulation_label"] = result.apply(_simulation_label, axis=1)
    result["policy_action"] = result.apply(_policy_action, axis=1)
    result["mode_push_set"] = result.apply(_mode_push_set, axis=1)
    result["mode_policy_note"] = result.apply(_mode_policy_note, axis=1)
    result["generated_at"] = generated_at

    pass_level = result.get("effective_pass_level", result.get("pass_level", pd.Series(dtype=str))).astype(str)
    push_candidates = result[pass_level.eq("push")].copy()
    blocked_candidates = result[pass_level.isin(["report", "blocked"])].copy()
    possible_missed = result[result["simulation_label"].eq("可能錯殺")].copy()
    mode_comparison = _build_mode_comparison(result)
    summary = {
        "status": "ok",
        "generated_at": generated_at,
        "original_count": int(len(result)),
        "push_count": int(len(push_candidates)),
        "report_count": int(pass_level.eq("report").sum()),
        "watch_count": int(pass_level.eq("watch").sum()),
        "blocked_count": int(pass_level.isin(["report", "blocked"]).sum()),
        "possible_missed_count": int(len(possible_missed)),
        "message": "勝率策略模擬已建立。",
    }

    if write_cache:
        path = get_data_path(SIMULATION_CACHE)
        path.parent.mkdir(parents=True, exist_ok=True)
        result.to_csv(path, index=False, encoding="utf-8-sig")

    return {
        "status": "ok",
        "summary": summary,
        "simulation_rows": result,
        "push_candidates": push_candidates,
        "blocked_candidates": blocked_candidates,
        "possible_missed": possible_missed,
        "mode_comparison": mode_comparison,
        "message": summary["message"],
    }


def format_win_rate_strategy_simulation_reply(result: dict[str, Any] | None = None, limit: int = 5) -> str:
    payload = result or build_win_rate_strategy_simulation(limit=limit)
    summary = payload.get("summary", {}) if isinstance(payload, dict) else {}
    if summary.get("status") == "empty":
        return f"【勝率策略模擬器】\n{summary.get('message', '資料不足')}\n提醒：研究輔助，不構成投資建議。"

    lines = [
        "【勝率策略模擬器】",
        f"時間：{summary.get('generated_at', '資料不足')}",
        f"原始候選：{summary.get('original_count', 0)} 檔｜守門員後可提醒：{summary.get('push_count', 0)} 檔｜只進報告/排除：{summary.get('blocked_count', 0)} 檔｜可能錯殺：{summary.get('possible_missed_count', 0)} 檔",
    ]
    mode_comparison = payload.get("mode_comparison")
    if isinstance(mode_comparison, pd.DataFrame) and not mode_comparison.empty:
        lines.append("")
        lines.append("三模式比較：")
        for _, row in mode_comparison.iterrows():
            lines.append(
                f"- {row.get('mode', '')}：可提醒 {int(_num(row.get('push_count')))}｜"
                f"只進報告 {int(_num(row.get('review_count')))}｜"
                f"等待 {int(_num(row.get('watch_count')))}｜排除 {int(_num(row.get('blocked_count')))}"
            )
    push = payload.get("push_candidates")
    if isinstance(push, pd.DataFrame) and not push.empty:
        lines.append("")
        lines.append("守門員後保留：")
        for _, row in push.head(limit).iterrows():
            lines.append(
                f"- {row.get('stock_id', '')} {row.get('stock_name', '')}｜策略分 { _num(row.get('strategy_score')):.0f}｜"
                f"{row.get('effective_gate_status', row.get('gate_status', ''))}/{row.get('win_rate_grade', '')}｜"
                f"族群 {row.get('group_win_rate_profile', '一般')}｜{row.get('group_gate_note', '')}｜"
                f"{row.get('boost_reasons', row.get('gate_boost_reasons', ''))}"
            )
    blocked = payload.get("blocked_candidates")
    if isinstance(blocked, pd.DataFrame) and not blocked.empty:
        lines.append("")
        lines.append("被守門員降級 / 擋下：")
        for _, row in blocked.head(limit).iterrows():
            lines.append(
                f"- {row.get('stock_id', '')} {row.get('stock_name', '')}｜{row.get('simulation_label', '')}｜"
                f"族群 {row.get('group_win_rate_profile', '一般')}｜{row.get('group_gate_note', '')}｜"
                f"{row.get('block_reasons', row.get('gate_block_reasons', '資料不足'))}"
            )
    lines.append("")
    lines.append("提醒：以上是研究輔助，不構成投資建議；重點是降低雜訊與保留檢討依據。")
    return "\n".join(lines)


def read_win_rate_strategy_simulation_cache() -> pd.DataFrame:
    from modules.data_loader import read_csv_safe

    return read_csv_safe(get_data_path(SIMULATION_CACHE))
