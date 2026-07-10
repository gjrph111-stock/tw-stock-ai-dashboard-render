from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from modules.broker_account import read_broker_account_cache, read_broker_positions_cache
from modules.cnyes_openapi import cnyes_openapi_status
from modules.data_loader import get_data_path, read_csv_safe
from modules.decision_center import inspect_watchlist_cache_completeness, read_watchlist_rank_cache
from modules.schedule_center import build_schedule_center_rows, summarize_schedule_center
from modules.shioaji_client import get_shioaji_status


HEALTH_COLUMNS = ["name", "status", "freshness", "last_updated", "detail", "source"]
CODEX_ROOT = Path(__file__).resolve().parents[2]
PORTFOLIO_JSON_PATH = CODEX_ROOT / "portfolio.json"


def _file_mtime(path: Path) -> datetime | None:
    try:
        if not path.exists():
            return None
        return datetime.fromtimestamp(path.stat().st_mtime)
    except Exception:
        return None


def _age_status(last_updated: datetime | None, max_age_hours: float) -> tuple[str, str, str]:
    if last_updated is None:
        return "缺資料", "未建立", ""
    age = datetime.now() - last_updated
    age_hours = age.total_seconds() / 3600
    if age <= timedelta(hours=max_age_hours):
        return "正常", "新鮮", last_updated.strftime("%Y-%m-%d %H:%M")
    return "過期", f"{age_hours:.1f} 小時前", last_updated.strftime("%Y-%m-%d %H:%M")


def _file_health(name: str, filename: str, max_age_hours: float, required_columns: list[str] | None = None) -> dict[str, Any]:
    path = get_data_path(filename)
    last_updated = _file_mtime(path)
    status, freshness, last_text = _age_status(last_updated, max_age_hours)
    data = read_csv_safe(path)
    detail = f"{len(data)} 筆"
    if not path.exists():
        status = "缺資料"
        detail = "檔案尚未建立"
    elif data.empty:
        status = "資料不足" if status == "正常" else status
        detail = "檔案存在但沒有資料"
    if required_columns and not data.empty:
        missing = [column for column in required_columns if column not in data.columns]
        if missing:
            status = "欄位異常"
            detail = "缺欄位：" + "、".join(missing[:5])
    return {"name": name, "status": status, "freshness": freshness, "last_updated": last_text, "detail": detail, "source": filename}


def _json_file_health(name: str, filename: str, max_age_hours: float) -> dict[str, Any]:
    path = get_data_path(filename)
    last_updated = _file_mtime(path)
    status, freshness, last_text = _age_status(last_updated, max_age_hours)
    if not path.exists():
        status = "缺資料"
        detail = "檔案尚未建立"
    else:
        detail = f"{path.stat().st_size:,} bytes"
        if path.stat().st_size <= 2:
            status = "資料不足" if status == "正常" else status
            detail = "檔案存在但內容不足"
    return {"name": name, "status": status, "freshness": freshness, "last_updated": last_text, "detail": detail, "source": filename}


def _watchlist_rank_health() -> dict[str, Any]:
    cache = read_watchlist_rank_cache()
    completeness = inspect_watchlist_cache_completeness(cache=cache)
    path = get_data_path("watchlist_rank_cache.csv")
    last_updated = _file_mtime(path)
    _, freshness, last_text = _age_status(last_updated, 24)
    status = "正常" if completeness.get("is_complete") else "需補齊"
    return {
        "name": "觀察排行快取",
        "status": status,
        "freshness": freshness,
        "last_updated": last_text,
        "detail": completeness.get("message", "觀察排行狀態不明"),
        "source": "watchlist_rank_cache.csv",
    }


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _shares_from_portfolio_json() -> dict[str, int]:
    try:
        payload = json.loads(PORTFOLIO_JSON_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    output: dict[str, int] = {}
    for item in payload.get("holdings", []) if isinstance(payload, dict) else []:
        stock_id = str(item.get("symbol") or item.get("stock_id") or item.get("code") or "").strip()
        shares = int(round(_num(item.get("shares"))))
        if stock_id and shares > 0:
            output[stock_id] = output.get(stock_id, 0) + shares
    return output


def _shares_from_dataframe(data: pd.DataFrame, id_col: str = "stock_id", shares_col: str = "shares") -> dict[str, int]:
    if data.empty or id_col not in data.columns or shares_col not in data.columns:
        return {}
    output: dict[str, int] = {}
    for _, row in data.fillna("").iterrows():
        stock_id = str(row.get(id_col, "") or "").strip()
        shares = int(round(_num(row.get(shares_col))))
        if stock_id and shares > 0:
            output[stock_id] = output.get(stock_id, 0) + shares
    return output


def _shares_from_trades() -> dict[str, int]:
    data = read_csv_safe(get_data_path("trades.csv"))
    if data.empty or not {"stock_id", "side", "shares"}.issubset(data.columns):
        return {}
    output: dict[str, float] = {}
    for _, row in data.fillna("").iterrows():
        stock_id = str(row.get("stock_id", "") or "").strip()
        if not stock_id:
            continue
        shares = _num(row.get("shares"))
        side = str(row.get("side", "") or "").strip()
        if side == "買進":
            output[stock_id] = output.get(stock_id, 0.0) + shares
        elif side == "賣出":
            output[stock_id] = output.get(stock_id, 0.0) - shares
    return {stock_id: int(round(shares)) for stock_id, shares in output.items() if shares > 0}


def _diff_summary(source: dict[str, int], target: dict[str, int]) -> list[str]:
    diffs: list[str] = []
    for stock_id in sorted(set(source) | set(target)):
        if source.get(stock_id, 0) != target.get(stock_id, 0):
            diffs.append(f"{stock_id}:{target.get(stock_id, 0)}->{source.get(stock_id, 0)}")
    return diffs


def _holdings_consistency_health() -> dict[str, Any]:
    broker = _shares_from_dataframe(read_broker_positions_cache())
    portfolio = _shares_from_portfolio_json()
    holdings = _shares_from_dataframe(read_csv_safe(get_data_path("holdings.csv")))
    trades = _shares_from_trades()
    if broker:
        adopted_name = "永豐庫存快取"
        adopted = broker
    elif portfolio:
        adopted_name = "portfolio.json"
        adopted = portfolio
    elif trades:
        adopted_name = "本機交易紀錄"
        adopted = trades
    else:
        adopted_name = "資料不足"
        adopted = holdings

    compared = []
    for name, shares in [("portfolio.json", portfolio), ("holdings.csv", holdings)]:
        if not shares:
            continue
        diffs = _diff_summary(adopted, shares)
        if diffs:
            compared.append(f"{name} 不一致 {len(diffs)} 檔：{', '.join(diffs[:4])}")
    trade_diffs = _diff_summary(adopted, trades) if trades else []
    if adopted_name == "資料不足":
        status = "缺資料"
        detail = "找不到可用持股來源"
    elif compared:
        status = "需同步"
        detail = f"採用 {adopted_name}；" + "；".join(compared[:2])
    else:
        status = "正常"
        trade_note = f"；trades.csv 與實際庫存不同 {len(trade_diffs)} 檔，僅作交易檢討參考。" if trade_diffs else ""
        detail = f"採用 {adopted_name}，{len(adopted)} 檔持股來源一致。{trade_note}"
    return {
        "name": "實際持股一致性",
        "status": status,
        "freshness": "即時比對",
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "detail": detail,
        "source": "broker_positions_cache.csv / portfolio.json / holdings.csv / trades.csv",
    }


def _realtime_stock_snapshot_health() -> dict[str, Any]:
    paths = sorted(get_data_path("").glob("realtime_stock_snapshot_*.json"))
    if not paths:
        return {"name": "個股即時快照", "status": "缺資料", "freshness": "未建立", "last_updated": "", "detail": "尚未建立個股即時 snapshot", "source": "realtime_stock_snapshot_*.json"}
    latest = max((_file_mtime(path) for path in paths), default=None)
    status, freshness, last_text = _age_status(latest, 24)
    return {"name": "個股即時快照", "status": status, "freshness": freshness, "last_updated": last_text, "detail": f"{len(paths)} 檔 snapshot", "source": "realtime_stock_snapshot_*.json"}


def _price_cache_quality_health() -> dict[str, Any]:
    cache_dir = get_data_path("price_cache")
    paths = sorted(cache_dir.glob("*.csv")) if cache_dir.exists() else []
    if not paths:
        return {"name": "價格快取 OHLC 品質", "status": "缺資料", "freshness": "未建立", "last_updated": "", "detail": "尚未建立價格快取", "source": "price_cache/*.csv"}
    checked = 0
    bad_files: list[str] = []
    latest = None
    for path in paths:
        modified = _file_mtime(path)
        if modified is not None:
            latest = max(latest, modified) if latest else modified
        data = read_csv_safe(path)
        if data.empty:
            continue
        checked += 1
        required = {"date", "open", "high", "low", "close", "volume"}
        if not required.issubset(data.columns):
            bad_files.append(path.name)
            continue
        work = data.copy()
        work["date"] = pd.to_datetime(work["date"], errors="coerce")
        for column in ["open", "high", "low", "close", "volume"]:
            work[column] = pd.to_numeric(work[column], errors="coerce")
        valid = work["date"].notna()
        for column in ["open", "high", "low", "close"]:
            valid = valid & work[column].notna() & (work[column] > 0)
        valid = valid & (work["high"] >= work["low"])
        valid = valid & work["open"].between(work["low"], work["high"], inclusive="both")
        valid = valid & work["close"].between(work["low"], work["high"], inclusive="both")
        valid = valid & (work["volume"].fillna(0) >= 0)
        if int((~valid).sum()):
            bad_files.append(path.name)
    _, freshness, last_text = _age_status(latest, 24 * 7)
    if bad_files:
        return {
            "name": "價格快取 OHLC 品質",
            "status": "欄位異常",
            "freshness": freshness,
            "last_updated": last_text,
            "detail": f"{len(bad_files)} 個快取含異常 OHLC：{', '.join(bad_files[:3])}",
            "source": "price_cache/*.csv",
        }
    return {
        "name": "價格快取 OHLC 品質",
        "status": "正常",
        "freshness": freshness,
        "last_updated": last_text,
        "detail": f"已檢查 {checked} 個價格快取，未發現 high/low/open/close 邏輯異常。",
        "source": "price_cache/*.csv",
    }


def _cnyes_openapi_health() -> dict[str, Any]:
    status = cnyes_openapi_status()
    return {
        "name": "鉅亨 OpenAPI",
        "status": "正常" if status.get("enabled") else "未授權",
        "freshness": "即時檢查",
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "detail": status.get("message", "OpenAPI 狀態不明"),
        "source": "CNYES_API_KEY",
    }


def _finmind_health() -> dict[str, Any]:
    try:
        from modules.finmind_client import finmind_status

        status = finmind_status(check_usage=False)
    except Exception as exc:
        return {
            "name": "FinMind 備援",
            "status": "不可用",
            "freshness": "即時檢查",
            "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "detail": f"FinMind 模組讀取失敗：{type(exc).__name__}",
            "source": "FINMIND_API_TOKEN",
        }
    configured = bool(status.get("token_configured"))
    return {
        "name": "FinMind 備援",
        "status": "正常" if configured else "未授權",
        "freshness": "即時檢查",
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "detail": status.get("message", "FinMind 狀態不明"),
        "source": "FINMIND_API_TOKEN",
    }


def _full_market_coverage_health() -> dict[str, Any]:
    try:
        from modules.full_market_sync import coverage_summary

        summary = coverage_summary()
    except Exception as exc:
        return {
            "name": "全市場補齊狀態",
            "status": "資料不足",
            "freshness": "無法讀取",
            "last_updated": "",
            "detail": f"讀取 full_market_coverage.csv 失敗：{type(exc).__name__}",
            "source": "full_market_coverage.csv / full_market_stock_profiles.csv",
        }
    total = int(summary.get("total", 0) or 0)
    complete = int(summary.get("complete_count", 0) or 0)
    if total <= 0:
        status = "缺資料"
        detail = "尚未建立股票主檔或全市場補齊摘要"
    elif complete <= 0:
        status = "需補齊"
        detail = f"股票總數 {total}，尚未完成個股摘要；請執行 full_market_backfill.py。"
    elif complete < total:
        status = "需補齊"
        detail = f"已完成 {complete}/{total}（{summary.get('complete_pct', 0)}%），待補 {summary.get('pending_count', 0)} 檔。"
    else:
        status = "正常"
        detail = f"已完成 {complete}/{total}（{summary.get('complete_pct', 0)}%）。"
    return {
        "name": "全市場補齊狀態",
        "status": status,
        "freshness": "可續跑",
        "last_updated": str(summary.get("latest_updated_at") or ""),
        "detail": detail,
        "source": "full_market_coverage.csv / full_market_stock_profiles.csv",
    }


def _telegram_schedule_health() -> dict[str, Any]:
    try:
        rows = build_schedule_center_rows()
        summary = summarize_schedule_center(rows)
    except Exception:
        summary = {"status": "資料不足", "registered": 0, "total": 0, "missing": 0}
    status_text = str(summary.get("status", "資料不足"))
    status = "正常" if status_text == "全部已註冊" else "部分可用" if status_text == "部分已註冊" else "不可用" if status_text == "不支援" else "需設定"
    return {
        "name": "提醒排程中心",
        "status": status,
        "freshness": f"{summary.get('registered', 0)}/{summary.get('total', 0)}",
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "detail": f"{status_text}；缺 {summary.get('missing', 0)} 個排程",
        "source": "Windows 工作排程",
    }


def _shioaji_health() -> dict[str, Any]:
    status = get_shioaji_status(check_login=True)
    ok = bool(status.get("login_ok"))
    ca_ok = bool(status.get("ca_ok"))
    detail = status.get("message", "")
    if ok and ca_ok:
        level = "正常"
    elif ok:
        level = "部分可用"
    else:
        level = "不可用"
    return {
        "name": "Shioaji API",
        "status": level,
        "freshness": "即時檢查",
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "detail": f"登入：{'成功' if ok else '失敗'}；CA：{'成功' if ca_ok else '未啟用或失敗'}；{detail}",
        "source": "永豐 Shioaji",
    }


def build_data_health_report(check_shioaji: bool = True) -> dict[str, Any]:
    rows = [
        _file_health("券商庫存快取", "broker_positions_cache.csv", 8, ["stock_id", "shares", "avg_price"]),
        _holdings_consistency_health(),
        _file_health("本機持股快取", "holdings.csv", 24, ["stock_id", "stock_name", "shares", "cost_price"]),
        _file_health("交易紀錄", "trades.csv", 24 * 14, ["date", "stock_id", "side", "shares", "price"]),
        _price_cache_quality_health(),
        _file_health("月營收", "monthly_revenue_cache.csv", 24 * 45, ["stock_id", "revenue_month", "yoy_pct", "mom_pct"]),
        _file_health("籌碼快取", "chip_cache.csv", 24 * 5, ["stock_id"]),
        _file_health("400張大戶快取", "major_holder_cache.csv", 24 * 14, ["stock_id", "date", "holders_400_lot", "holders_400_lot_change"]),
        _file_health("股票主檔", "stock_master.csv", 24 * 30, ["stock_id", "stock_name", "market", "industry"]),
        _full_market_coverage_health(),
        _file_health("市場雷達快取", "market_radar_snapshot.csv", 24, ["stock_id", "industry", "change_pct", "amount", "source"]),
        _file_health("族群回測快取", "theme_backtest_results.csv", 24 * 7, ["event_id", "topic", "stock_id", "return_3d_pct", "data_status"]),
        _file_health("提醒成效快取", "alert_effectiveness_results.csv", 24 * 7, ["created_at", "stock_id", "alert_type", "return_3d_pct", "data_status"]),
        _file_health("推薦成效快取", "watchlist_recommendation_effectiveness.csv", 24 * 7, ["generated_at", "stock_id", "return_3d_pct", "data_status"]),
        _json_file_health("推薦調權快取", "recommendation_weight_adjustments.json", 24 * 7),
        _file_health("FinMind 衍生性商品快取", "finmind_derivatives_summary.csv", 24, ["date", "category", "product_id", "source_status"]),
        _file_health("觀察名單", "watchlist.csv", 24 * 14, ["stock_id", "stock_name"]),
        _watchlist_rank_health(),
        _file_health("觀察決策紀錄", "watchlist_decision_log.csv", 24 * 7, ["logged_at", "stock_id", "status", "buy_zone"]),
        _file_health("新聞事件", "news_items.csv", 24, ["item_id", "fetched_at", "source_name", "title", "fetch_status"]),
        _file_health("操盤雷達快取", "news_event_radar.csv", 24, ["stock_id", "latest_title", "radar_status"]),
        _json_file_health("市場即時快照", "realtime_market_snapshot.json", 1),
        _realtime_stock_snapshot_health(),
        _cnyes_openapi_health(),
        _finmind_health(),
        _telegram_schedule_health(),
    ]
    if check_shioaji:
        rows.insert(0, _shioaji_health())

    bad_statuses = {"缺資料", "過期", "欄位異常", "不可用", "需設定", "需補齊", "需同步"}
    warning_statuses = {"資料不足", "部分可用", "未授權"}
    issue_count = sum(1 for row in rows if row["status"] in bad_statuses)
    warning_count = sum(1 for row in rows if row["status"] in warning_statuses)
    if issue_count:
        summary_status = "需處理"
    elif warning_count:
        summary_status = "部分可用"
    else:
        summary_status = "正常"
    return {
        "status": summary_status,
        "issue_count": issue_count,
        "warning_count": warning_count,
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "rows": rows,
    }


def summarize_data_health_for_push() -> str:
    report = build_data_health_report(check_shioaji=False)
    rows = report["rows"]
    issues = [row for row in rows if row["status"] not in {"正常"}]
    if not issues:
        return f"資料健康：正常，檢查時間 {report['checked_at']}。"
    parts = [f"資料健康：{report['status']}，異常/提醒 {len(issues)} 項。"]
    for row in issues[:5]:
        parts.append(f"- {row['name']}：{row['status']}，{row['detail']}")
    return "\n".join(parts)


def broker_cache_summary() -> dict[str, Any]:
    positions = read_broker_positions_cache()
    account = read_broker_account_cache()
    return {
        "positions_count": len(positions),
        "account_metrics_count": len(account),
        "positions_updated": positions["fetched_at"].max() if not positions.empty and "fetched_at" in positions.columns else "",
        "account_updated": account["fetched_at"].max() if not account.empty and "fetched_at" in account.columns else "",
    }
