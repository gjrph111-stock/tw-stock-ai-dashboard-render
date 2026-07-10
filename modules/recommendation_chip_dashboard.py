from __future__ import annotations

from typing import Any

import pandas as pd

from modules.watchlist_recommendation_effectiveness import read_recommendation_effectiveness


CHIP_EFFECTIVENESS_COLUMNS = [
    "chip_signal_light",
    "chip_signal_label",
    "event_count",
    "evaluated_count",
    "avg_1d_pct",
    "avg_3d_pct",
    "avg_5d_pct",
    "win_rate_3d_pct",
    "signal_quality",
    "next_action",
]


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _fmt_pct(value: Any) -> str:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return "--"
    return f"{float(number):+.2f}%"


def _fmt_rate(value: Any) -> str:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return "--"
    return f"{float(number):.2f}%"


def _signal_quality(evaluated_count: int, win_rate: float, avg_3d: float) -> str:
    if evaluated_count < 5:
        return "樣本不足"
    if win_rate >= 60 or avg_3d > 1:
        return "相對有效"
    if win_rate <= 40 or avg_3d < -1:
        return "雜訊偏高"
    return "中性觀察"


def _next_action(signal_quality: str, chip_light: str) -> str:
    if signal_quality == "相對有效" and chip_light == "綠燈":
        return "可提高排序權重"
    if signal_quality == "雜訊偏高" or chip_light == "紅燈":
        return "降低排序權重並抑制推播"
    if signal_quality == "樣本不足":
        return "累積樣本後再調整"
    return "維持觀察"


def summarize_recommendation_chip_effectiveness(data: pd.DataFrame | None = None) -> pd.DataFrame:
    detail = read_recommendation_effectiveness() if data is None else data.copy()
    if detail is None or detail.empty:
        return pd.DataFrame(columns=CHIP_EFFECTIVENESS_COLUMNS)
    work = detail.copy().fillna("")
    for column in ["chip_signal_light", "chip_signal_label", "data_status", "result_3d"]:
        if column not in work.columns:
            work[column] = ""
    rows: list[dict[str, Any]] = []
    for (chip_light, chip_label), group in work.groupby(["chip_signal_light", "chip_signal_label"], dropna=False):
        evaluated = group[group["data_status"].astype(str) == "ok"].copy()
        valid = evaluated[evaluated["result_3d"].astype(str).isin(["命中", "未命中"])]
        evaluated_count = int(len(valid))
        win_rate = round(float((valid["result_3d"].astype(str) == "命中").mean() * 100), 2) if evaluated_count else 0.0
        avg_1d = round(float(pd.to_numeric(evaluated.get("return_1d_pct"), errors="coerce").dropna().mean()), 4) if not evaluated.empty else 0.0
        avg_3d = round(float(pd.to_numeric(evaluated.get("return_3d_pct"), errors="coerce").dropna().mean()), 4) if not evaluated.empty else 0.0
        avg_5d = round(float(pd.to_numeric(evaluated.get("return_5d_pct"), errors="coerce").dropna().mean()), 4) if not evaluated.empty else 0.0
        light = str(chip_light or "資料不足").strip() or "資料不足"
        label = str(chip_label or "資料不足").strip() or "資料不足"
        quality = _signal_quality(evaluated_count, win_rate, avg_3d)
        rows.append(
            {
                "chip_signal_light": light,
                "chip_signal_label": label,
                "event_count": int(len(group)),
                "evaluated_count": evaluated_count,
                "avg_1d_pct": avg_1d,
                "avg_3d_pct": avg_3d,
                "avg_5d_pct": avg_5d,
                "win_rate_3d_pct": win_rate,
                "signal_quality": quality,
                "next_action": _next_action(quality, light),
            }
        )
    result = pd.DataFrame(rows, columns=CHIP_EFFECTIVENESS_COLUMNS).fillna("")
    if result.empty:
        return pd.DataFrame(columns=CHIP_EFFECTIVENESS_COLUMNS)
    result["_sort"] = pd.to_numeric(result["evaluated_count"], errors="coerce").fillna(0)
    return result.sort_values(["_sort", "event_count"], ascending=[False, False]).drop(columns=["_sort"]).reset_index(drop=True)


def format_recommendation_chip_effectiveness_reply(summary: pd.DataFrame | None = None, limit: int = 8) -> str:
    data = summarize_recommendation_chip_effectiveness() if summary is None else summary.copy()
    lines = ["【籌碼燈號成效】"]
    if data is None or data.empty:
        lines.append("目前沒有足夠推薦快照可檢討籌碼燈號。")
        lines.append("提醒：以上是研究輔助，不構成投資建議。")
        return "\n".join(lines)
    for _, row in data.fillna("").head(limit).iterrows():
        lines.append(
            f"- {row.get('chip_signal_light', '資料不足')}/{row.get('chip_signal_label', '資料不足')}："
            f"樣本 {row.get('evaluated_count', 0)}/{row.get('event_count', 0)}｜"
            f"1/3/5日 {_fmt_pct(row.get('avg_1d_pct'))} / {_fmt_pct(row.get('avg_3d_pct'))} / {_fmt_pct(row.get('avg_5d_pct'))}｜"
            f"3日命中率 {_fmt_rate(row.get('win_rate_3d_pct'))}｜"
            f"{row.get('signal_quality', '資料不足')}｜{row.get('next_action', '維持觀察')}"
        )
    lines.append("提醒：籌碼燈號只作排序與風控輔助，不構成投資建議。")
    return "\n".join(lines)


def chip_adjustment_suggestions(summary: pd.DataFrame | None = None, limit: int = 5) -> list[str]:
    data = summarize_recommendation_chip_effectiveness() if summary is None else summary.copy()
    if data is None or data.empty:
        return ["籌碼燈號樣本不足，先維持現有權重。"]
    suggestions: list[str] = []
    for _, row in data.fillna("").head(limit).iterrows():
        suggestions.append(
            f"{row.get('chip_signal_light', '資料不足')}/{row.get('chip_signal_label', '資料不足')}："
            f"{row.get('next_action', '維持觀察')}，3日命中率 {_fmt_rate(row.get('win_rate_3d_pct'))}。"
        )
    return suggestions


def build_today_chip_tasks(summary: pd.DataFrame | None = None, limit: int = 3) -> list[dict[str, str]]:
    """把籌碼燈號檢討整理成首頁今日任務卡片。"""

    data = summarize_recommendation_chip_effectiveness() if summary is None else summary.copy()
    if data is None or data.empty:
        return [
            {
                "title": "籌碼燈號樣本不足",
                "status": "資料不足",
                "reason": "推薦後 1 / 3 / 5 日資料仍在累積。",
                "next_step": "先維持原本推薦權重，盤後同步後再檢查。",
            }
        ]

    work = data.fillna("").copy()
    work["_evaluated"] = pd.to_numeric(work.get("evaluated_count"), errors="coerce").fillna(0)
    work["_win_rate"] = pd.to_numeric(work.get("win_rate_3d_pct"), errors="coerce").fillna(0)
    work["_avg_3d"] = pd.to_numeric(work.get("avg_3d_pct"), errors="coerce").fillna(0)

    tasks: list[dict[str, str]] = []

    red_rows = work[
        work["chip_signal_light"].astype(str).eq("紅燈")
        | work["next_action"].astype(str).str.contains("抑制|降低", na=False)
    ].sort_values(["_evaluated", "_avg_3d"], ascending=[False, True])
    for _, row in red_rows.head(limit).iterrows():
        tasks.append(
            {
                "title": f"籌碼紅燈：{row.get('chip_signal_label', '資料不足')}",
                "status": "風控優先",
                "reason": f"3日命中率 {_fmt_rate(row.get('win_rate_3d_pct'))}，3日均報酬 {_fmt_pct(row.get('avg_3d_pct'))}。",
                "next_step": "降低排序權重並抑制推播；只保留在報告中檢討。",
            }
        )

    green_rows = work[
        work["chip_signal_light"].astype(str).eq("綠燈")
        & work["next_action"].astype(str).str.contains("提高|有效", na=False)
    ].sort_values(["_evaluated", "_win_rate", "_avg_3d"], ascending=[False, False, False])
    for _, row in green_rows.head(max(0, limit - len(tasks))).iterrows():
        tasks.append(
            {
                "title": f"籌碼綠燈：{row.get('chip_signal_label', '資料不足')}",
                "status": "追蹤候選",
                "reason": f"3日命中率 {_fmt_rate(row.get('win_rate_3d_pct'))}，3日均報酬 {_fmt_pct(row.get('avg_3d_pct'))}。",
                "next_step": "可提高排序權重，但仍需確認買進區、停損與新聞風險。",
            }
        )

    if tasks:
        return tasks[:limit]

    neutral = work.sort_values(["_evaluated", "_avg_3d"], ascending=[False, False]).head(limit)
    for _, row in neutral.iterrows():
        tasks.append(
            {
                "title": f"籌碼觀察：{row.get('chip_signal_label', '資料不足')}",
                "status": str(row.get("signal_quality", "中性觀察") or "中性觀察"),
                "reason": f"樣本 {row.get('evaluated_count', 0)}/{row.get('event_count', 0)}，3日命中率 {_fmt_rate(row.get('win_rate_3d_pct'))}。",
                "next_step": str(row.get("next_action", "維持觀察") or "維持觀察"),
            }
        )
    return tasks or [
        {
            "title": "籌碼燈號樣本不足",
            "status": "資料不足",
            "reason": "目前沒有可整理的籌碼燈號檢討。",
            "next_step": "先完成盤後同步與推薦成效檢討。",
        }
    ]
