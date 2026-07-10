from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from modules.buy_zone_quality import row_has_news_risk
from modules.data_loader import get_data_path, read_csv_safe


GATE_CACHE = "win_rate_gate_cache.csv"
GATE_REVIEW_CACHE = "win_rate_gate_review.csv"

GATE_COLUMNS = [
    "stock_id",
    "stock_name",
    "win_rate_grade",
    "gate_status",
    "pass_level",
    "win_rate_gate_score",
    "block_reasons",
    "boost_reasons",
]


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text if text else default


def _price_number(value: Any) -> float:
    import re

    text = str(value or "").replace(",", "")
    match = re.search(r"[0-9]+(?:\.[0-9]+)?", text)
    return _num(match.group(0)) if match else 0.0


def _join(items: list[str]) -> str:
    return "；".join(dict.fromkeys([item for item in items if str(item or "").strip()]))


def _grade(score: float) -> str:
    if score >= 20:
        return "A"
    if score >= 10:
        return "B"
    if score >= 0:
        return "C"
    return "D"


def _matching_effectiveness(row: dict[str, Any], effectiveness: pd.DataFrame | None) -> dict[str, Any]:
    if effectiveness is None:
        try:
            from modules.watchlist_recommendation_effectiveness import read_recommendation_effectiveness

            effectiveness = read_recommendation_effectiveness()
        except Exception:
            effectiveness = pd.DataFrame()
    if effectiveness is None or effectiveness.empty:
        return {"status": "empty", "evaluated_count": 0, "sample_status": "資料不足"}

    work = effectiveness.copy().fillna("")
    if "evaluated_count" in work.columns:
        summary = work.copy()
    else:
        summary = _summarize_effectiveness_detail(work)
    if summary.empty:
        return {"status": "empty", "evaluated_count": 0, "sample_status": "資料不足"}

    candidates = summary.copy()
    for column in ["price_bucket", "recommendation_type", "theme_group", "quality_label", "red_light_category"]:
        value = _text(row.get(column))
        if value and column in candidates.columns:
            narrowed = candidates[candidates[column].astype(str).eq(value)]
            if not narrowed.empty:
                candidates = narrowed
    if candidates.empty:
        candidates = summary.copy()

    for column in ["evaluated_count", "win_rate_3d_pct", "avg_3d_pct"]:
        if column not in candidates.columns:
            candidates[column] = 0
        candidates[column] = pd.to_numeric(candidates[column], errors="coerce").fillna(0)
    candidates = candidates.sort_values(["evaluated_count", "win_rate_3d_pct", "avg_3d_pct"], ascending=[False, False, False])
    best = candidates.iloc[0].to_dict()
    evaluated = int(_num(best.get("evaluated_count"), 0))
    if evaluated < 5:
        best["sample_status"] = "樣本不足" if evaluated else "資料不足"
    else:
        best["sample_status"] = "ok"
    best["status"] = "ok"
    return best


def _summarize_effectiveness_detail(detail: pd.DataFrame) -> pd.DataFrame:
    if detail is None or detail.empty:
        return pd.DataFrame()
    work = detail.copy().fillna("")
    dims = [column for column in ["price_bucket", "recommendation_type", "theme_group", "quality_label", "red_light_category"] if column in work.columns]
    if not dims:
        return pd.DataFrame()
    rows: list[dict[str, Any]] = []
    for keys, group in work.groupby(dims, dropna=False):
        values = keys if isinstance(keys, tuple) else (keys,)
        row = {column: value for column, value in zip(dims, values)}
        ok = group[group.get("data_status", pd.Series(["ok"] * len(group), index=group.index)).astype(str).isin(["ok", ""])]
        valid = ok[ok.get("result_3d", pd.Series(dtype=str)).astype(str).isin(["命中", "未命中"])]
        evaluated = len(valid)
        row["evaluated_count"] = evaluated
        row["event_count"] = len(group)
        row["win_rate_3d_pct"] = round(float(valid["result_3d"].astype(str).eq("命中").mean() * 100), 2) if evaluated else 0.0
        for column in ["return_1d_pct", "return_3d_pct", "return_5d_pct"]:
            values_num = pd.to_numeric(ok.get(column, pd.Series(dtype=float)), errors="coerce").dropna()
            row[column.replace("return_", "avg_")] = round(float(values_num.mean()), 4) if not values_num.empty else 0.0
        rows.append(row)
    return pd.DataFrame(rows)


def _major_holder_signal(history: pd.DataFrame | None) -> tuple[float, list[str], list[str]]:
    if history is None or history.empty:
        return 0.0, [], ["400 張大戶資料不足"]
    work = history.copy()
    if "date" in work.columns:
        work["date_dt"] = pd.to_datetime(work["date"], errors="coerce")
        work = work.sort_values("date_dt")
    change_col = "holders_400_lot_change" if "holders_400_lot_change" in work.columns else ""
    if not change_col:
        return 0.0, [], ["400 張大戶缺少增減欄位"]
    changes = pd.to_numeric(work[change_col], errors="coerce").dropna().tail(3)
    if changes.empty:
        return 0.0, [], ["400 張大戶增減資料不足"]
    if len(changes) >= 3 and (changes > 0).all():
        return 10.0, ["400 張大戶連續增加"], []
    if len(changes) >= 3 and (changes < 0).all():
        return -10.0, [], ["400 張大戶連續減少"]
    latest = float(changes.iloc[-1])
    if latest > 0:
        return 5.0, ["400 張大戶近一期增加"], []
    if latest < 0:
        return -5.0, [], ["400 張大戶近一期減少"]
    return 0.0, [], []


def build_win_rate_gate(
    row: pd.Series | dict[str, Any],
    effectiveness: pd.DataFrame | None = None,
    trade_review: pd.DataFrame | None = None,
    major_holder_history: pd.DataFrame | None = None,
) -> dict[str, Any]:
    payload = row.to_dict() if isinstance(row, pd.Series) else dict(row or {})
    score = 0.0
    block_reasons: list[str] = []
    boost_reasons: list[str] = []

    quality = _text(payload.get("quality_label"), "資料不足")
    risk_light = _text(payload.get("risk_light"), "黃燈")
    chip_light = _text(payload.get("chip_signal_light"), "黃燈")
    red_category = _text(payload.get("red_light_category"))
    chase_heat = _text(payload.get("chase_heat"))

    if quality == "量價轉強":
        score += 8
        boost_reasons.append("買進區命中品質為量價轉強")
    elif quality == "剛進買進區":
        score += 5
        boost_reasons.append("價格剛進買進區")
    elif quality in {"追價過熱", "超出買進區"}:
        score -= 12
        block_reasons.append("追價風險偏高")
    elif quality == "新聞風險未解除":
        score -= 18
        block_reasons.append("新聞風險未解除")
    elif quality == "接近停損":
        score -= 8
        block_reasons.append("接近停損")

    if risk_light == "綠燈":
        score += 8
        boost_reasons.append("風險燈號為綠燈")
    elif risk_light == "紅燈":
        score -= 16
        block_reasons.append(red_category or "紅燈風險")

    if chip_light == "綠燈":
        score += 7
        boost_reasons.append("籌碼燈號偏多")
    elif chip_light == "紅燈":
        score -= 14
        block_reasons.append("籌碼燈號偏弱")

    if row_has_news_risk(payload):
        score -= 16
        block_reasons.append("重大新聞或風險字樣待確認")
    if chase_heat == "追價過熱":
        score -= 10
        block_reasons.append("追價過熱")

    current_price = _num(payload.get("current_price", payload.get("latest_price", payload.get("close", 0))))
    stop_loss = _price_number(payload.get("stop_loss_zone") or payload.get("short_stop") or payload.get("swing_stop"))
    stop_gap_pct = (current_price - stop_loss) / current_price * 100 if current_price > 0 and stop_loss > 0 else 999
    if stop_gap_pct <= 1.5:
        score -= 14
        block_reasons.append("停損距離過近")
    elif stop_gap_pct <= 3:
        score -= 8
        block_reasons.append("停損距離偏近")
    elif 3 < stop_gap_pct <= 10:
        score += 4
        boost_reasons.append("停損距離可規劃")

    holder_delta, holder_boosts, holder_blocks = _major_holder_signal(major_holder_history)
    score += holder_delta
    boost_reasons.extend(holder_boosts)
    block_reasons.extend(holder_blocks if holder_delta < 0 else [])

    eff = _matching_effectiveness(payload, effectiveness)
    sample_status = eff.get("sample_status", "資料不足")
    evaluated = int(_num(eff.get("evaluated_count"), 0))
    win_rate_3d = _num(eff.get("win_rate_3d_pct"), 0)
    avg_3d = _num(eff.get("avg_3d_pct"), 0)
    if sample_status == "ok":
        if win_rate_3d >= 60 or avg_3d > 1:
            score += 10
            boost_reasons.append(f"推薦回測相對有效：3日勝率 {win_rate_3d:.1f}%")
        elif win_rate_3d <= 40 or avg_3d < -1:
            score -= 12
            block_reasons.append(f"推薦回測雜訊偏高：3日勝率 {win_rate_3d:.1f}%")
    else:
        block_reasons.append(f"勝率樣本不足：{evaluated} 筆")

    if trade_review is not None and not trade_review.empty:
        matched = trade_review.copy().fillna("")
        stock_id = _text(payload.get("stock_id"))
        if stock_id and "stock_id" in matched.columns:
            matched = matched[matched["stock_id"].astype(str).eq(stock_id)]
        bad = matched.get("followup_status", pd.Series(dtype=str)).astype(str).str.contains("跌破停損|待追蹤", na=False).sum()
        good = matched.get("followup_status", pd.Series(dtype=str)).astype(str).str.contains("達停利", na=False).sum()
        if good > bad and good:
            score += 5
            boost_reasons.append("歷史交易檢討偏正向")
        elif bad > good and bad:
            score -= 5
            block_reasons.append("歷史交易檢討偏弱")

    score = max(-30.0, min(30.0, round(score, 2)))
    hard_block = any(word in _join(block_reasons) for word in ["新聞", "追價", "停損距離過近"])
    red_block = risk_light == "紅燈" or bool(red_category)
    sample_insufficient = sample_status != "ok"
    if score <= -24 or ("停損距離過近" in block_reasons and red_block):
        gate_status = "排除"
        pass_level = "blocked"
    elif hard_block or red_block or score < 0:
        gate_status = "只進報告"
        pass_level = "report"
    elif sample_insufficient:
        gate_status = "等待確認"
        pass_level = "watch"
    else:
        gate_status = "可提醒" if score >= 12 else "等待確認"
        pass_level = "push" if gate_status == "可提醒" else "watch"

    return {
        "stock_id": _text(payload.get("stock_id")),
        "stock_name": _text(payload.get("stock_name")),
        "win_rate_grade": _grade(score),
        "gate_status": gate_status,
        "pass_level": pass_level,
        "win_rate_gate_score": score,
        "block_reasons": block_reasons,
        "boost_reasons": boost_reasons,
        "block_reason_text": _join(block_reasons) or "無明確阻擋原因",
        "boost_reason_text": _join(boost_reasons) or "尚無明確加分原因",
        "effectiveness_evaluated_count": evaluated,
        "effectiveness_win_rate_3d_pct": round(win_rate_3d, 2),
        "effectiveness_avg_3d_pct": round(avg_3d, 4),
        "sample_status": sample_status,
    }


def apply_win_rate_gate_to_recommendations(
    rows: pd.DataFrame | list[dict[str, Any]] | None,
    effectiveness: pd.DataFrame | None = None,
    trade_review: pd.DataFrame | None = None,
    write_cache: bool = False,
) -> pd.DataFrame:
    data = pd.DataFrame(rows or []) if not isinstance(rows, pd.DataFrame) else rows.copy()
    if data.empty:
        return pd.DataFrame(columns=[*GATE_COLUMNS, "win_rate_adjusted_score"])
    gate_rows: list[dict[str, Any]] = []
    for _, row in data.fillna("").iterrows():
        gate = build_win_rate_gate(row, effectiveness=effectiveness, trade_review=trade_review)
        base = row.to_dict()
        adjusted = _num(base.get("adjusted_score", base.get("ai_score", 0)))
        base.update(
            {
                **gate,
                "block_reasons": gate.get("block_reason_text", ""),
                "boost_reasons": gate.get("boost_reason_text", ""),
                "win_rate_adjusted_score": max(0, min(100, round(adjusted + _num(gate.get("win_rate_gate_score")), 2))),
            }
        )
        gate_rows.append(base)
    result = pd.DataFrame(gate_rows).fillna("")
    if write_cache:
        path = get_data_path(GATE_CACHE)
        path.parent.mkdir(parents=True, exist_ok=True)
        result.to_csv(path, index=False, encoding="utf-8-sig")
    return result


def build_win_rate_gate_review(
    recommendations: pd.DataFrame | None = None,
    effectiveness: pd.DataFrame | None = None,
    trade_review: pd.DataFrame | None = None,
    *,
    write_cache: bool = True,
) -> pd.DataFrame:
    source = recommendations
    if source is None:
        source = read_csv_safe(get_data_path("watchlist_recommendation_history.csv"))
    if source is None or source.empty:
        return pd.DataFrame(columns=[*GATE_COLUMNS, "review_note", "generated_at"])
    gated = apply_win_rate_gate_to_recommendations(source, effectiveness=effectiveness, trade_review=trade_review, write_cache=False)
    if gated.empty:
        return gated
    gated["review_note"] = gated.apply(
        lambda row: "降低權重或只進報告" if row.get("pass_level") in {"report", "blocked"} else "保留候選，持續累積樣本",
        axis=1,
    )
    gated["generated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    columns = [column for column in [*GATE_COLUMNS, "win_rate_adjusted_score", "review_note", "generated_at"] if column in gated.columns]
    result = gated[columns].copy()
    if write_cache:
        path = get_data_path(GATE_REVIEW_CACHE)
        path.parent.mkdir(parents=True, exist_ok=True)
        result.to_csv(path, index=False, encoding="utf-8-sig")
    return result


def read_win_rate_gate_cache() -> pd.DataFrame:
    return read_csv_safe(get_data_path(GATE_CACHE))
