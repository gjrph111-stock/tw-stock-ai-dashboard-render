from __future__ import annotations

import contextlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from modules.asset_classifier import classify_asset, is_savings_asset
from modules.alert_effectiveness import build_alert_effectiveness, format_alert_effectiveness_reply, read_alert_effectiveness, summarize_alert_effectiveness
from modules.data_health import build_data_health_report
from modules.data_loader import get_data_path, read_csv_safe
from modules.data_source_compare import build_data_source_comparison
from modules.decision_center import build_watchlist_daily_tasks, inspect_watchlist_cache_completeness, read_watchlist_rank_cache
from modules.financial_metrics import financial_summary_for_stock
from modules.finmind_client import finmind_status
from modules.finmind_derivatives import read_derivatives_summary, summarize_derivatives
from modules.full_market_sync import coverage_summary, read_full_market_coverage, read_full_market_profiles
from modules.market_radar import build_market_radar_snapshot, read_market_radar_snapshot, summarize_market_radar
from modules.news_analyzer import read_news_impact_events
from modules.news_rotation_crosscheck import build_news_rotation_crosscheck
from modules.schedule_center import build_schedule_center_rows, summarize_schedule_center
from modules.theme_backtest import build_theme_backtest, format_theme_backtest_reply, read_theme_backtest, summarize_theme_backtest
from modules.theme_alerts import evaluate_theme_alerts, format_theme_alert_reply
from modules.today_task_settings import ordered_today_sections, read_today_task_settings
from modules.portfolio_risk import build_portfolio_risk_report
from modules.portfolio_ledger import read_trades
from modules.stock_analyzer import analyze_single_stock, build_operation_suggestion
from modules.trade_performance import build_trade_period_stats, calculate_trade_win_rate
from modules.recommendation_weighting import build_recommendation_weight_adjustments
from modules.watchlist_recommendations import build_daily_recommendation_buckets, format_daily_recommendation_reply
from modules.watchlist_recommendation_effectiveness import (
    append_recommendation_history,
    build_watchlist_recommendation_effectiveness,
    format_recommendation_effectiveness_reply,
    read_recommendation_effectiveness,
    summarize_watchlist_recommendation_effectiveness,
)
from modules.watchlist_recommendation_export import export_daily_recommendations, format_recommendation_export_reply
from modules.watchlist_ranker import rank_watchlist_stock
from modules.win_rate_gate import build_win_rate_gate_review
from modules.win_rate_strategy_simulator import build_win_rate_strategy_simulation, format_win_rate_strategy_simulation_reply


@contextlib.contextmanager
def _quiet_summary_price_source():
    original = os.getenv("PRICE_DATA_SOURCE")
    os.environ["PRICE_DATA_SOURCE"] = "yfinance"
    try:
        yield
    finally:
        if original is None:
            os.environ.pop("PRICE_DATA_SOURCE", None)
        else:
            os.environ["PRICE_DATA_SOURCE"] = original


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _fmt_money(value: Any) -> str:
    return f"{_num(value):,.0f}"


def _fmt_price(value: Any) -> str:
    number = _num(value)
    return f"{number:,.2f}" if number else "--"


def _fmt_pct(value: Any) -> str:
    return f"{_num(value):.1f}%"


def _fmt_optional_pct_value(value: Any) -> str:
    text = str(value if value is not None else "").strip()
    if not text:
        return "--"
    number = pd.to_numeric(text, errors="coerce")
    if pd.isna(number):
        return "--"
    return f"{float(number):.2f}%"


def _safe_text(value: Any, default: str = "資料不足") -> str:
    text = str(value or "").strip()
    return text if text else default


def _plain_status(value: Any) -> str:
    text = str(value or "").strip()
    for token in ["👀", "⚠️", "✅", "🚨", "📌", "📈", "🏦", "🔥", "📍", "💡"]:
        text = text.replace(token, "")
    return " ".join(text.split()) or "資料不足"


def get_assistant_tool_registry() -> list[dict[str, str]]:
    return [
        {
            "name": "DCF 估值輔助",
            "source": "YYJ-TW/YYJStock",
            "use_case": "借鏡二階段 EPS DCF 估值語言，加入資料日期、財報品質與三情境敏感度。",
            "status": "已導入概念；財報品質不足時保守降級，不複製外部程式碼。",
        },
        {
            "name": "OHLC 資料品質檢查",
            "source": "HKUDS/Vibe-Trading",
            "use_case": "借鏡資料邊界檢查，加入 high/low/open/close 邏輯檢查與首頁資料健康提醒。",
            "status": "已導入概念；不安裝大型框架。",
        },
        {
            "name": "多角色研究摘要",
            "source": "TauricResearch/TradingAgents",
            "use_case": "借鏡基本面、技術面、新聞、風控分工，轉成觀察名單研究摘要。",
            "status": "已導入概念；不導入多代理框架。",
        },
        {
            "name": "決策檢查清單",
            "source": "ZhuLinsen/daily_stock_analysis",
            "use_case": "借鏡決策看板、風險警報、買賣點與操作 checklist。",
            "status": "已導入概念；保留本機規則與 Telegram 工作流。",
        },
        {
            "name": "三大法人與均線策略語言",
            "source": "smalldan1022/Taiwan-Stocks",
            "use_case": "借鏡 K 線、均線與三大法人判讀語言。",
            "status": "只借鏡概念；不導入 MySQL 或爬蟲架構。",
        },
        {
            "name": "暫不導入",
            "source": "MiroFish / timesfm / autoresearch",
            "use_case": "MiroFish 授權與架構不適合；TimesFM 模型較重；autoresearch 偏 AI 訓練研究。",
            "status": "暫不加入主系統，避免增加維護風險。",
        },
    ]


def _read_watchlist(limit: int = 8) -> pd.DataFrame:
    data = read_csv_safe(get_data_path("watchlist.csv"))
    if data.empty or "stock_id" not in data.columns:
        return pd.DataFrame()
    if "stock_name" not in data.columns:
        data["stock_name"] = data["stock_id"]
    return data.drop_duplicates("stock_id").head(limit).fillna("")


def _read_watchlist_ranked(limit: int = 8) -> list[dict[str, Any]]:
    cache = read_watchlist_rank_cache()
    if cache.empty:
        return []
    data = cache.copy().fillna("")
    data = data[~data["error"].astype(str).str.strip().astype(bool)]
    if data.empty:
        return []
    data["_score"] = pd.to_numeric(data["readiness_score"], errors="coerce").fillna(pd.to_numeric(data["rank_score"], errors="coerce").fillna(0))
    data = data.sort_values("_score", ascending=False).head(limit)
    rows = []
    for _, row in data.iterrows():
        rows.append(
            {
                "stock_id": row.get("stock_id", ""),
                "stock_name": row.get("stock_name", ""),
                "status": row.get("buy_readiness_status", row.get("watch_status", "")),
                "score": row.get("readiness_score", row.get("rank_score", 0)),
                "reason": row.get("decision_funnel_status", row.get("watch_reason", "")),
                "missing": row.get("failed_checks", row.get("watch_missing", "")),
                "technical_score": row.get("technical_score", ""),
                "buy_zone": row.get("buy_price_zone", "資料不足"),
                "risk_reward": row.get("risk_reward_ratio", ""),
                "reward_status": row.get("reward_risk_status", "資料不足"),
                "entry_trigger": row.get("entry_trigger", row.get("next_step", "")),
                "avoid_reason": row.get("avoid_reason", row.get("failed_checks", "")),
                "rotation_status": row.get("rotation_status", "資料不足"),
                "candidate_expires_at": str(row.get("candidate_expires_at", ""))[:10],
                "research_checklist": row.get("research_checklist", ""),
                "research_role_summary": row.get("research_role_summary", ""),
                "review_task": row.get("review_task", row.get("next_step", "")),
                "next_step": row.get("review_task", row.get("next_step", "")),
            }
        )
    return rows


def _build_watchlist_focus(limit: int = 5) -> list[dict[str, Any]]:
    ranked_rows = _read_watchlist_ranked(limit=limit)
    if ranked_rows:
        return ranked_rows
    rows: list[dict[str, Any]] = []
    watchlist = _read_watchlist(limit=12)
    if watchlist.empty:
        return rows
    for _, item in watchlist.iterrows():
        stock_id = str(item.get("stock_id", "")).strip()
        if not stock_id:
            continue
        stock_name = str(item.get("stock_name", stock_id)).strip() or stock_id
        if is_savings_asset(stock_id, stock_name):
            continue
        result = analyze_single_stock(stock_id, stock_name, pd.DataFrame(), period="3mo")
        if "error" in result:
            rows.append(
                {
                    "stock_id": stock_id,
                    "stock_name": stock_name,
                    "status": "資料不足",
                    "score": 0,
                    "reason": result.get("error", "抓不到資料"),
                    "missing": "等待行情資料補齊",
                    "next_step": "先不要列入優先觀察。",
                }
            )
            continue
        rank = rank_watchlist_stock(result)
        status = rank.get("watch_status", "⚠️ 暫緩")
        next_step = "等量價與技術分同步確認。" if "等待" in status else "只做觀察，不直接追價。" if "暫緩" in status else "加入明日優先觀察，仍需設定買進後防守。"
        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": stock_name,
                "status": status,
                "score": rank.get("rank_score", 0),
                "reason": rank.get("watch_reason", ""),
                "missing": rank.get("watch_missing", ""),
                "technical_score": result.get("technical_score", ""),
                "buy_distance_pct": rank.get("buy_distance_pct", ""),
                "buy_zone": rank.get("buy_price_zone", "資料不足"),
                "risk_reward": rank.get("risk_reward_ratio", ""),
                "reward_status": rank.get("reward_risk_status", "資料不足"),
                "entry_trigger": rank.get("entry_trigger", ""),
                "avoid_reason": rank.get("avoid_reason", rank.get("watch_missing", "")),
                "research_checklist": rank.get("research_checklist", ""),
                "research_role_summary": rank.get("research_role_summary", ""),
                "next_step": next_step,
            }
        )
    return sorted(rows, key=lambda row: _num(row.get("score")), reverse=True)[:limit]


def _format_recommendations_with_technical(limit: int = 3) -> list[str]:
    return format_daily_recommendation_reply(build_daily_recommendation_buckets(limit=limit), limit=limit).splitlines()


def _build_trade_discipline() -> dict[str, Any]:
    trades = read_trades(init_from_holdings=False)
    win = calculate_trade_win_rate(trades, start_date="2026-04-01")
    period_cards = build_trade_period_stats(trades, start_date="2026-04-01")
    warnings: list[str] = []
    win_rate = _num(win.get("win_rate"))
    if win.get("valid_count", 0) == 0:
        warnings.append("有效已實現交易不足，先累積完整買賣配對。")
    elif win_rate < 50:
        warnings.append("已實現勝率低於 50%，下一步要減少非計畫交易。")
    if _num(win.get("profit_loss_ratio")) < 1 and win.get("valid_count", 0):
        warnings.append("盈虧比低於 1，需檢查停損太慢或停利太早。")
    for card in period_cards:
        status = str(card.get("status", ""))
        if any(token in status for token in ["過度", "集中", "偏弱", "需改善"]):
            warnings.append(f"{card.get('title')}：{status}")
    if not warnings:
        warnings.append("交易節奏暫無重大異常，維持進場前檢查清單。")
    return {
        "status": "需改善" if any("低於" in item or "過度" in item or "偏弱" in item for item in warnings) else "可追蹤",
        "win_rate": win.get("win_rate", 0),
        "profit_loss_ratio": win.get("profit_loss_ratio", 0),
        "valid_count": win.get("valid_count", 0),
        "warnings": warnings[:5],
        "period_cards": period_cards[:4],
    }


def _build_priority_actions(portfolio_risk: dict[str, Any], data_health: dict[str, Any], trade_discipline: dict[str, Any], watchlist_tasks: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    actions: list[dict[str, str]] = []
    for row in portfolio_risk.get("rows", []):
        if row.get("risk_status") in {"風控優先", "減碼觀察"}:
            actions.append(
                {
                    "title": f"{row.get('stock_name')} {row.get('stock_id')}",
                    "status": row.get("risk_status", "風控"),
                    "reason": row.get("action", ""),
                    "next_step": f"先看停損 {_fmt_price(row.get('stop_price'))}、占比 {_fmt_pct(row.get('value_ratio'))}，不要加碼。",
                }
            )
    for item in data_health.get("rows", []):
        if item.get("status") not in {"正常", "未授權"}:
            actions.append(
                {
                    "title": item.get("name", "資料健康"),
                    "status": item.get("status", "需確認"),
                    "reason": f"{item.get('freshness')}｜{item.get('detail')}",
                    "next_step": "先同步資料，再看策略結論。",
                }
            )
    if trade_discipline.get("status") == "需改善":
        actions.append(
            {
                "title": "交易紀律",
                "status": "需改善",
                "reason": "；".join(trade_discipline.get("warnings", [])[:2]),
                "next_step": "下一筆交易前先確認買進理由、停損價與出場條件。",
            }
        )
    for task in (watchlist_tasks or [])[:3]:
        actions.append(
            {
                "title": task.get("title", "觀察任務"),
                "status": task.get("status", "需確認"),
                "reason": task.get("reason", ""),
                "next_step": task.get("next_step", ""),
            }
        )
    if not actions:
        actions.append(
            {
                "title": "今日優先處理",
                "status": "無重大急件",
                "reason": "目前沒有明確持股風控或資料異常。",
                "next_step": "照原策略觀察，不因短線波動增加交易。",
            }
        )
    return actions[:6]


def _build_risk_alerts(portfolio_risk: dict[str, Any]) -> list[dict[str, Any]]:
    alerts = []
    for row in portfolio_risk.get("rows", []):
        if row.get("risk_status") in {"風控優先", "減碼觀察"}:
            financial = financial_summary_for_stock(row.get("stock_id", ""))
            alerts.append(
                {
                    "stock_id": row.get("stock_id", ""),
                    "stock_name": row.get("stock_name", ""),
                    "status": row.get("risk_status", ""),
                    "short_term": f"距停損 {_fmt_pct(row.get('stop_gap_pct'))}，現價 {_fmt_price(row.get('current_price'))}",
                    "mid_term": f"部位占比 {_fmt_pct(row.get('value_ratio'))}，未實現損益 {_fmt_money(row.get('pnl'))}",
                    "long_term": financial.get("status", "資料不足"),
                    "action": row.get("action", ""),
                }
            )
    return alerts[:6]


def _build_dont_do(data_health: dict[str, Any], portfolio_risk: dict[str, Any], watchlist_focus: list[dict[str, Any]]) -> list[str]:
    items = [
        "不要把新聞標題當成買進訊號；新聞只做背景快訊。",
        "技術分低於 55 的股票，不做追價，只能等待確認。",
    ]
    if int(data_health.get("issue_count", 0) or 0) > 0:
        items.append("資料健康未正常前，不要依舊快取做重倉決策。")
    if portfolio_risk.get("summary", {}).get("top_ratio", 0) >= 35:
        items.append("最大單檔占比偏高時，不要再集中加碼同一方向。")
    if any("過熱" in str(row.get("missing", "")) for row in watchlist_focus):
        items.append("RSI 過熱或離買點太遠的觀察股，不要直接追高。")
    if any(str(row.get("reward_status", "")) == "風險報酬不足" for row in watchlist_focus):
        items.append("風險報酬不足的候選，不列入可行動買進名單。")
    return items[:5]


def _build_stale_candidates(cache: pd.DataFrame | None = None) -> list[dict[str, Any]]:
    data = read_watchlist_rank_cache() if cache is None else cache.copy()
    if data.empty or "candidate_expires_at" not in data.columns:
        return []
    today = pd.Timestamp(datetime.now().date())
    parsed = pd.to_datetime(data["candidate_expires_at"], errors="coerce").dt.tz_localize(None)
    stale = data[parsed.dt.normalize() < today].fillna("")
    return stale.head(10).to_dict("records")


def _find_watch_row(stock_id: str) -> dict[str, Any] | None:
    clean_id = str(stock_id or "").strip()
    if not clean_id:
        return None
    cache = read_watchlist_rank_cache()
    if cache.empty:
        return None
    matched = cache[cache["stock_id"].astype(str).str.strip() == clean_id]
    if matched.empty:
        return None
    return matched.fillna("").iloc[0].to_dict()


def _build_market_candidates(limit: int = 8) -> list[dict[str, Any]]:
    data = read_full_market_profiles()
    if data.empty:
        return []
    work = data.copy().fillna("")
    work["_score"] = pd.to_numeric(work.get("total_score", 0), errors="coerce").fillna(0)
    work = work[work.get("profile_status", "").astype(str) == "ok"] if "profile_status" in work.columns else work
    if work.empty:
        return []
    work = work.sort_values("_score", ascending=False).head(limit)
    fields = [
        "stock_id",
        "stock_name",
        "market",
        "industry",
        "close",
        "price_date",
        "technical_score",
        "total_score",
        "action_gate",
        "financial_status",
        "revenue_status",
        "chip_status",
        "dcf_status",
    ]
    rows = []
    for _, row in work.iterrows():
        rows.append({field: row.get(field, "") for field in fields})
    return rows


def _build_market_radar_summary() -> dict[str, Any]:
    data = read_market_radar_snapshot()
    if data.empty:
        data, _ = build_market_radar_snapshot(write_cache=False)
    summary = summarize_market_radar(data)
    return {
        "status": "ok" if not data.empty else "資料不足",
        "row_count": int(len(data)),
        "updated_at": summary.get("updated_at", ""),
        "top_industry": summary.get("top_industry", "資料不足"),
        "weak_industry": summary.get("weak_industry", "資料不足"),
        "industry_rows": summary.get("industry_rows", [])[:8],
        "theme_rows": summary.get("theme_rows", [])[:8],
        "volume_leaders": summary.get("volume_leaders", [])[:8],
        "extreme_rows": summary.get("extreme_rows", [])[:10],
    }


def _build_news_impact_summary(limit: int = 5) -> dict[str, Any]:
    data = read_news_impact_events()
    if data.empty:
        return {"status": "資料不足", "row_count": 0, "rows": [], "latest_published": "", "top_title": "尚無重大新聞"}
    work = data.copy().fillna("")
    work["impact_score"] = pd.to_numeric(work["impact_score"], errors="coerce").fillna(0)
    work = work.sort_values(["impact_score", "published"], ascending=[False, False])
    rows = work.head(limit).to_dict("records")
    return {
        "status": "ok",
        "row_count": int(len(work)),
        "rows": rows,
        "latest_published": str(work.iloc[0].get("published", "") or ""),
        "top_title": str(work.iloc[0].get("title", "") or "重大新聞"),
    }


def _format_news_impact_lines(summary: dict[str, Any]) -> list[str]:
    if not summary or int(summary.get("row_count", 0) or 0) == 0:
        return ["重大新聞：目前沒有命中事件；若需更新，請到操盤雷達重抓新聞。"]
    lines = [f"重大新聞：{summary.get('row_count', 0)} 筆｜最新 {summary.get('latest_published', '資料不足')}"]
    for row in (summary.get("rows") or [])[:3]:
        lines.append(
            f"- {row.get('impact_level', '事件')}｜{row.get('title', '未命名')}｜"
            f"主題 {row.get('theme_keywords', '未偵測')}｜影響 {row.get('affected_stocks', '未偵測')}｜{row.get('next_check', '')}"
        )
    return lines


def _build_news_rotation_summary(limit: int = 3) -> dict[str, Any]:
    data = build_news_rotation_crosscheck()
    if data.empty:
        return {"status": "資料不足", "row_count": 0, "rows": []}
    priority = {"風險新聞且資金流出": 4, "新聞與資金同步轉強": 3, "新聞熱但資金未跟": 2, "資料不足": 1}
    work = data.copy().fillna("")
    work["priority"] = work["capital_status"].map(priority).fillna(0)
    work = work.sort_values(["priority", "source_updated_at"], ascending=[False, False])
    return {"status": "ok", "row_count": int(len(work)), "rows": work.head(limit).drop(columns=["priority"], errors="ignore").to_dict("records")}


def _format_news_rotation_lines(summary: dict[str, Any]) -> list[str]:
    if not summary or int(summary.get("row_count", 0) or 0) == 0:
        return ["新聞 × 資金：目前資料不足，請先更新新聞雷達與市場雷達。"]
    lines = ["新聞 × 資金交叉驗證："]
    for row in (summary.get("rows") or [])[:3]:
        lines.append(
            f"- {row.get('topic', '未分類')}：{row.get('capital_status', '資料不足')}｜"
            f"{row.get('rotation_status', '資料不足')}｜{row.get('next_check', '')}"
        )
    return lines


def _build_theme_backtest_summary(limit: int = 3) -> dict[str, Any]:
    data = read_theme_backtest()
    if data.empty:
        data, _ = build_theme_backtest(write_cache=False)
    summary = summarize_theme_backtest(data)
    if summary.empty:
        return {"status": "資料不足", "row_count": 0, "rows": []}
    work = summary.copy().fillna("")
    work["_event_count"] = pd.to_numeric(work.get("event_count", 0), errors="coerce").fillna(0)
    work = work.sort_values(["latest_event", "_event_count"], ascending=[False, False])
    return {"status": "ok", "row_count": int(len(work)), "rows": work.head(limit).drop(columns=["_event_count"], errors="ignore").to_dict("records")}


def _build_alert_effectiveness_summary() -> dict[str, Any]:
    detail = read_alert_effectiveness()
    if detail.empty:
        return {"status": "尚未建立", "top_alert_type": "資料不足", "win_rate_3d_pct": "", "signal_quality": "資料不足"}
    summary = summarize_alert_effectiveness(detail)
    if summary.empty:
        return {"status": "資料不足", "top_alert_type": "資料不足", "win_rate_3d_pct": "", "signal_quality": "資料不足"}
    row = summary.iloc[0].to_dict()
    return {
        "status": "ok",
        "top_alert_type": row.get("alert_type", "資料不足"),
        "win_rate_3d_pct": row.get("win_rate_3d_pct", ""),
        "signal_quality": row.get("signal_quality", "資料不足"),
        "evaluated_count": row.get("evaluated_count", 0),
        "event_count": row.get("event_count", 0),
    }


def _build_recommendation_effectiveness_summary() -> dict[str, Any]:
    detail = read_recommendation_effectiveness()
    if detail.empty:
        return {"status": "尚未建立", "top_group": "資料不足", "win_rate_3d_pct": "", "signal_quality": "資料不足"}
    summary = summarize_watchlist_recommendation_effectiveness(detail)
    if summary.empty:
        return {"status": "資料不足", "top_group": "資料不足", "win_rate_3d_pct": "", "signal_quality": "資料不足"}
    row = summary.iloc[0].to_dict()
    return {
        "status": "ok",
        "top_group": f"{row.get('price_bucket', '未分類')} / {row.get('recommendation_type', '未分類')}",
        "win_rate_3d_pct": row.get("win_rate_3d_pct", ""),
        "signal_quality": row.get("signal_quality", "資料不足"),
        "evaluated_count": row.get("evaluated_count", 0),
        "event_count": row.get("event_count", 0),
    }


def _format_theme_backtest_lines(summary: dict[str, Any]) -> list[str]:
    if not summary or int(summary.get("row_count", 0) or 0) == 0:
        return ["族群回測：資料不足，請先更新新聞雷達與價格快取。"]
    lines = ["族群回測："]
    for row in (summary.get("rows") or [])[:3]:
        lines.append(
            f"- {row.get('topic', '未分類')}：事件 {row.get('event_count', 0)} 筆｜"
            f"1/3/5日 {_fmt_optional_pct_value(row.get('avg_1d_pct'))} / {_fmt_optional_pct_value(row.get('avg_3d_pct'))} / {_fmt_optional_pct_value(row.get('avg_5d_pct'))}｜"
            f"3日勝率 {_fmt_optional_pct_value(row.get('win_rate_3d_pct'))}｜{row.get('status', '資料不足')}"
        )
    return lines


def _build_market_trend_summary_fast() -> dict[str, Any]:
    path = get_data_path("realtime_market_snapshot.json")
    if not path.exists():
        return {"market_status": "資料不足", "chase_advice": "尚未建立市場快照。"}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"market_status": "資料不足", "chase_advice": "市場快照讀取失敗。"}
    items = payload.get("items") or []
    index_items = [item for item in items if str(item.get("name", "")) in {"加權指數", "櫃買指數"}]
    changes = [float(item.get("change_pct", 0) or 0) for item in index_items if item.get("change_pct") not in {None, ""}]
    if len(changes) < 2:
        status = "資料不足"
        advice = "大盤快照缺少加權或櫃買漲跌幅。"
    elif all(change >= 0 for change in changes[:2]):
        status = "正常觀察"
        advice = "指數快照未同步轉弱，仍避免追高。"
    elif all(change < 0 for change in changes[:2]):
        status = "風控優先"
        advice = "加權與櫃買同步偏弱，降低追價。"
    else:
        status = "保守觀察"
        advice = "加權與櫃買不同步，個股需等量價確認。"
    lookup = {str(item.get("name", "")): item for item in items}
    sox_change = _num((lookup.get("費城半導體") or {}).get("change_pct"), default=float("nan"))
    nasdaq_change = _num((lookup.get("那斯達克") or {}).get("change_pct"), default=float("nan"))
    available_us = [value for value in [sox_change, nasdaq_change] if not pd.isna(value)]
    if not available_us:
        us_status = "美股科技資料不足"
        us_detail = "費半 --｜那斯達克 --"
    else:
        avg_us = sum(available_us) / len(available_us)
        if avg_us > 0.4:
            us_status = "美股半導體偏強"
        elif avg_us < -0.4:
            us_status = "美股半導體偏弱"
        else:
            us_status = "美股科技震盪"
        sox_text = "--" if pd.isna(sox_change) else f"{sox_change:+.2f}%"
        nasdaq_text = "--" if pd.isna(nasdaq_change) else f"{nasdaq_change:+.2f}%"
        us_detail = f"費半 {sox_text}｜那斯達克 {nasdaq_text}"
    return {
        "market_status": status,
        "chase_advice": advice,
        "updated_at": payload.get("updated_at", ""),
        "us_tech_status": us_status,
        "us_tech_detail": us_detail,
    }


def _build_derivatives_summary_fast() -> dict[str, Any]:
    return summarize_derivatives(read_derivatives_summary())


def _semiconductor_change(market_radar: dict[str, Any]) -> float | None:
    for row in market_radar.get("industry_rows", []) or []:
        if "半導體" in str(row.get("industry", "")):
            number = pd.to_numeric(row.get("weighted_change"), errors="coerce")
            if not pd.isna(number):
                return float(number)
    if "半導體" in str(market_radar.get("top_industry", "")):
        return 1.0
    if "半導體" in str(market_radar.get("weak_industry", "")):
        return -1.0
    return None


def _format_semiconductor_divergence(market_trend: dict[str, Any], market_radar: dict[str, Any]) -> str:
    us_status = str(market_trend.get("us_tech_status", ""))
    tw_change = _semiconductor_change(market_radar)
    if tw_change is None:
        return "台股 vs 美股半導體：台股半導體熱度資料不足。"
    if "偏強" in us_status and tw_change < 0:
        return "台股 vs 美股半導體：外強內弱，先觀察不追價。"
    if "偏弱" in us_status and tw_change > 0:
        return "台股 vs 美股半導體：外弱內強，留意隔日補跌風險。"
    if "偏強" in us_status and tw_change >= 0:
        return "台股 vs 美股半導體：內外同步偏強，仍需避免追高。"
    if "偏弱" in us_status and tw_change <= 0:
        return "台股 vs 美股半導體：內外同步偏弱，風控優先。"
    return "台股 vs 美股半導體：訊號分歧不明，先看個股量價。"


def _format_market_background_lines(market_trend: dict[str, Any], market_radar: dict[str, Any], derivatives: dict[str, Any]) -> list[str]:
    lines = [
        f"大盤：{market_trend.get('market_status', '資料不足')}｜{market_trend.get('chase_advice', '資料不足')}",
        f"市場雷達：最強 {market_radar.get('top_industry', '資料不足')}｜最弱 {market_radar.get('weak_industry', '資料不足')}",
    ]
    theme_rows = market_radar.get("theme_rows") or []
    if theme_rows:
        parts = []
        for row in theme_rows[:3]:
            name = str(row.get("sub_industry") or row.get("theme_group") or "未分類")
            change = pd.to_numeric(row.get("weighted_change", 0), errors="coerce")
            change_text = "資料不足" if pd.isna(change) else f"{float(change):+.2f}%"
            parts.append(f"{name} {change_text}")
        if parts:
            lines.append(f"細產業輪動：{'｜'.join(parts)}")
    if market_trend.get("us_tech_status") or market_trend.get("us_tech_detail"):
        lines.append(
            f"美股：{market_trend.get('us_tech_status', '美股科技資料不足')}｜"
            f"{market_trend.get('us_tech_detail', '費半 --｜那斯達克 --')}"
        )
        lines.append(_format_semiconductor_divergence(market_trend, market_radar))
    if not derivatives or derivatives.get("status") == "資料不足" or not derivatives.get("latest_date"):
        lines.append("期權：資料不足｜VIX --｜法人淨額 --")
        return lines
    vix = (derivatives.get("vix") or {}).get("vix", 0)
    institutional_net = (derivatives.get("institutional") or {}).get("net", 0)
    latest_date = derivatives.get("latest_date") or "資料不足"
    lines.append(f"期權：{latest_date}｜VIX {float(vix or 0):.2f}｜法人淨額 {_fmt_money(institutional_net)}")
    return lines


def _format_finmind_reply(status: dict[str, Any] | None = None, comparison: dict[str, Any] | None = None) -> str:
    status = status or finmind_status(check_usage=False)
    comparison = comparison or build_data_source_comparison()
    token_text = "已設定" if status.get("token_configured") else "未設定"
    lines = [
        "【FinMind 資料源狀態】",
        f"Token：{token_text}",
        f"狀態：{status.get('status', '資料不足')}",
        f"說明：{status.get('message', '資料不足')}",
        "可用用途：價格備援、PER/PBR、月營收、籌碼、期貨/選擇權/VIX。",
        "已移除：不可用的 sponsor-only 即時快照，不再作為主流程。",
        "資料來源比較：",
    ]
    for row in (comparison.get("rows") or [])[:4]:
        lines.append(f"- {row.get('source')}：{row.get('status')}｜最新 {row.get('latest_date')}｜{row.get('detail')}")
    lines.append("提醒：此狀態不輸出 token、API key 或私人帳務資訊。")
    return "\n".join(lines)


def _format_priority_action_lines(context: dict[str, Any], *, limit: int = 5) -> list[str]:
    lines = ["持股風控："]
    rows = context.get("priority_actions", [])[:limit]
    if not rows:
        return lines + ["- 目前沒有需要優先處理的持股風控。"]
    for item in rows:
        lines.append(f"- {item.get('title')}：{item.get('status')}｜{item.get('next_step')}")
    return lines


def _format_watchlist_focus_lines(context: dict[str, Any], *, limit: int = 5) -> list[str]:
    lines = ["觀察名單："]
    rows = context.get("watchlist_focus", [])[:limit]
    if not rows:
        return lines + ["- 尚無觀察候選，請到觀察名單補齊資料。"]
    for row in rows:
        lines.append(f"- {row.get('stock_id')} {row.get('stock_name')}：{row.get('status')}｜買進區 {row.get('buy_zone', '資料不足')}｜不能買：{row.get('missing', '資料不足')}")
    return lines


def _format_dont_do_lines(context: dict[str, Any], *, limit: int = 5) -> list[str]:
    lines = ["今日不要做："]
    rows = context.get("dont_do", [])[:limit]
    if not rows:
        return lines + ["- 不因短線波動增加交易，照既有條件執行。"]
    return lines + [f"- {item}" for item in rows]


def _format_data_health_task_lines(context: dict[str, Any]) -> list[str]:
    data_health = context.get("data_health", {}) or {}
    summary = context.get("summary", {}) or {}
    market_coverage = context.get("market_coverage", {}) or {}
    return [
        "資料健康：",
        f"- 狀態：{data_health.get('status') or summary.get('data_health', '資料不足')}｜檢查 {str(data_health.get('checked_at') or summary.get('generated_at') or '')[:16]}",
        f"- 全市場補齊：{market_coverage.get('status') or summary.get('market_coverage_status', '資料不足')}｜完成率 {market_coverage.get('complete_pct', summary.get('market_complete_pct', 0))}%",
    ]


def _format_trade_discipline_task_lines(context: dict[str, Any]) -> list[str]:
    trade = context.get("trade_discipline", {}) or {}
    summary = context.get("summary", {}) or {}
    lines = ["交易紀律：", f"- 狀態：{trade.get('status') or summary.get('trade_status', '資料不足')}"]
    for warning in (trade.get("warnings") or [])[:3]:
        lines.append(f"- {warning}")
    alert_summary = context.get("alert_effectiveness_summary", {}) or {}
    if alert_summary.get("status") == "ok":
        win_rate = pd.to_numeric(alert_summary.get("win_rate_3d_pct"), errors="coerce")
        win_text = "--" if pd.isna(win_rate) else f"{float(win_rate):.1f}%"
        lines.append(
            f"- 提醒成效：{alert_summary.get('top_alert_type', '資料不足')}｜"
            f"3日命中率 {win_text}｜{alert_summary.get('signal_quality', '資料不足')}"
        )
    elif alert_summary:
        lines.append(f"- 提醒成效：{alert_summary.get('status', '資料不足')}，可到持股管理後台重建。")
    recommendation_summary = context.get("recommendation_effectiveness_summary", {}) or {}
    if recommendation_summary.get("status") == "ok":
        win_rate = pd.to_numeric(recommendation_summary.get("win_rate_3d_pct"), errors="coerce")
        win_text = "--" if pd.isna(win_rate) else f"{float(win_rate):.1f}%"
        lines.append(
            f"- 推薦成效：{recommendation_summary.get('top_group', '資料不足')}｜"
            f"3日命中率 {win_text}｜{recommendation_summary.get('signal_quality', '資料不足')}"
        )
    elif recommendation_summary:
        lines.append(f"- 推薦成效：{recommendation_summary.get('status', '資料不足')}，可到觀察名單重建。")
    return lines


def _build_today_task_sections(context: dict[str, Any]) -> dict[str, list[str]]:
    news_lines = []
    news_lines.extend(_format_news_impact_lines(context.get("news_impact_summary", {})))
    news_lines.extend(_format_news_rotation_lines(context.get("news_rotation_summary", {})))
    return {
        "持股風控": _format_priority_action_lines(context),
        "重大新聞": news_lines,
        "市場背景": ["市場背景：", *_format_market_background_lines(context.get("market_trend_summary", {}), context.get("market_radar_summary", {}), context.get("derivatives_summary", {}))],
        "族群回測": _format_theme_backtest_lines(context.get("theme_backtest_summary", {})),
        "觀察名單": _format_watchlist_focus_lines(context),
        "資料健康": _format_data_health_task_lines(context),
        "交易紀律": _format_trade_discipline_task_lines(context),
        "今日不要做": _format_dont_do_lines(context),
    }


def _format_today_reply(context: dict[str, Any]) -> str:
    summary = context.get("summary", {})
    settings = read_today_task_settings()
    lines = [
        "【今日看盤任務】",
        f"資料時間：{summary.get('generated_at', '資料不足')}",
        summary.get("headline", "今日摘要資料不足"),
        *_format_schedule_lines(context.get("schedule_summary", {})),
        f"排序：{settings.get('preset', '持股優先')}",
        "",
    ]
    lines.extend(ordered_today_sections(_build_today_task_sections(context), settings))
    lines.append("")
    lines.append("提醒：以上是研究輔助，不構成投資建議。")
    return "\n".join(lines)


def _format_coverage_lines(summary: dict[str, Any]) -> list[str]:
    return [
        "【全市場資料覆蓋率】",
        f"資料時間：{summary.get('generated_at', '資料不足')}",
        f"股票總數：{summary.get('total', 0)}｜已完成 {summary.get('complete_count', 0)}（{summary.get('complete_pct', 0)}%）｜待補 {summary.get('pending_count', 0)}",
        f"價格：{summary.get('price_count', 0)}（{summary.get('price_pct', 0)}%）｜財務：{summary.get('financial_count', 0)}（{summary.get('financial_pct', 0)}%）",
        f"月營收：{summary.get('revenue_count', 0)}（{summary.get('revenue_pct', 0)}%）｜籌碼：{summary.get('chip_count', 0)}（{summary.get('chip_pct', 0)}%）",
        f"個股摘要：{summary.get('profile_count', 0)}（{summary.get('profile_pct', 0)}%）｜錯誤列：{summary.get('error_count', 0)}",
        f"最後補齊時間：{summary.get('latest_updated_at') or '尚未建立'}",
    ]


def _build_schedule_summary() -> dict[str, Any]:
    try:
        rows = build_schedule_center_rows()
        summary = summarize_schedule_center(rows)
    except Exception:
        return {"status": "資料不足", "registered": 0, "total": 0, "missing": 0}
    return summary


def _format_schedule_lines(summary: dict[str, Any]) -> list[str]:
    return [
        f"排程中心：{summary.get('status', '資料不足')}｜"
        f"已註冊 {summary.get('registered', 0)}/{summary.get('total', 0)}｜"
        f"缺 {summary.get('missing', 0)}"
    ]


def _build_fast_assistant_context() -> dict[str, Any]:
    from modules.home_summary import load_home_summary_fast

    home = load_home_summary_fast()
    summary = dict(home.get("assistant_summary", {}))
    portfolio_risk = home.get("portfolio_risk", {})
    market_coverage = home.get("market_coverage", {})
    summary.update(
        {
            "portfolio_value": portfolio_risk.get("summary", {}).get("total_value", 0),
            "risk_count": portfolio_risk.get("summary", {}).get("risk_count", 0),
            "portfolio_source": (home.get("holdings_source", {}) or {}).get("source", "資料不足"),
            "portfolio_synced_at": (home.get("holdings_source", {}) or {}).get("synced_at", ""),
            "savings_count": (portfolio_risk.get("savings_summary", {}) or {}).get("count", 0),
            "watch_count": len(home.get("watch_focus", [])),
            "trade_status": "快取摘要",
            "watchlist_status": "快取摘要",
            "market_coverage_status": market_coverage.get("status", "資料不足"),
            "market_complete_pct": market_coverage.get("complete_pct", 0),
        }
    )
    data_health = {
        "status": summary.get("data_health", "資料不足"),
        "checked_at": summary.get("generated_at", ""),
        "issue_count": 0 if summary.get("data_health") == "正常" else 1,
        "warning_count": 0,
        "rows": home.get("data_health_rows", []),
    }
    return {
        "summary": summary,
        "priority_actions": home.get("priority_actions", []),
        "risk_alerts": [],
        "watchlist_focus": home.get("watch_focus", []),
        "watchlist_tasks": [],
        "watchlist_completeness": {"status": "快取摘要"},
        "stale_candidates": _build_stale_candidates(),
        "recommendation_lines": _format_recommendations_with_technical(limit=3),
        "portfolio_risk_rows": portfolio_risk.get("rows", []),
        "trade_discipline": {"status": "快取摘要", "warnings": []},
        "data_health": data_health,
        "market_coverage": market_coverage,
        "market_candidates": _build_market_candidates(limit=8),
        "market_radar_summary": _build_market_radar_summary(),
        "market_trend_summary": _build_market_trend_summary_fast(),
        "derivatives_summary": _build_derivatives_summary_fast(),
        "news_impact_summary": _build_news_impact_summary(),
        "news_rotation_summary": _build_news_rotation_summary(),
        "theme_backtest_summary": _build_theme_backtest_summary(),
        "alert_effectiveness_summary": _build_alert_effectiveness_summary(),
        "recommendation_effectiveness_summary": _build_recommendation_effectiveness_summary(),
        "schedule_summary": _build_schedule_summary(),
        "dont_do": home.get("dont_do", []),
        "telegram_short_text": "",
    }


def build_assistant_context(fast: bool = False) -> dict[str, Any]:
    if fast:
        return _build_fast_assistant_context()
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    data_health = build_data_health_report(check_shioaji=False)
    watchlist = _read_watchlist(limit=50)
    watch_cache = read_watchlist_rank_cache()
    watch_completeness = inspect_watchlist_cache_completeness(watchlist, watch_cache)
    watchlist_tasks = build_watchlist_daily_tasks(watchlist, watch_cache, watch_completeness)
    with _quiet_summary_price_source():
        portfolio_risk = build_portfolio_risk_report()
        watchlist_focus = _build_watchlist_focus(limit=5)
    market_coverage = coverage_summary()
    trade_discipline = _build_trade_discipline()
    priority_actions = _build_priority_actions(portfolio_risk, data_health, trade_discipline, watchlist_tasks)
    risk_alerts = _build_risk_alerts(portfolio_risk)
    dont_do = _build_dont_do(data_health, portfolio_risk, watchlist_focus)
    data_has_issues = int(data_health.get("issue_count", 0) or 0) > 0
    summary = {
        "status": "先補資料" if data_has_issues else "風控優先" if risk_alerts else "可觀察",
        "generated_at": generated_at,
        "portfolio_value": portfolio_risk.get("summary", {}).get("total_value", 0),
        "risk_count": portfolio_risk.get("summary", {}).get("risk_count", 0),
        "portfolio_source": (portfolio_risk.get("source", {}) or {}).get("source", "資料不足"),
        "portfolio_synced_at": (portfolio_risk.get("source", {}) or {}).get("synced_at", ""),
        "savings_count": (portfolio_risk.get("savings_summary", {}) or {}).get("count", 0),
        "data_health": data_health.get("status", "資料不足"),
        "watch_count": len(watchlist_focus),
        "trade_status": trade_discipline.get("status", "資料不足"),
        "watchlist_status": watch_completeness.get("status", "資料不足"),
        "market_coverage_status": market_coverage.get("status", "尚未建立全市場覆蓋率"),
        "market_complete_pct": market_coverage.get("complete_pct", 0),
        "headline": "",
    }
    summary["headline"] = (
        f"目前持股總曝險約 {_fmt_money(summary['portfolio_value'])}，"
        f"風控持股 {summary['risk_count']} 檔，資料健康為 {summary['data_health']}。"
    )
    return {
        "summary": summary,
        "priority_actions": priority_actions,
        "risk_alerts": risk_alerts,
        "watchlist_focus": watchlist_focus,
        "watchlist_tasks": watchlist_tasks,
        "watchlist_completeness": watch_completeness,
        "stale_candidates": _build_stale_candidates(watch_cache),
        "recommendation_lines": _format_recommendations_with_technical(limit=3),
        "portfolio_risk_rows": portfolio_risk.get("rows", []),
        "trade_discipline": trade_discipline,
        "data_health": data_health,
        "market_coverage": market_coverage,
        "market_candidates": _build_market_candidates(limit=8),
        "market_radar_summary": _build_market_radar_summary(),
        "market_trend_summary": _build_market_trend_summary_fast(),
        "derivatives_summary": _build_derivatives_summary_fast(),
        "news_impact_summary": _build_news_impact_summary(),
        "news_rotation_summary": _build_news_rotation_summary(),
        "theme_backtest_summary": _build_theme_backtest_summary(),
        "alert_effectiveness_summary": _build_alert_effectiveness_summary(),
        "recommendation_effectiveness_summary": _build_recommendation_effectiveness_summary(),
        "schedule_summary": _build_schedule_summary(),
        "dont_do": dont_do,
        "telegram_short_text": "",
    }


def _lines_for_daily(context: dict[str, Any]) -> list[str]:
    summary = context.get("summary", {})
    settings = read_today_task_settings()
    lines = [
        "【今日投資助理摘要】",
        summary.get("headline", "資料不足"),
        f"持股來源：{summary.get('portfolio_source', '資料不足')}｜同步 {str(summary.get('portfolio_synced_at', '') or '時間不明')[:16]}｜儲蓄資產排除 {summary.get('savings_count', 0)} 檔",
        f"全市場補齊：{summary.get('market_coverage_status', '資料不足')}｜完成率 {summary.get('market_complete_pct', 0)}%",
        *_format_schedule_lines(context.get("schedule_summary", {})),
        f"策略狀態：{summary.get('status', '資料不足')}｜交易紀律：{summary.get('trade_status', '資料不足')}",
        f"任務排序：{settings.get('preset', '持股優先')}",
        "",
    ]
    lines.extend(ordered_today_sections(_build_today_task_sections(context), settings))
    return lines


def generate_assistant_brief(mode: str = "daily", fast: bool = False) -> dict[str, Any]:
    context = build_assistant_context(fast=fast)
    context["mode"] = mode
    context["telegram_short_text"] = "\n".join(_lines_for_daily(context))[:3200]
    return context


def generate_telegram_reply(command: str, fast: bool = False) -> str:
    clean = str(command or "").strip().lower().lstrip("/")
    if clean == "finmind":
        return _format_finmind_reply()
    if clean == "alerts":
        rows = evaluate_theme_alerts(write_history=False)
        return format_theme_alert_reply(rows)
    if clean == "recommend":
        payload = build_daily_recommendation_buckets(limit=3)
        if payload.get("status") == "ok":
            append_recommendation_history(payload)
        return format_daily_recommendation_reply(payload, limit=3)
    if clean == "recommendexport":
        payload = build_daily_recommendation_buckets(limit=3)
        result = export_daily_recommendations(payload=payload)
        return format_recommendation_export_reply(result)
    if clean == "winsim":
        payload = build_daily_recommendation_buckets(limit=3)
        rows: list[dict[str, Any]] = []
        for bucket, groups in (payload.get("buckets") or {}).items():
            for title, key in [("AI分數最高", "top_ai"), ("進入買入區", "reached_buy")]:
                for item in groups.get(key, []):
                    rows.append({"price_bucket": bucket, "recommendation_type": title, **item})
        simulation = build_win_rate_strategy_simulation(pd.DataFrame(rows), write_cache=True)
        return format_win_rate_strategy_simulation_reply(simulation)
    if clean == "recommendreview":
        detail, _ = build_watchlist_recommendation_effectiveness(write_cache=False)
        weights = build_recommendation_weight_adjustments(effectiveness=detail, write_cache=True)
        gate_review = build_win_rate_gate_review(effectiveness=detail, write_cache=True)
        gate_counts = gate_review.get("gate_status", pd.Series(dtype=str)).astype(str).replace("", "資料不足").value_counts() if isinstance(gate_review, pd.DataFrame) and not gate_review.empty else pd.Series(dtype=int)
        gate_text = "｜".join(f"{status} {count}" for status, count in gate_counts.items()) if not gate_counts.empty else "資料不足"
        return "\n".join(
            [
                format_recommendation_effectiveness_reply(detail),
                "",
                f"推薦調權：{weights.get('message', '資料不足')}｜條件數 {len(weights.get('adjustments', {}))}",
                f"勝率守門檢討：{gate_text}",
            ]
        )
    if clean == "alertreview":
        detail, _ = build_alert_effectiveness(write_cache=False)
        return format_alert_effectiveness_reply(summarize_alert_effectiveness(detail))
    if clean == "backtest":
        return format_theme_backtest_reply()
    if clean.startswith("stock "):
        query = clean.split(" ", 1)[1].strip()
        if not query:
            return "請輸入股票代號，例如 /stock 2330。"
        asset = classify_asset(query)
        if asset.get("is_savings"):
            return f"【單檔摘要】{asset.get('stock_id')} {asset.get('stock_name')} 已歸類為儲蓄資產（{asset.get('reason')}），系統不產生操作建議。"
        result = analyze_single_stock(asset.get("stock_id"), asset.get("stock_name"), pd.DataFrame(), period="3mo")
        if "error" in result:
            return f"【單檔摘要】{query} 資料不足：{result.get('error')}"
        operation = build_operation_suggestion(result)
        gate = result.get("action_gate", "資料不足")
        if gate == "風控優先":
            next_step = "先檢查停損與部位，不加碼。"
        elif gate == "優先觀察":
            next_step = "可列入優先觀察，進場前仍要確認量價延續與停損。"
        elif gate == "等待確認":
            next_step = "等待技術分、量價與籌碼同步改善。"
        else:
            next_step = "暫緩操作，等結構改善或資料補齊。"
        deductions = "；".join((result.get("risk_deductions", []) or [])[:3]) or "目前沒有主要風控扣分。"
        return "\n".join(
            [
                f"【單檔決策摘要】{result.get('stock_id')} {result.get('stock_name')}",
                f"資料日：{result.get('data_quality', {}).get('latest_date', '資料不足')}",
                f"目前狀態：{result.get('status')}｜操作閘門：{gate}",
                f"總分：{result.get('total_score')}｜技術分：{result.get('technical_score')}｜風控扣分：{result.get('risk_penalty')}",
                f"關鍵價位：支撐 {result.get('support')}｜壓力 {result.get('resistance')}｜短線停損 {result.get('short_stop')}",
                f"扣分原因：{deductions}",
                f"下一步：{next_step}",
                f"本機建議：{operation}",
                "提醒：此為研究摘要與風控輔助，不是買進指令。",
            ]
        )
    context = generate_assistant_brief(mode=clean or "daily", fast=fast)
    if clean == "todo":
        lines = ["【今日行動任務】", f"資料時間：{context.get('summary', {}).get('generated_at', '資料不足')}"]
        for item in context.get("priority_actions", [])[:8]:
            lines.append(f"- {item.get('title')}：{item.get('status')}｜{item.get('reason')}｜下一步：{item.get('next_step')}")
        lines.append("提醒：先補資料與控風險，再看買進候選。")
        return "\n".join(lines)
    if clean.startswith("buyzone "):
        stock_id = clean.split(" ", 1)[1].strip()
        row = _find_watch_row(stock_id)
        if not row:
            return f"【買進區間】{stock_id} 不在已補齊的觀察排行快取，請先到觀察名單按「補齊觀察資料」。"
        return "\n".join(
            [
                f"【買進區間】{row.get('stock_id')} {row.get('stock_name')}",
                f"偏好買進區：{row.get('buy_price_zone', '資料不足')}",
                f"積極 / 穩健 / 低接：{row.get('aggressive_buy_zone', '資料不足')} / {row.get('stable_buy_zone', '資料不足')} / {row.get('low_buy_zone', '資料不足')}",
                f"風險報酬：{row.get('reward_risk_status', '資料不足')}｜R/R {row.get('risk_reward_ratio', '--')}",
                f"等待條件：{row.get('entry_trigger', row.get('next_step', '資料不足'))}",
                f"買進後防守：{row.get('buy_after_defense', '資料不足')}",
                "提醒：這是研究參考，不是買進指令。",
            ]
        )
    if clean.startswith("why "):
        stock_id = clean.split(" ", 1)[1].strip()
        row = _find_watch_row(stock_id)
        if not row:
            return f"【不能買原因】{stock_id} 不在已補齊的觀察排行快取。"
        return "\n".join(
            [
                f"【不能買原因】{row.get('stock_id')} {row.get('stock_name')}",
                f"狀態：{row.get('buy_readiness_status', '資料不足')}",
                f"漏斗：{row.get('decision_funnel_status', '資料不足')}",
                f"失敗條件：{row.get('failed_checks', '資料不足')}",
                f"研究檢查：{row.get('research_checklist', '資料不足')}",
                f"不追價原因：{row.get('avoid_reason', '資料不足')}",
                f"下一步：{row.get('review_task', row.get('next_step', '資料不足'))}",
            ]
        )
    if clean == "cleanup":
        stale = context.get("stale_candidates", [])
        lines = ["【過期候選清理】"]
        if not stale:
            lines.append("目前沒有過期候選。")
        else:
            for row in stale[:8]:
                lines.append(f"- {row.get('stock_id')} {row.get('stock_name')}：期限 {str(row.get('candidate_expires_at', ''))[:10]}｜{row.get('decision_funnel_status', '')}")
        lines.append("清理原則：過期仍未接近買進區，就降低優先序或移出觀察名單。")
        return "\n".join(lines)
    if clean == "coverage":
        return "\n".join(_format_coverage_lines(context.get("market_coverage", {})))
    if clean == "news":
        lines = ["【重大新聞雷達】"]
        lines.extend(_format_news_impact_lines(context.get("news_impact_summary", {})))
        lines.extend(_format_news_rotation_lines(context.get("news_rotation_summary", {})))
        lines.extend(_format_theme_backtest_lines(context.get("theme_backtest_summary", {})))
        lines.append("提醒：重大新聞只代表需要確認，不是買賣指令。")
        return "\n".join(lines)
    if clean in {"radar", "heatmap"}:
        market_radar = context.get("market_radar_summary", {}) or {}
        lines = [
            "【市場雷達】",
            f"資料時間：{market_radar.get('updated_at') or market_radar.get('last_updated') or '資料不足'}",
            f"涵蓋檔數：{market_radar.get('row_count', 0)}｜最強產業：{market_radar.get('top_industry', '資料不足')}｜最弱產業：{market_radar.get('weak_industry', '資料不足')}",
        ]
        lines.extend(_format_market_background_lines(context.get("market_trend_summary", {}), market_radar, context.get("derivatives_summary", {})))
        lines.extend(_format_news_impact_lines(context.get("news_impact_summary", {})))
        lines.extend(_format_news_rotation_lines(context.get("news_rotation_summary", {})))
        lines.extend(_format_theme_backtest_lines(context.get("theme_backtest_summary", {})))
        industry_rows = market_radar.get("industry_rows", []) or []
        if industry_rows:
            lines.append("產業強弱前段：")
            for row in industry_rows[:5]:
                lines.append(f"- {row.get('industry')}：平均漲跌 {float(row.get('weighted_change', 0) or 0):+.2f}%｜成交 {_fmt_money(row.get('amount'))}")
        volume_rows = market_radar.get("volume_leaders", []) or []
        if volume_rows:
            lines.append("放量個股：")
            for row in volume_rows[:5]:
                lines.append(
                    f"- {row.get('stock_id')} {row.get('stock_name')}："
                    f"{float(row.get('change_pct', 0) or 0):+.2f}%｜量比 {float(row.get('volume_ratio', 0) or 0):.2f}｜{row.get('industry', '未分類')}"
                )
        if not industry_rows and not volume_rows:
            lines.append("尚未建立市場雷達快取，請到 Streamlit 的市場雷達頁更新。")
        lines.append("提醒：市場雷達是市場研究輔助，不構成投資建議。")
        return "\n".join(lines)
    if clean == "syncstatus":
        summary = context.get("market_coverage", {})
        coverage = read_full_market_coverage()
        lines = ["【補資料進度】"]
        lines.extend(_format_coverage_lines(summary)[1:])
        if coverage.empty:
            lines.append("尚未建立 full_market_coverage.csv，請先執行 scripts\\full_market_backfill.py --limit 10。")
        else:
            pending = coverage[coverage["overall_status"].astype(str) != "完成"].fillna("").head(8)
            if pending.empty:
                remaining = int(summary.get("pending_count", 0) or 0)
                if remaining:
                    lines.append(f"已建列股票目前沒有失敗待補；另有 {remaining} 檔尚未開始補齊。")
                else:
                    lines.append("目前沒有待補股票。")
            else:
                lines.append("待補前幾檔：")
                for _, row in pending.iterrows():
                    reason = row.get("last_error") or row.get("price_status") or "待補"
                    lines.append(f"- {row.get('stock_id')} {row.get('stock_name')}：{row.get('overall_status')}｜{reason}")
        lines.append("下一步：若要完整補齊，執行 python scripts\\full_market_backfill.py --all --batch-size 60 --sleep-seconds 1.5 --resume。")
        return "\n".join(lines)
    if clean == "market":
        rows = context.get("market_candidates", [])
        lines = ["【全市場候選摘要】", f"資料時間：{context.get('summary', {}).get('generated_at', '資料不足')}"]
        market_radar = context.get("market_radar_summary", {}) or {}
        if market_radar:
            lines.extend(_format_market_background_lines(context.get("market_trend_summary", {}), market_radar, context.get("derivatives_summary", {})))
        lines.extend(_format_news_impact_lines(context.get("news_impact_summary", {})))
        lines.extend(_format_news_rotation_lines(context.get("news_rotation_summary", {})))
        lines.extend(_format_theme_backtest_lines(context.get("theme_backtest_summary", {})))
        if not rows:
            lines.append("尚無全市場個股摘要，請先執行 scripts\\full_market_backfill.py。")
        else:
            for row in rows[:8]:
                lines.append(
                    f"- {row.get('stock_id')} {row.get('stock_name')}：總分 {row.get('total_score', '--')}｜"
                    f"技術 {row.get('technical_score', '--')}｜{row.get('action_gate', '資料不足')}｜"
                    f"財務 {row.get('financial_status', '資料不足')}｜營收 {row.get('revenue_status', '資料不足')}｜DCF {row.get('dcf_status', '資料不足')}"
                )
        lines.append("提醒：以上是全市場研究排序，不是買進建議。")
        return "\n".join(lines)
    if clean in {"today"}:
        return _format_today_reply(context)
    if clean in {"status", "daily", ""}:
        return context["telegram_short_text"]
    if clean == "risk":
        alerts = context.get("risk_alerts", [])
        risk_rows = sorted(
            context.get("portfolio_risk_rows", []),
            key=lambda row: (float(row.get("stop_gap_pct", 999) or 999), -float(row.get("value_ratio", 0) or 0)),
        )
        summary = context.get("summary", {})
        lines = [
            "【持股風控摘要】",
            f"資料時間：{summary.get('generated_at', '資料不足')}",
            f"持股來源：{summary.get('portfolio_source', '資料不足')}｜同步 {str(summary.get('portfolio_synced_at', '') or '時間不明')[:16]}｜儲蓄資產排除 {summary.get('savings_count', 0)} 檔",
        ]
        if not alerts and not risk_rows:
            return "【持股風控摘要】目前沒有主動操作普通股持股需要特別處理。仍請依停損與部位規則檢查。"
        emitted: set[str] = set()
        for item in alerts:
            emitted.add(str(item.get("stock_id", "")))
            lines.append(f"- {item.get('stock_id')} {item.get('stock_name')}：{item.get('status')}｜短期 {item.get('short_term')}｜中期 {item.get('mid_term')}｜{item.get('action')}")
        for row in risk_rows[:6]:
            if str(row.get("stock_id", "")) in emitted:
                continue
            lines.append(
                f"- {row.get('stock_id')} {row.get('stock_name')}：{row.get('risk_status')}｜"
                f"距停損 {_fmt_pct(row.get('stop_gap_pct'))}｜部位 {_fmt_pct(row.get('value_ratio'))}｜"
                f"未實現 {_fmt_money(row.get('pnl'))}｜{row.get('action')}"
            )
        lines.append("不能做：距停損太近、部位過大或資料不足時，不加碼。")
        lines.append("提醒：以上是風控摘要，不是買賣指令。")
        return "\n".join(lines)
    if clean == "watch":
        rows = context.get("watchlist_focus", [])
        recommendation_lines = context.get("recommendation_lines", [])
        if not rows:
            lines = ["【明日觀察名單】目前沒有可排序的既有觀察名單。"]
            lines.extend(recommendation_lines)
            lines.append("下一步：只把候選股加入觀察，技術分低於 55 或跌破停損時不得追價。")
            lines.append("提醒：以上是觀察候選，不是買進建議。")
            return "\n".join(lines)
        lines = ["【明日觀察名單】", f"資料時間：{context.get('summary', {}).get('generated_at', '資料不足')}"]
        for row in rows:
            lines.append(
                f"- {row.get('stock_id')} {row.get('stock_name')}：{_plain_status(row.get('status'))}｜"
                f"買進區 {row.get('buy_zone', '資料不足')}｜R/R {row.get('risk_reward', '--')} {row.get('reward_status', '')}｜"
                f"等待：{row.get('entry_trigger', row.get('next_step', '資料不足'))}｜檢查：{row.get('research_checklist') or row.get('missing', '資料不足')}"
            )
        lines.append("")
        lines.extend(recommendation_lines)
        lines.append("下一步：先看買進區、風險報酬比與不能買原因，不因推薦名單直接買進。")
        lines.append("提醒：以上是觀察候選，不是買進建議。")
        return "\n".join(lines)
    if clean == "discipline":
        trade = context.get("trade_discipline", {})
        lines = [
            "【交易紀律提醒】",
            f"狀態：{trade.get('status')}｜勝率：{_fmt_pct(trade.get('win_rate'))}｜盈虧比：{trade.get('profit_loss_ratio', 0)}｜有效交易：{trade.get('valid_count', 0)}",
        ]
        for item in trade.get("warnings", [])[:5]:
            lines.append(f"- {item}")
        return "\n".join(lines)
    return "支援指令：/status、/today、/todo、/risk、/watch、/recommend、/winsim、/recommendexport、/recommendreview、/news、/alerts、/alertreview、/backtest、/coverage、/syncstatus、/market、/radar、/heatmap、/finmind、/buyzone 3189、/why 3189、/cleanup、/stock 2330、/discipline。"
