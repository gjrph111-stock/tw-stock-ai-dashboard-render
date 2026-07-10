from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = PROJECT_ROOT / "picker_site" / "public" / "data" / "market-public.json"

PROFILE_PATH = PROJECT_ROOT / "data" / "full_market_stock_profiles.csv"
RECOMMENDATION_PATH = PROJECT_ROOT / "data" / "watchlist_rank_cache.csv"

FORBIDDEN_KEY_PARTS = (
    "token",
    "chat_id",
    "api_key",
    "secret",
    "password",
    "broker",
    "account",
    "portfolio",
    "holding",
    "holdings",
    "trade",
    "trades",
    "cost",
    "shares",
    "qty",
    "quantity",
    "pnl",
)

PUBLIC_PROFILE_FIELDS = [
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
    "dcf_message",
    "profile_status",
    "profile_message",
    "updated_at",
]

PUBLIC_RECOMMENDATION_FIELDS = [
    "stock_id",
    "stock_name",
    "industry",
    "theme",
    "close",
    "technical_score",
    "rank_score",
    "watch_status",
    "watch_reason",
    "watch_missing",
    "preferred_buy_zone",
    "entry_trigger",
    "avoid_reason",
    "risk_reward_ratio",
    "reward_risk_status",
    "decision_funnel_status",
    "research_checklist",
    "next_step",
    "risk_note",
    "refreshed_at",
]


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path, dtype=str, encoding="utf-8-sig").fillna("")


def _clean_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, float) and pd.isna(value):
        return ""
    return str(value).strip()


def _records_from_fields(data: pd.DataFrame, fields: list[str], limit: int | None = None) -> list[dict[str, Any]]:
    if data.empty:
        return []
    records: list[dict[str, Any]] = []
    subset = data.head(limit) if limit else data
    for _, row in subset.iterrows():
        item: dict[str, Any] = {}
        for field in fields:
            if field in row.index:
                item[field] = _clean_value(row.get(field, ""))
        records.append(item)
    return records


def _sort_recommendations(data: pd.DataFrame) -> pd.DataFrame:
    if data.empty or "rank_score" not in data.columns:
        return data
    ranked = data.copy()
    ranked["_rank_number"] = pd.to_numeric(ranked["rank_score"], errors="coerce").fillna(0)
    ranked = ranked.sort_values("_rank_number", ascending=False)
    return ranked.drop(columns=["_rank_number"])


def validate_no_sensitive_fields(payload: Any, path: str = "root") -> None:
    if isinstance(payload, dict):
        for key, value in payload.items():
            lowered = str(key).lower()
            if any(part in lowered for part in FORBIDDEN_KEY_PARTS):
                raise ValueError(f"公開快照包含敏感欄位：{path}.{key}")
            validate_no_sensitive_fields(value, f"{path}.{key}")
    elif isinstance(payload, list):
        for index, value in enumerate(payload):
            validate_no_sensitive_fields(value, f"{path}[{index}]")


def build_payload(profiles: pd.DataFrame, recommendations: pd.DataFrame) -> dict[str, Any]:
    recommendations = _sort_recommendations(recommendations)
    payload = {
        "metadata": {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source": "tw_stock_ai_dashboard_local public snapshot",
            "profile_count": int(len(profiles)) if profiles is not None else 0,
            "recommendation_count": int(len(recommendations)) if recommendations is not None else 0,
            "disclaimer": "本網站僅供研究輔助，不構成投資建議。",
        },
        "market_summary": {
            "title": "台股互動選股工具",
            "description": "公開資料快照搭配使用者本機自選清單；私人持股與帳務資料不會上傳。",
            "latest_price_date": _latest_value(profiles, "price_date"),
            "latest_profile_update": _latest_value(profiles, "updated_at"),
        },
        "stocks": _records_from_fields(profiles, PUBLIC_PROFILE_FIELDS),
        "recommendations": _records_from_fields(recommendations, PUBLIC_RECOMMENDATION_FIELDS, limit=80),
    }
    validate_no_sensitive_fields(payload)
    return payload


def _latest_value(data: pd.DataFrame, field: str) -> str:
    if data.empty or field not in data.columns:
        return ""
    values = data[field].fillna("").astype(str).str.strip()
    values = values[values != ""]
    if values.empty:
        return ""
    return str(values.max())


def build_public_snapshot(output_path: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    profiles = _read_csv(PROFILE_PATH)
    recommendations = _read_csv(RECOMMENDATION_PATH)
    payload = build_payload(profiles, recommendations)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Build public snapshot for Netlify picker site.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    payload = build_public_snapshot(args.output)
    print(
        f"已產生公開快照：{args.output}，"
        f"股票 {payload['metadata']['profile_count']} 檔，"
        f"推薦 {payload['metadata']['recommendation_count']} 筆。"
    )


if __name__ == "__main__":
    main()
