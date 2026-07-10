from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.data_loader import fetch_stock_price, get_data_path, read_csv_safe, save_csv_safe
from modules.watchlist_recommendations import build_daily_recommendation_buckets


RECOMMENDATION_HISTORY_COLUMNS = [
    "generated_at",
    "generated_date",
    "stock_id",
    "stock_name",
    "price_bucket",
    "recommendation_type",
    "ai_score",
    "trigger_price",
    "buy_zone",
    "take_profit_zone",
    "stop_loss_zone",
    "entry_trigger",
    "quality_label",
    "risk_light",
    "red_light_category",
    "chip_signal_light",
    "chip_signal_label",
    "industry",
    "sub_industry",
    "theme_group",
]

RECOMMENDATION_EFFECTIVENESS_COLUMNS = [
    *RECOMMENDATION_HISTORY_COLUMNS,
    "trigger_date",
    "trigger_close",
    "close_1d",
    "return_1d_pct",
    "result_1d",
    "close_3d",
    "return_3d_pct",
    "result_3d",
    "close_5d",
    "return_5d_pct",
    "result_5d",
    "data_status",
]

SUMMARY_COLUMNS = [
    "price_bucket",
    "recommendation_type",
    "event_count",
    "evaluated_count",
    "avg_ai_score",
    "avg_1d_pct",
    "avg_3d_pct",
    "avg_5d_pct",
    "win_rate_3d_pct",
    "signal_quality",
    "quality_label",
    "risk_light",
    "red_light_category",
    "chip_signal_light",
    "chip_signal_label",
    "theme_group",
]


def recommendation_history_path() -> Path:
    return get_data_path("watchlist_recommendation_history.csv")


def recommendation_effectiveness_path() -> Path:
    return get_data_path("watchlist_recommendation_effectiveness.csv")


def _with_columns(data: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    work = data.copy() if data is not None else pd.DataFrame()
    for column in columns:
        if column not in work.columns:
            work[column] = ""
    if work.empty:
        return pd.DataFrame(columns=columns)
    return work[columns].fillna("")


def read_recommendation_history(path: str | Path | None = None) -> pd.DataFrame:
    return _with_columns(read_csv_safe(path or recommendation_history_path()), RECOMMENDATION_HISTORY_COLUMNS)


def read_recommendation_effectiveness(path: str | Path | None = None) -> pd.DataFrame:
    return _with_columns(read_csv_safe(path or recommendation_effectiveness_path()), RECOMMENDATION_EFFECTIVENESS_COLUMNS)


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


def _generated_parts(value: Any) -> tuple[str, str]:
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        parsed = pd.Timestamp.now()
    return parsed.strftime("%Y-%m-%d %H:%M:%S"), parsed.strftime("%Y-%m-%d")


def _history_rows_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    generated_at, generated_date = _generated_parts(payload.get("generated_at"))
    rows: list[dict[str, Any]] = []
    for price_bucket, bucket in (payload.get("buckets") or {}).items():
        for group_key, group_label in [("top_ai", "AI分數最高"), ("reached_buy", "進入買入區")]:
            for item in bucket.get(group_key, []) or []:
                stock_id = normalize_stock_id(item.get("stock_id", ""))
                if not stock_id:
                    continue
                rows.append(
                    {
                        "generated_at": generated_at,
                        "generated_date": generated_date,
                        "stock_id": stock_id,
                        "stock_name": str(item.get("stock_name", "") or "").strip(),
                        "price_bucket": str(item.get("bucket") or price_bucket or "").strip(),
                        "recommendation_type": group_label,
                        "ai_score": round(_num(item.get("ai_score")), 4),
                        "trigger_price": round(_num(item.get("current_price")), 4),
                        "buy_zone": str(item.get("buy_zone", "") or "").strip(),
                        "take_profit_zone": str(item.get("take_profit_zone", "") or "").strip(),
                        "stop_loss_zone": str(item.get("stop_loss_zone", "") or "").strip(),
                        "entry_trigger": str(item.get("entry_trigger", "") or "").strip(),
                        "quality_label": str(item.get("quality_label", "") or "").strip(),
                        "risk_light": str(item.get("risk_light", "") or "").strip(),
                        "red_light_category": str(item.get("red_light_category", "") or "").strip(),
                        "chip_signal_light": str(item.get("chip_signal_light", "") or "").strip(),
                        "chip_signal_label": str(item.get("chip_signal_label", "") or "").strip(),
                        "industry": str(item.get("industry", "") or "").strip(),
                        "sub_industry": str(item.get("sub_industry", "") or "").strip(),
                        "theme_group": str(item.get("theme_group", "") or "").strip(),
                    }
                )
    return rows


def append_recommendation_history(
    payload: dict[str, Any] | None = None,
    *,
    path: str | Path | None = None,
) -> pd.DataFrame:
    """保存每日推薦快照；同一天同檔同區間同類型只留最新一筆。"""

    source = payload or build_daily_recommendation_buckets(limit=3)
    new_rows = pd.DataFrame(_history_rows_from_payload(source), columns=RECOMMENDATION_HISTORY_COLUMNS)
    existing = read_recommendation_history(path)
    combined = pd.concat([existing, new_rows], ignore_index=True) if not new_rows.empty else existing
    if combined.empty:
        result = pd.DataFrame(columns=RECOMMENDATION_HISTORY_COLUMNS)
    else:
        result = _with_columns(combined, RECOMMENDATION_HISTORY_COLUMNS)
        result = result.drop_duplicates(
            subset=["generated_date", "stock_id", "price_bucket", "recommendation_type"],
            keep="last",
        ).reset_index(drop=True)
    save_csv_safe(result, path or recommendation_history_path())
    return result


def _safe_price_frame(stock_id: str) -> pd.DataFrame:
    try:
        data = fetch_stock_price(stock_id, period="6mo", source="auto")
    except Exception:
        return pd.DataFrame()
    if data is None or data.empty:
        return pd.DataFrame()
    work = data.copy()
    if "date" not in work.columns or "close" not in work.columns:
        return pd.DataFrame()
    work["date"] = pd.to_datetime(work["date"], errors="coerce")
    work["close"] = pd.to_numeric(work["close"], errors="coerce")
    work = work.dropna(subset=["date", "close"]).sort_values("date").reset_index(drop=True)
    return work


def _target_row(work: pd.DataFrame, trigger_index: int, horizon: int) -> pd.Series | None:
    # 價格快取可能跨假日，這裡用第 1 / 2 / 3 個可用觀察點代表 1 / 3 / 5 日。
    offset = {1: 1, 3: 2, 5: 3}.get(horizon, horizon)
    target_index = trigger_index + offset
    if target_index >= len(work):
        return None
    return work.iloc[target_index]


def _result_from_return(value: Any) -> str:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return "資料不足"
    return "命中" if float(number) >= 0 else "未命中"


def _evaluate_recommendation(row: pd.Series, price_cache: dict[str, pd.DataFrame] | None = None) -> dict[str, Any]:
    stock_id = normalize_stock_id(row.get("stock_id", ""))
    generated_date = pd.to_datetime(row.get("generated_date") or row.get("generated_at"), errors="coerce")
    base = {column: row.get(column, "") for column in RECOMMENDATION_HISTORY_COLUMNS}
    base.update(
        {
            "stock_id": stock_id,
            "trigger_date": "",
            "trigger_close": "",
            "close_1d": "",
            "return_1d_pct": "",
            "result_1d": "資料不足",
            "close_3d": "",
            "return_3d_pct": "",
            "result_3d": "資料不足",
            "close_5d": "",
            "return_5d_pct": "",
            "result_5d": "資料不足",
            "data_status": "資料不足",
        }
    )
    if not stock_id:
        base["data_status"] = "缺少股票代號"
        return base
    if pd.isna(generated_date):
        base["data_status"] = "缺少推薦日期"
        return base

    if price_cache is not None and stock_id in price_cache:
        prices = price_cache[stock_id]
    else:
        prices = _safe_price_frame(stock_id)
        if price_cache is not None:
            price_cache[stock_id] = prices
    if prices.empty:
        base["data_status"] = "價格資料不足"
        return base

    matched = prices[prices["date"].dt.normalize() >= generated_date.normalize()]
    if matched.empty:
        base["data_status"] = "推薦後價格不足"
        return base
    trigger_index = int(matched.index[0])
    trigger = prices.iloc[trigger_index]
    trigger_close = float(trigger["close"])
    base["trigger_date"] = trigger["date"].strftime("%Y-%m-%d")
    base["trigger_close"] = round(trigger_close, 4)

    has_any_result = False
    for horizon in [1, 3, 5]:
        target = _target_row(prices, trigger_index, horizon)
        if target is None:
            continue
        close_value = float(target["close"])
        return_pct = round((close_value - trigger_close) / trigger_close * 100, 4) if trigger_close else 0
        base[f"close_{horizon}d"] = round(close_value, 4)
        base[f"return_{horizon}d_pct"] = return_pct
        base[f"result_{horizon}d"] = _result_from_return(return_pct)
        has_any_result = True
    base["data_status"] = "ok" if has_any_result else "觀察期間不足"
    return base


def build_watchlist_recommendation_effectiveness(
    history: pd.DataFrame | None = None,
    *,
    write_cache: bool = True,
    max_rows: int = 180,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    source = read_recommendation_history() if history is None else _with_columns(history, RECOMMENDATION_HISTORY_COLUMNS)
    if source.empty:
        detail = pd.DataFrame(columns=RECOMMENDATION_EFFECTIVENESS_COLUMNS)
        return detail, {"status": "empty", "row_count": 0, "message": "尚無每日推薦快照可檢討。"}
    if max_rows and len(source) > max_rows:
        work = source.copy()
        work["_generated_dt"] = pd.to_datetime(work.get("generated_at"), errors="coerce")
        source = work.sort_values("_generated_dt", ascending=False).head(max_rows).drop(columns=["_generated_dt"], errors="ignore")
    price_cache: dict[str, pd.DataFrame] = {}
    rows = [_evaluate_recommendation(row, price_cache=price_cache) for _, row in source.fillna("").iterrows()]
    detail = pd.DataFrame(rows, columns=RECOMMENDATION_EFFECTIVENESS_COLUMNS).fillna("")
    if write_cache:
        save_csv_safe(detail, recommendation_effectiveness_path())
    ok_count = int((detail["data_status"].astype(str) == "ok").sum()) if not detail.empty else 0
    status = "ok" if ok_count == len(detail) else "partial" if len(detail) else "empty"
    return detail, {"status": status, "row_count": int(len(detail)), "evaluated_count": ok_count}


def summarize_watchlist_recommendation_effectiveness(data: pd.DataFrame | None = None) -> pd.DataFrame:
    detail = read_recommendation_effectiveness() if data is None else _with_columns(data, RECOMMENDATION_EFFECTIVENESS_COLUMNS)
    if detail.empty:
        return pd.DataFrame(columns=SUMMARY_COLUMNS)
    rows: list[dict[str, Any]] = []
    if "red_light_category" not in detail.columns:
        detail["red_light_category"] = ""
    if "chip_signal_light" not in detail.columns:
        detail["chip_signal_light"] = ""
    if "chip_signal_label" not in detail.columns:
        detail["chip_signal_label"] = ""
    for (
        price_bucket,
        recommendation_type,
        quality_label,
        risk_light,
        red_light_category,
        chip_signal_light,
        chip_signal_label,
        theme_group,
    ), group in detail.groupby(
        [
            "price_bucket",
            "recommendation_type",
            "quality_label",
            "risk_light",
            "red_light_category",
            "chip_signal_light",
            "chip_signal_label",
            "theme_group",
        ],
        dropna=False,
    ):
        evaluated = group[group["data_status"].astype(str) == "ok"].copy()
        row: dict[str, Any] = {
            "price_bucket": str(price_bucket or "未分類"),
            "recommendation_type": str(recommendation_type or "未分類"),
            "event_count": int(len(group)),
            "evaluated_count": int(len(evaluated)),
            "avg_ai_score": "",
            "avg_1d_pct": "",
            "avg_3d_pct": "",
            "avg_5d_pct": "",
            "win_rate_3d_pct": "",
            "signal_quality": "資料不足",
            "quality_label": str(quality_label or "未分類"),
            "risk_light": str(risk_light or "未分類"),
            "red_light_category": str(red_light_category or ""),
            "chip_signal_light": str(chip_signal_light or "資料不足"),
            "chip_signal_label": str(chip_signal_label or "資料不足"),
            "theme_group": str(theme_group or "未分類"),
        }
        group_ai_values = pd.to_numeric(group.get("ai_score"), errors="coerce").dropna()
        row["avg_ai_score"] = round(float(group_ai_values.mean()), 2) if not group_ai_values.empty else ""
        if not evaluated.empty:
            for horizon in [1, 3, 5]:
                values = pd.to_numeric(evaluated.get(f"return_{horizon}d_pct"), errors="coerce").dropna()
                row[f"avg_{horizon}d_pct"] = round(float(values.mean()), 4) if not values.empty else ""
            results = evaluated["result_3d"].astype(str)
            valid = results[results.isin(["命中", "未命中"])]
            if not valid.empty:
                win_rate = round(float((valid == "命中").mean() * 100), 2)
                row["win_rate_3d_pct"] = win_rate
                if len(valid) < 5:
                    row["signal_quality"] = "樣本不足"
                elif win_rate >= 60:
                    row["signal_quality"] = "相對有效"
                elif win_rate <= 40:
                    row["signal_quality"] = "雜訊偏高"
                else:
                    row["signal_quality"] = "中性觀察"
        elif int(len(group)):
            row["signal_quality"] = "觀察期不足"
        rows.append(row)
    result = pd.DataFrame(rows, columns=SUMMARY_COLUMNS).fillna("")
    if result.empty:
        return pd.DataFrame(columns=SUMMARY_COLUMNS)
    result["_sort_count"] = pd.to_numeric(result["evaluated_count"], errors="coerce").fillna(0)
    result = result.sort_values(["_sort_count", "event_count"], ascending=[False, False]).drop(columns=["_sort_count"])
    return result.reset_index(drop=True)


def format_recommendation_effectiveness_reply(summary: pd.DataFrame | list[dict[str, Any]] | None = None, limit: int = 8) -> str:
    data = pd.DataFrame(summary or []) if not isinstance(summary, pd.DataFrame) else summary.copy()
    detail_count = 0
    evaluated_count = 0
    top_status = ""
    if not data.empty and "data_status" in data.columns:
        detail_count = int(len(data))
        evaluated_count = int((data["data_status"].astype(str) == "ok").sum())
        status_counts = data["data_status"].astype(str).replace("", "資料不足").value_counts()
        top_status = str(status_counts.index[0]) if not status_counts.empty else "資料不足"
        data = summarize_watchlist_recommendation_effectiveness(data)
    if data.empty:
        data = summarize_watchlist_recommendation_effectiveness()
    lines = ["【推薦名單成效檢討】"]
    if data.empty:
        if detail_count:
            lines.append(f"已累積每日推薦快照 {detail_count} 筆，目前可評估 {evaluated_count} 筆。")
            lines.append(f"目前狀態：{top_status}。通常需要等推薦後 1 / 3 / 5 個可用交易點才會有成效。")
        else:
            lines.append("目前沒有足夠每日推薦快照可檢討。")
            lines.append("下一步：每日執行 recommend、pre 或 after 後，系統會累積推薦快照。")
        lines.append("提醒：以上是研究輔助，不構成投資建議。")
        return "\n".join(lines)
    for _, row in data.fillna("").head(limit).iterrows():
        lines.append(
            f"- {row.get('price_bucket', '未分類')} / {row.get('recommendation_type', '未分類')}："
            f"{row.get('theme_group', '未分類')}｜{row.get('quality_label', '未分類')}｜{row.get('risk_light', '未分類')}｜"
            f"籌碼 {row.get('chip_signal_light', '資料不足')}/{row.get('chip_signal_label', '資料不足')}｜"
            f"樣本 {row.get('evaluated_count', 0)}/{row.get('event_count', 0)}｜AI均分 {row.get('avg_ai_score', '--')}｜"
            f"1/3/5日 {_fmt_pct(row.get('avg_1d_pct'))} / {_fmt_pct(row.get('avg_3d_pct'))} / {_fmt_pct(row.get('avg_5d_pct'))}｜"
            f"3日命中率 {_fmt_rate(row.get('win_rate_3d_pct'))}｜{row.get('signal_quality', '資料不足')}"
        )
    lines.append("提醒：樣本不足時只作檢討參考，不構成投資建議。")
    return "\n".join(lines)
