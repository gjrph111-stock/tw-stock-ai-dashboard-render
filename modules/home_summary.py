from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, time
from pathlib import Path
from typing import Any

import pandas as pd

from modules.asset_classifier import filter_active_rows
from modules.asset_classifier import classify_asset
from modules.data_loader import get_data_path, get_price_cache_path, read_csv_safe
from modules.decision_center import read_watchlist_rank_cache
from modules.full_market_sync import coverage_summary
from modules.portfolio_risk import load_current_holdings_with_source
from modules.risk_manager import calculate_stop_loss
from modules.shioaji_client import get_shioaji_status
from modules.stock_master import lookup_stock, resolve_stock_name


CODEX_ROOT = Path(__file__).resolve().parents[2]
INTRADAY_TASK_NAME = "CodexStockIntradayMonitor"


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _mtime_text(path: Path) -> str:
    if not path.exists():
        return ""
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _safe_csv_mtime(filename: str) -> str:
    return _mtime_text(get_data_path(filename))


def _latest_cached_close(stock_id: str, fallback: float) -> float:
    for period in ["1mo", "3mo", "6mo"]:
        path = get_price_cache_path(stock_id, period)
        data = read_csv_safe(path)
        if data.empty or "close" not in data.columns:
            continue
        close = pd.to_numeric(data["close"], errors="coerce").dropna()
        if not close.empty:
            return float(close.iloc[-1])
    return fallback


def _risk_status(value_ratio: float, stop_gap_pct: float, pnl_pct: float, cost_price: float, current_price: float) -> tuple[str, str]:
    if current_price and cost_price and current_price < cost_price * 0.92:
        return "風控優先", "低於成本 8% 以上，先檢查停損紀律與部位大小。"
    if stop_gap_pct <= 2:
        return "風控優先", "距離停損 2% 內，避免加碼並檢查是否需要減碼。"
    if value_ratio >= 35:
        return "減碼觀察", "單檔曝險超過 35%，需要控制集中度。"
    if pnl_pct >= 8 and stop_gap_pct > 4:
        return "續抱", "已有成本優勢，使用移動停利保護獲利。"
    return "觀察", "等待技術、量價與籌碼同步確認。"


def build_portfolio_risk_report_fast(holdings: pd.DataFrame, source_meta: dict[str, Any]) -> dict[str, Any]:
    if holdings is None or holdings.empty:
        return {
            "status": "資料不足",
            "summary": {"total_value": 0, "risk_count": 0, "top_ratio": 0, "max_loss_at_stop": 0},
            "rows": [],
            "industry_rows": [],
            "savings_summary": {"count": 0, "market_value": 0, "hidden": True},
            "source": source_meta,
        }
    base_rows: list[dict[str, Any]] = []
    savings_count = 0
    savings_value = 0.0
    for _, row in holdings.fillna("").iterrows():
        stock_id = str(row.get("stock_id", "")).strip()
        if not stock_id:
            continue
        stock_name = str(row.get("stock_name", "") or resolve_stock_name(stock_id, stock_id))
        shares = _num(row.get("shares"))
        cost_price = _num(row.get("cost_price"))
        broker_last_price = _num(row.get("broker_last_price"))
        current_price = _latest_cached_close(stock_id, broker_last_price or cost_price)
        value = shares * current_price
        asset = classify_asset(stock_id, stock_name)
        if asset.get("is_savings"):
            savings_count += 1
            savings_value += value
            continue
        cost_value = shares * cost_price
        pnl = value - cost_value if cost_price else 0.0
        pnl_pct = pnl / cost_value * 100 if cost_value else 0.0
        stop_price = 0.0
        if current_price:
            stop_loss = calculate_stop_loss({"close": current_price, "recent_low": current_price * 0.95, "ma20": current_price * 0.96, "ma60": current_price * 0.92})
            stop_price = _num(stop_loss.get("short_stop")) or current_price * 0.95
        max_loss_at_stop = max(0.0, (current_price - stop_price) * shares) if stop_price else 0.0
        stop_gap_pct = (current_price - stop_price) / current_price * 100 if current_price and stop_price else 0.0
        info = lookup_stock(stock_id) or {}
        base_rows.append(
            {
                "stock_id": stock_id,
                "stock_name": stock_name,
                "industry": str(info.get("industry") or info.get("market") or "未分類"),
                "shares": shares,
                "cost_price": cost_price,
                "current_price": current_price,
                "market_value": value,
                "pnl": pnl,
                "pnl_pct": pnl_pct,
                "stop_price": stop_price,
                "stop_gap_pct": stop_gap_pct,
                "max_loss_at_stop": max_loss_at_stop,
            }
        )
    if not base_rows:
        return {
            "status": "無主動操作持股",
            "summary": {"total_value": 0, "risk_count": 0, "top_ratio": 0, "max_loss_at_stop": 0, "industry_count": 0},
            "rows": [],
            "industry_rows": [],
            "savings_summary": {"count": savings_count, "market_value": round(savings_value, 2), "hidden": True},
            "source": source_meta,
        }
    total_value = sum(row["market_value"] for row in base_rows)
    industry_values: dict[str, float] = {}
    for row in base_rows:
        value_ratio = row["market_value"] / total_value * 100 if total_value else 0.0
        status, action = _risk_status(value_ratio, row["stop_gap_pct"], row["pnl_pct"], row["cost_price"], row["current_price"])
        row["value_ratio"] = round(value_ratio, 2)
        row["risk_status"] = status
        row["action"] = action
        industry_values[row["industry"]] = industry_values.get(row["industry"], 0.0) + row["market_value"]
    industry_rows = [
        {"industry": industry, "market_value": value, "ratio": round(value / total_value * 100, 2) if total_value else 0.0}
        for industry, value in sorted(industry_values.items(), key=lambda item: item[1], reverse=True)
    ]
    risk_count = sum(1 for row in base_rows if row["risk_status"] in {"風控優先", "減碼觀察"})
    top_ratio = max((row["value_ratio"] for row in base_rows), default=0.0)
    max_loss_at_stop = sum(row["max_loss_at_stop"] for row in base_rows)
    status = "風控優先" if any(row["risk_status"] == "風控優先" for row in base_rows) else "留意集中" if top_ratio >= 35 else "正常"
    return {
        "status": status,
        "summary": {
            "total_value": round(total_value, 2),
            "risk_count": risk_count,
            "top_ratio": round(top_ratio, 2),
            "max_loss_at_stop": round(max_loss_at_stop, 2),
            "industry_count": len(industry_rows),
        },
        "rows": sorted(base_rows, key=lambda item: item["market_value"], reverse=True),
        "industry_rows": industry_rows,
        "savings_summary": {"count": savings_count, "market_value": round(savings_value, 2), "hidden": True},
        "source": source_meta,
    }


def read_latest_data_health_summary() -> dict[str, Any]:
    """首頁只讀每日同步紀錄，不掃描所有價格快取。"""
    log = read_csv_safe(get_data_path("daily_sync_log.csv"))
    if log.empty or "step" not in log.columns:
        return {
            "status": "資料不足",
            "checked_at": "",
            "detail": "尚未建立 daily_sync_log.csv，請先執行一次同步。",
        }
    health = log[log["step"].astype(str) == "資料健康"].fillna("")
    if health.empty:
        latest = log.fillna("").tail(1).iloc[0].to_dict()
        return {
            "status": "待檢查",
            "checked_at": str(latest.get("created_at", "")),
            "detail": "最近同步未留下資料健康摘要；可在後台手動重新檢查。",
        }
    latest = health.tail(1).iloc[0].to_dict()
    message = str(latest.get("message", "")).strip()
    status = message.split("｜", 1)[0].strip() if message else str(latest.get("status", "資料不足"))
    return {
        "status": status or "資料不足",
        "checked_at": str(latest.get("created_at", "")),
        "detail": message or "資料健康摘要缺少說明。",
    }


def read_price_cache_summary() -> dict[str, Any]:
    cache_dir = get_data_path("price_cache")
    if not cache_dir.exists():
        return {
            "status": "缺資料",
            "file_count": 0,
            "last_updated": "",
            "detail": "尚未建立價格快取資料夾。",
        }
    file_count = 0
    latest_mtime = 0.0
    try:
        with os.scandir(cache_dir) as entries:
            for entry in entries:
                if not entry.is_file() or not entry.name.endswith(".csv"):
                    continue
                file_count += 1
                try:
                    latest_mtime = max(latest_mtime, entry.stat().st_mtime)
                except OSError:
                    continue
    except OSError:
        return {
            "status": "讀取失敗",
            "file_count": 0,
            "last_updated": "",
            "detail": "價格快取資料夾暫時無法讀取。",
        }
    last_updated = datetime.fromtimestamp(latest_mtime).strftime("%Y-%m-%d %H:%M:%S") if latest_mtime else ""
    return {
        "status": "快取已建立" if file_count else "缺資料",
        "file_count": file_count,
        "last_updated": last_updated,
        "detail": f"已建立 {file_count:,} 個價格快取檔；首頁不逐檔掃 OHLC。",
    }


def read_market_snapshot_fast() -> dict[str, Any]:
    path = get_data_path("realtime_market_snapshot.json")
    snapshot = _read_json(path)
    items = snapshot.get("items") or []
    return {
        "status": "已建立" if items else "缺資料",
        "updated_at": str(snapshot.get("updated_at", "")),
        "item_count": len(items),
        "last_modified": _mtime_text(path),
        "detail": f"{len(items)} 個市場報價項目" if items else "尚無市場即時快照。",
    }


def read_finmind_status_fast() -> dict[str, Any]:
    try:
        from modules.finmind_client import finmind_status

        return finmind_status(check_usage=False)
    except Exception as exc:
        return {
            "enabled": False,
            "token_configured": False,
            "status": "不可用",
            "message": f"FinMind 模組讀取失敗：{type(exc).__name__}",
            "source": "FINMIND_API_TOKEN",
        }


def read_market_radar_summary_fast() -> dict[str, Any]:
    try:
        from modules.market_radar import market_radar_snapshot_path, read_market_radar_snapshot, summarize_market_radar

        data = read_market_radar_snapshot()
        path = market_radar_snapshot_path()
        summary = summarize_market_radar(data)
        return {
            "status": "已建立" if not data.empty else "缺資料",
            "row_count": int(len(data)),
            "last_updated": _mtime_text(path),
            "top_industry": summary.get("top_industry", "資料不足"),
            "weak_industry": summary.get("weak_industry", "資料不足"),
            "detail": f"最強 {summary.get('top_industry', '資料不足')}｜最弱 {summary.get('weak_industry', '資料不足')}｜{len(data)} 檔",
        }
    except Exception as exc:
        return {
            "status": "讀取失敗",
            "row_count": 0,
            "last_updated": "",
            "top_industry": "資料不足",
            "weak_industry": "資料不足",
            "detail": f"市場雷達摘要讀取失敗：{type(exc).__name__}",
        }


def read_watchlist_focus_fast(limit: int = 5) -> list[dict[str, Any]]:
    cache = read_watchlist_rank_cache()
    if cache.empty:
        return []
    data = cache.copy().fillna("")
    if "error" in data.columns:
        data = data[~data["error"].astype(str).str.strip().astype(bool)]
    if data.empty:
        return []
    score_col = "readiness_score" if "readiness_score" in data.columns else "rank_score"
    data["_score"] = pd.to_numeric(data.get(score_col, 0), errors="coerce").fillna(0)
    data = data.sort_values("_score", ascending=False).head(limit)
    rows: list[dict[str, Any]] = []
    for _, row in data.iterrows():
        rows.append(
            {
                "stock_id": row.get("stock_id", ""),
                "stock_name": row.get("stock_name", ""),
                "status": row.get("buy_readiness_status", row.get("watch_status", "資料不足")),
                "score": row.get("readiness_score", row.get("rank_score", 0)),
                "buy_zone": row.get("buy_price_zone", "資料不足"),
                "risk_reward": row.get("risk_reward_ratio", "--"),
                "reward_status": row.get("reward_risk_status", "資料不足"),
                "missing": row.get("failed_checks", row.get("watch_missing", "")),
                "entry_trigger": row.get("entry_trigger", row.get("next_step", "")),
                "next_step": row.get("review_task", row.get("next_step", "")),
                "rotation_status": row.get("rotation_status", ""),
                "candidate_expires_at": str(row.get("candidate_expires_at", ""))[:10],
            }
        )
    return rows


def read_news_impact_summary_fast(limit: int = 3) -> dict[str, Any]:
    data = read_csv_safe(get_data_path("news_impact_events.csv"))
    if data.empty:
        return {"status": "資料不足", "count": 0, "latest": "", "top_title": "尚無重大新聞", "rows": []}
    work = data.copy().fillna("")
    work["impact_score"] = pd.to_numeric(work.get("impact_score", 0), errors="coerce").fillna(0)
    work = work.sort_values(["impact_score", "published"], ascending=[False, False])
    return {
        "status": "ok",
        "count": int(len(work)),
        "latest": str(work.iloc[0].get("published", "") or ""),
        "top_title": str(work.iloc[0].get("title", "") or "重大新聞"),
        "rows": work.head(limit).to_dict("records"),
    }


def _build_priority_actions_fast(
    portfolio_risk: dict[str, Any],
    data_health_summary: dict[str, Any],
    watch_focus: list[dict[str, Any]],
) -> list[dict[str, str]]:
    actions: list[dict[str, str]] = []
    for row in portfolio_risk.get("rows", []):
        if row.get("risk_status") in {"風控優先", "減碼觀察"}:
            actions.append(
                {
                    "title": f"{row.get('stock_name', '')} {row.get('stock_id', '')}".strip(),
                    "stock_id": str(row.get("stock_id", "")),
                    "stock_name": str(row.get("stock_name", "")),
                    "status": str(row.get("risk_status", "風控")),
                    "source": "持股風控",
                    "reason": str(row.get("action", "")),
                    "next_step": f"先看停損 {row.get('stop_price', '--')} 與部位占比 {row.get('value_ratio', '--')}%，不要加碼。",
                }
            )
    if data_health_summary.get("status") not in {"正常", "ok"}:
        actions.append(
            {
                "title": "資料健康",
                "stock_id": "",
                "stock_name": "資料健康",
                "status": str(data_health_summary.get("status", "需確認")),
                "source": "同步摘要",
                "reason": str(data_health_summary.get("detail", "")),
                "next_step": "需要時按後台「重新檢查完整資料健康」。",
            }
        )
    news_summary = read_news_impact_summary_fast(limit=1)
    if int(news_summary.get("count", 0) or 0) > 0:
        top = (news_summary.get("rows") or [{}])[0]
        actions.append(
            {
                "title": "重大新聞待確認",
                "stock_id": "",
                "stock_name": "重大新聞",
                "status": str(top.get("impact_level", "需確認")),
                "source": "news_impact_events.csv",
                "reason": str(top.get("title", news_summary.get("top_title", "重大新聞"))),
                "next_step": str(top.get("next_check", "到操盤雷達查看來源與受影響股票。")),
            }
        )
    for item in watch_focus[:2]:
        if str(item.get("status", "")) not in {"可列入買進準備", "可追蹤"}:
            actions.append(
                {
                    "title": f"{item.get('stock_name', '')} {item.get('stock_id', '')}".strip(),
                    "stock_id": str(item.get("stock_id", "")),
                    "stock_name": str(item.get("stock_name", "")),
                    "status": str(item.get("status", "觀察")),
                    "source": "觀察排行快取",
                    "reason": str(item.get("missing", "")),
                    "next_step": str(item.get("next_step") or item.get("entry_trigger") or "等待條件補齊。"),
                }
            )
    if not actions:
        actions.append(
            {
                "title": "今日優先處理",
                "stock_id": "",
                "stock_name": "今日優先處理",
                "status": "無重大急件",
                "source": "快取摘要",
                "reason": "目前沒有明確持股風控或資料異常。",
                "next_step": "照原策略觀察，不因短線波動增加交易。",
            }
        )
    return actions[:6]


def _read_task_status(task_name: str) -> dict[str, str]:
    if os.name != "nt":
        return {"exists": "false", "message": "雲端或非 Windows 環境不支援本機 schtasks。"}
    try:
        completed = subprocess.run(
            ["schtasks", "/Query", "/TN", task_name, "/FO", "LIST"],
            cwd=str(CODEX_ROOT),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            encoding="utf-8",
            errors="replace",
        )
    except Exception as exc:
        return {"exists": "false", "message": f"排程查詢失敗：{type(exc).__name__}"}
    output = (completed.stdout or "") + "\n" + (completed.stderr or "")
    if completed.returncode != 0:
        return {"exists": "false", "message": "尚未建立盤中監控排程。"}
    parsed: dict[str, str] = {"exists": "true", "message": "盤中監控排程已建立。"}
    for line in output.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        normalized = " ".join(key.strip().lower().split())
        value = value.strip()
        if normalized in {"status", "狀態"}:
            parsed["task_status"] = value
        elif normalized in {"next run time", "下次執行時間"}:
            parsed["next_run"] = value
        elif normalized in {"taskname", "工作名稱"}:
            parsed["task_name"] = value
    return parsed


def read_intraday_monitor_status() -> dict[str, Any]:
    now = datetime.now()
    is_weekday = now.weekday() < 5
    in_session = is_weekday and time(9, 0) <= now.time() <= time(13, 30)
    task = _read_task_status(INTRADAY_TASK_NAME)
    exists = task.get("exists") == "true"
    if not exists:
        state = "未啟用"
        detail = task.get("message", "尚未建立盤中監控排程。")
    elif in_session:
        state = "已排程"
        detail = "目前為台股盤中時段，排程應每 5 分鐘檢查。"
    else:
        state = "待命（非盤中）"
        detail = "盤中監控只在平日 09:00-13:30 執行；非盤中不是故障。"
    return {
        "state": state,
        "detail": detail,
        "task_exists": exists,
        "task_status": task.get("task_status", ""),
        "next_run": task.get("next_run", ""),
        "checked_at": _now_text(),
    }


def load_home_summary_fast() -> dict[str, Any]:
    holdings_df, holdings_source = load_current_holdings_with_source()
    watchlist = filter_active_rows(read_csv_safe(get_data_path("watchlist.csv")), "stock_id", "stock_name")
    portfolio_risk = build_portfolio_risk_report_fast(holdings_df, holdings_source)
    data_health_summary = read_latest_data_health_summary()
    price_cache = read_price_cache_summary()
    market_snapshot = read_market_snapshot_fast()
    finmind_status = read_finmind_status_fast()
    market_radar = read_market_radar_summary_fast()
    news_impact = read_news_impact_summary_fast()
    market_coverage = coverage_summary()
    watch_focus = read_watchlist_focus_fast(limit=5)
    priority_actions = _build_priority_actions_fast(portfolio_risk, data_health_summary, watch_focus)
    risk_count = int(portfolio_risk.get("summary", {}).get("risk_count", 0) or 0)
    assistant_status = "先補資料" if data_health_summary.get("status") not in {"正常", "ok"} else "風控優先" if risk_count else "可觀察"
    headline = (
        f"目前持股總曝險約 {_num(portfolio_risk.get('summary', {}).get('total_value', 0)):,.0f}，"
        f"風控持股 {risk_count} 檔，資料健康為 {data_health_summary.get('status', '資料不足')}。"
    )
    return {
        "generated_at": _now_text(),
        "holdings_source": holdings_source,
        "watch_count": int(len(watchlist)) if watchlist is not None else 0,
        "portfolio_risk": portfolio_risk,
        "portfolio_summary": portfolio_risk.get("summary", {}),
        "assistant_summary": {
            "status": assistant_status,
            "headline": headline,
            "data_health": data_health_summary.get("status", "資料不足"),
            "generated_at": data_health_summary.get("checked_at") or _now_text(),
            "market_coverage_status": market_coverage.get("status", "資料不足"),
            "market_complete_pct": market_coverage.get("complete_pct", 0),
        },
        "priority_actions": priority_actions,
        "dont_do": [
            "沒有停損價不進場",
            "技術分未更新不追價",
            "新聞題材不當買點",
            "風控持股先處理",
            "資料健康未確認時不重倉",
        ],
        "watch_focus": watch_focus,
        "data_health_rows": [
            {
                "name": "資料健康摘要",
                "status": data_health_summary.get("status", "資料不足"),
                "freshness": data_health_summary.get("checked_at", ""),
                "detail": data_health_summary.get("detail", ""),
                "source": "daily_sync_log.csv",
            },
            {
                "name": "價格快取摘要",
                "status": price_cache.get("status", "資料不足"),
                "freshness": price_cache.get("last_updated", ""),
                "detail": price_cache.get("detail", ""),
                "source": "data/price_cache",
            },
            {
                "name": "實際持股來源",
                "status": holdings_source.get("source", "資料不足"),
                "freshness": str(holdings_source.get("synced_at", "") or ""),
                "detail": f"首頁採用 {holdings_source.get('source', '資料不足')}；排除儲蓄資產 {(portfolio_risk.get('savings_summary') or {}).get('count', 0)} 檔。",
                "source": "broker_positions_cache.csv / portfolio.json / trades.csv",
            },
            {
                "name": "全市場補齊",
                "status": market_coverage.get("status", "資料不足"),
                "freshness": str(market_coverage.get("latest_updated_at") or ""),
                "detail": f"完成 {market_coverage.get('complete_count', 0)}/{market_coverage.get('total', 0)}（{market_coverage.get('complete_pct', 0)}%），錯誤 {market_coverage.get('error_count', 0)}。",
                "source": "full_market_coverage.csv",
            },
            {
                "name": "重大新聞雷達",
                "status": news_impact.get("status", "資料不足"),
                "freshness": news_impact.get("latest", ""),
                "detail": f"命中 {news_impact.get('count', 0)} 筆；最高優先：{news_impact.get('top_title', '尚無重大新聞')}",
                "source": "news_impact_events.csv",
            },
            {
                "name": "市場即時快照",
                "status": market_snapshot.get("status", "資料不足"),
                "freshness": market_snapshot.get("last_modified", ""),
                "detail": market_snapshot.get("detail", ""),
                "source": "realtime_market_snapshot.json",
            },
            {
                "name": "FinMind 備援",
                "status": finmind_status.get("status", "未設定"),
                "freshness": "環境變數",
                "detail": finmind_status.get("message", ""),
                "source": "FINMIND_API_TOKEN",
            },
            {
                "name": "市場雷達",
                "status": market_radar.get("status", "資料不足"),
                "freshness": market_radar.get("last_updated", ""),
                "detail": market_radar.get("detail", ""),
                "source": "market_radar_snapshot.csv",
            },
        ],
        "freshness_rows": [
            {"name": "券商庫存", "status": "快取", "filename": "broker_positions_cache.csv", "last_updated": _safe_csv_mtime("broker_positions_cache.csv"), "next_step": "必要時到持股管理同步券商帳務。"},
            {"name": "觀察排行", "status": "快取", "filename": "watchlist_rank_cache.csv", "last_updated": _safe_csv_mtime("watchlist_rank_cache.csv"), "next_step": "必要時到觀察名單重建排行。"},
            {"name": "全市場覆蓋", "status": market_coverage.get("status", "資料不足"), "filename": "full_market_coverage.csv", "last_updated": _safe_csv_mtime("full_market_coverage.csv"), "next_step": "用 full_market_backfill.py 補齊。"},
            {"name": "市場雷達", "status": market_radar.get("status", "資料不足"), "filename": "market_radar_snapshot.csv", "last_updated": _safe_csv_mtime("market_radar_snapshot.csv"), "next_step": "到市場雷達頁更新。"},
            {"name": "每日同步紀錄", "status": data_health_summary.get("status", "資料不足"), "filename": "daily_sync_log.csv", "last_updated": _safe_csv_mtime("daily_sync_log.csv"), "next_step": "必要時按完整手動同步。"},
        ],
        "market_coverage": market_coverage,
        "market_snapshot": market_snapshot,
        "market_radar": market_radar,
        "finmind_status": finmind_status,
        "shioaji_status": get_shioaji_status(check_login=False),
        "intraday_status": read_intraday_monitor_status(),
    }
