from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from modules.backup_manager import backup_data_files
from modules.broker_account import fetch_broker_account_snapshot, sync_holdings_cache_from_broker
from modules.chip_data import refresh_chip_cache
from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe
from modules.data_health import build_data_health_report
from modules.decision_center import refresh_watchlist_rank_cache
from modules.financial_metrics import refresh_financial_metrics_for_stocks
from modules.fundamentals import refresh_monthly_revenue
from modules.news_analyzer import refresh_news_event_pipeline
from modules.portfolio_ledger import build_holdings_from_trades, read_trades
from modules.portfolio_pnl import refresh_portfolio_daily_pnl
from modules.stock_master import refresh_stock_master
from modules.major_holder_data import refresh_major_holder_cache_for_stocks


SYNC_COLUMNS = ["created_at", "mode", "status", "step", "message"]
PROJECT_ROOT = Path(__file__).resolve().parents[1]
CODEX_ROOT = PROJECT_ROOT.parent
RUN_ANALYSIS = CODEX_ROOT / "run_analysis.py"


def sync_log_path():
    return get_data_path("daily_sync_log.csv")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _row(mode: str, status: str, step: str, message: str) -> dict[str, str]:
    return {"created_at": _now(), "mode": mode, "status": status, "step": step, "message": str(message or "")[:500]}


def _run_refresh_command() -> tuple[str, str]:
    if not RUN_ANALYSIS.exists():
        return "warning", "找不到 D:\\CODEX\\run_analysis.py，略過市場 refresh。"
    completed = subprocess.run(
        [sys.executable, str(RUN_ANALYSIS), "refresh"],
        cwd=str(CODEX_ROOT),
        capture_output=True,
        text=True,
        timeout=420,
        check=False,
        encoding="utf-8",
        errors="replace",
    )
    output = ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()
    if completed.returncode == 0:
        return "ok", output.splitlines()[-1] if output else "市場資料 refresh 完成。"
    return "warning", output.splitlines()[-1] if output else f"refresh 回傳 {completed.returncode}"


def _save_log(rows: list[dict[str, str]]) -> None:
    import pandas as pd

    path = sync_log_path()
    existing = pd.read_csv(path, dtype=str, encoding="utf-8-sig") if path.exists() else pd.DataFrame(columns=SYNC_COLUMNS)
    updated = pd.concat([existing, pd.DataFrame(rows, columns=SYNC_COLUMNS)], ignore_index=True).tail(300)
    save_csv_safe(updated[SYNC_COLUMNS], path)


def _collect_sync_stock_ids(*sources: Any) -> list[str]:
    import pandas as pd

    ids: set[str] = set()
    for source in sources:
        if source is None:
            continue
        if isinstance(source, pd.DataFrame):
            rows = source.to_dict("records")
        elif isinstance(source, list):
            rows = source
        else:
            rows = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            for key in ("stock_id", "symbol", "code"):
                value = str(row.get(key, "") or "").strip()
                if value:
                    ids.add(value)
    watchlist = get_data_path("watchlist.csv")
    if watchlist.exists():
        try:
            watch_rows = pd.read_csv(watchlist, dtype=str, encoding="utf-8-sig").fillna("").to_dict("records")
            for row in watch_rows:
                value = str(row.get("stock_id", "") or "").strip()
                if value:
                    ids.add(value)
        except Exception:
            pass
    return sorted(ids)


def run_daily_sync(mode: str = "manual") -> dict[str, Any]:
    clean_mode = mode if mode in {"pre_open", "after_close", "manual"} else "manual"
    rows: list[dict[str, str]] = []

    backup_results = backup_data_files(["holdings.csv", "trades.csv", "watchlist.csv", "broker_positions_cache.csv"], reason=f"{clean_mode} 同步前備份")
    rows.append(_row(clean_mode, "ok", "備份", f"完成 {sum(1 for item in backup_results if item.get('ok'))} 個檔案備份。"))

    trades = read_trades(init_from_holdings=False)
    local_holdings = build_holdings_from_trades(trades)

    snapshot = fetch_broker_account_snapshot(write_cache=True)
    broker_positions = snapshot.get("positions") if isinstance(snapshot, dict) else []
    if snapshot.get("status") in {"ok", "partial"}:
        sync_holdings_cache_from_broker(local_holdings, broker_positions)
        rows.append(_row(clean_mode, snapshot.get("status", "ok"), "永豐帳務", snapshot.get("message", "帳務同步完成。")))
    else:
        rows.append(_row(clean_mode, "warning", "永豐帳務", snapshot.get("message", "帳務同步失敗，保留舊快取。")))

    try:
        if str(CODEX_ROOT) not in sys.path:
            sys.path.insert(0, str(CODEX_ROOT))
        from stock_bot.dashboard_sync import sync_dashboard_portfolio

        portfolio_sync = sync_dashboard_portfolio(dry_run=False)
        rows.append(_row(clean_mode, "ok" if portfolio_sync.get("ok") else "warning", "portfolio.json", portfolio_sync.get("message", "portfolio.json 同步狀態不明。")))
    except Exception as exc:
        rows.append(_row(clean_mode, "warning", "portfolio.json", f"{type(exc).__name__}: {exc}"))

    if clean_mode in {"pre_open", "after_close", "manual"}:
        status, message = _run_refresh_command()
        step = "盤後市場資料" if clean_mode == "after_close" else "市場資料"
        rows.append(_row(clean_mode, status, step, message))
        try:
            pnl_status = refresh_portfolio_daily_pnl()
            rows.append(_row(clean_mode, pnl_status.get("status", "ok"), "綜合損益", pnl_status.get("message", "4 月起綜合損益已更新。")))
        except Exception as exc:
            rows.append(_row(clean_mode, "warning", "綜合損益", f"{type(exc).__name__}: 綜合損益更新失敗，保留舊快取。"))

    if clean_mode in {"after_close", "manual"}:
        try:
            from modules.finmind_client import finmind_status

            finmind = finmind_status(check_usage=False)
            rows.append(_row(clean_mode, "ok", "FinMind 備援", finmind.get("message", "FinMind 狀態不明")))
        except Exception as exc:
            rows.append(_row(clean_mode, "warning", "FinMind 備援", f"{type(exc).__name__}: FinMind 狀態檢查失敗"))
        try:
            _, stock_status = refresh_stock_master()
            rows.append(_row(clean_mode, "ok", "股票主檔", "；".join(f"{k}={v}" for k, v in stock_status.items())))
        except Exception as exc:
            rows.append(_row(clean_mode, "warning", "股票主檔", f"{type(exc).__name__}: {exc}"))
        try:
            _, revenue_status = refresh_monthly_revenue()
            rows.append(_row(clean_mode, "ok", "月營收", "；".join(f"{k}={v}" for k, v in revenue_status.items())))
        except Exception as exc:
            rows.append(_row(clean_mode, "warning", "月營收", f"{type(exc).__name__}: {exc}"))
        try:
            stock_ids = _collect_sync_stock_ids(local_holdings, broker_positions)
            _, financial_status = refresh_financial_metrics_for_stocks(stock_ids)
            rows.append(_row(clean_mode, "ok", "基本面財務", f"已更新 {len(financial_status)} 檔 EPS / 毛利率 / 現金流快取。"))
        except Exception as exc:
            rows.append(_row(clean_mode, "warning", "基本面財務", f"{type(exc).__name__}: {exc}"))
        try:
            _, chip_status = refresh_chip_cache()
            rows.append(_row(clean_mode, "ok", "籌碼", "；".join(f"{k}={v}" for k, v in chip_status.items())))
        except Exception as exc:
            rows.append(_row(clean_mode, "warning", "籌碼", f"{type(exc).__name__}: {exc}"))
        try:
            stock_ids = _collect_sync_stock_ids(local_holdings, broker_positions)
            stock_names = {}
            for source in [local_holdings, read_csv_safe(get_data_path("watchlist.csv"))]:
                if source is not None and not source.empty:
                    for item in source.fillna("").to_dict("records"):
                        sid = str(item.get("stock_id", "") or "").strip()
                        name = str(item.get("stock_name", "") or "").strip()
                        if sid and name:
                            stock_names[sid] = name
            _, holder_status = refresh_major_holder_cache_for_stocks(stock_ids, stock_names=stock_names, write_cache=True, max_stocks=80)
            rows.append(_row(clean_mode, "ok" if holder_status.get("updated_count", 0) else "warning", "400張大戶", holder_status.get("message", "")))
        except Exception as exc:
            rows.append(_row(clean_mode, "warning", "400張大戶", f"{type(exc).__name__}: {exc}"))
        try:
            news_items, news_analysis, news_radar = refresh_news_event_pipeline(limit_per_source=8)
            from modules.news_analyzer import read_news_impact_events

            impacts = read_news_impact_events()
            rows.append(_row(clean_mode, "ok", "新聞事件", f"已更新新聞 {len(news_items)} 筆、分析 {len(news_analysis)} 筆、雷達 {len(news_radar)} 筆、重大事件 {len(impacts)} 筆。"))
        except Exception as exc:
            rows.append(_row(clean_mode, "warning", "新聞事件", f"{type(exc).__name__}: {exc}"))
        try:
            watchlist = read_csv_safe(get_data_path("watchlist.csv"))
            rank_cache = refresh_watchlist_rank_cache(watchlist)
            rows.append(_row(clean_mode, "ok", "觀察排行", f"已重建 {len(rank_cache)} 檔觀察排行快取。"))
        except Exception as exc:
            rows.append(_row(clean_mode, "warning", "觀察排行", f"{type(exc).__name__}: {exc}"))

    health = build_data_health_report(check_shioaji=False)
    rows.append(_row(clean_mode, "ok" if health.get("status") == "正常" else "warning", "資料健康", f"{health.get('status')}｜異常 {health.get('issue_count')}｜提醒 {health.get('warning_count')}"))
    _save_log(rows)
    status = "ok" if all(row["status"] == "ok" for row in rows if row["step"] != "資料健康") else "partial"
    return {"ok": status == "ok", "status": status, "message": f"{clean_mode} 同步完成：{len(rows)} 個步驟。", "rows": rows}


def read_daily_sync_log(limit: int = 12) -> list[dict[str, Any]]:
    import pandas as pd

    path = sync_log_path()
    if not path.exists():
        return []
    data = pd.read_csv(path, dtype=str, encoding="utf-8-sig").fillna("")
    for column in SYNC_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[SYNC_COLUMNS].sort_values("created_at", ascending=False).head(limit).to_dict("records")
