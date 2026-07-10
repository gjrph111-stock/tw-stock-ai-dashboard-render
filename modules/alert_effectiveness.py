from __future__ import annotations

from typing import Any

import pandas as pd

from modules.alert_history import read_alert_history
from modules.csv_manager import normalize_stock_id
from modules.data_loader import fetch_stock_price, get_data_path, read_csv_safe, save_csv_safe


ALERT_EFFECTIVENESS_COLUMNS = [
    "created_at",
    "stock_id",
    "stock_name",
    "alert_type",
    "status",
    "source",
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
    "alert_type",
    "event_count",
    "evaluated_count",
    "avg_1d_pct",
    "avg_3d_pct",
    "avg_5d_pct",
    "win_rate_3d_pct",
    "signal_quality",
]

THEME_CHIP_ALERT_TYPES = {"族群籌碼轉強", "族群籌碼轉弱"}

THEME_CHIP_EFFECTIVENESS_COLUMNS = [
    "topic",
    "alert_type",
    "alert_count",
    "theme_event_count",
    "stock_count",
    "avg_1d_pct",
    "avg_3d_pct",
    "avg_5d_pct",
    "win_rate_3d_pct",
    "signal_quality",
    "next_action",
]


def alert_effectiveness_path():
    return get_data_path("alert_effectiveness_results.csv")


def read_alert_effectiveness() -> pd.DataFrame:
    data = read_csv_safe(alert_effectiveness_path())
    for column in ALERT_EFFECTIVENESS_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[ALERT_EFFECTIVENESS_COLUMNS].fillna("")


def _empty_detail() -> pd.DataFrame:
    return pd.DataFrame(columns=ALERT_EFFECTIVENESS_COLUMNS)


def _empty_summary() -> pd.DataFrame:
    return pd.DataFrame(columns=SUMMARY_COLUMNS)


def _signal_direction(alert_type: str, status: str, message: str = "") -> str:
    text = f"{alert_type} {status} {message}"
    if any(token in text for token in ["轉強", "買進", "接近買進", "積極區", "穩健區", "到達", "高於", "突破", "同步轉強", "流入"]):
        return "up"
    if any(token in text for token in ["轉弱", "跌破", "停損", "風險", "流出", "偏空", "減碼"]):
        return "down"
    return "neutral"


def _result_from_return(value: Any, direction: str) -> str:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return "資料不足"
    if direction == "down":
        return "命中" if float(number) <= 0 else "未命中"
    if direction == "up":
        return "命中" if float(number) >= 0 else "未命中"
    return "觀察"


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
    # 快取資料不一定每個交易日都有；v1 用「第 1 / 第 2 / 第 3 個可用觀察點」
    # 代表 1 / 3 / 5 日觀察窗，避免休市日造成整列資料不足。
    offset = {1: 1, 3: 2, 5: 3}.get(horizon, horizon)
    target_index = trigger_index + offset
    if target_index >= len(work):
        return None
    return work.iloc[target_index]


def _evaluate_stock_alert(row: pd.Series, price_cache: dict[str, pd.DataFrame] | None = None) -> dict[str, Any]:
    stock_id = normalize_stock_id(row.get("stock_id", ""))
    created_at = pd.to_datetime(row.get("created_at"), errors="coerce")
    base = {
        "created_at": str(row.get("created_at", "")),
        "stock_id": stock_id,
        "stock_name": str(row.get("stock_name", "")),
        "alert_type": str(row.get("alert_type", "")),
        "status": str(row.get("status", "")),
        "source": str(row.get("source", "")),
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
    if not stock_id:
        base["data_status"] = "缺少股票代號"
        return base
    if str(row.get("stock_id", "")).upper().startswith("THEME:"):
        base["stock_id"] = str(row.get("stock_id", ""))
        base["data_status"] = "主題提醒需看族群回測"
        return base
    if pd.isna(created_at):
        base["data_status"] = "缺少提醒時間"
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
    matched = prices[prices["date"].dt.normalize() >= created_at.normalize()]
    if matched.empty:
        base["data_status"] = "提醒後價格不足"
        return base
    trigger_index = int(matched.index[0])
    trigger = prices.iloc[trigger_index]
    trigger_close = float(trigger["close"])
    base["trigger_date"] = trigger["date"].strftime("%Y-%m-%d")
    base["trigger_close"] = round(trigger_close, 4)
    direction = _signal_direction(str(row.get("alert_type", "")), str(row.get("status", "")), str(row.get("message", "")))
    has_any_result = False
    for horizon in [1, 3, 5]:
        target = _target_row(prices, trigger_index, horizon)
        if target is None:
            continue
        close_value = float(target["close"])
        return_pct = round((close_value - trigger_close) / trigger_close * 100, 4) if trigger_close else 0
        base[f"close_{horizon}d"] = round(close_value, 4)
        base[f"return_{horizon}d_pct"] = return_pct
        base[f"result_{horizon}d"] = _result_from_return(return_pct, direction)
        has_any_result = True
    base["data_status"] = "ok" if has_any_result else "觀察期間不足"
    return base


def build_alert_effectiveness(
    history: pd.DataFrame | None = None,
    *,
    write_cache: bool = True,
    max_rows: int = 120,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    source = read_alert_history() if history is None else history.copy()
    if source is None or source.empty:
        detail = _empty_detail()
        return detail, {"status": "empty", "row_count": 0, "message": "尚無提醒紀錄。"}
    if max_rows and len(source) > max_rows:
        work = source.copy()
        work["_created_dt"] = pd.to_datetime(work.get("created_at"), errors="coerce")
        source = work.sort_values("_created_dt", ascending=False).head(max_rows).drop(columns=["_created_dt"], errors="ignore")
    price_cache: dict[str, pd.DataFrame] = {}
    rows = [_evaluate_stock_alert(row, price_cache=price_cache) for _, row in source.fillna("").iterrows()]
    detail = pd.DataFrame(rows, columns=ALERT_EFFECTIVENESS_COLUMNS).fillna("")
    if write_cache:
        save_csv_safe(detail, alert_effectiveness_path())
    ok_count = int((detail["data_status"].astype(str) == "ok").sum()) if not detail.empty else 0
    status = "ok" if ok_count == len(detail) else "partial" if len(detail) else "empty"
    return detail, {"status": status, "row_count": int(len(detail)), "evaluated_count": ok_count}


def summarize_alert_effectiveness(data: pd.DataFrame | None = None) -> pd.DataFrame:
    detail = read_alert_effectiveness() if data is None else data.copy()
    if detail is None or detail.empty:
        return _empty_summary()
    work = detail.copy().fillna("")
    rows: list[dict[str, Any]] = []
    for alert_type, group in work.groupby("alert_type", dropna=False):
        evaluated = group[group["data_status"].astype(str) == "ok"].copy()
        row: dict[str, Any] = {
            "alert_type": str(alert_type or "未分類"),
            "event_count": int(len(group)),
            "evaluated_count": int(len(evaluated)),
            "avg_1d_pct": "",
            "avg_3d_pct": "",
            "avg_5d_pct": "",
            "win_rate_3d_pct": "",
            "signal_quality": "資料不足",
        }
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
        rows.append(row)
    result = pd.DataFrame(rows, columns=SUMMARY_COLUMNS).fillna("")
    if result.empty:
        return _empty_summary()
    result["_sort_count"] = pd.to_numeric(result["evaluated_count"], errors="coerce").fillna(0)
    result = result.sort_values(["_sort_count", "event_count"], ascending=[False, False]).drop(columns=["_sort_count"])
    return result.reset_index(drop=True)


def _topic_from_theme_stock_id(value: Any) -> str:
    text = str(value or "").strip()
    if text.upper().startswith("THEME:"):
        return text.split(":", 1)[1].strip()
    return text


def _theme_signal_quality(alert_type: str, win_rate: float, avg_3d: float, status: str = "") -> str:
    if status and status != "ok":
        return "資料不足"
    if pd.isna(win_rate):
        return "資料不足"
    direction = _signal_direction(alert_type, "")
    if direction == "down":
        if win_rate >= 60 or avg_3d < -1:
            return "相對有效"
        if win_rate <= 40 or avg_3d > 1:
            return "雜訊偏高"
    else:
        if win_rate >= 60 or avg_3d > 1:
            return "相對有效"
        if win_rate <= 40 or avg_3d < -1:
            return "雜訊偏高"
    return "中性觀察"


def summarize_theme_chip_alert_effectiveness(
    *,
    alerts: pd.DataFrame | None = None,
    theme_backtest: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """用族群回測檢討 THEME: 主題籌碼提醒的有效性。"""

    detail = read_alert_effectiveness() if alerts is None else alerts.copy()
    if detail is None or detail.empty:
        return pd.DataFrame(columns=THEME_CHIP_EFFECTIVENESS_COLUMNS)
    work = detail.fillna("").copy()
    if "alert_type" not in work.columns or "stock_id" not in work.columns:
        return pd.DataFrame(columns=THEME_CHIP_EFFECTIVENESS_COLUMNS)
    theme_alerts = work[
        work["alert_type"].astype(str).isin(THEME_CHIP_ALERT_TYPES)
        & work["stock_id"].astype(str).str.upper().str.startswith("THEME:")
    ].copy()
    if theme_alerts.empty:
        return pd.DataFrame(columns=THEME_CHIP_EFFECTIVENESS_COLUMNS)
    theme_alerts["topic"] = theme_alerts["stock_id"].map(_topic_from_theme_stock_id)

    if theme_backtest is None:
        try:
            from modules.theme_backtest import read_theme_backtest, summarize_theme_backtest

            theme_summary = summarize_theme_backtest(read_theme_backtest())
        except Exception:
            theme_summary = pd.DataFrame()
    else:
        theme_summary = theme_backtest.copy()
    if theme_summary is None:
        theme_summary = pd.DataFrame()
    theme_summary = theme_summary.fillna("")
    if "topic" not in theme_summary.columns and "theme_group" in theme_summary.columns:
        theme_summary["topic"] = theme_summary["theme_group"]

    rows: list[dict[str, Any]] = []
    for (topic, alert_type), group in theme_alerts.groupby(["topic", "alert_type"], dropna=False):
        match = theme_summary[theme_summary.get("topic", pd.Series(dtype=str)).astype(str) == str(topic)] if not theme_summary.empty else pd.DataFrame()
        source = match.iloc[0] if not match.empty else pd.Series(dtype=object)
        avg_1d = pd.to_numeric(source.get("avg_1d_pct", ""), errors="coerce")
        avg_3d = pd.to_numeric(source.get("avg_3d_pct", ""), errors="coerce")
        avg_5d = pd.to_numeric(source.get("avg_5d_pct", ""), errors="coerce")
        win_rate = pd.to_numeric(source.get("win_rate_3d_pct", ""), errors="coerce")
        status = str(source.get("status", "") or "")
        quality = _theme_signal_quality(str(alert_type), float(win_rate) if pd.notna(win_rate) else float("nan"), float(avg_3d) if pd.notna(avg_3d) else 0.0, status=status)
        if quality == "相對有效":
            next_action = "保留提醒條件，可納入今日任務。"
        elif quality == "雜訊偏高":
            next_action = "降低提醒權重，避免雜訊推播。"
        else:
            next_action = "累積更多族群回測樣本後再調整。"
        rows.append(
            {
                "topic": str(topic or "未分類"),
                "alert_type": str(alert_type or "未分類"),
                "alert_count": int(len(group)),
                "theme_event_count": int(pd.to_numeric(source.get("event_count", 0), errors="coerce") or 0) if not source.empty else 0,
                "stock_count": int(pd.to_numeric(source.get("stock_count", 0), errors="coerce") or 0) if not source.empty else 0,
                "avg_1d_pct": round(float(avg_1d), 4) if pd.notna(avg_1d) else "",
                "avg_3d_pct": round(float(avg_3d), 4) if pd.notna(avg_3d) else "",
                "avg_5d_pct": round(float(avg_5d), 4) if pd.notna(avg_5d) else "",
                "win_rate_3d_pct": round(float(win_rate), 2) if pd.notna(win_rate) else "",
                "signal_quality": quality,
                "next_action": next_action,
            }
        )
    result = pd.DataFrame(rows, columns=THEME_CHIP_EFFECTIVENESS_COLUMNS).fillna("")
    if result.empty:
        return pd.DataFrame(columns=THEME_CHIP_EFFECTIVENESS_COLUMNS)
    result["_sort"] = pd.to_numeric(result["alert_count"], errors="coerce").fillna(0)
    return result.sort_values(["_sort", "win_rate_3d_pct"], ascending=[False, False]).drop(columns=["_sort"]).reset_index(drop=True)


def format_alert_effectiveness_reply(summary: pd.DataFrame | list[dict[str, Any]] | None = None, limit: int = 6) -> str:
    data = pd.DataFrame(summary or []) if not isinstance(summary, pd.DataFrame) else summary.copy()
    if data.empty:
        data = summarize_alert_effectiveness()
    lines = ["【提醒成效檢討】"]
    if data.empty:
        lines.append("目前沒有足夠提醒紀錄可檢討。")
        lines.append("提醒：以上是研究輔助，不構成投資建議。")
        return "\n".join(lines)
    for _, row in data.fillna("").head(limit).iterrows():
        lines.append(
            f"- {row.get('alert_type', '未分類')}：樣本 {row.get('evaluated_count', 0)}/{row.get('event_count', 0)}｜"
            f"1/3/5日 {_fmt_pct(row.get('avg_1d_pct'))} / {_fmt_pct(row.get('avg_3d_pct'))} / {_fmt_pct(row.get('avg_5d_pct'))}｜"
            f"3日命中率 {_fmt_rate(row.get('win_rate_3d_pct'))}｜{row.get('signal_quality', '資料不足')}"
        )
    lines.append("提醒：樣本不足時只作檢討參考，不構成投資建議。")
    return "\n".join(lines)
