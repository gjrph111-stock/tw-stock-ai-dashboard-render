from __future__ import annotations

import argparse
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from modules.full_market_sync import coverage_summary, run_full_market_backfill


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="台股全市場資料補齊工具")
    parser.add_argument("--all", action="store_true", help="處理 stock_master.csv 內全部股票")
    parser.add_argument("--limit", type=int, default=None, help="只處理前 N 檔，適合 smoke test")
    parser.add_argument("--batch-size", type=int, default=60, help="每幾檔寫一次狀態檔")
    parser.add_argument("--sleep-seconds", type=float, default=1.5, help="每檔處理後暫停秒數，避免打爆來源")
    parser.add_argument("--period", default="6mo", choices=["1mo", "3mo", "6mo", "1y"], help="主要價格抓取期間")
    parser.add_argument("--resume", action="store_true", default=True, help="略過已完成股票")
    parser.add_argument("--no-resume", dest="resume", action="store_false", help="不略過已完成股票")
    parser.add_argument("--max-retry", type=int, default=3, help="失敗股票最多重試次數")
    parser.add_argument("--refresh-base", action="store_true", help="先刷新股票主檔、月營收與籌碼整批快取")
    parser.add_argument("--status", action="store_true", help="只顯示目前補齊狀態，不抓資料")
    return parser


def print_summary(summary: dict) -> None:
    print("【全市場資料覆蓋率】")
    print(f"資料時間：{summary.get('generated_at', '資料不足')}")
    print(f"股票總數：{summary.get('total', 0)}")
    print(f"已完成：{summary.get('complete_count', 0)} / {summary.get('total', 0)}（{summary.get('complete_pct', 0)}%）")
    print(f"價格：{summary.get('price_count', 0)}（{summary.get('price_pct', 0)}%）")
    print(f"財務：{summary.get('financial_count', 0)}（{summary.get('financial_pct', 0)}%）")
    print(f"月營收：{summary.get('revenue_count', 0)}（{summary.get('revenue_pct', 0)}%）")
    print(f"籌碼：{summary.get('chip_count', 0)}（{summary.get('chip_pct', 0)}%）")
    print(f"個股摘要：{summary.get('profile_count', 0)}（{summary.get('profile_pct', 0)}%）")
    print(f"待補：{summary.get('pending_count', 0)}｜錯誤列：{summary.get('error_count', 0)}")
    print(f"最後更新：{summary.get('latest_updated_at') or '尚未建立'}")


def main() -> int:
    args = build_parser().parse_args()
    if args.status:
        print_summary(coverage_summary())
        return 0

    if args.all:
        limit = None
    else:
        limit = args.limit
    if not args.all and limit is None:
        limit = 10
        print("未指定 --all 或 --limit，預設只跑 10 檔 smoke test。")

    result = run_full_market_backfill(
        limit=limit,
        batch_size=args.batch_size,
        sleep_seconds=args.sleep_seconds,
        period=args.period,
        resume=args.resume,
        max_retry=args.max_retry,
        refresh_base=args.refresh_base,
    )
    print("【全市場資料補齊完成】")
    if result.get("base_results"):
        for item in result["base_results"]:
            print(f"- {item.get('name')}：{item.get('status')}｜{item.get('message')}")
    print(f"本次處理：{result.get('processed', 0)}｜成功：{result.get('ok', 0)}｜失敗：{result.get('failed', 0)}｜跳過：{result.get('skipped', 0)}")
    print_summary(result.get("summary", {}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
