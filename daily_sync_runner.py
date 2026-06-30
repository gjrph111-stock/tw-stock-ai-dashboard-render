from __future__ import annotations

import argparse
import json
import sys

from modules.daily_sync import run_daily_sync


def main() -> int:
    parser = argparse.ArgumentParser(description="台股儀表板每日同步入口")
    parser.add_argument(
        "mode",
        nargs="?",
        default="manual",
        choices=["pre_open", "after_close", "manual"],
        help="同步模式：pre_open=盤前、after_close=盤後、manual=完整手動同步",
    )
    parser.add_argument("--json", action="store_true", help="輸出 JSON，方便排程或其他程式讀取。")
    args = parser.parse_args()

    result = run_daily_sync(args.mode)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(result.get("message", "同步完成"))
        for row in result.get("rows", []):
            print(f"- [{row.get('status')}] {row.get('step')}: {row.get('message')}")

    # partial 代表有資料源失敗但系統已保留舊快取，不視為排程硬失敗。
    return 0 if result.get("status") in {"ok", "partial"} else 1


if __name__ == "__main__":
    sys.exit(main())
