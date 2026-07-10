from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from modules.major_holder_data import (
    backfill_major_holders_for_market,
    build_major_holder_backfill_dashboard,
    read_major_holder_backfill_status,
    read_major_holder_cache,
    refresh_tdcc_current_major_holder_cache,
    refresh_tdcc_major_holder_history_for_stocks,
    build_scheduled_major_holder_batch_plan,
    execute_major_holder_backfill_batch,
    select_failed_major_holder_backfill_targets,
    select_priority_major_holder_targets,
    select_major_holder_backfill_targets,
)
from modules.major_holder_backfill_monitor import build_major_holder_backfill_monitor
from modules.data_loader import get_data_path, read_csv_safe
from modules.portfolio_risk import build_portfolio_risk_report
from modules.stock_master import read_stock_master
from modules.watchlist_recommendations import recommendation_rows_for_ui


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="補齊全市場近三個月 400 張大戶資料")
    parser.add_argument("--all", action="store_true", help="處理 stock_master.csv 內全部股票。")
    parser.add_argument("--limit", type=int, default=None, help="只處理前 N 檔，適合 smoke test 或分批補資料。")
    parser.add_argument("--batch-size", type=int, default=50, help="每幾檔寫一次快取與狀態檔。")
    parser.add_argument("--sleep-seconds", type=float, default=0.5, help="每檔處理後暫停秒數，避免觸發來源限制。")
    parser.add_argument("--lookback-days", type=int, default=95, help="抓取天數；預設約近三個月。")
    parser.add_argument("--resume", action="store_true", default=True, help="略過近期已完成股票。")
    parser.add_argument("--no-resume", dest="resume", action="store_false", help="不略過已完成股票。")
    parser.add_argument("--status", action="store_true", help="只顯示目前 400 張大戶補資料狀態。")
    parser.add_argument("--tdcc-current-only", action="store_true", help="只用 TDCC OpenData 補最新一期全市場資料，不跑逐檔歷史補資料。")
    parser.add_argument("--tdcc-history-only", action="store_true", help="只用 TDCC 單檔查詢分批補近三個月歷史資料。")
    parser.add_argument("--priority", action="store_true", help="TDCC 歷史補資料優先處理持股、觀察名單與每日推薦。")
    parser.add_argument("--refresh-tdcc-current", action="store_true", help="先用 TDCC OpenData 補最新一期，再嘗試逐檔補近三個月歷史。")
    parser.add_argument("--scheduled-batch", action="store_true", help="固定批次模式：先重跑失敗，再續跑過期或未完成股票。")
    parser.add_argument("--retry-failed", action="store_true", help="只重跑 major_holder_backfill_status.csv 中失敗或無資料股票。")
    parser.add_argument("--json", action="store_true", help="輸出 JSON。")
    return parser


def build_status_payload() -> dict:
    master = read_stock_master(auto_refresh=False)
    status = read_major_holder_backfill_status()
    cache = read_major_holder_cache()
    payload = build_major_holder_backfill_dashboard(stock_master=master, status=status, cache=cache)
    payload["ok_count"] = payload.get("history_done", 0)
    payload["latest_only_count"] = payload.get("latest_only", 0)
    payload["pending_count"] = payload.get("history_pending", 0)
    payload["backfill_task"] = build_major_holder_backfill_monitor()
    return payload


def print_status(payload: dict) -> None:
    print("【400 張大戶補資料狀態】")
    print(f"股票總數：{payload.get('stock_total', 0)}")
    print(f"狀態列：{payload.get('status_rows', 0)}")
    print(f"近三個月已完成：{payload.get('ok_count', 0)}")
    print(f"最新一期已補：{payload.get('latest_only_count', 0)}")
    print(f"近三個月待補：{payload.get('pending_count', 0)}")
    print(f"快取資料列：{payload.get('cache_rows', 0)}")
    print(f"最新快取日期：{payload.get('latest_cache_date') or '資料不足'}")
    print(f"預估每檔秒數：{payload.get('estimated_seconds_per_stock', 30)}")
    print(f"完整補完預估：約 {payload.get('estimated_remaining_hours', 0)} 小時")
    task = payload.get("backfill_task") or {}
    print("【背景完整補齊任務】")
    print(f"任務狀態：{task.get('status_label', '未執行')}｜PID：{task.get('pid') or '--'}")
    print(f"stdout log：{task.get('latest_stdout_log') or '資料不足'}")
    print(f"stderr log：{task.get('latest_stderr_log') or '資料不足'}")


def main() -> int:
    args = build_parser().parse_args()
    if args.status:
        payload = build_status_payload()
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print_status(payload)
        return 0

    if args.tdcc_current_only:
        master = read_stock_master(auto_refresh=False)
        stock_names = {}
        if not master.empty and {"stock_id", "stock_name"}.issubset(master.columns):
            stock_names = {
                str(row.get("stock_id", "")).strip(): str(row.get("stock_name", "") or "")
                for _, row in master.fillna("").iterrows()
            }
        _, result = refresh_tdcc_current_major_holder_cache(stock_names=stock_names, write_cache=True)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print("【400 張大戶最新全市場補資料】")
            print(result.get("message", "執行完成。"))
            print(f"最新日期：{result.get('latest_date') or '資料不足'}｜更新檔數：{result.get('updated_count', 0)}")
        return 0 if result.get("status") in {"ok", "empty"} else 1

    if args.tdcc_history_only:
        master = read_stock_master(auto_refresh=False)
        status = read_major_holder_backfill_status()
        limit = None if args.all else args.limit
        if limit is None and not args.all:
            limit = 10
            print("未指定 --all 或 --limit，TDCC 歷史補資料預設只跑 10 檔 smoke test。")
        if args.priority:
            try:
                holdings = pd.DataFrame(build_portfolio_risk_report().get("rows", []))
            except Exception:
                holdings = pd.DataFrame()
            watchlist = read_csv_safe(get_data_path("watchlist.csv"))
            try:
                recommendations = recommendation_rows_for_ui(limit=3)
            except Exception:
                recommendations = []
            targets = select_priority_major_holder_targets(
                master,
                status=status,
                holdings=holdings,
                watchlist=watchlist,
                recommendations=recommendations,
                limit=limit,
            )
        else:
            targets = select_major_holder_backfill_targets(master, status=status, resume=args.resume, limit=limit)
        stock_names = {item["stock_id"]: item.get("stock_name", item["stock_id"]) for item in targets}
        data, result = refresh_tdcc_major_holder_history_for_stocks(
            [item["stock_id"] for item in targets],
            stock_names=stock_names,
            write_cache=True,
            lookback_days=args.lookback_days,
            sleep_seconds=args.sleep_seconds,
        )
        payload = {**result, "target_count": len(targets), "cache_rows": len(data)}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print("【400 張大戶 TDCC 近三個月歷史補資料】")
            print(result.get("message", "執行完成。"))
            print(f"目標：{len(targets)}｜成功：{result.get('updated_count', 0)}｜失敗/無資料：{result.get('failed_count', 0)}")
        return 0 if result.get("status") in {"ok", "empty"} else 1

    if args.scheduled_batch or args.retry_failed:
        master = read_stock_master(auto_refresh=False)
        status = read_major_holder_backfill_status()
        effective_batch_size = args.limit or args.batch_size
        if args.retry_failed:
            targets = select_failed_major_holder_backfill_targets(status=status, limit=effective_batch_size)
            queue = pd.DataFrame(
                [
                    {
                        "priority_rank": index + 1,
                        "stock_id": item.get("stock_id", ""),
                        "stock_name": item.get("stock_name", ""),
                        "priority_source": item.get("priority_source", "失敗重跑"),
                        "queue_status": "pending",
                    }
                    for index, item in enumerate(targets)
                ]
            )
            plan = {"message": f"失敗重跑目標 {len(targets)} 檔。", "progress": {}, "queue": queue}
        else:
            plan = build_scheduled_major_holder_batch_plan(
                master,
                status=status,
                batch_size=effective_batch_size,
                stale_days=7,
                retry_failed_first=True,
            )
            queue = plan.get("queue", pd.DataFrame())
        result = execute_major_holder_backfill_batch(
            queue,
            batch_size=effective_batch_size,
            lookback_days=args.lookback_days,
            sleep_seconds=args.sleep_seconds,
        )
        payload = {**result, "plan_message": plan.get("message", ""), "progress": plan.get("progress", {})}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        else:
            print("【400 張大戶排程批次補資料】")
            print(plan.get("message", "已建立排程批次。"))
            print(result.get("message", "執行完成。"))
            print(f"目標：{result.get('target_count', 0)}｜成功：{result.get('updated_count', 0)}｜失敗：{result.get('failed_count', 0)}")
        return 0 if result.get("status") in {"ok", "empty"} else 1

    limit = None if args.all else args.limit
    if limit is None and not args.all:
        limit = 10
        print("未指定 --all 或 --limit，預設只跑 10 檔 smoke test。")

    result = backfill_major_holders_for_market(
        limit=limit,
        batch_size=args.batch_size,
        sleep_seconds=args.sleep_seconds,
        resume=args.resume,
        lookback_days=args.lookback_days,
        refresh_tdcc_current=args.refresh_tdcc_current,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("【400 張大戶近三個月補資料】")
        tdcc_status = result.get("tdcc_status") or {}
        if tdcc_status:
            print(f"TDCC 最新資料：{tdcc_status.get('message', '已嘗試更新。')}")
        print(result.get("message", "執行完成。"))
        print(f"處理：{result.get('processed', 0)}｜成功：{result.get('ok', 0)}｜失敗/無資料：{result.get('failed', 0)}")
    return 0 if result.get("status") in {"ok", "empty"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
