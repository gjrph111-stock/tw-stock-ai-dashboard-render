from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.graph_objects as go

from modules.ui_components import dark_plotly_layout
from modules.watchlist_recommendation_effectiveness import read_recommendation_effectiveness


DASHBOARD_COLUMNS = [
    "price_bucket",
    "recommendation_type",
    "theme_group",
    "quality_label",
    "chip_signal_light",
    "chip_signal_label",
    "event_count",
    "evaluated_count",
    "avg_1d_pct",
    "avg_3d_pct",
    "avg_5d_pct",
    "win_rate_3d_pct",
    "signal_quality",
]


MAJOR_HOLDER_CROSS_COLUMNS = [
    "stock_id",
    "stock_name",
    "theme_group",
    "major_holder_status",
    "chip_signal_light",
    "event_count",
    "evaluated_count",
    "avg_3d_pct",
    "win_rate_3d_pct",
    "signal",
    "next_action",
]


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _quality(evaluated_count: int, win_rate: float, avg_3d: float) -> str:
    if evaluated_count <= 0:
        return "資料不足"
    if evaluated_count < 5:
        return "樣本不足"
    if win_rate >= 60 or avg_3d > 1:
        return "相對有效"
    if win_rate <= 40 or avg_3d < -1:
        return "雜訊偏高"
    return "中性觀察"


def _summarize_group(group: pd.DataFrame) -> dict[str, Any]:
    evaluated = group[group["data_status"].astype(str).eq("ok")].copy() if "data_status" in group.columns else group.copy()
    valid = evaluated[evaluated.get("result_3d", pd.Series(dtype=str)).astype(str).isin(["命中", "未命中"])]
    evaluated_count = int(len(valid))
    win_rate = round(float((valid["result_3d"].astype(str).eq("命中")).mean() * 100), 2) if evaluated_count else 0.0
    avg_1d = _mean_column(evaluated, "return_1d_pct")
    avg_3d = _mean_column(evaluated, "return_3d_pct")
    avg_5d = _mean_column(evaluated, "return_5d_pct")
    return {
        "event_count": int(len(group)),
        "evaluated_count": evaluated_count,
        "avg_1d_pct": avg_1d,
        "avg_3d_pct": avg_3d,
        "avg_5d_pct": avg_5d,
        "win_rate_3d_pct": win_rate,
        "signal_quality": _quality(evaluated_count, win_rate, avg_3d),
    }


def _mean_column(data: pd.DataFrame, column: str) -> float:
    if data is None or data.empty or column not in data.columns:
        return 0.0
    values = pd.to_numeric(data[column], errors="coerce").dropna()
    if values.empty:
        return 0.0
    return round(float(values.mean()), 4)


def build_recommendation_performance_dashboard(
    data: pd.DataFrame | None = None,
    *,
    dimensions: list[str] | None = None,
) -> dict[str, Any]:
    detail = read_recommendation_effectiveness() if data is None else data.copy()
    if detail is None or detail.empty:
        return {"status": "empty", "message": "尚無推薦成效資料。", "rows": pd.DataFrame(columns=DASHBOARD_COLUMNS)}
    work = detail.fillna("").copy()
    dims = dimensions or ["price_bucket", "recommendation_type", "theme_group", "quality_label", "chip_signal_light", "chip_signal_label"]
    dims = [item for item in dims if item in work.columns]
    if not dims:
        dims = ["price_bucket"] if "price_bucket" in work.columns else []
    if not dims:
        return {"status": "empty", "message": "推薦成效資料缺少可分組欄位。", "rows": pd.DataFrame(columns=DASHBOARD_COLUMNS)}

    rows: list[dict[str, Any]] = []
    for keys, group in work.groupby(dims, dropna=False):
        values = keys if isinstance(keys, tuple) else (keys,)
        row = {column: "" for column in DASHBOARD_COLUMNS}
        for column, value in zip(dims, values):
            row[column] = value
        row.update(_summarize_group(group))
        rows.append(row)
    result = pd.DataFrame(rows, columns=DASHBOARD_COLUMNS).fillna("")
    if result.empty:
        return {"status": "empty", "message": "尚無可彙總的推薦成效資料。", "rows": result}
    result["_sort"] = pd.to_numeric(result["evaluated_count"], errors="coerce").fillna(0)
    result = result.sort_values(["_sort", "win_rate_3d_pct", "avg_3d_pct"], ascending=[False, False, False]).drop(columns=["_sort"]).reset_index(drop=True)
    return {"status": "ok", "message": f"已彙總 {len(result)} 組推薦成效。", "rows": result}


def filter_recommendation_performance_rows(rows: pd.DataFrame | None, filters: dict[str, list[str]] | None = None) -> pd.DataFrame:
    if rows is None or rows.empty:
        return pd.DataFrame(columns=DASHBOARD_COLUMNS)
    result = rows.copy().fillna("")
    for column, values in (filters or {}).items():
        if column not in result.columns:
            continue
        allowed = [str(item).strip() for item in values or [] if str(item).strip()]
        if allowed:
            result = result[result[column].astype(str).isin(allowed)]
    return result.reset_index(drop=True)


def build_theme_recommendation_performance_rankings(rows: pd.DataFrame | None = None) -> pd.DataFrame:
    if rows is None:
        rows = build_recommendation_performance_dashboard(dimensions=["theme_group"])["rows"]
    if rows is None or rows.empty or "theme_group" not in rows.columns:
        return pd.DataFrame(columns=["theme_group", "event_count", "evaluated_count", "avg_3d_pct", "win_rate_3d_pct", "signal_quality", "next_action"])
    work = rows.copy().fillna("")
    for column in ["event_count", "evaluated_count", "avg_3d_pct", "win_rate_3d_pct"]:
        if column not in work.columns:
            work[column] = 0
        work[column] = pd.to_numeric(work[column], errors="coerce").fillna(0)
    grouped = (
        work.groupby("theme_group", dropna=False)
        .agg(
            event_count=("event_count", "sum"),
            evaluated_count=("evaluated_count", "sum"),
            avg_3d_pct=("avg_3d_pct", "mean"),
            win_rate_3d_pct=("win_rate_3d_pct", "mean"),
        )
        .reset_index()
    )
    grouped["signal_quality"] = [
        _quality(int(row["evaluated_count"]), float(row["win_rate_3d_pct"]), float(row["avg_3d_pct"]))
        for _, row in grouped.iterrows()
    ]
    grouped["next_action"] = grouped["signal_quality"].map(
        {
            "相對有效": "保留或提高排序權重。",
            "雜訊偏高": "降低排序權重，先觀察。",
            "樣本不足": "累積樣本後再判斷。",
            "資料不足": "先補推薦與價格資料。",
        }
    ).fillna("維持中性觀察。")
    grouped = grouped.sort_values(["evaluated_count", "win_rate_3d_pct", "avg_3d_pct"], ascending=[False, False, False]).reset_index(drop=True)
    return grouped


def build_recommendation_performance_timeseries(
    data: pd.DataFrame | None = None,
    *,
    dimensions: list[str] | None = None,
    window_days: int | None = None,
    today: str | None = None,
) -> pd.DataFrame:
    detail = read_recommendation_effectiveness() if data is None else data.copy()
    if detail is None or detail.empty:
        return pd.DataFrame(columns=["generated_date", "event_count", "evaluated_count", "avg_3d_pct", "win_rate_3d_pct", "trend_status", "window_label"])
    work = detail.copy().fillna("")
    if window_days is not None and "generated_date" in work.columns:
        work["_generated_date_ts"] = pd.to_datetime(work["generated_date"], errors="coerce")
        anchor = pd.to_datetime(today, errors="coerce") if today else work["_generated_date_ts"].max()
        if pd.notna(anchor):
            cutoff = anchor.normalize() - pd.Timedelta(days=max(0, int(window_days) - 1))
            work = work[work["_generated_date_ts"].notna() & (work["_generated_date_ts"] >= cutoff)].copy()
        if work.empty:
            return pd.DataFrame(columns=["generated_date", "event_count", "evaluated_count", "avg_3d_pct", "win_rate_3d_pct", "trend_status", "window_label"])
    dims = dimensions or ["generated_date"]
    dims = [column for column in dims if column in work.columns]
    if "generated_date" not in dims and "generated_date" in work.columns:
        dims = ["generated_date", *dims]
    if not dims:
        return pd.DataFrame(columns=["generated_date", "event_count", "evaluated_count", "avg_3d_pct", "win_rate_3d_pct", "trend_status", "window_label"])
    rows: list[dict[str, Any]] = []
    for keys, group in work.groupby(dims, dropna=False):
        values = keys if isinstance(keys, tuple) else (keys,)
        row = {column: value for column, value in zip(dims, values)}
        summary = _summarize_group(group)
        row.update(summary)
        row["trend_status"] = (
            "轉強" if summary["evaluated_count"] and (summary["win_rate_3d_pct"] >= 60 or summary["avg_3d_pct"] > 1)
            else "轉弱" if summary["evaluated_count"] and (summary["win_rate_3d_pct"] <= 40 or summary["avg_3d_pct"] < -1)
            else "觀察"
        )
        row["window_label"] = f"近{int(window_days)}日" if window_days is not None else "全部"
        rows.append(row)
    result = pd.DataFrame(rows).fillna("")
    if "generated_date" in result.columns:
        result = result.sort_values("generated_date").reset_index(drop=True)
    return result


def build_red_light_policy_suggestions(data: pd.DataFrame | None = None) -> pd.DataFrame:
    detail = read_recommendation_effectiveness() if data is None else data.copy()
    columns = ["red_light_category", "event_count", "evaluated_count", "avg_3d_pct", "win_rate_3d_pct", "suggested_policy", "reason"]
    if detail is None or detail.empty or "red_light_category" not in detail.columns:
        return pd.DataFrame(columns=columns)
    work = detail.copy().fillna("")
    red = work[work["red_light_category"].astype(str).str.strip() != ""].copy()
    if red.empty:
        return pd.DataFrame(columns=columns)
    rows: list[dict[str, Any]] = []
    for category, group in red.groupby("red_light_category", dropna=False):
        summary = _summarize_group(group)
        if summary["win_rate_3d_pct"] <= 40 or summary["avg_3d_pct"] < 0:
            suggested = "report_only"
            reason = "歷史結果雜訊偏高，建議不要主動推播。"
        elif summary["evaluated_count"] < 3:
            suggested = "report_only"
            reason = "樣本不足，先只進報告。"
        else:
            suggested = "push"
            reason = "歷史結果尚可，可考慮允許推播但仍需風控。"
        rows.append(
            {
                "red_light_category": category,
                **summary,
                "suggested_policy": suggested,
                "reason": reason,
            }
        )
    return pd.DataFrame(rows, columns=columns).fillna("").sort_values(["evaluated_count", "win_rate_3d_pct"], ascending=[False, False]).reset_index(drop=True)


def apply_red_light_policy_suggestions(
    suggestions: pd.DataFrame | None,
    *,
    base_preferences: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """把紅燈成效建議轉成推薦偏好設定。

    這個 helper 只回傳更新後的設定，不直接寫檔，讓 UI 可以先預覽再決定是否儲存。
    """

    from modules.recommendation_preferences import normalize_recommendation_preferences

    prefs = normalize_recommendation_preferences(base_preferences or {})
    policies = dict(prefs.get("red_light_category_policies", {}))
    applied_categories: list[str] = []
    if suggestions is None or suggestions.empty:
        prefs["red_light_category_policies"] = policies
        return {"preferences": prefs, "applied_count": 0, "applied_categories": [], "message": "沒有可套用的紅燈策略建議。"}
    for _, row in suggestions.fillna("").iterrows():
        category = str(row.get("red_light_category", "") or "").strip()
        policy = str(row.get("suggested_policy", "") or "").strip()
        if not category or policy not in {"report_only", "push"}:
            continue
        if policies.get(category) != policy:
            applied_categories.append(category)
        policies[category] = policy
    prefs["red_light_category_policies"] = policies
    return {
        "preferences": prefs,
        "applied_count": len(applied_categories),
        "applied_categories": applied_categories,
        "message": f"已套用 {len(applied_categories)} 個紅燈分類策略建議。",
    }


def build_red_light_policy_backtest(
    data: pd.DataFrame | None = None,
    *,
    preferences: dict[str, Any] | None = None,
) -> pd.DataFrame:
    from modules.recommendation_preferences import normalize_recommendation_preferences, red_light_policy_for_category

    detail = read_recommendation_effectiveness() if data is None else data.copy()
    columns = [
        "red_light_category",
        "current_policy",
        "event_count",
        "evaluated_count",
        "avg_3d_pct",
        "win_rate_3d_pct",
        "effectiveness_status",
        "next_action",
    ]
    if detail is None or detail.empty or "red_light_category" not in detail.columns:
        return pd.DataFrame(columns=columns)
    prefs = normalize_recommendation_preferences(preferences or {})
    work = detail.copy().fillna("")
    work = work[work["red_light_category"].astype(str).str.strip() != ""].copy()
    if work.empty:
        return pd.DataFrame(columns=columns)
    rows: list[dict[str, Any]] = []
    for category, group in work.groupby("red_light_category", dropna=False):
        summary = _summarize_group(group)
        policy = red_light_policy_for_category(prefs, str(category))
        if summary["evaluated_count"] < 3:
            status = "樣本不足"
            action = "建議先只進報告，累積樣本後再調整。"
        elif policy == "report_only" and (summary["win_rate_3d_pct"] <= 40 or summary["avg_3d_pct"] < 0):
            status = "抑制有效"
            action = "建議維持只進報告，避免雜訊推播。"
        elif policy == "report_only" and summary["win_rate_3d_pct"] >= 60 and summary["avg_3d_pct"] > 0:
            status = "可評估放寬"
            action = "建議觀察是否改為保守提醒。"
        elif policy == "push" and (summary["win_rate_3d_pct"] <= 40 or summary["avg_3d_pct"] < 0):
            status = "推播雜訊偏高"
            action = "建議改成只進報告。"
        else:
            status = "中性觀察"
            action = "建議維持現行策略並持續回測。"
        rows.append(
            {
                "red_light_category": category,
                "current_policy": "只進報告" if policy == "report_only" else "允許推播",
                **summary,
                "effectiveness_status": status,
                "next_action": action,
            }
        )
    return pd.DataFrame(rows, columns=columns).fillna("").sort_values(["evaluated_count", "avg_3d_pct"], ascending=[False, True]).reset_index(drop=True)


def build_recommendation_horizon_comparison(
    data: pd.DataFrame | None = None,
    *,
    dimensions: list[str] | None = None,
) -> pd.DataFrame:
    detail = read_recommendation_effectiveness() if data is None else data.copy()
    dims = dimensions or ["price_bucket", "theme_group", "red_light_category", "quality_label"]
    columns = [*dims, "event_count", "evaluated_count", "avg_1d_pct", "avg_3d_pct", "avg_5d_pct", "win_rate_1d_pct", "win_rate_3d_pct", "win_rate_5d_pct", "horizon_status"]
    if detail is None or detail.empty:
        return pd.DataFrame(columns=columns)
    work = detail.copy().fillna("")
    dims = [column for column in dims if column in work.columns]
    if not dims:
        dims = ["price_bucket"] if "price_bucket" in work.columns else []
    if not dims:
        return pd.DataFrame(columns=columns)
    rows: list[dict[str, Any]] = []
    for keys, group in work.groupby(dims, dropna=False):
        values = keys if isinstance(keys, tuple) else (keys,)
        row = {column: value for column, value in zip(dims, values)}
        evaluated = group[group["data_status"].astype(str).eq("ok")].copy() if "data_status" in group.columns else group.copy()
        row["event_count"] = int(len(group))
        row["evaluated_count"] = int(len(evaluated))
        for horizon in [1, 3, 5]:
            returns = pd.to_numeric(evaluated.get(f"return_{horizon}d_pct", pd.Series(dtype=float)), errors="coerce").dropna()
            results = evaluated.get(f"result_{horizon}d", pd.Series(dtype=str)).astype(str)
            valid = results[results.isin(["命中", "未命中"])]
            row[f"avg_{horizon}d_pct"] = round(float(returns.mean()), 4) if not returns.empty else 0.0
            row[f"win_rate_{horizon}d_pct"] = round(float((valid == "命中").mean() * 100), 2) if len(valid) else 0.0
        row["horizon_status"] = (
            "短中期轉強" if row["win_rate_3d_pct"] >= 60 or row["avg_3d_pct"] > 1
            else "短中期偏弱" if row["win_rate_3d_pct"] <= 40 or row["avg_3d_pct"] < -1
            else "中性觀察"
        )
        rows.append(row)
    return pd.DataFrame(rows).fillna("").sort_values(["evaluated_count", "win_rate_3d_pct", "avg_3d_pct"], ascending=[False, False, False]).reset_index(drop=True)


def build_red_light_auto_adjustment_plan(data: pd.DataFrame | None = None) -> pd.DataFrame:
    suggestions = build_red_light_policy_suggestions(data)
    columns = ["red_light_category", "event_count", "evaluated_count", "avg_3d_pct", "win_rate_3d_pct", "suggested_policy", "suggested_score_adjustment", "auto_action", "reason"]
    if suggestions.empty:
        return pd.DataFrame(columns=columns)
    rows: list[dict[str, Any]] = []
    for _, row in suggestions.fillna("").iterrows():
        avg_3d = _num(row.get("avg_3d_pct"))
        win_rate = _num(row.get("win_rate_3d_pct"))
        policy = str(row.get("suggested_policy", "report_only") or "report_only")
        if policy == "report_only" and (win_rate <= 40 or avg_3d < 0):
            score_delta = -10 if avg_3d < -1 or win_rate <= 30 else -6
            auto_action = "降權並只進報告"
        elif policy == "push" and win_rate >= 60 and avg_3d > 0:
            score_delta = 3
            auto_action = "小幅加權並可推播"
        else:
            score_delta = 0
            auto_action = "維持觀察"
        rows.append(
            {
                "red_light_category": row.get("red_light_category", ""),
                "event_count": row.get("event_count", 0),
                "evaluated_count": row.get("evaluated_count", 0),
                "avg_3d_pct": avg_3d,
                "win_rate_3d_pct": win_rate,
                "suggested_policy": policy,
                "suggested_score_adjustment": score_delta,
                "auto_action": auto_action,
                "reason": row.get("reason", ""),
            }
        )
    return pd.DataFrame(rows, columns=columns).fillna("")


def _row_label(row: pd.Series) -> str:
    parts = []
    for column in ["price_bucket", "recommendation_type", "theme_group", "quality_label", "chip_signal_light"]:
        value = str(row.get(column, "") or "").strip()
        if value and value not in parts:
            parts.append(value)
    return " / ".join(parts[:3]) or "未分類"


def build_recommendation_performance_charts(rows: pd.DataFrame | None = None, *, top_n: int = 12) -> dict[str, go.Figure]:
    """把推薦成效摘要轉成三張輕量圖表，供觀察名單頁直接顯示。"""

    if rows is None:
        rows = build_recommendation_performance_dashboard()["rows"]
    if rows is None or rows.empty:
        return {}
    work = rows.copy().fillna("")
    for column in ["event_count", "evaluated_count", "avg_1d_pct", "avg_3d_pct", "avg_5d_pct", "win_rate_3d_pct"]:
        if column not in work.columns:
            work[column] = 0
        work[column] = pd.to_numeric(work[column], errors="coerce").fillna(0)
    work["label"] = work.apply(_row_label, axis=1)
    work = work.sort_values(["evaluated_count", "win_rate_3d_pct", "avg_3d_pct"], ascending=[False, False, False]).head(max(1, int(top_n)))

    win_rate = go.Figure(
        go.Bar(
            x=work["label"],
            y=work["win_rate_3d_pct"],
            marker_color="#ef4444",
            text=[f"{value:.1f}%" for value in work["win_rate_3d_pct"]],
            textposition="outside",
            name="3日命中率",
        )
    )
    win_rate.update_layout(title="推薦 3 日命中率", yaxis_title="命中率 %", xaxis_title="")

    avg_return = go.Figure()
    for column, name, color in [
        ("avg_1d_pct", "1日平均", "#0ea5e9"),
        ("avg_3d_pct", "3日平均", "#f97316"),
        ("avg_5d_pct", "5日平均", "#22c55e"),
    ]:
        avg_return.add_trace(go.Bar(x=work["label"], y=work[column], name=name, marker_color=color))
    avg_return.update_layout(title="推薦後平均報酬", yaxis_title="平均報酬 %", xaxis_title="", barmode="group")

    sample_count = go.Figure()
    sample_count.add_trace(go.Bar(x=work["label"], y=work["event_count"], name="事件數", marker_color="#cbd5e1"))
    sample_count.add_trace(go.Bar(x=work["label"], y=work["evaluated_count"], name="可評估數", marker_color="#6366f1"))
    sample_count.update_layout(title="推薦樣本數", yaxis_title="筆數", xaxis_title="", barmode="group")

    return {
        "win_rate": dark_plotly_layout(win_rate, height=360),
        "avg_return": dark_plotly_layout(avg_return, height=360),
        "sample_count": dark_plotly_layout(sample_count, height=320),
    }


def _condition_text(row: pd.Series) -> str:
    parts = []
    for column in ["price_bucket", "recommendation_type", "theme_group", "quality_label", "chip_signal_light", "chip_signal_label"]:
        value = str(row.get(column, "") or "").strip()
        if value and value not in parts:
            parts.append(value)
    return " / ".join(parts[:4]) or "未分類條件"


def build_daily_recommendation_review_summary(rows: pd.DataFrame | None = None, *, limit: int = 3) -> dict[str, Any]:
    """產出每日推薦檢討摘要，讓報告與 UI 使用同一份文字。"""

    if rows is None:
        rows = build_recommendation_performance_dashboard()["rows"]
    if rows is None or rows.empty:
        return {"status": "empty", "text": "每日推薦檢討摘要：目前沒有足夠推薦成效資料。", "effective": [], "noisy": []}
    work = rows.copy().fillna("")
    for column in ["evaluated_count", "avg_3d_pct", "win_rate_3d_pct"]:
        if column not in work.columns:
            work[column] = 0
        work[column] = pd.to_numeric(work[column], errors="coerce").fillna(0)
    effective = work[work["signal_quality"].astype(str).eq("相對有效")].sort_values(["win_rate_3d_pct", "avg_3d_pct"], ascending=[False, False]).head(limit)
    noisy = work[work["signal_quality"].astype(str).eq("雜訊偏高")].sort_values(["avg_3d_pct", "win_rate_3d_pct"], ascending=[True, True]).head(limit)

    lines = ["每日推薦檢討摘要"]
    if not effective.empty:
        lines.append("相對有效：")
        for _, row in effective.iterrows():
            lines.append(f"- {_condition_text(row)}｜3日命中率 {row.get('win_rate_3d_pct'):.1f}%｜3日平均 {row.get('avg_3d_pct'):+.2f}%")
    else:
        lines.append("相對有效：目前樣本不足，先不加權。")
    if not noisy.empty:
        lines.append("雜訊偏高：")
        for _, row in noisy.iterrows():
            lines.append(f"- {_condition_text(row)}｜3日命中率 {row.get('win_rate_3d_pct'):.1f}%｜3日平均 {row.get('avg_3d_pct'):+.2f}%｜下次降權")
    else:
        lines.append("雜訊偏高：目前沒有明確需要降權的條件。")
    lines.append("提醒：檢討結果只調整排序，不覆蓋原始 AI 分數。")
    return {
        "status": "ok",
        "text": "\n".join(lines),
        "effective": effective.to_dict("records"),
        "noisy": noisy.to_dict("records"),
    }


def _cross_signal(row: pd.Series) -> tuple[str, str]:
    status = str(row.get("major_holder_status", "") or "")
    chip_light = str(row.get("chip_signal_light", "") or "")
    avg_3d = _num(row.get("avg_3d_pct"))
    win_rate = _num(row.get("win_rate_3d_pct"))
    if ("增加" in status or chip_light == "綠燈") and (avg_3d > 0 or win_rate >= 50):
        return "大戶增加後推薦表現偏強", "可保留加權，但仍需買進區與停損確認。"
    if ("減少" in status or chip_light == "紅燈") and (avg_3d < 0 or win_rate <= 50):
        return "大戶減少後推薦表現偏弱", "降低排序權重，紅燈只進報告。"
    return "大戶與推薦表現尚未明確", "累積樣本後再調整。"


def build_major_holder_recommendation_crosscheck(data: pd.DataFrame | None = None) -> dict[str, Any]:
    detail = read_recommendation_effectiveness() if data is None else data.copy()
    if detail is None or detail.empty:
        return {"status": "empty", "message": "尚無推薦成效資料可與 400 張大戶交叉分析。", "rows": pd.DataFrame(columns=MAJOR_HOLDER_CROSS_COLUMNS)}
    work = detail.fillna("").copy()
    for column in ["stock_id", "stock_name", "theme_group", "major_holder_status", "chip_signal_light"]:
        if column not in work.columns:
            work[column] = ""
    rows: list[dict[str, Any]] = []
    for keys, group in work.groupby(["stock_id", "stock_name", "theme_group", "major_holder_status", "chip_signal_light"], dropna=False):
        stock_id, stock_name, theme_group, holder_status, chip_light = keys
        summary = _summarize_group(group)
        row = {
            "stock_id": stock_id,
            "stock_name": stock_name,
            "theme_group": theme_group,
            "major_holder_status": holder_status,
            "chip_signal_light": chip_light,
            **summary,
        }
        signal, next_action = _cross_signal(pd.Series(row))
        row["signal"] = signal
        row["next_action"] = next_action
        rows.append(row)
    result = pd.DataFrame(rows, columns=MAJOR_HOLDER_CROSS_COLUMNS).fillna("")
    if result.empty:
        return {"status": "empty", "message": "尚無可交叉分析的推薦資料。", "rows": result}
    result["_sort"] = pd.to_numeric(result["evaluated_count"], errors="coerce").fillna(0)
    result = result.sort_values(["_sort", "avg_3d_pct"], ascending=[False, False]).drop(columns=["_sort"]).reset_index(drop=True)
    return {"status": "ok", "message": f"已建立 {len(result)} 筆 400 張大戶 × 推薦成效交叉分析。", "rows": result}
