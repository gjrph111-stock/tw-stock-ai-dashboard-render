from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PICKER_ROOT = PROJECT_ROOT / "picker_site"

PipelineTarget = Literal["local", "picker", "render-public"]


@dataclass(frozen=True)
class PipelineStep:
    name: str
    command: list[str]
    cwd: Path = PROJECT_ROOT


def _python_command(*args: str) -> list[str]:
    return [sys.executable, *args]


def _npx_command(*args: str) -> list[str]:
    executable = "npx.cmd" if os.name == "nt" else "npx"
    return [executable, *args]


def build_pipeline_steps(
    target: str,
    *,
    deploy: bool,
    full_market_all: bool,
    backfill_limit: int,
) -> list[PipelineStep]:
    if target not in {"local", "picker", "render-public"}:
        raise ValueError(f"不支援的 target：{target}")

    backfill_args = [
        "scripts/full_market_backfill.py",
        "--batch-size",
        "30",
        "--sleep-seconds",
        "1",
        "--resume",
    ]
    if full_market_all:
        backfill_args.insert(1, "--all")
    else:
        backfill_args.extend(["--limit", str(backfill_limit)])

    steps: list[PipelineStep] = []
    if target == "local":
        steps.extend(
            [
                PipelineStep("本機盤後同步", _python_command("daily_sync_runner.py", "after_close", "--json")),
                PipelineStep("增量補全市場資料", _python_command(*backfill_args)),
                PipelineStep("補最新全市場 400 張大戶", _python_command("scripts/backfill_major_holders.py", "--tdcc-current-only")),
                PipelineStep("增量補 400 張大戶近三個月歷史", _python_command("scripts/backfill_major_holders.py", "--tdcc-history-only", "--priority", "--limit", "5", "--sleep-seconds", "0.5")),
                PipelineStep(
                    "重建市場雷達摘要",
                    _python_command("-c", "from modules.market_radar import build_market_radar_snapshot; data,status=build_market_radar_snapshot(write_cache=True); print(len(data), status)"),
                ),
                PipelineStep(
                    "重建提醒成效檢討",
                    _python_command("-c", "from modules.alert_effectiveness import build_alert_effectiveness; data,status=build_alert_effectiveness(write_cache=True); print(len(data), status)"),
                ),
                PipelineStep(
                    "重建推薦成效檢討",
                    _python_command("-c", "from modules.watchlist_recommendation_effectiveness import build_watchlist_recommendation_effectiveness; data,status=build_watchlist_recommendation_effectiveness(write_cache=True); print(len(data), status)"),
                ),
                PipelineStep(
                    "重建籌碼燈號成效摘要",
                    _python_command("-c", "from modules.recommendation_chip_dashboard import summarize_recommendation_chip_effectiveness; data=summarize_recommendation_chip_effectiveness(); print(len(data), 'ok' if len(data) else 'empty')"),
                ),
                PipelineStep(
                    "重建推薦自動調權",
                    _python_command("-c", "from modules.recommendation_weighting import build_recommendation_weight_adjustments; result=build_recommendation_weight_adjustments(write_cache=True); print(result.get('status'), len(result.get('adjustments', {})))"),
                ),
                PipelineStep(
                    "產生每日推薦復盤",
                    _python_command("-c", "from modules.watchlist_recommendation_export import export_daily_recommendations; result=export_daily_recommendations(); print(result.get('status'), result.get('latest_review_markdown_path'))"),
                ),
                PipelineStep("重建私人手機快照", _python_command("scripts/build_mobile_snapshot.py")),
                PipelineStep("重建公開選股快照", _python_command("scripts/build_picker_public_snapshot.py")),
            ]
        )
    elif target == "picker":
        steps.append(PipelineStep("重建公開選股快照", _python_command("scripts/build_picker_public_snapshot.py")))
        if deploy:
            steps.append(
                PipelineStep(
                    "部署 Netlify 互動選股站",
                    _npx_command("netlify-cli", "deploy", "--prod", "--dir", "public"),
                    cwd=PICKER_ROOT,
                )
            )
    else:
        steps.extend(
            [
                PipelineStep("雲端公開資料同步", _python_command(*backfill_args)),
                PipelineStep("重建公開選股快照", _python_command("scripts/build_picker_public_snapshot.py")),
            ]
        )

    return steps


def run_pipeline(
    target: str,
    *,
    dry_run: bool,
    deploy: bool,
    full_market_all: bool,
    backfill_limit: int,
) -> dict:
    steps = build_pipeline_steps(
        target,
        deploy=deploy,
        full_market_all=full_market_all,
        backfill_limit=backfill_limit,
    )
    results: list[dict] = []
    for step in steps:
        row = {
            "step": step.name,
            "cwd": str(step.cwd),
            "command": step.command,
            "status": "dry_run" if dry_run else "pending",
        }
        if not dry_run:
            completed = subprocess.run(step.command, cwd=step.cwd, text=True)
            row["returncode"] = completed.returncode
            row["status"] = "ok" if completed.returncode == 0 else "failed"
            results.append(row)
            if completed.returncode != 0:
                return {"status": "failed", "target": target, "steps": results}
        else:
            results.append(row)
    return {"status": "dry_run" if dry_run else "ok", "target": target, "steps": results}


def main() -> int:
    parser = argparse.ArgumentParser(description="台股 Dashboard 自動更新 pipeline")
    parser.add_argument("--target", choices=["local", "picker", "render-public"], default="local")
    parser.add_argument("--dry-run", action="store_true", help="只列出要執行的步驟，不真正同步或部署。")
    parser.add_argument("--deploy", action="store_true", help="target=picker 時部署 Netlify production。")
    parser.add_argument("--full-market-all", action="store_true", help="補全市場資料時跑完整模式。")
    parser.add_argument("--backfill-limit", type=int, default=180, help="增量補資料預設處理檔數。")
    parser.add_argument("--json", action="store_true", help="輸出 JSON 結果。")
    args = parser.parse_args()

    result = run_pipeline(
        args.target,
        dry_run=args.dry_run,
        deploy=args.deploy,
        full_market_all=args.full_market_all,
        backfill_limit=args.backfill_limit,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"pipeline target={args.target} status={result['status']}")
        for step in result["steps"]:
            print(f"- [{step['status']}] {step['step']}: {' '.join(step['command'])}")
    return 0 if result["status"] in {"ok", "dry_run"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
