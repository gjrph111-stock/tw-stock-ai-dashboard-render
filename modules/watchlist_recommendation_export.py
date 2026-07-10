from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from modules.data_loader import get_data_path, save_csv_safe
from modules.recommendation_chip_dashboard import chip_adjustment_suggestions
from modules.recommendation_weighting import build_recommendation_weight_adjustments
from modules.recommendation_trade_review import build_recommendation_trade_review
from modules.watchlist_recommendation_effectiveness import summarize_watchlist_recommendation_effectiveness
from modules.watchlist_recommendations import build_daily_recommendation_buckets, format_daily_recommendation_reply, recommendation_rows_for_ui
from modules.win_rate_gate import build_win_rate_gate_review


def recommendation_export_dir() -> Path:
    return get_data_path("recommendation_exports")


def _safe_stamp(value: Any) -> str:
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        parsed = pd.Timestamp.now()
    return parsed.strftime("%Y%m%d_%H%M")


def export_daily_recommendations(
    payload: dict[str, Any] | None = None,
    *,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """將每日推薦匯出為 Markdown 與 CSV，方便事後檢討。"""

    source = payload or build_daily_recommendation_buckets(limit=3)
    folder = Path(output_dir or recommendation_export_dir())
    folder.mkdir(parents=True, exist_ok=True)
    stamp = _safe_stamp(source.get("generated_at") or datetime.now())

    markdown_path = folder / f"daily_recommendations_{stamp}.md"
    csv_path = folder / f"daily_recommendations_{stamp}.csv"
    review_markdown_path = folder / f"daily_recommendations_review_{stamp}.md"
    latest_markdown_path = folder / "latest_daily_recommendations.md"
    latest_csv_path = folder / "latest_daily_recommendations.csv"
    latest_review_markdown_path = folder / "latest_daily_recommendations_review.md"

    markdown_text = format_daily_recommendation_reply(source, limit=3)
    rows = pd.DataFrame(recommendation_rows_for_ui(limit=3) if payload is None else _rows_from_payload(source))
    review_text = _build_review_markdown(source, rows)

    markdown_path.write_text(markdown_text, encoding="utf-8")
    review_markdown_path.write_text(review_text, encoding="utf-8")
    latest_markdown_path.write_text(markdown_text, encoding="utf-8")
    latest_review_markdown_path.write_text(review_text, encoding="utf-8")
    save_csv_safe(rows, csv_path)
    save_csv_safe(rows, latest_csv_path)

    return {
        "status": "ok" if source.get("status") == "ok" else source.get("status", "empty"),
        "generated_at": source.get("generated_at", ""),
        "exported_count": int(len(rows)),
        "markdown_path": str(markdown_path),
        "csv_path": str(csv_path),
        "review_markdown_path": str(review_markdown_path),
        "latest_markdown_path": str(latest_markdown_path),
        "latest_csv_path": str(latest_csv_path),
        "latest_review_markdown_path": str(latest_review_markdown_path),
    }


def _rows_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for price_bucket, bucket in (payload.get("buckets") or {}).items():
        for recommendation_type, group_key in [("AI分數最高", "top_ai"), ("進入買入區", "reached_buy")]:
            for item in bucket.get(group_key, []) or []:
                rows.append({"price_bucket": price_bucket, "recommendation_type": recommendation_type, **item})
    return rows


def _fmt_pct(value: Any) -> str:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return "--"
    return f"{float(number):+.2f}%"


def _build_review_markdown(payload: dict[str, Any], rows: pd.DataFrame) -> str:
    generated_at = payload.get("generated_at", "資料不足")
    summary = summarize_watchlist_recommendation_effectiveness()
    weights = build_recommendation_weight_adjustments(write_cache=False)
    lines = [
        "# 每日推薦檢討報告",
        "",
        f"- 產生時間：{generated_at}",
        f"- 匯出筆數：{len(rows)}",
        "- 用途：追蹤每日推薦後 1 / 3 / 5 日表現，作為後續調權與檢討，不構成投資建議。",
        "",
        "## 當日推薦摘要",
    ]
    if rows.empty:
        lines.append("目前沒有可匯出的推薦資料。")
    else:
        for _, row in rows.fillna("").iterrows():
            lines.append(
                f"- {row.get('price_bucket', '未分類')} / {row.get('recommendation_type', '未分類')}："
                f"{row.get('stock_id', '')} {row.get('stock_name', '')}｜"
                f"AI {row.get('ai_score', '--')}｜調整後 {row.get('adjusted_score', row.get('ai_score', '--'))}｜"
                f"燈號 {row.get('risk_light', '資料不足')}｜品質 {row.get('quality_label', '資料不足')}｜"
                f"籌碼 {row.get('chip_signal_light', '資料不足')}/{row.get('chip_signal_label', '資料不足')}"
            )
    lines.extend(["", "## 本日加權 / 降權原因"])
    if rows.empty:
        lines.append("目前沒有可檢討的當日推薦加權資料。")
    else:
        for _, row in rows.fillna("").iterrows():
            reason = str(row.get("adjustment_reason", "") or "調整原因：未觸發額外加權。")
            major_holder_adj = pd.to_numeric(row.get("major_holder_score_adjustment", 0), errors="coerce")
            chip_adj = pd.to_numeric(row.get("chip_signal_score_adjustment", 0), errors="coerce")
            chip_backtest_adj = pd.to_numeric(row.get("chip_backtest_score_adjustment", 0), errors="coerce")
            major_holder_adj = 0 if pd.isna(major_holder_adj) else float(major_holder_adj)
            chip_adj = 0 if pd.isna(chip_adj) else float(chip_adj)
            chip_backtest_adj = 0 if pd.isna(chip_backtest_adj) else float(chip_backtest_adj)
            lines.append(
                f"- {row.get('stock_id', '')} {row.get('stock_name', '')}｜"
                f"原始 AI {row.get('ai_score', '--')} → 調整後 {row.get('adjusted_score', row.get('ai_score', '--'))}｜"
                f"大戶 {major_holder_adj:+.1f} / 籌碼 {chip_adj:+.1f} / 回測 {chip_backtest_adj:+.1f}｜"
                f"調整原因：{reason}"
            )
    lines.extend(["", "## 1 / 3 / 5 日成效"])
    if summary.empty:
        lines.append("目前沒有足夠推薦後價格資料可檢討。")
    else:
        for _, row in summary.fillna("").iterrows():
            lines.append(
                f"- {row.get('price_bucket', '未分類')} / {row.get('recommendation_type', '未分類')}："
                f"樣本 {row.get('evaluated_count', 0)}/{row.get('event_count', 0)}｜"
                f"1/3/5日 {_fmt_pct(row.get('avg_1d_pct'))} / {_fmt_pct(row.get('avg_3d_pct'))} / {_fmt_pct(row.get('avg_5d_pct'))}｜"
                f"3日命中率 {row.get('win_rate_3d_pct', '--')}%｜{row.get('signal_quality', '資料不足')}｜"
                f"籌碼 {row.get('chip_signal_light', '資料不足')}/{row.get('chip_signal_label', '資料不足')}"
            )
    lines.extend(["", "## 下次調權摘要"])
    adjustments = weights.get("adjustments", {}) if isinstance(weights, dict) else {}
    if not adjustments:
        lines.append("目前沒有足夠樣本可調權。")
    else:
        for key, item in list(adjustments.items())[:12]:
            lines.append(
                f"- {key}：調整 {item.get('score_adjustment', 0):+} 分｜"
                f"樣本 {item.get('evaluated_count', 0)}｜3日命中率 {item.get('win_rate_3d_pct', 0)}%｜"
                f"{item.get('signal_quality', '資料不足')}"
            )
    lines.extend(["", "## 籌碼燈號調整建議"])
    lines.extend(f"- {item}" for item in chip_adjustment_suggestions())
    lines.extend(["", "## 勝率守門檢討"])
    gate_review = build_win_rate_gate_review(recommendations=rows, write_cache=True)
    if gate_review.empty:
        lines.append("目前沒有足夠資料建立勝率守門檢討。")
    else:
        for _, row in gate_review.head(12).fillna("").iterrows():
            lines.append(
                f"- {row.get('stock_id', '')} {row.get('stock_name', '')}｜"
                f"{row.get('gate_status', '資料不足')} / 等級 {row.get('win_rate_grade', 'C')}｜"
                f"分數 {row.get('win_rate_gate_score', 0)}｜"
                f"阻擋：{row.get('block_reasons', '資料不足')}｜"
                f"加分：{row.get('boost_reasons', '資料不足')}｜"
                f"{row.get('review_note', '')}"
            )
    lines.extend(["", "## 推薦與實際交易檢討"])
    trade_review = build_recommendation_trade_review()
    trade_rows = trade_review.get("rows")
    lines.append(trade_review.get("message", "推薦與交易紀錄資料不足。"))
    if isinstance(trade_rows, pd.DataFrame) and not trade_rows.empty:
        for _, row in trade_rows.tail(12).fillna("").iterrows():
            lines.append(
                f"- {row.get('generated_date', '')}｜{row.get('stock_id', '')} {row.get('stock_name', '')}｜"
                f"{row.get('recommendation_type', '')}｜{row.get('trade_status', '資料不足')}｜"
                f"首次交易 {row.get('first_trade_date', '無')} {row.get('first_trade_price', '')}｜"
                f"追蹤 {row.get('followup_status', '未進場')} {row.get('followup_note', '')}"
            )
    lines.extend(["", "提醒：以上是研究輔助，不構成投資建議。"])
    return "\n".join(lines)


def format_recommendation_export_reply(result: dict[str, Any]) -> str:
    if not result or result.get("status") in {"empty", "資料不足"}:
        return "【每日推薦匯出】資料不足，請先補齊觀察排行快取。"
    return "\n".join(
        [
            "【每日推薦匯出】",
            f"匯出筆數：{result.get('exported_count', 0)}",
            f"Markdown：{result.get('markdown_path', '資料不足')}",
            f"CSV：{result.get('csv_path', '資料不足')}",
            f"檢討報告：{result.get('review_markdown_path', '資料不足')}",
            "提醒：匯出檔只包含觀察名單推薦資料，不包含券商持股、成本、股數或損益。",
        ]
    )
