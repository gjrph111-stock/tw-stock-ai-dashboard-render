from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from modules.asset_classifier import filter_active_rows, is_savings_asset
from modules.chip_data import build_capital_rotation_rows, classify_capital_rotation_theme, read_chip_cache
from modules.csv_manager import normalize_stock_id
from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe
from modules.portfolio_risk import build_portfolio_risk_report
from modules.stock_analyzer import analyze_single_stock
from modules.stock_master import lookup_stock, read_stock_master
from modules.watchlist_ranker import build_buy_readiness, rank_watchlist_stock


WATCHLIST_RANK_COLUMNS = [
    "stock_id",
    "stock_name",
    "industry",
    "theme",
    "note",
    "close",
    "technical_score",
    "total_score",
    "rank_score",
    "watch_status",
    "watch_reason",
    "watch_missing",
    "buy_distance_pct",
    "stop_distance_pct",
    "aggressive_buy_zone",
    "stable_buy_zone",
    "low_buy_zone",
    "preferred_buy_zone",
    "buy_price_zone",
    "entry_trigger",
    "avoid_reason",
    "risk_reward_ratio",
    "reward_risk_status",
    "buy_after_defense",
    "risk_reward_note",
    "decision_funnel_status",
    "data_health_status",
    "research_checklist",
    "research_role_summary",
    "review_task",
    "candidate_expires_at",
    "revenue_status",
    "chip_status",
    "rotation_status",
    "buy_readiness_status",
    "readiness_score",
    "passed_checks",
    "failed_checks",
    "next_step",
    "risk_note",
    "error",
    "refreshed_at",
]

FRESHNESS_TARGETS = [
    {"filename": "holdings.csv", "label": "持股快取", "max_hours": 24},
    {"filename": "trades.csv", "label": "交易紀錄", "max_hours": 24 * 14},
    {"filename": "watchlist.csv", "label": "觀察名單", "max_hours": 24 * 14},
    {"filename": "watchlist_rank_cache.csv", "label": "觀察排行快取", "max_hours": 24},
    {"filename": "chip_cache.csv", "label": "籌碼快取", "max_hours": 24},
    {"filename": "monthly_revenue_cache.csv", "label": "月營收快取", "max_hours": 24 * 7},
    {"filename": "realtime_market_snapshot.json", "label": "市場即時快取", "max_hours": 1},
]


def _now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _read_json(path: Path) -> dict[str, Any]:
    try:
        if not path.exists():
            return {}
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    except Exception:
        return


def decision_center_cache_path() -> Path:
    return get_data_path("decision_center_cache.json")


def watchlist_rank_cache_path() -> Path:
    return get_data_path("watchlist_rank_cache.csv")


def watchlist_decision_log_path() -> Path:
    return get_data_path("watchlist_decision_log.csv")


def read_watchlist_decision_log() -> pd.DataFrame:
    columns = ["logged_at", "stock_id", "stock_name", "status", "buy_zone", "reason", "next_step"]
    data = read_csv_safe(watchlist_decision_log_path())
    for column in columns:
        if column not in data.columns:
            data[column] = ""
    return data[columns].fillna("")


def read_watchlist_rank_cache() -> pd.DataFrame:
    data = read_csv_safe(watchlist_rank_cache_path())
    if data.empty:
        return pd.DataFrame(columns=WATCHLIST_RANK_COLUMNS)
    for column in WATCHLIST_RANK_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[WATCHLIST_RANK_COLUMNS].fillna("")


def inspect_watchlist_cache_completeness(watchlist: pd.DataFrame | None = None, cache: pd.DataFrame | None = None) -> dict[str, Any]:
    source = watchlist if watchlist is not None else read_csv_safe(get_data_path("watchlist.csv"))
    raw_cache = read_csv_safe(watchlist_rank_cache_path()) if cache is None else cache.copy()
    required_columns = [
        "buy_price_zone",
        "aggressive_buy_zone",
        "stable_buy_zone",
        "low_buy_zone",
        "buy_readiness_status",
        "rotation_status",
        "entry_trigger",
        "avoid_reason",
        "risk_reward_ratio",
        "reward_risk_status",
        "decision_funnel_status",
        "data_health_status",
    ]
    active_count = 0 if source is None or source.empty else len(filter_active_rows(source, "stock_id", "stock_name"))
    if raw_cache.empty:
        return {
            "is_complete": False,
            "status": "尚未補齊",
            "message": "尚未建立觀察排行快取，請按「補齊觀察資料」。",
            "missing_columns": required_columns,
            "incomplete_rows": active_count,
            "stale": True,
        }
    missing_columns = [column for column in required_columns if column not in raw_cache.columns]
    data = raw_cache.copy()
    for column in required_columns:
        if column not in data.columns:
            data[column] = ""
    key_columns = ["buy_price_zone", "buy_readiness_status", "rotation_status", "entry_trigger", "decision_funnel_status"]
    incomplete_mask = data[key_columns].fillna("").astype(str).apply(lambda row: any(not value.strip() for value in row), axis=1)
    stale = False
    try:
        modified = datetime.fromtimestamp(watchlist_rank_cache_path().stat().st_mtime).astimezone()
        stale = (datetime.now().astimezone() - modified).total_seconds() > 24 * 3600
    except Exception:
        stale = True
    incomplete_rows = int(incomplete_mask.sum())
    is_complete = not missing_columns and incomplete_rows == 0 and not stale and len(raw_cache) >= active_count
    if is_complete:
        status = "已補齊"
        message = "觀察資料完整，可直接判讀買進區間與等待條件。"
    elif stale:
        status = "需更新"
        message = "觀察排行快取超過 24 小時，建議重新補齊。"
    elif missing_columns:
        status = "缺欄位"
        message = "觀察排行快取是舊版欄位，請重新補齊。"
    else:
        status = "缺資料"
        message = "部分候選缺買進區間、輪動或買進準備度。"
    return {
        "is_complete": is_complete,
        "status": status,
        "message": message,
        "missing_columns": missing_columns,
        "incomplete_rows": incomplete_rows,
        "stale": stale,
    }


def build_watchlist_daily_tasks(watchlist: pd.DataFrame | None, cache: pd.DataFrame | None, completeness: dict[str, Any] | None = None) -> list[dict[str, str]]:
    completeness = completeness or inspect_watchlist_cache_completeness(watchlist, cache)
    tasks: list[dict[str, str]] = []
    if not completeness.get("is_complete"):
        tasks.append(
            {
                "title": "補齊觀察資料",
                "status": str(completeness.get("status", "需更新")),
                "reason": str(completeness.get("message", "")),
                "next_step": "按下「補齊觀察資料」重算買進區、輪動、風險報酬比與等待條件。",
            }
        )
    data = read_watchlist_rank_cache() if cache is None else cache.copy()
    if data.empty:
        tasks.append(
            {
                "title": "建立候選排行",
                "status": "尚未建立",
                "reason": "目前只有 watchlist.csv，沒有可判讀的排行快取。",
                "next_step": "先補齊觀察資料，再決定今日是否有可行動候選。",
            }
        )
        return tasks
    actionable = data[data["buy_readiness_status"].astype(str).str.contains("可列入買進準備", na=False)]
    wait_rows = data[data["buy_readiness_status"].astype(str).str.contains("等待回測", na=False)]
    blocked = data[data["buy_readiness_status"].astype(str).str.contains("風控不適合|只觀察不追價", na=False, regex=True)]
    if not actionable.empty:
        names = "、".join((actionable["stock_name"].astype(str) + " " + actionable["stock_id"].astype(str)).head(3))
        tasks.append({"title": "複查可行動候選", "status": f"{len(actionable)} 檔", "reason": names, "next_step": "回個股頁確認量價、買進區與買進後防守價。"})
    if not wait_rows.empty:
        names = "、".join((wait_rows["stock_name"].astype(str) + " " + wait_rows["stock_id"].astype(str)).head(3))
        tasks.append({"title": "追蹤等待回測", "status": f"{len(wait_rows)} 檔", "reason": names, "next_step": "只在價格回到買進區附近時重新判讀，不追價。"})
    if not blocked.empty:
        tasks.append({"title": "清理低品質候選", "status": f"{len(blocked)} 檔", "reason": "風控不適合或離買進條件太遠。", "next_step": "保留觀察但降低優先序，必要時移除過期候選。"})
    return tasks[:6]


def _safe_number(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def refresh_watchlist_rank_cache(watchlist: pd.DataFrame | None = None, limit: int | None = None) -> pd.DataFrame:
    source = watchlist if watchlist is not None else read_csv_safe(get_data_path("watchlist.csv"))
    if source is None or source.empty:
        empty = pd.DataFrame(columns=WATCHLIST_RANK_COLUMNS)
        save_csv_safe(empty, watchlist_rank_cache_path())
        return empty

    data = filter_active_rows(source, "stock_id", "stock_name")
    if "stock_id" in data.columns:
        data = data.drop_duplicates(subset=["stock_id"])
    if limit:
        data = data.head(limit)

    rows: list[dict[str, Any]] = []
    refreshed_at = _now_text()
    candidate_expires_at = (datetime.now().astimezone() + timedelta(days=14)).isoformat(timespec="seconds")
    stock_master = read_stock_master(auto_refresh=False)
    rotation_rows = build_capital_rotation_rows(read_chip_cache(), stock_master, watchlist=source)
    rotation_records = rotation_rows.fillna("").to_dict("records")
    rotation_lookup = {str(row.get("industry", "")): row for row in rotation_records}
    for _, item in data.fillna("").iterrows():
        stock_id = normalize_stock_id(item.get("stock_id", ""))
        stock_name = str(item.get("stock_name", stock_id)).strip() or stock_id
        theme = str(item.get("theme", "")).strip()
        note = str(item.get("note", "")).strip()
        stock_info = lookup_stock(stock_id) or {}
        industry = str(stock_info.get("industry", "") or stock_info.get("market", "") or "未分類")
        theme_info = classify_capital_rotation_theme(stock_id, stock_name, industry)
        theme_rotation = next((row for row in rotation_records if str(row.get("sub_industry", "")) == theme_info.get("sub_industry")), None)
        if not stock_id or is_savings_asset(stock_id, stock_name):
            continue
        base = {
            "stock_id": stock_id,
            "stock_name": stock_name,
            "industry": industry,
            "theme": theme,
            "note": note,
            "refreshed_at": refreshed_at,
        }
        try:
            result = analyze_single_stock(stock_id, stock_name, pd.DataFrame(), period="3mo")
        except Exception as exc:
            rows.append({**base, "error": f"{type(exc).__name__}: {exc}"})
            continue
        if "error" in result:
            rows.append({**base, "error": result.get("error", "資料不足")})
            continue
        rank_info = rank_watchlist_stock(result)
        readiness_row = {
            **base,
            **result,
            **rank_info,
            "industry": industry,
            "rotation_status": (theme_rotation or rotation_lookup.get(industry) or {}).get("rotation_status", "資料不足"),
        }
        readiness = build_buy_readiness(readiness_row, rotation_lookup=rotation_lookup)
        rows.append(
            {
                **base,
                "close": result.get("close", ""),
                "technical_score": result.get("technical_score", ""),
                "total_score": result.get("total_score", ""),
                "rank_score": rank_info.get("rank_score", result.get("total_score", "")),
                "watch_status": rank_info.get("watch_status", ""),
                "watch_reason": rank_info.get("watch_reason", ""),
                "watch_missing": rank_info.get("watch_missing", ""),
                "buy_distance_pct": rank_info.get("buy_distance_pct", ""),
                "stop_distance_pct": rank_info.get("stop_distance_pct", ""),
                "aggressive_buy_zone": readiness.get("aggressive_buy_zone", rank_info.get("aggressive_buy_zone", "")),
                "stable_buy_zone": readiness.get("stable_buy_zone", rank_info.get("stable_buy_zone", "")),
                "low_buy_zone": readiness.get("low_buy_zone", rank_info.get("low_buy_zone", "")),
                "preferred_buy_zone": readiness.get("preferred_buy_zone", rank_info.get("preferred_buy_zone", "")),
                "buy_price_zone": readiness.get("buy_price_zone", rank_info.get("buy_price_zone", "")),
                "entry_trigger": readiness.get("entry_trigger", ""),
                "avoid_reason": readiness.get("avoid_reason", ""),
                "risk_reward_ratio": readiness.get("risk_reward_ratio", ""),
                "reward_risk_status": readiness.get("reward_risk_status", ""),
                "buy_after_defense": readiness.get("buy_after_defense", ""),
                "risk_reward_note": readiness.get("risk_reward_note", ""),
                "decision_funnel_status": _build_decision_funnel_status(readiness, rank_info),
                "data_health_status": (result.get("data_quality", {}) or {}).get("quality_status", "可判讀"),
                "research_checklist": rank_info.get("research_checklist", ""),
                "research_role_summary": rank_info.get("research_role_summary", ""),
                "review_task": _build_review_task(readiness),
                "candidate_expires_at": candidate_expires_at,
                "revenue_status": rank_info.get("revenue_status", ""),
                "chip_status": rank_info.get("chip_status", ""),
                "rotation_status": readiness.get("rotation_status", "資料不足"),
                "buy_readiness_status": readiness.get("buy_readiness_status", ""),
                "readiness_score": readiness.get("readiness_score", ""),
                "passed_checks": readiness.get("passed_checks", ""),
                "failed_checks": readiness.get("failed_checks", ""),
                "next_step": readiness.get("next_step", ""),
                "risk_note": readiness.get("risk_note", ""),
                "error": "",
            }
        )

    output = pd.DataFrame(rows, columns=WATCHLIST_RANK_COLUMNS)
    if not output.empty:
        output["_rank"] = pd.to_numeric(output["rank_score"], errors="coerce").fillna(-1)
        output = output.sort_values("_rank", ascending=False).drop(columns=["_rank"]).reset_index(drop=True)
    save_csv_safe(output[WATCHLIST_RANK_COLUMNS] if not output.empty else output, watchlist_rank_cache_path())
    _append_watchlist_decision_log(output)
    return output[WATCHLIST_RANK_COLUMNS] if not output.empty else pd.DataFrame(columns=WATCHLIST_RANK_COLUMNS)


def _build_decision_funnel_status(readiness: dict[str, Any], rank_info: dict[str, Any]) -> str:
    status = str(readiness.get("buy_readiness_status", "") or "")
    risk_reward = str(readiness.get("reward_risk_status", "") or "")
    if status == "可列入買進準備" and risk_reward in {"風險報酬佳", "風險報酬可接受"}:
        return "通過：資料、輪動、技術、買進區、籌碼、風險報酬"
    if status == "等待回測":
        return "等待：價格回到買進區並確認量價"
    if "偏空" in str(rank_info.get("chip_status", "")):
        return "卡關：籌碼偏空"
    if risk_reward == "風險報酬不足":
        return "卡關：風險報酬不足"
    return "觀察：條件未同步"


def _build_review_task(readiness: dict[str, Any]) -> str:
    status = str(readiness.get("buy_readiness_status", "") or "")
    if status == "可列入買進準備":
        return "回個股頁確認量價與買進後防守價。"
    if status == "等待回測":
        return str(readiness.get("entry_trigger") or readiness.get("next_step") or "等待價格接近買進區。")
    if status == "風控不適合":
        return "暫不追蹤買進，等籌碼或過熱風險解除。"
    return "保留觀察，等技術、輪動或買進區同步。"


def _append_watchlist_decision_log(output: pd.DataFrame) -> None:
    if output is None or output.empty:
        return
    existing = read_watchlist_decision_log()
    logged_at = _now_text()
    rows = []
    for _, row in output.fillna("").iterrows():
        rows.append(
            {
                "logged_at": logged_at,
                "stock_id": row.get("stock_id", ""),
                "stock_name": row.get("stock_name", ""),
                "status": row.get("buy_readiness_status", ""),
                "buy_zone": row.get("buy_price_zone", ""),
                "reason": row.get("decision_funnel_status", "") or row.get("failed_checks", ""),
                "next_step": row.get("review_task", "") or row.get("next_step", ""),
            }
        )
    data = pd.concat([existing, pd.DataFrame(rows)], ignore_index=True).tail(500)
    save_csv_safe(data, watchlist_decision_log_path())


def build_data_freshness_summary() -> dict[str, Any]:
    now = datetime.now().astimezone()
    rows: list[dict[str, Any]] = []
    warning_count = 0
    issue_count = 0
    for item in FRESHNESS_TARGETS:
        path = get_data_path(item["filename"])
        max_hours = float(item["max_hours"])
        if not path.exists():
            rows.append(
                {
                    "name": item["label"],
                    "filename": item["filename"],
                    "status": "缺資料",
                    "age_hours": "",
                    "last_updated": "尚未建立",
                    "next_step": "執行資料更新或使用對應頁面手動刷新。",
                }
            )
            issue_count += 1
            continue
        modified = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
        age_hours = (now - modified).total_seconds() / 3600
        if age_hours > max_hours:
            status = "需更新"
            warning_count += 1
            next_step = "資料已過建議時間，進後台手動更新。"
        else:
            status = "正常"
            next_step = "可直接使用。"
        rows.append(
            {
                "name": item["label"],
                "filename": item["filename"],
                "status": status,
                "age_hours": round(age_hours, 1),
                "last_updated": modified.strftime("%Y-%m-%d %H:%M"),
                "next_step": next_step,
            }
        )
    overall = "需更新" if issue_count or warning_count else "正常"
    return {
        "status": overall,
        "issue_count": issue_count,
        "warning_count": warning_count,
        "checked_at": now.strftime("%Y-%m-%d %H:%M"),
        "rows": rows,
    }


def _priority_from_risk(portfolio_risk: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for row in portfolio_risk.get("rows", []):
        value_ratio = _safe_number(row.get("value_ratio"))
        stop_gap = _safe_number(row.get("stop_gap_pct"), 999)
        pnl = _safe_number(row.get("pnl"))
        risk_status = str(row.get("risk_status", "觀察"))
        priority = 50
        if risk_status == "風控優先":
            priority += 45
        elif risk_status == "減碼觀察":
            priority += 30
        if stop_gap <= 2:
            priority += 20
        if value_ratio >= 35:
            priority += 15
        if pnl < 0:
            priority += 8
        reason = f"{risk_status}；占比 {value_ratio:.1f}%；距停損 {stop_gap:.2f}%"
        next_step = "先檢查停損與部位，不加碼。" if risk_status == "風控優先" else "留意集中度，必要時分批降低曝險。" if risk_status == "減碼觀察" else "照既定停損與移動停利追蹤。"
        rows.append(
            {
                "stock_id": row.get("stock_id", ""),
                "stock_name": row.get("stock_name", ""),
                "status": risk_status,
                "reason": reason,
                "next_step": next_step,
                "priority": round(priority, 2),
                "source": "持股風控",
            }
        )
    return rows


def _priority_from_watchlist(cache: pd.DataFrame) -> list[dict[str, Any]]:
    if cache is None or cache.empty:
        return []
    rows = []
    valid = cache[cache["error"].astype(str).str.strip() == ""].copy()
    if valid.empty:
        return []
    valid["_rank"] = pd.to_numeric(valid.get("rank_score", 0), errors="coerce").fillna(0)
    for _, row in valid.sort_values("_rank", ascending=False).head(5).iterrows():
        status = str(row.get("watch_status", "觀察"))
        rank_score = _safe_number(row.get("rank_score"))
        rows.append(
            {
                "stock_id": row.get("stock_id", ""),
                "stock_name": row.get("stock_name", ""),
                "status": status,
                "reason": row.get("watch_reason", "") or f"觀察排行 {rank_score:.0f} 分",
                "next_step": row.get("watch_missing", "") or "等量價、技術與籌碼同步確認。",
                "priority": rank_score,
                "source": "觀察名單",
            }
        )
    return rows


def _first_non_empty(*values: Any, default: str = "") -> str:
    for value in values:
        text = str(value or "").strip()
        if text:
            return text
    return default


def _action_tone(status: str, score: float) -> str:
    if status in {"風控優先", "減碼觀察"} or score >= 85:
        return "tone-warn"
    if status in {"續抱", "健康"}:
        return "tone-accent"
    return "tone-muted"


def _compact_money(value: Any) -> str:
    number = _safe_number(value)
    sign = "+" if number > 0 else ""
    return f"{sign}{number:,.0f}"


def build_holding_action_rows(portfolio_risk: dict[str, Any], holdings_rows: Any) -> list[dict[str, Any]]:
    holding_lookup: dict[str, dict[str, Any]] = {}
    if isinstance(holdings_rows, pd.DataFrame) and not holdings_rows.empty:
        for _, holding in holdings_rows.fillna("").iterrows():
            stock_id = normalize_stock_id(holding.get("stock_id", ""))
            if stock_id:
                holding_lookup[stock_id] = holding.to_dict()

    rows: list[dict[str, Any]] = []
    for row in portfolio_risk.get("rows", []):
        stock_id = normalize_stock_id(row.get("stock_id", ""))
        holding = holding_lookup.get(stock_id, {})
        status = _first_non_empty(row.get("risk_status"), default="觀察")
        value_ratio = _safe_number(row.get("value_ratio"))
        stop_gap = _safe_number(row.get("stop_gap_pct"), 999)
        pnl = _safe_number(row.get("pnl"))
        max_loss = abs(_safe_number(row.get("max_loss_at_stop")))

        score = 35.0
        if status == "風控優先":
            score += 45
        elif status == "減碼觀察":
            score += 30
        elif status == "續抱":
            score += 6
        if stop_gap <= 2:
            score += 18
        elif stop_gap <= 5:
            score += 10
        if value_ratio >= 35:
            score += 16
        elif value_ratio >= 20:
            score += 8
        if pnl < 0:
            score += 8

        if status == "風控優先" or stop_gap <= 2:
            next_step = "先確認停損價與可減碼股數，今天不加碼。"
        elif status == "減碼觀察" or value_ratio >= 35:
            next_step = "分批降低集中度，等風險解除再評估。"
        elif pnl > 0:
            next_step = "保留核心部位，設定移動停利。"
        else:
            next_step = "照既定停損與觀察條件追蹤。"

        reasons = [
            f"部位占比 {value_ratio:.1f}%，距停損 {stop_gap:.1f}%。",
            f"未實現損益 {_compact_money(pnl)}，停損曝險約 {max_loss:,.0f}。",
        ]
        if holding:
            reasons.append(f"庫存 {holding.get('shares', row.get('shares', 0))} 股，成本 {holding.get('cost_price', row.get('cost_price', '--'))}。")

        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": row.get("stock_name", ""),
                "status": status,
                "reasons": reasons,
                "next_steps": [next_step],
                "score": round(min(score, 100), 0),
                "tone": _action_tone(status, score),
                "value_ratio": round(value_ratio, 2),
                "stop_gap_pct": round(stop_gap, 2),
                "pnl": round(pnl, 2),
            }
        )

    return sorted(rows, key=lambda item: (_safe_number(item.get("score")), _safe_number(item.get("value_ratio"))), reverse=True)


def build_position_health_matrix(portfolio_risk: dict[str, Any]) -> list[dict[str, Any]]:
    cells = {
        "high_close": {
            "title": "高占比 × 接近停損",
            "subtitle": "最需要先處理",
            "tone": "tone-warn",
            "items": [],
        },
        "high_far": {
            "title": "高占比 × 遠離停損",
            "subtitle": "留意集中度",
            "tone": "tone-accent",
            "items": [],
        },
        "low_close": {
            "title": "低占比 × 接近停損",
            "subtitle": "小部位也要守紀律",
            "tone": "tone-warn",
            "items": [],
        },
        "low_far": {
            "title": "低占比 × 遠離停損",
            "subtitle": "維持追蹤",
            "tone": "tone-muted",
            "items": [],
        },
    }
    for row in portfolio_risk.get("rows", []):
        value_ratio = _safe_number(row.get("value_ratio"))
        stop_gap = _safe_number(row.get("stop_gap_pct"), 999)
        high = value_ratio >= 25
        close = stop_gap <= 5
        key = "high_close" if high and close else "high_far" if high else "low_close" if close else "low_far"
        label = f"{row.get('stock_name', '')} {row.get('stock_id', '')}".strip()
        cells[key]["items"].append(f"{label}｜占比 {value_ratio:.1f}%｜距停損 {stop_gap:.1f}%")

    result: list[dict[str, Any]] = []
    for cell in cells.values():
        items = cell["items"]
        if items:
            summary = f"{len(items)} 檔：{items[0]}"
        else:
            summary = "目前沒有持股落在這一區。"
        result.append({**cell, "count": len(items), "summary": summary})
    return result


def build_decision_center_summary(portfolio_risk: dict[str, Any] | None = None) -> dict[str, Any]:
    portfolio_risk = portfolio_risk if portfolio_risk is not None else build_portfolio_risk_report()
    freshness = build_data_freshness_summary()
    watch_cache = read_watchlist_rank_cache()
    priority_actions = _priority_from_risk(portfolio_risk) + _priority_from_watchlist(watch_cache)
    priority_actions = sorted(priority_actions, key=lambda row: _safe_number(row.get("priority")), reverse=True)[:5]
    watch_focus = _priority_from_watchlist(watch_cache)[:5]
    status = "風控優先" if any(row.get("status") == "風控優先" for row in priority_actions) else freshness.get("status", "正常")
    summary = {
        "status": status,
        "headline": "先看高風險持股，再看已更新的觀察排行。",
        "risk_count": portfolio_risk.get("summary", {}).get("risk_count", 0),
        "watch_count": len(watch_cache[watch_cache["error"].astype(str).str.strip() == ""]) if not watch_cache.empty else 0,
        "data_health": freshness.get("status", "資料不足"),
        "generated_at": _now_text(),
    }
    payload = {
        "summary": summary,
        "priority_actions": priority_actions,
        "watchlist_focus": watch_focus,
        "freshness": freshness,
        "portfolio_risk": portfolio_risk.get("summary", {}),
    }
    _write_json(decision_center_cache_path(), payload)
    return payload
