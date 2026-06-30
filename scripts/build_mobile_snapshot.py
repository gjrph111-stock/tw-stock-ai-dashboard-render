from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from modules.data_health import build_data_health_report
from modules.full_market_sync import coverage_summary, read_full_market_profiles
from modules.personal_assistant import generate_assistant_brief
from modules.portfolio_risk import build_portfolio_risk_report


SNAPSHOT_PATH = PROJECT_ROOT / "mobile_site" / "private-data" / "dashboard-data.json"


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _safe(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, float) and pd.isna(value):
        return ""
    return value


def _pick(row: dict[str, Any], fields: list[str]) -> dict[str, Any]:
    return {field: _safe(row.get(field, "")) for field in fields}


def _portfolio_payload(report: dict[str, Any]) -> dict[str, Any]:
    rows = []
    fields = [
        "stock_id",
        "stock_name",
        "industry",
        "shares",
        "cost_price",
        "current_price",
        "market_value",
        "pnl",
        "pnl_pct",
        "value_ratio",
        "stop_price",
        "stop_gap_pct",
        "risk_status",
        "action",
    ]
    for row in report.get("rows", []):
        rows.append(_pick(row, fields))
    return {
        "status": report.get("status", "資料不足"),
        "source": report.get("source", {}),
        "summary": report.get("summary", {}),
        "savings_summary": report.get("savings_summary", {}),
        "rows": rows,
        "industry_rows": report.get("industry_rows", []),
    }


def _watchlist_payload(context: dict[str, Any]) -> list[dict[str, Any]]:
    fields = [
        "stock_id",
        "stock_name",
        "status",
        "score",
        "reason",
        "missing",
        "technical_score",
        "buy_zone",
        "risk_reward",
        "reward_status",
        "entry_trigger",
        "avoid_reason",
        "research_checklist",
        "next_step",
    ]
    return [_pick(row, fields) for row in context.get("watchlist_focus", [])]


def _market_profiles(limit: int = 120) -> list[dict[str, Any]]:
    data = read_full_market_profiles()
    if data.empty:
        return []
    work = data.copy()
    work["_score"] = pd.to_numeric(work.get("total_score", 0), errors="coerce").fillna(0)
    work["_updated"] = pd.to_datetime(work.get("updated_at", ""), errors="coerce")
    work = work.sort_values(["_score", "_updated"], ascending=[False, False]).head(limit)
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
        "data_quality_status",
        "financial_status",
        "revenue_status",
        "chip_status",
        "dcf_status",
        "dcf_fair_value",
        "dcf_upside_pct",
        "profile_message",
        "updated_at",
    ]
    return [_pick(row, fields) for row in work.fillna("").to_dict("records")]


def _data_health_payload(report: dict[str, Any]) -> dict[str, Any]:
    rows = []
    for row in report.get("rows", []):
        rows.append(_pick(row, ["name", "status", "freshness", "last_updated", "detail", "source"]))
    return {
        "status": report.get("status", "資料不足"),
        "issue_count": report.get("issue_count", 0),
        "rows": rows,
        "generated_at": report.get("generated_at", ""),
    }


def build_snapshot() -> dict[str, Any]:
    context = generate_assistant_brief(mode="mobile")
    portfolio = build_portfolio_risk_report()
    data_health = build_data_health_report(check_shioaji=False)
    coverage = coverage_summary()
    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    return {
        "schema_version": 1,
        "generated_at": generated_at,
        "disclaimer": "本系統為研究輔助，不構成投資建議。",
        "summary": context.get("summary", {}),
        "priority_actions": context.get("priority_actions", []),
        "dont_do": context.get("dont_do", []),
        "portfolio": _portfolio_payload(portfolio),
        "watchlist": _watchlist_payload(context),
        "coverage": coverage,
        "data_health": _data_health_payload(data_health),
        "market_profiles": _market_profiles(),
    }


def main() -> int:
    snapshot = build_snapshot()
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"手機版快照已建立：{SNAPSHOT_PATH}")
    print(f"資料時間：{snapshot.get('generated_at')}")
    print(f"持股來源：{snapshot.get('portfolio', {}).get('source', {}).get('source', '資料不足')}")
    print(f"全市場完成率：{snapshot.get('coverage', {}).get('complete_pct', 0)}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
